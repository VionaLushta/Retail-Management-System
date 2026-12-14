from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from . import auth
from .main import app


class CourierAuthorizationTests(TestCase):
    def test_non_courier_cannot_use_assigned_invoice_route(self):
        with patch.dict(app.dependency_overrides, {
            auth.get_current_user: lambda: {'user_id': 9, 'role': 'customer', 'is_active': True},
        }), TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50190)) as client:
            self.assertEqual(client.get('/api/courier/invoice/1').status_code, 403)

    def test_courier_cannot_assign_or_confirm_collection(self):
        with patch.dict(app.dependency_overrides, {
            auth.get_current_user: lambda: {'user_id': 9, 'role': 'courier', 'is_active': True},
        }), TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50190)) as client:
            self.assertEqual(client.patch('/api/logistics/shipments/1/courier', json={'user_id': 9}).status_code, 403)
            self.assertEqual(client.patch('/api/logistics/shipments/1', json={
                'status': 'delivered', 'collection': 'collected',
            }).status_code, 403)
            self.assertEqual(client.put('/api/logistics/courier-accounts/9', json={'courier_id': 3}).status_code, 403)
