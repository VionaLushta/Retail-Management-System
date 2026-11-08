"""Importer unit tests: pure fixtures/mocks only, never connect to PostgreSQL.

Run: python -B -m unittest database.test_staging_import -v
Database-backed verification is an explicitly invoked --dry-run, not this suite.
"""
import copy
from datetime import datetime
from decimal import Decimal
from io import StringIO
import unittest
from unittest.mock import MagicMock, patch

from . import full_import as cli
from . import plan_full_import as launcher
from . import staging_import as imp


def row(n=1, invoice='S1', stock='SKU', quantity='2', price='1.25',
        date='2010-12-01 08:26:00', customer='00123', country='UK'):
    return dict(source_row_number=n, invoice_no=invoice, stock_code=stock,
                description='Description', quantity=quantity, unit_price=price,
                invoice_date=date, customer_id=customer, country=country)


def make_plan(rows=None, customers=None, products=None, headers=None, items=None, **kw):
    return imp.prepare_plan(rows if rows is not None else [row()],
        customers if customers is not None else [dict(customer_id=17, source_customer_id='00123',
            country='Different catalog country', first_name='Existing', unit_price='irrelevant')],
        products if products is not None else [dict(product_id=31, stock_code='SKU',
            description='Existing catalog description', unit_price=Decimal('99.99'), is_active=True)],
        headers or [], items or [], audited=False, **kw)


def materialized(plan):
    """Represent already imported records without issuing any SQL."""
    headers, items = [], []
    for iid, (inv, lines) in enumerate(plan.invoices.items(), 100):
        first = lines[0]
        headers.append(dict(invoice_id=iid, invoice_no=inv, invoice_date=first.invoice_date,
            customer_id=plan.customer_ids.get(first.source_customer_id), country=first.country))
        for r in lines:
            items.append(dict(invoice_item_id=len(items)+1, invoice_id=iid,
                product_id=plan.product_ids[r.stock_code], quantity=r.quantity,
                unit_price=r.unit_price, source_row_number=r.source_row_number))
    return headers, items


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.contract = imp.schema_contract()

    def test_current_schema_contract(self):
        columns = self.contract['columns']
        self.assertEqual(columns['customers.source_customer_id']['type'], 'character varying(40)')
        self.assertEqual(columns['products.unit_price']['type'], 'numeric(12,2)')
        self.assertIn('invoice_items.source_row_number', columns)
        self.assertIn('invoices.country', columns)
        self.assertEqual(columns['invoices.invoice_id']['identity'], 'a')
        self.assertNotIn('customers.original_customer_id', columns)
        self.assertNotIn('products.current_price', columns)
        self.assertEqual(imp.validate_schema(copy.deepcopy(self.contract)), imp.digest(self.contract))

    def test_old_column_name_rejected(self):
        actual = copy.deepcopy(self.contract)
        actual['columns']['products.current_price'] = actual['columns'].pop('products.unit_price')
        with self.assertRaisesRegex(imp.PlanError, 'columns'):
            imp.validate_schema(actual)

    def test_wrong_type_default_nullability_or_identity_rejected(self):
        for field, value in [('type', 'numeric(10,3)'), ('not_null', False),
                             ('default', '42'), ('identity', 'a')]:
            with self.subTest(field=field):
                actual = copy.deepcopy(self.contract)
                actual['columns']['invoice_items.unit_price'][field] = value
                with self.assertRaises(imp.PlanError):
                    imp.validate_schema(actual)

    def test_missing_fk_and_unique_source_index_rejected(self):
        for group, name in [('constraints', 'invoice_items.invoice_items_product_id_fkey'),
                            ('indexes', 'uq_invoice_items_source_row')]:
            with self.subTest(group=group):
                actual = copy.deepcopy(self.contract)
                del actual[group][name]
                with self.assertRaises(imp.PlanError):
                    imp.validate_schema(actual)

    def test_changed_delete_action_rejected(self):
        actual = copy.deepcopy(self.contract)
        actual['constraints']['customers.fk_customers_users'] = 'FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE SET NULL'
        with self.assertRaises(imp.PlanError):
            imp.validate_schema(actual)


