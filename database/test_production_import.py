"""Production authorization tests: mocked DBs only; never connect or write SQL."""
import copy
from contextlib import contextmanager, ExitStack
import hashlib
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from . import production_import as prod
from . import staging_import as imp
from . import full_import
from .test_staging_import import make_plan, row


def baseline():
    return dict(schema_sha256=imp.digest(imp.schema_contract()),
        counts=dict(prod.BASELINE_COUNTS), fingerprints={t:'a'*64 for t in imp.TABLES},
        sequences={t+'_'+('document_id' if t=='payment_documents' else 'source_row_number' if t=='retail_import'
            else t[:-1]+'_id')+'_seq':dict(last_value=1,is_called=False) for t in imp.TABLES},
        database_properties=dict(encoding='UTF8',datlocprovider='c',datcollate='test',datctype='test',datlocale=None))


def audited_fixture_plan():
    plan=make_plan(target=dict(database=prod.TARGET['database'],address=prod.TARGET['address'],port=5432,role='operator'))
    plan.audited=True
    plan.summary.update(existing_complete_invoices=0,would_create_invoices=25851,would_create_invoice_items=538438,
                        would_create_customers=0,would_create_products=0)
    return plan


class FakeDB:
    autocommit=True
    def __init__(self):
        self.info=SimpleNamespace(host='127.0.0.1',port=5432)
        self.events=[]
        self.execute=MagicMock(return_value=SimpleNamespace(fetchone=lambda:dict(prod.TARGET,
            replication_role='origin',triggers_enabled=True)))
    @contextmanager
    def transaction(self):
        self.events.append('begin')
        try:yield
        except BaseException:
            self.events.append('rollback');raise
        else:self.events.append('commit')


