"""Regressions found during the December repository review."""

from datetime import date
import hashlib
import hmac
import json
import unittest

from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.config import Settings
from app.core.database import Base, get_db
from app.main import app
from app.models.business import Business
from app.models.customer import Customer
from app.models.invoice import Invoice
from app.models.payment import Payment, WebhookEvent
from app.models.product import Product
from app.models.user import User
from app.repositories.product_repo import ProductRepository
from app.schemas.invoice import InvoiceCreate, InvoiceItemCreate
from app.services import analytics_service, invoice_service, payment_service, product_service
from app.api.invoices import invoice_qr


class ReviewRegressionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
        )
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.addCleanup(self.db.close)
        self.shop = Business(name="Review shop", upi_id="shop@upi")
        self.db.add(self.shop)
        self.db.flush()
        self.customer = Customer(business_id=self.shop.id, name="Customer")
        self.db.add(self.customer)
        self.db.flush()

    def invoice(self, number="INV-1", **kwargs):
        invoice = Invoice(
            business_id=self.shop.id, customer_id=self.customer.id,
            invoice_number=number, public_token=number, issue_date=date.today(),
            total_amount=100, paid_amount=0, balance_amount=100,
            status="unpaid", **kwargs,
        )
        self.db.add(invoice)
        self.db.flush()
        return invoice

    def pending(self, invoice, amount=100, method="upi", reference="REF-1234"):
        payment = Payment(
            business_id=invoice.business_id, customer_id=invoice.customer_id,
            invoice_id=invoice.id, method=method, amount=amount,
            reference=reference, status="submitted",
        )
        self.db.add(payment)
        self.db.flush()
        return payment

    def webhook(self, **data):
        payload = {"data": {"status": "success", **data}}
        raw = json.dumps(payload).encode()
        secret = "review-test-secret"
        signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return payment_service.process_webhook(
            self.db, "test", str(self.db.query(WebhookEvent).count()),
            payload, raw, signature, secret,
        )

    def test_webhook_amount_mismatch_never_confirms_payment(self):
        invoice = self.invoice()
        payment = self.pending(invoice)
        event = self.webhook(reference=payment.reference, amount=1)
        self.assertFalse(event.processed)
        self.assertEqual(payment.status, "submitted")
        self.assertEqual(invoice.paid_amount, 0)

    def test_webhook_duplicate_reference_is_rejected_without_server_error(self):
        first = self.pending(self.invoice("INV-1"))
        second = self.pending(self.invoice("INV-2"))
        event = self.webhook(reference=first.reference, amount=100)
        self.assertFalse(event.processed)
        self.assertIn("ambiguous", event.error.lower())
        self.assertEqual([first.status, second.status], ["submitted", "submitted"])

    def test_webhook_uses_all_identifiers_to_disambiguate_split_payments(self):
        invoice = self.invoice()
        cash = self.pending(invoice, amount=60, method="cash")
        upi = self.pending(invoice, amount=40)
        event = self.webhook(reference=upi.reference, invoice_number=invoice.invoice_number, amount=40)
        self.assertTrue(event.processed)
        self.assertEqual(cash.status, "submitted")
        self.assertEqual(upi.status, "confirmed")
        self.assertEqual(invoice.paid_amount, 40)

    def test_webhook_conflicting_identifiers_do_not_fall_back(self):
        first = self.pending(self.invoice("INV-1"), reference="FIRST-REF")
        second = self.pending(self.invoice("INV-2"), reference="SECOND-REF")
        event = self.webhook(reference=first.reference, invoice_number="INV-2", amount=100)
        self.assertFalse(event.processed)
        self.assertEqual([first.status, second.status], ["submitted", "submitted"])

    def test_webhook_shared_invoice_number_across_tenants_is_ambiguous(self):
        first = self.pending(self.invoice())
        other = Business(name="Other shop")
        self.db.add(other)
        self.db.flush()
        customer = Customer(business_id=other.id, name="Other customer")
        self.db.add(customer)
        self.db.flush()
        invoice = Invoice(
            business_id=other.id, customer_id=customer.id, invoice_number="INV-1",
            public_token="other-token", issue_date=date.today(), total_amount=100, paid_amount=0,
            balance_amount=100, status="unpaid",
        )
        self.db.add(invoice)
        self.db.flush()
        second = self.pending(invoice)
        event = self.webhook(invoice_number="INV-1", amount=100)
        self.assertFalse(event.processed)
        self.assertEqual([first.status, second.status], ["submitted", "submitted"])

    def test_missing_or_invalid_webhook_amount_does_not_confirm(self):
        payment = self.pending(self.invoice())
        for data in ({}, {"amount": "invalid"}, {"amount": "NaN"}, {"amount": -1}):
            with self.subTest(data=data):
                event = self.webhook(reference=payment.reference, **data)
                self.assertFalse(event.processed)
                self.assertEqual(payment.status, "submitted")

    def test_webhook_replay_does_not_repeat_collection(self):
        invoice = self.invoice()
        payment = self.pending(invoice)
        payload = {"reference": payment.reference, "amount": 100, "status": "success"}
        raw = json.dumps(payload).encode()
        signature = hmac.new(b"test-secret", raw, hashlib.sha256).hexdigest()
        for _ in range(2):
            event = payment_service.process_webhook(
                self.db, "test", "same-event", payload, raw, signature, "test-secret",
            )
            self.assertTrue(event.processed)
        self.assertEqual(invoice.paid_amount, 100)

    def test_malformed_webhook_objects_return_400(self):
        app.dependency_overrides[get_db] = lambda: self.db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app, raise_server_exceptions=False)
        self.addCleanup(client.close)
        for payload in ([], None, {"data": []}, {"data": "invalid"}):
            with self.subTest(payload=payload):
                response = client.post("/api/v1/webhooks/payments/test", json=payload)
                self.assertEqual(response.status_code, 400, response.text)

    def test_archived_products_cannot_be_scanned_or_quoted_but_history_remains(self):
        product = Product(business_id=self.shop.id, name="Archived", price=100, barcode="1234")
        self.db.add(product)
        self.db.flush()
        invoice = invoice_service.create_invoice(self.db, self.shop.id, None, InvoiceCreate(
            items=[InvoiceItemCreate(product_id=product.id, quantity=1)],
        ))
        product.is_active = False
        self.db.flush()
        with self.assertRaises(product_service.NotFoundError):
            product_service.get_by_barcode(self.db, self.shop.id, "1234")
        for item in (InvoiceItemCreate(product_id=product.id, quantity=1),
                     InvoiceItemCreate(barcode="1234", quantity=1)):
            with self.assertRaisesRegex(invoice_service.ValidationError, "archived"):
                invoice_service.calculate_quote(self.db, self.shop.id, [item])
        self.assertEqual(product_service.get_product(self.db, self.shop.id, product.id).id, product.id)
        self.assertEqual(invoice_service.get_invoice(self.db, self.shop.id, invoice.id).total_amount, 100)

    def test_sellable_products_are_filtered_before_pagination(self):
        self.db.add_all([
            Product(business_id=self.shop.id, name="A archived", price=1, is_active=False),
            Product(business_id=self.shop.id, name="Z available", price=1),
        ])
        self.db.flush()
        items, total = ProductRepository(self.db).search(self.shop.id, None, False, 0, 1, active_only=True)
        self.assertEqual(total, 1)
        self.assertEqual([item.name for item in items], ["Z available"])
        self.assertEqual(ProductRepository(self.db).search(self.shop.id, None, False, 0, 20)[1], 2)

    def test_unavailable_public_payment_links_return_404(self):
        invoice = self.invoice()
        invoice.status = "cancelled"
        app.dependency_overrides[get_db] = lambda: self.db
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app, raise_server_exceptions=False)
        self.addCleanup(client.close)
        for token in ("unknown", invoice.public_token):
            response = client.post(f"/api/v1/public/invoices/{token}/payments", json={
                "amount": 100, "reference": "REF-1234",
            })
            self.assertEqual(response.status_code, 404, response.text)

    def test_paid_invoice_qr_metadata_matches_uri_balance(self):
        invoice = self.invoice()
        invoice.paid_amount = 100
        invoice.balance_amount = 0
        invoice.status = "paid"
        user = User(business_id=self.shop.id)
        qr = invoice_qr(invoice.id, user=user, db=self.db)
        self.assertEqual(qr["amount"], 0)
        self.assertIn("am=0.00", qr["upi_uri"])

    def test_analytics_low_stock_agrees_with_overview(self):
        for name, extra in (
            ("Low", {}), ("Archived", {"is_active": False}),
            ("Service", {"is_service": True}), ("Untracked", {"track_inventory": False}),
        ):
            self.db.add(Product(business_id=self.shop.id, name=name, price=1, stock=0, **extra))
        self.db.flush()
        report = analytics_service.build_analytics(self.db, self.shop.id)
        overview = analytics_service.build_overview(self.db, self.shop.id)
        self.assertEqual(report.low_stock_products, 1)
        self.assertEqual(report.low_stock_products, overview.low_stock_products)

    def test_drafts_and_cancellations_do_not_count_as_sales_activity(self):
        for status in ("draft", "cancelled"):
            customer = Customer(business_id=self.shop.id, name=status)
            self.db.add(customer)
            self.db.flush()
            invoice = invoice_service.create_invoice(self.db, self.shop.id, None, InvoiceCreate(
                customer_id=customer.id, status="draft",
                items=[InvoiceItemCreate(description=status, quantity=1, unit_price=500)],
            ))
            invoice.status = status
        self.db.flush()
        report = analytics_service.build_analytics(self.db, self.shop.id)
        self.assertEqual(report.summary.total_sales, 0)
        self.assertEqual(report.top_products, [])
        self.assertEqual(report.active_customers, 0)


class ProductionSettingsTests(unittest.TestCase):
    def test_production_refuses_development_signing_secrets(self):
        for values in ({}, {"SECRET_KEY": "private-signing-secret"}, {"PAYMENT_WEBHOOK_SECRET": "private-webhook-secret"}):
            with self.subTest(values=list(values)), self.assertRaises(ValidationError):
                Settings(_env_file=None, DEBUG=False, **values)

    def test_custom_secrets_allow_production_and_development_still_starts(self):
        self.assertTrue(Settings(_env_file=None, DEBUG=True).DEBUG)
        settings = Settings(
            _env_file=None, DEBUG=False, SECRET_KEY="private-signing-secret",
            PAYMENT_WEBHOOK_SECRET="private-webhook-secret",
        )
        self.assertFalse(settings.DEBUG)