class CheckRepresentationTests(unittest.TestCase):
    # Captured restored-catalog definitions, independent of the implementation's
    # construction of its allowlist. No PostgreSQL connection is made here.
    RESTORED = {
        'customers.customers_identity_data_source_check': "CHECK (((identity_data_source)::text = ANY (ARRAY[('not_provided'::character varying)::text, ('verified'::character varying)::text, ('synthetic'::character varying)::text])))",
        'payments.payments_payment_status_check': "CHECK (((payment_status)::text = ANY (ARRAY[('pending'::character varying)::text, ('completed'::character varying)::text, ('failed'::character varying)::text, ('refunded'::character varying)::text])))",
        'users.users_role_check': "CHECK (((role)::text = ANY (ARRAY[('super_admin'::character varying)::text, ('supervisor'::character varying)::text, ('payment_admin'::character varying)::text, ('customer'::character varying)::text])))",
    }

    def setUp(self):
        self.contract = imp.schema_contract()

    def test_each_restored_check_is_equivalent_and_hash_is_stable(self):
        for name, definition in self.RESTORED.items():
            with self.subTest(name=name):
                actual = copy.deepcopy(self.contract)
                actual['constraints'][name] = definition
                before = copy.deepcopy(actual)
                self.assertEqual(imp.validate_schema(actual), imp.digest(self.contract))
                self.assertEqual(actual, before, 'Validation must not mutate raw diagnostics')

    def test_all_restored_checks_and_reverse_comparison(self):
        restored = copy.deepcopy(self.contract)
        restored['constraints'].update(self.RESTORED)
        self.assertEqual(imp.validate_schema(restored), imp.validate_schema(self.contract))
        self.assertEqual(imp.validate_schema(self.contract, restored), imp.validate_schema(restored))

    def test_changed_values_operators_columns_casts_and_attributes_are_rejected(self):
        for name, definition in self.RESTORED.items():
            mutations = [definition.replace(' = ANY ', ' <> ANY '),
                definition.replace(' = ANY ', ' = ALL '),
                definition.replace('::text =', '::varchar ='),
                definition.replace('character varying', 'character varying(10)'),
                definition.replace(')::text =', '_changed)::text ='),
                definition.replace('ARRAY[', "ARRAY[('unexpected'::character varying)::text, "),
                definition + ' NOT VALID', definition + ' NOT ENFORCED',
                definition + ' DEFERRABLE', definition + ' OR true']
            for value in ('not_provided', 'pending', 'super_admin'):
                if "'" + value + "'" in definition:
                    mutations.append(definition.replace("'" + value + "'", "'changed'"))
            for mutated in mutations:
                with self.subTest(name=name, mutation=mutated):
                    actual = copy.deepcopy(self.contract)
                    actual['constraints'][name] = mutated
                    with self.assertRaisesRegex(imp.PlanError, 'constraints'):
                        imp.validate_schema(actual)

    def test_changed_whole_array_values_are_also_rejected(self):
        for name in self.RESTORED:
            actual = copy.deepcopy(self.contract)
            actual['constraints'][name] = actual['constraints'][name].replace('ARRAY[', "ARRAY['changed'::character varying, ")
            with self.subTest(name=name), self.assertRaises(imp.PlanError):
                imp.validate_schema(actual)

    def test_missing_extra_or_renamed_constraint_rejected(self):
        name = 'users.users_role_check'
        for mode in ('missing', 'extra', 'renamed'):
            actual = copy.deepcopy(self.contract)
            if mode != 'extra':
                del actual['constraints'][name]
            if mode != 'missing':
                actual['constraints']['users.other_role_check'] = self.RESTORED[name]
            with self.subTest(mode=mode), self.assertRaises(imp.PlanError):
                imp.validate_schema(actual)

    def test_unknown_names_and_unrelated_checks_are_not_normalized(self):
        for name, definition in self.RESTORED.items():
            self.assertEqual(imp.constraint_signature('other.' + name, definition), definition)
        name = 'payments.payments_amount_check'
        actual = copy.deepcopy(self.contract)
        actual['constraints'].update(self.RESTORED)
        actual['constraints'][name] = 'CHECK ((amount > (0)::numeric))'
        with self.assertRaises(imp.PlanError):
            imp.validate_schema(actual)

    def test_foreign_key_changes_still_fail_with_equivalent_checks(self):
        name = 'invoice_items.invoice_items_product_id_fkey'
        definition = self.contract['constraints'][name]
        for changed in [definition.replace('product_id)', 'invoice_id)', 1),
                        definition.replace('products(', 'customers('),
                        definition.replace('RESTRICT', 'CASCADE'),
                        definition + ' ON UPDATE CASCADE', definition + ' DEFERRABLE']:
            actual = copy.deepcopy(self.contract)
            actual['constraints'].update(self.RESTORED)
            actual['constraints'][name] = changed
            with self.subTest(changed=changed), self.assertRaises(imp.PlanError):
                imp.validate_schema(actual)

    def test_columns_indexes_and_identity_remain_strict(self):
        for group, name in [('columns', 'invoices.invoice_id'), ('indexes', 'uq_invoice_items_source_row')]:
            actual = copy.deepcopy(self.contract)
            actual['constraints'].update(self.RESTORED)
            if group == 'columns':
                actual[group][name]['identity'] = 'd'
            else:
                del actual[group][name]
            with self.subTest(group=group), self.assertRaises(imp.PlanError):
                imp.validate_schema(actual)


