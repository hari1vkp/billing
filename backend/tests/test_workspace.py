"""Durable drafts: transaction safety, tenant/user scope and checkout recovery."""
import json
import unittest
from types import SimpleNamespace as N
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
import app.models
from app.api.workspace import Change, Changes, save, validate_value
from app.core.database import Base
from app.models.business import Business
from app.services import workspace_service as store


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine('sqlite:///:memory:')
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        business = Business(name='Test shop')
        other = Business(name='Other shop')
        self.db.add_all([business, other]); self.db.flush()
        self.owner = N(id='owner', business_id=business.id)
        self.staff = N(id='staff', business_id=business.id)
        self.other = N(id='outsider', business_id=other.id)

    def put(self, user, **documents):
        return save(Changes(changes=[Change(key=key, revision=revision, value=value) for key, (revision, value) in documents.items()]), user, self.db)

    def get(self, user, key):
        return store.document(store.row_for(self.db, user.business_id, user.id, key))

    def test_user_and_business_isolation(self):
        self.put(self.owner, onboarding=(0, {'region': 'IN', 'step': 1, 'done': {}}))
        shelf = {'bills': [], 'nextWalkIn': 5}
        self.put(self.owner, **{'held-bills': (0, shelf)})
        self.assertEqual(self.get(self.staff, 'held-bills')['value'], shelf)
        self.assertIsNone(self.get(self.staff, 'onboarding')['value'])
        self.assertIsNone(self.get(self.other, 'held-bills')['value'])
        self.assertIsNone(self.get(self.other, 'onboarding')['value'])

    def test_stale_or_partial_batch_cannot_overwrite(self):
        self.put(self.owner, preferences=(0, {'billflow.color-theme': 'dark'}))
        with self.assertRaises(HTTPException) as failure:
            self.put(self.owner, onboarding=(0, {'region': 'IN', 'step': 1, 'done': {}, 'finished': True}), preferences=(0, {'billflow.color-theme': 'light'}))
        self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(self.get(self.owner, 'onboarding')['revision'], 0)
        self.assertEqual(self.get(self.owner, 'preferences')['value'], {'billflow.color-theme': 'dark'})

    def test_cart_and_held_shelf_commit_together_and_checkout_tombstone(self):
        cart = {'items': [{'product': {'id': 'item', 'name': 'Test item', 'price': 10}, 'quantity': 1, 'discount_percent': 0}], 'pricingMode': 'retail', 'invoiceDiscountPct': 0}
        self.put(self.owner, **{'active-cart': (0, cart)})
        self.put(self.owner, **{'active-cart': (1, None), 'held-bills': (0, {'bills': [{**cart, 'id': 'held', 'label': 'Test bill', 'grandTotal': 10, 'createdAt': '2026-11-29T12:00:00Z'}], 'nextWalkIn': 2})})
        self.assertIsNone(self.get(self.owner, 'active-cart')['value'])
        self.assertEqual(len(self.get(self.owner, 'held-bills')['value']['bills']), 1)
        self.put(self.owner, **{'active-cart': (2, cart), 'held-bills': (1, {'bills': [], 'nextWalkIn': 2})})
        store.clear_checkout_cart(self.db, self.owner.business_id, self.owner.id)
        with self.assertRaises(HTTPException) as failure:
            self.put(self.owner, **{'active-cart': (3, cart)})
        self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(self.get(self.owner, 'active-cart'), {'revision': 4, 'value': None})

    def test_malformed_state_rejected_without_replacing_good_data(self):
        for value in ([], {'nextWalkIn': 0, 'bills': []}, {'nextWalkIn': True, 'bills': []}, {'nextWalkIn': 1, 'bills': [{'id': 'same'}, {'id': 'same'}]}, {'nextWalkIn': 1, 'bills': [{'id': 'bad', 'items': [], 'pricingMode': 'invalid'}]}):
            with self.subTest(value=value), self.assertRaises(HTTPException):
                validate_value('held-bills', value)
        with self.assertRaises(HTTPException):
            save(Changes(changes=[Change(key='onboarding', revision=0, value={}), Change(key='onboarding', revision=0, value={})]), self.owner, self.db)
        self.assertEqual(self.get(self.owner, 'held-bills')['revision'], 0)

    def test_recovery_copy_is_user_private_and_preserves_original(self):
        original = {'region': 'IN', 'step': 1, 'done': {}, 'details': {'logo': 'original', 'name': 'A&B', 'address': '', 'industry': '', 'slug': 'shop', 'currency': 'INR', 'timeZone': 'Asia/Kolkata', 'language': 'en', 'taxId': ''}}
        self.put(self.owner, onboarding=(0, original), recovery=(0, {'import-1': original}))
        self.put(self.owner, onboarding=(1, {'region': 'IN', 'step': 1, 'done': {}, 'finished': True}))
        self.assertEqual(self.get(self.owner, 'recovery')['value']['import-1'], original)
        self.assertIsNone(self.get(self.staff, 'recovery')['value'])
