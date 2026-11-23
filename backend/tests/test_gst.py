import unittest
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.models  # noqa: F401 - register models on the metadata
from app.api.business import update_business
from app.core.database import Base
from app.models.business import Business
from app.models.customer import Customer
from app.models.product import Product
from app.schemas.business import BusinessUpdate
from app.schemas.invoice import InvoiceCreate, InvoiceItemCreate, InvoiceUpdate
from app.services import invoice_service


class GstTests(unittest.TestCase):
    gstin = "27AAPFU0939F1ZV"

    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.business = Business(name="Test Business")
        self.db.add(self.business)
        self.db.flush()
        self.customer = Customer(business_id=self.business.id, name="Test Customer", gstin="29ABCDE1234F1Z9")
        self.product = Product(business_id=self.business.id, name="Test Product", price=100, gst_rate=18, hsn_code="6109")
        self.db.add_all([self.customer, self.product])
        self.db.flush()
        self.items = [InvoiceItemCreate(product_id=self.product.id, quantity=2, gst_rate=18)]

    def save_settings(self, **fields):
        owner = SimpleNamespace(business_id=self.business.id, id=None)
        return update_business(BusinessUpdate(**fields), owner, self.db)

    def create_invoice(self):
        return invoice_service.create_invoice(self.db, self.business.id, None, InvoiceCreate(
            customer_id=self.customer.id, items=self.items,
        ))

    def test_enabling_gst_requires_valid_registration_details(self):
        for fields in ({"gstin": "INVALID", "gst_type": "regular"}, {"gstin": self.gstin}, {"gst_type": "regular"}):
            with self.subTest(fields=fields), self.assertRaises(HTTPException) as error:
                self.save_settings(gst_registered=True, **fields)
            self.assertEqual(error.exception.status_code, 422)
        self.assertFalse(self.business.gst_registered)
        self.save_settings(gst_registered=True, gstin=self.gstin.lower(), gst_type="regular")
        self.assertEqual(self.business.gstin, self.gstin)

    def test_non_gst_quotes_and_invoices_do_not_charge_gst(self):
        quote = invoice_service.calculate_quote(self.db, self.business.id, self.items)
        invoice = self.create_invoice()
        self.assertEqual((quote["total_amount"], quote["tax_amount"]), (200, 0))
        self.assertEqual((invoice.total_amount, invoice.tax_amount), (200, 0))
        self.assertEqual(invoice.items[0].gst_rate, 0)
        self.assertIsNone(invoice.items[0].hsn_code)
        self.assertIsNone(invoice.customer_gstin)

    def test_invoices_preserve_registration_and_tax_across_settings_changes(self):
        self.save_settings(gst_registered=True, gstin=self.gstin, gst_type="regular")
        original = self.create_invoice()
        self.save_settings(gst_registered=False)
        non_gst = self.create_invoice()
        self.assertIsNone(self.business.gstin)
        self.assertIsNone(self.business.gst_type)
        self.assertEqual((original.supplier_gstin, original.customer_gstin), (self.gstin, self.customer.gstin))
        self.assertEqual(original.items[0].hsn_code, "6109")
        self.assertEqual(original.tax_amount, 36)

        self.save_settings(gst_registered=True, gstin=self.gstin, gst_type="composition")
        composition = self.create_invoice()
        self.assertEqual((composition.supplier_gstin, composition.tax_amount), (self.gstin, 0))
        self.assertEqual(composition.items[0].hsn_code, "6109")
        updated = invoice_service.update_invoice(
            self.db, self.business.id, non_gst.id, InvoiceUpdate(items=self.items),
        )
        self.assertEqual((updated.total_amount, updated.tax_amount), (200, 0))