class TargetTests(unittest.TestCase):
    def test_exact_target_passes(self):
        self.assertEqual(prod.verify_target(FakeDB()),prod.TARGET)

    def test_every_server_identity_component_is_required(self):
        for key,value in [('database','retail_import_test_foo'),('address','192.0.2.1/32'),('port',54777),
                          ('system_identifier','different'),('data_directory','C:/wrong/data')]:
            with self.subTest(key=key):
                db=FakeDB();found=dict(prod.TARGET,replication_role='origin',triggers_enabled=True);found[key]=value
                db.execute.return_value.fetchone=lambda:found
                with self.assertRaises(imp.PlanError):prod.verify_target(db)

    def test_connection_endpoint_mismatch_refuses_before_sql(self):
        for host,port in [('localhost',5432),('127.0.0.1',54777)]:
            db=FakeDB();db.info=SimpleNamespace(host=host,port=port)
            with self.subTest(host=host,port=port),self.assertRaises(imp.PlanError):prod.verify_target(db)
            db.execute.assert_not_called()

    def test_disabled_integrity_checks_refused(self):
        for role,enabled in [('replica',True),('origin',False)]:
            db=FakeDB()
            db.execute.return_value.fetchone=lambda:dict(prod.TARGET,replication_role=role,triggers_enabled=enabled)
            with self.subTest(role=role,enabled=enabled),self.assertRaises(imp.PlanError):prod.verify_target(db)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.archive=self.root/'backup.dump'
        self.archive.write_bytes(b'fixture archive; pg_restore is mocked')
        self.sha=hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.baseline=baseline()
        self.reports=[dict(stages=dict(source_baseline_verified=dict(baseline=self.baseline,identity=prod.TARGET),
            backup_created_and_archive_verified=dict(sha256=self.sha,path=str(self.archive)))),
            dict(status='passed_restore_and_readonly_planning',stages=dict(
                restore_verified=dict(restored=copy.deepcopy(self.baseline)),existing_backup_preserved=dict(sha256=self.sha))),
            dict(status='passed_representative_full_import_and_idempotency',authorized_database='retail_import_test_fixture',
                authorized_port=55432,authorized_system_identifier='lab',stages=dict(
                full_import_passed=dict(result=dict(verified_backup_sha256=self.sha),verification=dict(
                    counts=prod.FINAL_COUNTS,source_field_mismatches=0,missing_source_rows=0,
                    per_invoice_total_mismatches=0,fk_orphans=0,exclusions=dict(invoices=49,rows=3471,imported=0),
                    protected_table_fingerprints_unchanged=True,line_checks=dict(signed_total='9704479.02'))),
                idempotency_passed=dict(result=dict(inserted_invoices=0,inserted_invoice_items=0,verified_backup_sha256=self.sha),
                    all_eight_data_fingerprints_unchanged=True,all_sequence_states_unchanged=True,schema_unchanged=True)))]
        self.paths=prod.EvidencePaths(self.archive,*(self.root/name for name in ['baseline.json','restore.json','isolated.json']))
        self.save_reports()
        self.addCleanup(patch.stopall)
        patch.object(prod,'BACKUP_SHA256',self.sha).start()
        toc='\n'.join('1 TABLE DATA public '+t+' owner' for t in imp.TABLES)+'\n1 SEQUENCE SET public invoices_invoice_id_seq owner'
        self.tool=patch.object(prod.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=toc)).start()

    def save_reports(self):
        for path,report in zip((self.paths.baseline_report,self.paths.restore_report,self.paths.isolated_report),self.reports):
            path.write_text(json.dumps(report),encoding='utf-8')

    def test_valid_complete_evidence_passes_and_list_is_readonly(self):
        result=prod.load_evidence(self.paths)
        self.assertEqual(result['baseline'],self.baseline)
        self.assertEqual(len(result['sha256']),64)
        self.assertEqual(self.tool.call_args.args[0][1],'--list')
        self.assertNotIn('--dbname',self.tool.call_args.args[0])

    def test_missing_or_modified_backup_refused(self):
        self.archive.write_bytes(b'changed')
        with self.assertRaises(imp.PlanError):prod.load_evidence(self.paths)
        self.tool.assert_not_called()
        self.archive.unlink()
        with self.assertRaises(FileNotFoundError):prod.load_evidence(self.paths)

    def test_backup_inside_repo_refused(self):
        with patch.object(imp,'ROOT',self.root),self.assertRaisesRegex(imp.PlanError,'outside'):
            prod.load_evidence(self.paths)

    def test_unreadable_or_incomplete_archive_refused(self):
        for result in [SimpleNamespace(returncode=1,stdout=''),SimpleNamespace(returncode=0,stdout='partial')]:
            self.tool.return_value=result
            with self.subTest(result=result),self.assertRaises(imp.PlanError):prod.load_evidence(self.paths)

    def test_mismatched_baseline_target_schema_and_counts_refused(self):
        original=copy.deepcopy(self.reports)
        mutations=[lambda r:r[0]['stages']['source_baseline_verified']['identity'].update(port=54777),
            lambda r:r[0]['stages']['source_baseline_verified']['baseline']['counts'].update(invoices=1),
            lambda r:r[0]['stages']['source_baseline_verified']['baseline'].update(schema_sha256='f'*64),
            lambda r:r[0]['stages']['backup_created_and_archive_verified'].update(sha256='f'*64)]
        for mutate in mutations:
            self.reports=copy.deepcopy(original);mutate(self.reports);self.save_reports()
            with self.subTest(mutation=mutate),self.assertRaises(imp.PlanError):prod.load_evidence(self.paths)

    def test_missing_restore_or_failed_reconciliation_refused(self):
        original=copy.deepcopy(self.reports)
        mutations=[lambda r:r[1].update(status='failed'),
            lambda r:r[1]['stages']['restore_verified']['restored']['fingerprints'].update(customers='f'*64),
            lambda r:r[2]['stages']['full_import_passed']['verification'].update(fk_orphans=1),
            lambda r:r[2]['stages']['idempotency_passed']['result'].update(inserted_invoices=1),
            lambda r:r[2].update(authorized_system_identifier=prod.TARGET['system_identifier'])]
        for mutate in mutations:
            self.reports=copy.deepcopy(original);mutate(self.reports);self.save_reports()
            with self.subTest(mutation=mutate),self.assertRaises(imp.PlanError):prod.load_evidence(self.paths)

    def test_evidence_bytes_are_bound_to_approval_hash(self):
        before=prod.load_evidence(self.paths)['sha256']
        self.reports[2]['review_note']='changed';self.save_reports()
        self.assertNotEqual(prod.load_evidence(self.paths)['sha256'],before)