class GroupingPolicyTests(unittest.TestCase):
    def test_preserves_duplicate_rows_source_numbers_and_historical_price(self):
        plan = make_plan([row(1), row(2)])
        self.assertEqual([r.source_row_number for r in plan.invoices['S1']], [1, 2])
        self.assertEqual(plan.summary['eligible_items'], 2)
        self.assertEqual(plan.summary['repeated_business_line_occurrences'], 1)
        self.assertEqual(plan.summary['signed_total'], '5.00')
        self.assertEqual(plan.invoices['S1'][0].unit_price, Decimal('1.25'))

    def test_preserves_cancelled_non_c_negative_zero_and_null_customer(self):
        plan = make_plan([row(1, 'C001', quantity='-2'),
                          row(2, 'S2', quantity='-1'),
                          row(3, 'S3', price='0', customer=None)])
        self.assertIn('C001', plan.invoices)
        self.assertEqual(plan.summary['negative_quantity_lines'], 2)
        self.assertEqual(plan.summary['cancelled_invoices'], 1)
        self.assertEqual(plan.summary['zero_price_lines'], 1)
        self.assertEqual(plan.summary['missing_customer_invoices'], 1)

    def test_groups_noncontiguous_invoice_rows(self):
        plan = make_plan([row(1, 'S1'), row(2, 'S2'), row(3, 'S1')])
        self.assertEqual(len(plan.invoices), 2)
        self.assertEqual([r.source_row_number for r in plan.invoices['S1']], [1, 3])

    def test_conflicting_dates_exclude_whole_invoice(self):
        plan = make_plan([row(1), row(2, date='2010-12-01 08:27:00')])
        self.assertEqual(plan.invoices, {})
        self.assertEqual(plan.excluded['S1'], dict(reasons=['conflicting_datetime'], rows=2))

    def test_conflicting_customer_or_country_excludes_whole_invoice(self):
        for kw in [dict(customer=None), dict(customer='999'), dict(country='France')]:
            with self.subTest(kw=kw):
                plan = make_plan([row(1), row(2, **kw)])
                self.assertEqual(plan.summary['excluded_rows'], 2)
                self.assertIn('other_constraint_issue', plan.excluded['S1']['reasons'])

    def test_negative_and_subcent_prices_hold_entire_invoice(self):
        for price, reason in [('-1.00', 'negative_price'), ('0.001', 'unsupported_price_precision')]:
            with self.subTest(price=price):
                plan = make_plan([row(1), row(2, price=price)])
                self.assertEqual(plan.summary['eligible_items'], 0)
                self.assertEqual(plan.summary['excluded_rows'], 2)
                self.assertIn(reason, plan.excluded['S1']['reasons'])

    def test_quantity_bounds_and_exact_precision(self):
        for quantity in ['2147483648', '-2147483649', '1.5', 'NaN', 'Infinity', 'bad', None]:
            with self.subTest(quantity=quantity), self.assertRaises(imp.PlanError):
                make_plan([row(quantity=quantity)])
        self.assertEqual(make_plan([row(quantity='-2147483648')]).invoices['S1'][0].quantity, -2147483648)
        self.assertEqual(make_plan([row(price='1.2500')]).invoices['S1'][0].unit_price, Decimal('1.25'))

    def test_malformed_price_or_timestamp_refuses_plan(self):
        for kw in [dict(price='NaN'), dict(price='Infinity'), dict(price='x'),
                   dict(date='01/12/2010 08:26'), dict(date='2010-12-01 08:26:00+00:00'),
                   dict(date='2010-02-30 08:26:00'), dict(date=None)]:
            with self.subTest(kw=kw), self.assertRaises(imp.PlanError):
                make_plan([row(**kw)])

    def test_duplicate_or_invalid_source_row_refuses_plan(self):
        with self.assertRaises(imp.PlanError):
            make_plan([row(1), row(1)])
        for n in [0, -1, True, '1']:
            with self.subTest(n=n), self.assertRaises(imp.PlanError):
                make_plan([row(n)])

    def test_audited_dataset_guard_not_bypassed_by_fixture_counts(self):
        with self.assertRaisesRegex(imp.PlanError, 'audited policy'):
            imp.prepare_plan([row()], [dict(customer_id=1, source_customer_id='00123')],
                             [dict(product_id=2, stock_code='SKU')], [], [])
        self.assertEqual(len(imp.EXCLUSIONS), 49)
        self.assertEqual(imp.EXPECTED['source_rows'], imp.EXPECTED['eligible_items'] + imp.EXPECTED['excluded_rows'])

    def test_price_overflow_held_without_rounding(self):
        plan = make_plan([row(price='10000000000')])
        self.assertIn('other_constraint_issue', plan.excluded['S1']['reasons'])


