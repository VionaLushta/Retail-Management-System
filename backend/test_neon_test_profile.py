"""Offline checks for the private target selector used by the Neon test harness."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json

from tools import verify_neon_write_test as harness


class PrivateTargetTests(TestCase):
    host = 'ep-fixture.c-1.example.aws.neon.tech'
    branch = 'br-fixture-synthetic'

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.ca = root / 'test-ca.pem'
        self.profile = root / harness.TARGET_FILE
        self.acl = self.enterContext(patch.object(harness, 'check_target_acl'))
        self.target = {'host': self.host, 'branch_id': self.branch}

    def write_target(self):
        self.profile.write_text(json.dumps(self.target), encoding='utf-8')

    def test_private_target_loads_only_expected_fields(self):
        self.write_target()
        self.assertEqual(harness.private_target(self.ca), (self.host, self.branch))
        self.acl.assert_called_once()
        self.target['password'] = 'fixture'
        self.write_target()
        with self.assertRaises(ValueError):
            harness.private_target(self.ca)

    def test_rejects_pooler_and_protected_host(self):
        self.target['host'] = self.host.replace('ep-fixture.', 'ep-fixture-pooler.')
        self.write_target()
        with self.assertRaises(ValueError):
            harness.private_target(self.ca)
        self.target['host'] = self.host
        self.write_target()
        with patch.object(harness.neon_runtime, 'ENDPOINT_SHA256', sha256(self.host.encode()).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'Protected runtime endpoint rejected'):
                harness.private_target(self.ca)

    def test_mismatched_branch_stops_before_reading_credentials(self):
        self.write_target()
        with patch.object(harness.neon_runtime, 'paths', return_value=(self.profile, self.ca)), \
             patch.object(harness.neon_runtime, '_required', False), \
             patch.object(harness, 'credentials') as credentials:
            with self.assertRaisesRegex(ValueError, 'does not match'):
                with harness.test_profile('br-other-synthetic'):
                    self.fail('Mismatched branch reached the runtime')
            credentials.assert_not_called()