class ExecutionTests(unittest.TestCase):
    @contextmanager
    def workflow(self):
        plan=audited_fixture_plan();base=baseline();state=dict(base,constraint_attributes=[],sequence_parameters=[])
        evidence=dict(baseline=base,sha256='e'*64)
        db=FakeDB();auth=prod.Authorization(prod.CONFIRMATION,plan.plan_hash,'c'*64,'e'*64)
        with ExitStack() as stack:
            mocks={}
            for name,kwargs in {
                'load_evidence':dict(return_value=evidence),'capture_state':dict(return_value=state),
                'verify_target':dict(return_value=prod.TARGET),'code_sha256':dict(return_value='c'*64),
                'verify_post_import':dict(return_value=dict(final_counts=prod.FINAL_COUNTS))}.items():
                mocks[name]=stack.enter_context(patch.object(prod,name,**kwargs))
            mocks['read_plan']=stack.enter_context(patch.object(imp,'read_plan',return_value=plan))
            mocks['insert']=stack.enter_context(patch.object(imp,'_insert_invoices',return_value=dict(
                inserted_invoices=25851,inserted_invoice_items=538438)))
            yield db,auth,plan,state,mocks

    def test_successful_authorization_and_atomic_commit_with_mock_db(self):
        with self.workflow() as (db,auth,plan,state,m):
            result=prod.apply_production(db,None,auth)
            self.assertEqual(result['inserted_invoices'],25851)
            m['insert'].assert_called_once_with(db,plan,list(plan.invoices))
            self.assertEqual(db.events,['begin','commit','begin','commit'])
            statements=[c.args[0] for c in db.execute.call_args_list]
            self.assertTrue(statements[0].endswith('READ ONLY'))
            self.assertIn('SET TRANSACTION ISOLATION LEVEL SERIALIZABLE, READ WRITE',statements)

    def test_invalid_authorization_refused_before_sql(self):
        for phrase,hashes in [('yes',('a'*64,)*3),(prod.CONFIRMATION,('',)*3),
                             (prod.CONFIRMATION,('x'*64,)*3)]:
            db=FakeDB()
            with self.subTest(phrase=phrase),self.assertRaises(imp.PlanError):
                prod.apply_production(db,None,prod.Authorization(phrase,*hashes))
            db.execute.assert_not_called();self.assertEqual(db.events,[])

    def test_approved_hash_mismatch_refuses_before_write_transaction(self):
        for field in ['plan_sha256','code_sha256','evidence_sha256']:
            with self.workflow() as (db,auth,plan,state,m):
                values=dict(confirmation=auth.confirmation,plan_sha256=auth.plan_sha256,
                    code_sha256=auth.code_sha256,evidence_sha256=auth.evidence_sha256)
                values[field]='f'*64
                with self.subTest(field=field),self.assertRaises(imp.PlanError):
                    prod.apply_production(db,None,prod.Authorization(**values))
                m['insert'].assert_not_called();self.assertEqual(db.events,['begin','commit'])

    def test_changed_baseline_under_lock_refuses_inserts_and_rolls_back(self):
        for field in prod.BASELINE_FIELDS:
            with self.workflow() as (db,auth,plan,state,m):
                changed=copy.deepcopy(state);changed[field]='changed'
                m['capture_state'].side_effect=[state,changed]
                with self.subTest(field=field),self.assertRaises(imp.PlanError):prod.apply_production(db,None,auth)
                m['insert'].assert_not_called();self.assertEqual(db.events[-1],'rollback')

    def test_target_changed_under_lock_refuses_inserts(self):
        with self.workflow() as (db,auth,plan,state,m):
            m['verify_target'].side_effect=[prod.TARGET,imp.PlanError('wrong target')]
            with self.assertRaises(imp.PlanError):prod.apply_production(db,None,auth)
            m['insert'].assert_not_called();self.assertEqual(db.events[-1],'rollback')

    def test_code_or_evidence_changed_under_lock_refuses_inserts(self):
        for which in ('code','evidence'):
            with self.workflow() as (db,auth,plan,state,m):
                if which=='code':m['code_sha256'].side_effect=['c'*64,'f'*64]
                else:m['load_evidence'].side_effect=[dict(baseline=baseline(),sha256='e'*64),dict(baseline=baseline(),sha256='f'*64)]
                with self.subTest(which=which),self.assertRaises(imp.PlanError):prod.apply_production(db,None,auth)
                m['insert'].assert_not_called();self.assertEqual(db.events[-1],'rollback')

    def test_insert_failure_or_postcheck_failure_rolls_back(self):
        for phase in ('insert','verify_post_import'):
            with self.workflow() as (db,auth,plan,state,m):
                m[phase].side_effect=RuntimeError('simulated failure')
                with self.subTest(phase=phase),self.assertRaises(RuntimeError):prod.apply_production(db,None,auth)
                self.assertEqual(db.events[-1],'rollback')

    def test_mismatched_insert_counts_roll_back(self):
        with self.workflow() as (db,auth,plan,state,m):
            m['insert'].return_value=dict(inserted_invoices=1,inserted_invoice_items=1)
            with self.assertRaises(imp.PlanError):prod.apply_production(db,None,auth)
            self.assertEqual(db.events[-1],'rollback')

    def test_changed_code_before_commit_rolls_back(self):
        with self.workflow() as (db,auth,plan,state,m):
            m['code_sha256'].side_effect=['c'*64,'c'*64,'f'*64]
            with self.assertRaises(imp.PlanError):prod.apply_production(db,None,auth)
            self.assertEqual(db.events[-1],'rollback')

    def test_existing_invoices_or_changed_plan_are_rejected(self):
        for key,value in [('existing_complete_invoices',1),('would_create_invoices',25850),('would_create_products',1)]:
            plan=audited_fixture_plan();plan.summary[key]=value
            with self.subTest(key=key),self.assertRaises(imp.PlanError):prod.check_plan(plan)

    def test_non_autocommit_connection_is_rejected(self):
        db=FakeDB();db.autocommit=False
        with self.assertRaises(imp.PlanError):prod.preflight(db,None)
        self.assertEqual(db.events,[])