class MappingTests(unittest.TestCase):
    def test_reuses_ids_leading_zeros_and_does_not_mutate_catalog(self):
        customers = [dict(customer_id=17, source_customer_id='00123', country='France'),
                     dict(customer_id=99, source_customer_id='excluded-only')]
        products = [dict(product_id=31, stock_code='SKU', unit_price=Decimal('999.99'),
                         description='Preserve me', is_active=True)]
        before = copy.deepcopy((customers, products))
        plan = make_plan(customers=customers, products=products)
        self.assertEqual(plan.customer_ids['00123'], 17)
        self.assertEqual(plan.product_ids['SKU'], 31)
        self.assertEqual(plan.invoices['S1'][0].country, 'UK')
        self.assertEqual((customers, products), before)
        self.assertEqual(plan.summary['would_create_customers'], 0)
        self.assertEqual(plan.summary['would_create_products'], 0)

    def test_missing_nonblank_customer_and_product_refused(self):
        for kw in [dict(customers=[]), dict(products=[])]:
            with self.subTest(kw=kw), self.assertRaisesRegex(imp.PlanError, 'mapping'):
                make_plan(**kw)

    def test_missing_customer_is_null_not_fabricated(self):
        plan = make_plan([row(customer='  ')], customers=[])
        self.assertIsNone(plan.invoices['S1'][0].source_customer_id)
        headers, _ = materialized(plan)
        self.assertIsNone(headers[0]['customer_id'])

    def test_ambiguous_mapping_refused(self):
        with self.assertRaises(imp.PlanError):
            make_plan(customers=[dict(customer_id=1, source_customer_id='00123'),
                                 dict(customer_id=2, source_customer_id='00123')])
        with self.assertRaises(imp.PlanError):
            make_plan(products=[dict(product_id=1, stock_code=' SKU ')])


