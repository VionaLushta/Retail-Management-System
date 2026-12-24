from datetime import datetime, timezone
from unittest import TestCase
from uuid import uuid4

from fastapi import HTTPException

from .entity_profiles import NoteCreate, _filtered, require_entity_access
from .main import app


class Result:
    def __init__(self, row=None): self.row = row
    def fetchone(self): return self.row


class EntityDB:
    def __init__(self, owner=17): self.owner = owner
    def execute(self, sql, params=()):
        if 'SELECT customer_id FROM public.customers WHERE customer_id=%s' in sql:
            return Result({'customer_id': params[0]})
        if 'SELECT customer_id,user_id FROM public.customers' in sql:
            return Result({'customer_id': params[0], 'user_id': self.owner})
        return Result(None)


class EntityProfileTests(TestCase):
    def test_customer_can_open_only_own_customer_record(self):
        actor = {'user_id': 17, 'role': 'customer'}
        record = require_entity_access(EntityDB(), 'customer', 1, actor)
        self.assertEqual(record['user_id'], 17)
        with self.assertRaises(HTTPException) as denied:
            require_entity_access(EntityDB(owner=18), 'customer', 1, actor)
        self.assertEqual(denied.exception.status_code, 403)

    def test_activity_filters_dates_sort_and_private_values(self):
        events = [
            {'event_id':'a','event_type':'profile_update','category':'profile','description':'Profile updated',
             'created_at':datetime(2026,12,2,tzinfo=timezone.utc),'actor_id':'1','related_entity_id':None,
             'reason':'private reason','previous_values':{'email':'old@example.test'},'new_values':{'email':'new@example.test'}},
            {'event_id':'b','event_type':'order_placed','category':'order','description':'Order placed',
             'created_at':datetime(2026,12,1,tzinfo=timezone.utc),'actor_id':'1','related_entity_id':'4',
             'reason':None,'previous_values':{},'new_values':{}},
        ]
        page = _filtered(events, search='', start=None, end=None, category=None,
                         sort='oldest', page=1, page_size=1, private=False)
        self.assertEqual(page['total'], 2)
        self.assertEqual(page['items'][0]['event_id'], 'b')
        page = _filtered(events, search='profile', start=datetime(2026,12,2).date(),
                         end=datetime(2026,12,2).date(), category='profile', sort='newest',
                         page=1, page_size=20, private=False)
        self.assertEqual(page['items'][0]['previous_values'], {})
        self.assertIsNone(page['items'][0]['reason'])

    def test_note_request_requires_uuid_and_application_routes_are_registered(self):
        self.assertEqual(NoteCreate(request_id=uuid4(), body='Review customer delivery').body,
                         'Review customer delivery')
        paths = app.openapi()['paths']
        self.assertIn('/api/profiles/{entity_type}/{entity_id}/activity', paths)
        self.assertIn('/api/profiles/{entity_type}/{entity_id}/notes', paths)
        self.assertIn('/api/profiles/products/{product_id}/sales', paths)
