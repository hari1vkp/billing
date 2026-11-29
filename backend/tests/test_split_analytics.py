import unittest
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.core.database import Base
from app.models.business import Business
from app.models.customer import Customer
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.services.analytics_service import build_analytics


class SplitAnalyticsTests(unittest.TestCase):
    def test_sales_receivables_and_actual_tenders_are_separate(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        today = date.today()
        with Session(engine) as db:
            shop = Business(name="Test shop")
            db.add(shop)
            db.flush()
            customer = Customer(business_id=shop.id, name="Named customer")
            db.add(customer)
            db.flush()

            def add_invoice(number, total, paid, status):
                invoice = Invoice(
                    business_id=shop.id, customer_id=customer.id, invoice_number=number,
                    public_token=number, issue_date=today, total_amount=total,
                    paid_amount=paid, balance_amount=total - paid, status=status,
                )
                db.add(invoice)
                db.flush()
                return invoice

            split = add_invoice("INV-1", Decimal("670.88"), Decimal("670.88"), "paid")
            add_invoice("INV-2", Decimal("600"), Decimal("0"), "unpaid")
            add_invoice("INV-3", Decimal("500"), Decimal("0"), "draft")
            add_invoice("INV-4", Decimal("300"), Decimal("0"), "cancelled")
            created = datetime.combine(today, datetime.min.time(), timezone.utc)
            for method, amount, status in (
                ("cash", Decimal("200"), "confirmed"),
                ("upi", Decimal("470.88"), "confirmed"),
                ("upi", Decimal("500"), "submitted"),
            ):
                db.add(Payment(
                    business_id=shop.id, invoice_id=split.id, customer_id=customer.id,
                    method=method, amount=amount, status=status, created_at=created,
                ))
            db.flush()

            report = build_analytics(db, shop.id, today, today)
            self.assertEqual(report.summary.total_sales, 1270.88)
            self.assertEqual(report.summary.total_collections, 670.88)
            self.assertEqual(report.summary.outstanding, 600)
            self.assertEqual(report.summary.total_invoices, 2)
            self.assertEqual(report.summary.total_transactions, 2)
            self.assertEqual({method.method: method.amount for method in report.payment_methods}, {"cash": 200, "upi": 470.88})