class IdempotencyTests(unittest.TestCase):
    def setUp(self):
        self.plan = make_plan([row(1), row(2), row(3, 'C2', quantity='-1')])
        self.headers, self.items = materialized(self.plan)

    def test_first_run_and_exact_rerun(self):
        self.assertEqual(imp.reconcile(self.plan, [], []), ['S1', 'C2'])
        self.assertEqual(imp.reconcile(self.plan, self.headers, self.items), [])

    def test_partial_completed_invoice_set_can_resume(self):
        self.assertEqual(imp.reconcile(self.plan, self.headers[:1], self.items[:2]), ['C2'])

    def test_partial_invoice_refused(self):
        with self.assertRaisesRegex(imp.PlanError, 'partial'):
            imp.reconcile(self.plan, self.headers, self.items[1:])

    def test_wrong_historical_price_product_quantity_or_provenance_refused(self):
        for key, value in [('unit_price', Decimal('99.99')), ('product_id', 999),
                           ('quantity', 42), ('source_row_number', 999)]:
            with self.subTest(key=key):
                items = copy.deepcopy(self.items)
                items[0][key] = value
                with self.assertRaises(imp.PlanError):
                    imp.reconcile(self.plan, self.headers, items)

    def test_wrong_date_customer_country_refused(self):
        for key, value in [('invoice_date', datetime(2020, 1, 1)), ('customer_id', None), ('country', None)]:
            with self.subTest(key=key):
                headers = copy.deepcopy(self.headers)
                headers[0][key] = value
                with self.assertRaises(imp.PlanError):
                    imp.reconcile(self.plan, headers, self.items)

    def test_missing_or_duplicate_provenance_refused(self):
        for value in [None, 2]:
            with self.subTest(value=value):
                items = copy.deepcopy(self.items)
                items[0]['source_row_number'] = value
                with self.assertRaises(imp.PlanError):
                    imp.reconcile(self.plan, self.headers, items)

    def test_extra_or_excluded_invoice_and_orphan_refused(self):
        headers = copy.deepcopy(self.headers)
        headers[0]['invoice_no'] = 'A563186'
        with self.assertRaises(imp.PlanError):
            imp.reconcile(self.plan, headers, self.items)
        items = copy.deepcopy(self.items)
        items[0]['invoice_id'] = 999
        with self.assertRaises(imp.PlanError):
            imp.reconcile(self.plan, self.headers, items)

    def test_fingerprint_binds_all_existing_record_fields(self):
        original = [dict(product_id=1, description='A', unit_price='2.00')]
        changed = copy.deepcopy(original)
        changed[0]['description'] = 'B'
        self.assertNotEqual(imp.rows_digest(original), imp.rows_digest(changed))
        self.assertNotEqual(make_plan(fingerprints={'products': 'a'}).plan_hash,
                            make_plan(fingerprints={'products': 'b'}).plan_hash)


