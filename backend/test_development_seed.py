import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from tools import seed_retail_development as seed


class Result:
    def __init__(self, *, one=None, many=None):
        self.one = one
        self.many = many or []

    def fetchone(self):
        return self.one

    def fetchall(self):
        return self.many


class CourierDB:
    def __init__(self):
        self.couriers = {}
        self.zone_calls = 0

    def execute(self, query, params=None):
        if 'WHERE lower(name)=ANY' in query:
            return Result(many=list(self.couriers.values()))
        if 'INSERT INTO public.logistics_couriers' in query:
            name = params[0]
            row = {'courier_id':len(self.couriers)+1,'name':name}
            self.couriers[name.lower()] = row
            return Result(one=row)
        if 'INSERT INTO public.logistics_zones' in query:
            self.zone_calls += 1
            return Result()
        if 'count(z.zone_id)' in query:
            return Result(many=[{'name':name,'zones':len(seed.MUNICIPALITIES)}
                                for name in seed.COURIERS])
        raise AssertionError(f'unexpected query shape: {query}')


class DevelopmentSeedTests(unittest.TestCase):
    def test_courier_coverage_uses_both_existing_carriers_and_all_municipalities(self):
        db = CourierDB()
        rows = seed.seed_courier_network(db)
        self.assertEqual({row['name']:row['zones'] for row in rows},
                         {name:38 for name in seed.COURIERS})
        self.assertEqual(db.zone_calls, 76)

    def test_wrong_database_identity_is_rejected(self):
        class IdentityDB:
            def execute(self, *_):
                return Result(one={'database':'neondb','role':'retail_account_writer',
                    'login':'retail_account_writer','branch':'production'})
        with patch.dict(os.environ, {'APP_ENV':'development'}):
            with self.assertRaises(RuntimeError):
                seed.require_development_identity(IdentityDB())

    def test_local_test_coupon_is_idempotent_and_disabled(self):
        from backend import store_extras
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(store_extras, 'FILE', Path(directory)/'store.sqlite3'), \
             patch.dict(os.environ, {'APP_ENV':'development'}):
            first = seed.seed_disabled_local_coupon()
            second = seed.seed_disabled_local_coupon()
        self.assertEqual((first['code'],first['percent'],first['active']),('DEVTEST10',10,0))
        self.assertEqual((second['code'],second['percent'],second['active']),('DEVTEST10',10,0))

    def test_account_provisioning_requires_interactive_terminal(self):
        with patch.object(seed.sys, 'stdin', SimpleNamespace(isatty=lambda:False)):
            with self.assertRaisesRegex(RuntimeError, 'interactive local terminal'):
                seed.account_passwords([('dev.test@retail-studio.test','customer')])


if __name__ == '__main__':
    unittest.main()