class PostImportTests(unittest.TestCase):
    @contextmanager
    def scenario(self):
        plan=audited_fixture_plan();final=copy.deepcopy(plan)
        final.summary.update(would_create_invoices=0,would_create_invoice_items=0)
        before=dict(baseline(),constraint_attributes=[],sequence_parameters=[])
        after=copy.deepcopy(before);after['counts']=dict(prod.FINAL_COUNTS)
        db=FakeDB()
        db.execute.return_value.fetchone=lambda:dict(lines=538438,total='9704479.02',repeated_sources=0)
        with patch.object(imp,'read_plan',return_value=final),patch.object(prod,'capture_state',return_value=after):
            yield db,plan,final,before,after

    def test_complete_matching_reconciliation_passes(self):
        with self.scenario() as (db,plan,final,before,after):
            result=prod.verify_post_import(db,before,plan)
            self.assertTrue(result['complete_source_reconciliation'])
            self.assertEqual(result['final_counts'],prod.FINAL_COUNTS)

    def test_incomplete_source_or_changed_plan_refused(self):
        for mutation in ('missing','plan'):
            with self.scenario() as (db,plan,final,before,after):
                if mutation=='missing':final.summary['would_create_invoice_items']=1
                else:final.fingerprints['retail_import']='changed'
                with self.subTest(mutation=mutation),self.assertRaises(imp.PlanError):
                    prod.verify_post_import(db,before,plan)

    def test_changed_counts_schema_or_constraint_attributes_refused(self):
        for field in ('counts','schema_sha256','constraint_attributes','sequence_parameters'):
            with self.scenario() as (db,plan,final,before,after):
                after[field]='changed'
                with self.subTest(field=field),self.assertRaises(imp.PlanError):
                    prod.verify_post_import(db,before,plan)

    def test_any_protected_table_fingerprint_change_refused(self):
        for table in imp.PROTECTED:
            with self.scenario() as (db,plan,final,before,after):
                after['fingerprints'][table]='changed'
                with self.subTest(table=table),self.assertRaises(imp.PlanError):
                    prod.verify_post_import(db,before,plan)

    def test_protected_sequence_change_refused(self):
        with self.scenario() as (db,plan,final,before,after):
            after['sequences']['products_product_id_seq']['last_value']+=1
            with self.assertRaises(imp.PlanError):prod.verify_post_import(db,before,plan)

    def test_bad_total_duplicate_source_or_line_count_refused(self):
        for field,value in [('total','0.00'),('lines',538437),('repeated_sources',1)]:
            with self.scenario() as (db,plan,final,before,after):
                result=dict(lines=538438,total='9704479.02',repeated_sources=0);result[field]=value
                db.execute.return_value.fetchone=lambda:result
                with self.subTest(field=field),self.assertRaises(imp.PlanError):
                    prod.verify_post_import(db,before,plan)


