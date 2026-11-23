"""Regression coverage for the owner overview's four metrics."""

import unittest
from datetime import date, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.models  # noqa: F401 - register all models on the metadata
from app.core.database import Base
from app.models.business import Business
from app.models.customer import Customer
from app.models.invoice import Invoice
from app.models.product import Product
from app.models.stock_movement import StockMovement
from app.repositories.product_repo import ProductRepository
from app.schemas.invoice import InvoiceCreate, InvoiceItemCreate
from app.services import invoice_service
from app.services.analytics_service import build_overview


class OverviewTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.business = Business(name="Test business")
        self.other_business = Business(name="Other business")
        self.db.add_all([self.business, self.other_business])
        self.db.flush()

    def test_today_sales_uses_final_invoice_totals_and_requires_costs_for_profit(self):
        self.business.gst_registered = True
        self.business.gst_type = "regular"
        for business in (self.business, self.other_business):
            customer = Customer(business_id=business.id, name="Test customer")
            self.db.add(customer)
            self.db.flush()
            for index, (issue_date, status) in enumerate([
                (date.today(), "draft"),
                (date.today(), "cancelled"),
                (date.today() - timedelta(days=1), "paid"),
            ]):
                self.db.add(Invoice(
                    business_id=business.id,
                    customer_id=customer.id,
                    invoice_number=str(index),
                    public_token=f"{business.id}-{index}",
                    issue_date=issue_date,
                    status=status,
                    total_amount=1000,
                ))
        self.db.flush()

        overview = build_overview(self.db, self.business.id)
        self.assertEqual(overview.today_sales, 0)
        self.assertEqual(overview.today_profit, 0)

        invoice = invoice_service.create_invoice(
            self.db,
            self.business.id,
            None,
            InvoiceCreate(
                items=[InvoiceItemCreate(
                    description="Item", quantity=2, unit_price=100,
                    gst_rate=10, discount_percent=10,
                )],
                discount_percent=5,
            ),
        )
        self.assertEqual(invoice.status, "unpaid")
        overview = build_overview(self.db, self.business.id)
        self.assertEqual(overview.today_sales, 188.1)
        self.assertIsNone(overview.today_profit)
        self.assertEqual(build_overview(self.db, self.other_business.id).today_sales, 0)

    def test_stock_total_and_low_stock_filter_use_sellable_inventory(self):
        products = [
            Product(name="At threshold", stock=1.125, low_stock_threshold=1.125),
            Product(name="Sufficient", stock=18.375, low_stock_threshold=2),
            Product(name="Out of stock", stock=0, low_stock_threshold=0),
            Product(name="Oversold", stock=-1, low_stock_threshold=0),
            Product(name="Archived", stock=3, is_active=False),
            Product(name="Untracked", stock=8, track_inventory=False),
            Product(name="Service", stock=2, is_service=True),
        ]
        for product in products:
            product.business_id = self.business.id
            product.price = 100
        self.db.add_all(products + [
            Product(business_id=self.other_business.id, name="Other", stock=2, price=100),
        ])
        self.db.flush()

        overview = build_overview(self.db, self.business.id)
        self.assertEqual(overview.available_stock, 19.5)
        self.assertEqual(overview.low_stock_products, 3)

        items, total = ProductRepository(self.db).search(self.business.id, None, True, 0, 20)
        self.assertEqual(total, 3)
        self.assertEqual({item.name for item in items}, {"At threshold", "Out of stock", "Oversold"})

        products[1].stock = 2
        self.db.flush()
        overview = build_overview(self.db, self.business.id)
        self.assertEqual(overview.available_stock, 3.125)
        self.assertEqual(overview.low_stock_products, 4)

    def test_return_without_a_financial_record_cannot_be_valued(self):
        self.db.add(StockMovement(
            business_id=self.business.id,
            product_name="Returned item",
            quantity_change=1,
            quantity_before=0,
            quantity_after=1,
            reason="return",
        ))
        self.db.flush()

        overview = build_overview(self.db, self.business.id)
        self.assertEqual(overview.today_sales, 0)
        self.assertIsNone(overview.today_profit)
        self.assertEqual(build_overview(self.db, self.other_business.id).today_profit, 0)