class SafetyTests(unittest.TestCase):
    def test_cli_default_and_dry_run_only(self):
        with patch.object(cli, 'run', return_value=make_plan()) as run, patch('sys.stdout', new_callable=StringIO):
            self.assertEqual(cli.main([]), 0)
            self.assertEqual(cli.main(['--dry-run']), 0)
            self.assertEqual(run.call_count, 2)
        with patch.object(cli, 'run') as run, patch('sys.stderr', new_callable=StringIO):
            with self.assertRaises(SystemExit):
                cli.main(['--execute'])
            run.assert_not_called()

    def test_connection_is_read_only_and_api_role_is_selected(self):
        env = dict(PGHOST='127.0.0.1', PGPORT='5432', PGDATABASE='retail_management_db',
                   PGUSER='operator', PGPASSWORD='operator-test', API_PGUSER='reader', API_PGPASSWORD='reader-test')
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = dict(mode='on')
        with patch.dict('os.environ', env, clear=True), patch.object(cli, 'load_dotenv'), \
             patch.object(cli.psycopg, 'connect') as connect:
            connect.return_value.__enter__.return_value = db
            with cli.readonly_database():
                pass
            self.assertEqual(connect.call_args.kwargs['user'], 'reader')
            self.assertEqual(connect.call_args.kwargs['password'], 'reader-test')
            self.assertEqual(connect.call_args.kwargs['options'], '-c default_transaction_read_only=on')
            statements = [c.args[0].strip().upper() for c in db.execute.call_args_list]
            self.assertTrue(all(s.startswith(('SET ', 'SELECT ')) for s in statements))
            self.assertIn('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY', statements)

    def test_incomplete_api_credentials_refused_before_connect(self):
        env = dict(PGDATABASE='retail_management_db', API_PGUSER='reader')
        with patch.dict('os.environ', env, clear=True), patch.object(cli, 'load_dotenv'), \
             patch.object(cli.psycopg, 'connect') as connect:
            with self.assertRaises(imp.PlanError):
                with cli.readonly_database():
                    pass
            connect.assert_not_called()

    def test_driver_errors_are_sanitized(self):
        with patch.object(cli, 'run', side_effect=RuntimeError('secret=do-not-print')), \
             patch('sys.stdout', new_callable=StringIO) as output:
            self.assertEqual(cli.main([]), 1)
            self.assertNotIn('do-not-print', output.getvalue())

    def test_live_execution_refused_before_any_sql(self):
        plan = make_plan(target=dict(database='retail_management_db'))
        plan.audited = True
        db = MagicMock(autocommit=True)
        with self.assertRaisesRegex(imp.PlanError, 'live execution is disabled'):
            imp.apply_isolated(db, plan, approved_target=plan.target, original_target={}, verified_backup_sha256='a'*64)
        db.execute.assert_not_called()
        db.transaction.assert_not_called()

    def test_missing_backup_or_unvalidated_plan_refused_before_sql(self):
        plan = make_plan(target=dict(database='retail_import_test_fixture'))
        db = MagicMock(autocommit=True)
        with self.assertRaises(imp.PlanError):
            imp.apply_isolated(db, plan, approved_target=plan.target, original_target={}, verified_backup_sha256='a'*64)
        plan.audited = True
        with self.assertRaises(imp.PlanError):
            imp.apply_isolated(db, plan, approved_target=plan.target, original_target={}, verified_backup_sha256='')
        db.transaction.assert_not_called()

    def test_test_database_on_original_server_refused_before_sql(self):
        target = dict(database='retail_import_test_fixture', address='127.0.0.1/32', port=5432, role='lab')
        plan = make_plan(target=target)
        plan.audited = True
        db = MagicMock(autocommit=True)
        original = dict(database='retail_management_db', address='127.0.0.1/32', port=5432)
        with self.assertRaisesRegex(imp.PlanError, 'distinct'):
            imp.apply_isolated(db, plan, approved_target=target, original_target=original,
                               verified_backup_sha256='a'*64)
        db.transaction.assert_not_called()

    def test_excluded_test_subset_refused_before_sql(self):
        target = dict(database='retail_import_test_fixture', address='127.0.0.1/32', port=55432, role='lab')
        plan = make_plan(target=target)
        plan.audited = True
        original = dict(database='retail_management_db', address='127.0.0.1/32', port=5432)
        db = MagicMock(autocommit=True)
        with self.assertRaisesRegex(imp.PlanError, 'subset'):
            imp.apply_isolated(db, plan, approved_target=target, original_target=original,
                verified_backup_sha256='a'*64, invoice_numbers=['A563186'])
        db.transaction.assert_not_called()

    def test_wrong_isolated_connection_refused_before_locks_or_inserts(self):
        target = dict(database='retail_import_test_fixture', address='127.0.0.1/32', port=55432, role='lab')
        plan = make_plan(target=target)
        plan.audited = True
        db = MagicMock(autocommit=True)
        original = dict(database='retail_management_db', address='127.0.0.1/32', port=5432)
        # Mock transaction/identity only: no SQL is sent to a database.
        with patch.object(imp, 'identity', return_value=original), self.assertRaisesRegex(imp.PlanError, 'Connection differs'):
            imp.apply_isolated(db, plan, approved_target=target, original_target=original,
                               verified_backup_sha256='a'*64)
        self.assertTrue(all(c.args[0].startswith('SET ') for c in db.execute.call_args_list))

    def test_planner_compatibility_launcher_uses_same_readonly_workflow(self):
        with patch.object(launcher, 'run', return_value=make_plan()) as run:
            report = launcher.build_plan()
            run.assert_called_once_with(None)
            self.assertFalse(report['execution_enabled_in_cli'])
            self.assertFalse(report['ready_for_live_import'])


if __name__ == '__main__':
    unittest.main()