class EntryPointTests(unittest.TestCase):
    def args(self):
        return ['--backup','b','--baseline-report','s','--restore-report','r','--isolated-report','i']

    def test_new_default_and_preflight_cli_cannot_call_writer(self):
        checked=dict(target=prod.TARGET,plan=audited_fixture_plan(),code_sha256='c'*64,evidence=dict(sha256='e'*64))
        with patch.object(prod,'connect_readonly'),patch.object(prod,'preflight',return_value=checked), \
             patch.object(prod,'apply_production') as write,patch('sys.stdout',new_callable=StringIO):
            self.assertEqual(prod.main(self.args()),0)
            self.assertEqual(prod.main(self.args()+['--preflight']),0)
            write.assert_not_called()

    def test_execute_requires_confirmation_and_hashes_before_connect(self):
        with patch.object(prod,'connect_readonly') as connect,patch('sys.stdout',new_callable=StringIO):
            self.assertEqual(prod.main(self.args()+['--execute-production']),1)
            connect.assert_not_called()

    def test_approval_arguments_without_execution_flag_are_rejected(self):
        with patch.object(prod,'connect_readonly') as connect,patch('sys.stdout',new_callable=StringIO):
            self.assertEqual(prod.main(self.args()+['--confirm',prod.CONFIRMATION]),1)
            connect.assert_not_called()

    def test_existing_dryrun_launcher_still_rejects_execution(self):
        with patch.object(full_import,'run') as run,patch('sys.stderr',new_callable=StringIO):
            with self.assertRaises(SystemExit):full_import.main(['--execute-production'])
            run.assert_not_called()

    def test_connection_always_starts_readonly_on_fixed_endpoint(self):
        env=dict(PGHOST='127.0.0.1',PGPORT='5432',PGDATABASE='retail_management_db',PGUSER='operator',PGPASSWORD='fake')
        with patch.dict('os.environ',env,clear=True),patch.object(prod,'load_dotenv'),patch.object(prod.psycopg,'connect') as connect:
            prod.connect_readonly()
            kw=connect.call_args.kwargs
            self.assertEqual((kw['host'],kw['port'],kw['dbname']),('127.0.0.1',5432,'retail_management_db'))
            self.assertEqual(kw['options'],'-c default_transaction_read_only=on')

    def test_cli_driver_exception_is_sanitized(self):
        with patch.object(prod,'connect_readonly',side_effect=RuntimeError('private-secret')),patch('sys.stdout',new_callable=StringIO) as out:
            self.assertEqual(prod.main(self.args()),1)
            self.assertNotIn('private-secret',out.getvalue())


class SharedInsertTests(unittest.TestCase):
    def test_exact_existing_mapping_is_used_without_catalog_writes(self):
        plan=make_plan([row(1,invoice='C1',quantity='-2',price='0',customer=None),
                        row(2,invoice='C1',quantity='-2',price='0',customer=None)],customers=[])
        db=MagicMock();db.execute.return_value.fetchone.return_value=dict(invoice_id=42)
        result=imp._insert_invoices(db,plan,['C1'])
        self.assertEqual(result,dict(inserted_invoices=1,inserted_invoice_items=2))
        self.assertEqual(db.execute.call_args.args[1],('C1',plan.invoices['C1'][0].invoice_date,None,'UK'))
        lines=db.cursor.return_value.__enter__.return_value.executemany.call_args.args[1]
        self.assertEqual([r[-1] for r in lines],[1,2])
        self.assertTrue(all(r[0]==42 and r[1]==31 and r[2]==-2 and r[3]==0 for r in lines))
        self.assertIn('INSERT INTO public.invoices',db.execute.call_args.args[0])
        self.assertIn('INSERT INTO public.invoice_items',db.cursor.return_value.__enter__.return_value.executemany.call_args.args[0])


if __name__=='__main__':unittest.main()
