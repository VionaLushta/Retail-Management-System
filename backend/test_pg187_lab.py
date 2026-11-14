"""Offline harness guards. No PostgreSQL installation, startup or real connection."""
from contextlib import contextmanager, redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import psycopg

from tools import pg187_lab as lab
from backend import test_pg187_integration as integration


class LabGuardTests(unittest.TestCase):
    def setUp(self):
        self.driver = self.enterContext(patch.object(psycopg, 'connect', side_effect=AssertionError('Real DB forbidden')))
        self.token = 'a'*32
        self.directory = Path(tempfile.gettempdir()).resolve()/('retail-pg187-lab-'+self.token)/'data'
        self.data = dict(format='retail-pg187-disposable-v1', token=self.token, host='127.0.0.1',
                         port=55487, data_directory=str(self.directory), system_identifier='123456789')

    def test_valid_local_configuration_without_files_or_connections(self):
        config = lab.validate_config(self.data)
        self.assertEqual(config.database, 'retail_pg187_lab_'+self.token)
        self.assertNotIn(config.database, ('neondb','retail_management_db','postgres'))
        self.assertEqual(config.data_directory, self.directory)
        self.driver.assert_not_called()

    def test_remote_production_redirects_and_credential_fields_are_rejected(self):
        changes = [dict(host='localhost'),dict(host='ep-example.neon.tech'),dict(host='192.0.2.1'),
                   dict(host='127.0.0.1,remote'),dict(host='postgresql://example'),
                   dict(port=5432),dict(port='55487'),dict(port=True),
                   dict(data_directory=str(lab.ROOT/'data')),dict(data_directory='relative'),
                   dict(token='bad'),dict(system_identifier=''),dict(password='DO_NOT_LOG'),
                   dict(service='production'),dict(hostaddr='192.0.2.1'),
                   dict(dbname='neondb'),dict(user='neondb_owner')]
        for change in changes:
            with self.subTest(field=next(iter(change))), self.assertRaises(lab.LabRejected) as error:
                lab.validate_config(dict(self.data, **change))
            self.assertNotIn('DO_NOT_LOG', str(error.exception))
        self.driver.assert_not_called()

    def test_symlink_or_junction_rejection(self):
        with patch.object(Path,'is_symlink',return_value=True), self.assertRaises(lab.LabRejected):
            lab.validate_config(self.data)

    def test_check_config_missing_environment_never_connects(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(lab.main(['--check-config']), 0)
            self.assertEqual(lab.main(['--check-config','--manifest','missing-synthetic-file']), 1)
        self.assertIn('LAB_SKIPPED_NO_APPROVED_ENVIRONMENT', output.getvalue())
        self.driver.assert_not_called()

    def test_connection_guard_rejects_before_driver_and_closes_on_identity_failure(self):
        config = lab.validate_config(self.data)
        with patch.object(lab, 'load_config', side_effect=lab.LabRejected('LAB_ISOLATION_REJECTED')):
            with self.assertRaises(lab.LabRejected):
                with lab.connect_lab(config, 'SYNTHETIC_ONLY'): pass
        self.driver.assert_not_called()
        db = Mock()
        identity = dict(db=config.database,role=config.owner,login=config.owner,version='180007',
                        directory=str(config.data_directory),cluster=config.cluster_name,readonly='on',
                        address=config.host,port=config.port,system_id=config.system_identifier)
        for field, value in (('version','180006'),('db','neondb'),('directory',str(lab.ROOT)),
                             ('cluster','production'),('system_id','999'),('address','192.0.2.1'),
                             ('readonly','off'),('role','neondb_owner'),('port',5432)):
            db.reset_mock()
            db.execute.return_value.fetchone.return_value = dict(identity, **{field:value})
            with patch.object(lab,'load_config',return_value=config), patch.object(psycopg,'connect',return_value=db):
                with self.assertRaises(lab.LabRejected):
                    with lab.connect_lab(config,'SYNTHETIC_ONLY'): self.fail('Unverified identity yielded')
            db.close.assert_called_once()
            self.assertTrue(all(c.args[0].startswith(('BEGIN ','SELECT ')) for c in db.execute.call_args_list))

    def test_existing_cluster_inventory_is_rejected(self):
        config=lab.validate_config(self.data)
        for category in ('databases','roles','objects','schemas','extensions','foreign','sessions'):
            db=Mock()
            def execute(query):
                cursor=Mock()
                if query=='SELECT datname FROM pg_database':
                    names={'postgres','template0','template1',config.database}
                    if category=='databases': names.add('retail_management_db')
                    cursor.fetchall.return_value=[dict(datname=n) for n in names]
                elif 'SELECT rolname' in query:
                    cursor.fetchall.return_value=[dict(rolname=config.owner)]
                    if category=='roles':cursor.fetchall.return_value.append(dict(rolname='retail_api_readonly'))
                else:
                    selected=('objects' if 'pg_class' in query else 'schemas' if 'pg_namespace' in query
                              else 'extensions' if 'pg_extension' in query else 'foreign' if 'pg_foreign_server' in query
                              else 'sessions')
                    cursor.fetchone.return_value={'n':int(selected==category)}
                return cursor
            db.execute.side_effect=execute
            with self.subTest(category=category), self.assertRaises(lab.LabRejected):
                lab.verify_fresh_cluster(db,config)
            self.assertTrue(all(c.args[0].startswith('SELECT ') for c in db.execute.call_args_list))

    def test_integration_suite_skips_without_opt_in(self):
        self.assertIsNone(integration.PG187IntegrationTests.lab)
        result=unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromTestCase(integration.PG187IntegrationTests).run(result)
        self.assertTrue(result.wasSuccessful())
        self.assertEqual(len(result.skipped),1)
        self.driver.assert_not_called()

    def test_unverified_cluster_cannot_reach_fixture_setup(self):
        config=lab.validate_config(self.data)
        db=Mock()
        @contextmanager
        def synthetic_connection(*args): yield db
        with patch.object(integration.PG187IntegrationTests,'lab',(config,'SYNTHETIC_ONLY')), \
             patch('backend.test_pg187_integration.connect_lab',synthetic_connection), \
             patch('backend.test_pg187_integration.verify_fresh_cluster',side_effect=lab.LabRejected('LAB_ISOLATION_REJECTED')), \
             patch('backend.test_pg187_integration.schema_statements') as schema:
            try:
                with self.assertRaises(lab.LabRejected): integration.PG187IntegrationTests.setUpClass()
                schema.assert_not_called()
                db.execute.assert_not_called()
            finally: integration.PG187IntegrationTests.doClassCleanups()

    def test_reviewed_schema_and_catalog_helpers_are_read_only_to_load(self):
        statements=integration.schema_statements()
        self.assertEqual(sum(s.startswith('CREATE TABLE ') for s in statements),8)
        self.assertFalse(any(s.startswith(('SET ','INSERT ','DROP ','COPY ')) for s in statements))
        self.assertEqual(set(integration.reviewed_catalog_functions()),{'schema_state','acl_state','db_acl','roles','memberships'})
        self.driver.assert_not_called()

    def test_test_result_redacts_exception_and_assertion_details(self):
        class SecretFailure(unittest.TestCase):
            def runTest(self): raise RuntimeError('SYNTHETIC_PASSWORD_AND_HASH')
        output=io.StringIO()
        result=unittest.TextTestRunner(stream=output,resultclass=lab.SanitizedResult).run(SecretFailure())
        self.assertFalse(result.wasSuccessful())
        self.assertNotIn('SYNTHETIC_PASSWORD_AND_HASH',output.getvalue())
        self.assertIn('LAB_TEST_ERROR',output.getvalue())


if __name__ == '__main__':
    unittest.main()
