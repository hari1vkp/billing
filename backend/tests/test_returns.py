from tests import test_credit_checkout as fixture
import unittest
from app.services import (
    return_service as service,
    pos_service,
    invoice_service,
    analytics_service,
)
from app.schemas.pos import PosCheckoutRequest
from app.schemas.returns import ReturnCreate, SettleCredit
from app.models.cash_shift import CashShift
from app.models.product import Product
from app.services.credit_note_pdf import generate
from app.models.credit_note import CreditNote
from fastapi import HTTPException
from uuid import uuid4
from decimal import Decimal


class ReturnsTests(unittest.TestCase):
    setUp = fixture.CheckoutRegressionTests.setUp
    tearDown = fixture.CheckoutRegressionTests.tearDown
    _user = fixture.CheckoutRegressionTests._user
    _product = fixture.CheckoutRegressionTests._product
    _customer = fixture.CheckoutRegressionTests._customer

    # Reuse the existing financial fixture; inherited checkout regressions also apply.
    def sale(self, paid=True):
        product = self._product("Return fixture", 100, stock=10)
        customer = self._customer()
        data = PosCheckoutRequest(
            customer_id=customer.id,
            items=[{"product_id": product.id, "quantity": 3}],
            method="cash" if paid else None,
            allow_credit=not paid,
        )
        result = pos_service.complete_checkout(
            self.db, self.business_id, self.owner.id, data
        )
        return product, result.invoice

    def credit(self, inv, qty):
        return service.create(
            self.db,
            self.owner,
            inv.id,
            ReturnCreate(
                request_key=uuid4(),
                reason="Returned goods",
                items=[{"invoice_item_id": inv.items[0].id, "quantity": qty}],
            ),
        )

    def test_return_refund_exchange_and_no_double_return(self):
        product, inv = self.sale()
        self.db.add(
            CashShift(
                business_id=self.business_id, user_id=self.owner.id, opening_cash=0
            )
        )
        self.db.flush()
        note = self.credit(inv, 1)
        self.assertEqual(note["total"], 100)
        self.assertEqual(product.stock, 8)
        request = SettleCredit(request_key=uuid4(), amount=40, method="cash")
        first = service.settle(self.db, self.owner, note["id"], request)
        self.assertEqual(
            service.settle(self.db, self.owner, note["id"], request), first
        )
        replacement = self._product("Replacement", 80, stock=5)
        result = service.settle(
            self.db,
            self.owner,
            note["id"],
            SettleCredit(
                request_key=uuid4(),
                amount=60,
                method="exchange",
                replacement_payments=[{"method": "upi", "amount": 20}],
                replacement={"items": [{"product_id": replacement.id, "quantity": 1}]},
            ),
        )
        self.assertIsNotNone(result["replacement_invoice_id"])
        self.assertEqual(replacement.stock, 4)
        self.assertEqual(
            service.describe(self.db, self.db.get(CreditNote, note["id"]))["available"],
            0,
        )
        with self.assertRaises(HTTPException):
            self.credit(inv, 3)
        self.assertTrue(
            generate(self.db, self.db.get(CreditNote, note["id"])).startswith(b"%PDF")
        )
        with self.assertRaises(invoice_service.ValidationError):
            invoice_service.set_status(
                self.db, self.business_id, inv.id, "cancelled", self.owner.id
            )

    def test_unpaid_return_reduces_debt_without_cash_refund(self):
        product, inv = self.sale(False)
        note = self.credit(inv, 3)
        self.assertEqual(product.stock, 10)
        self.assertEqual(note["available"], 0)
        with self.assertRaises(HTTPException):
            service.settle(
                self.db,
                self.owner,
                note["id"],
                SettleCredit(request_key=uuid4(), amount=1, method="upi"),
            )
        self.assertEqual(
            analytics_service.build_analytics(
                self.db, self.business_id
            ).summary.total_sales,
            0,
        )

    def test_idempotent_return_and_exact_last_cent(self):
        product, inv = self.sale()
        data = ReturnCreate(
            request_key=uuid4(),
            reason="Return",
            items=[{"invoice_item_id": inv.items[0].id, "quantity": "0.333"}],
        )
        first = service.create(self.db, self.owner, inv.id, data)
        service.create(self.db, self.owner, inv.id, data)
        with self.assertRaises(HTTPException):
            service.create(
                self.db,
                self.owner,
                inv.id,
                data.model_copy(update={"reason": "Changed request"}),
            )
        self.assertEqual(product.stock, Decimal("7.333"))
        self.assertEqual(first["total"], Decimal("33.30"))
        last = self.credit(inv, "2.667")
        self.assertEqual(first["total"] + last["total"], 300)

    def test_partially_paid_return_and_non_restockable_goods(self):
        product = self._product("Damaged return", 100, stock=10)
        customer = self._customer()
        result = pos_service.complete_checkout(
            self.db,
            self.business_id,
            self.owner.id,
            PosCheckoutRequest(
                customer_id=customer.id,
                items=[{"product_id": product.id, "quantity": 3}],
                payments=[{"method": "upi", "amount": 40}],
                allow_credit=True,
            ),
        )
        note = service.create(
            self.db,
            self.owner,
            result.invoice.id,
            ReturnCreate(
                request_key=uuid4(),
                reason="Damaged goods",
                items=[
                    {
                        "invoice_item_id": result.invoice.items[0].id,
                        "quantity": 3,
                        "restock": False,
                    }
                ],
            ),
        )
        self.assertEqual(product.stock, 7)
        self.assertEqual(note["total"], 300)
        self.assertEqual(note["available"], 40)
        service.settle(
            self.db,
            self.owner,
            note["id"],
            SettleCredit(request_key=uuid4(), amount=40, method="upi"),
        )
        with self.assertRaises(HTTPException):
            service.settle(
                self.db,
                self.owner,
                note["id"],
                SettleCredit(request_key=uuid4(), amount=1, method="upi"),
            )
        report = analytics_service.build_analytics(self.db, self.business_id)
        self.assertEqual(report.summary.total_sales, 0)
        self.assertEqual(report.summary.total_collections, 0)

    def test_discounted_fractional_returns_preserve_original_sale_and_tax(self):
        product = self._product("Discounted goods", 10.01, stock=20)
        # The original saved GST/totals are the authority even after product repricing.
        result = pos_service.complete_checkout(
            self.db,
            self.business_id,
            self.owner.id,
            PosCheckoutRequest(
                items=[{"product_id": product.id, "quantity": 3}],
                discount_percent=17,
                method="upi",
            ),
        )
        original = result.invoice.total_amount
        product.price = 999
        first = self.credit(result.invoice, 1)
        second = self.credit(result.invoice, 1)
        last = self.credit(result.invoice, 1)
        self.assertEqual(
            first["total"] + second["total"] + last["total"], Decimal(str(original))
        )
        self.assertEqual(
            self.db.get(
                __import__("app.models.invoice", fromlist=["Invoice"]).Invoice,
                result.invoice.id,
            ).total_amount,
            Decimal(str(original)),
        )

    def test_return_is_reported_on_credit_date_without_rewriting_historical_sale(self):
        from datetime import date, timedelta
        from app.models.invoice import Invoice

        product, sale = self.sale()
        original = self.db.get(Invoice, sale.id)
        original.issue_date = date.today() - timedelta(days=2)
        self.db.flush()
        note = self.credit(sale, 1)
        self.assertEqual(
            analytics_service._sales_sum(
                self.db, self.business_id, date.today(), date.today()
            ),
            -100,
        )
        self.assertEqual(
            analytics_service._sales_sum(
                self.db, self.business_id, original.issue_date, original.issue_date
            ),
            300,
        )
        rows = analytics_service.sales_csv_rows(
            self.db, self.business_id, date.today(), date.today()
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][-1], -100)

    def test_unpaid_goods_can_be_exchanged_on_named_customer_credit(self):
        from app.models.invoice import Invoice

        product, sale = self.sale(False)
        note = self.credit(sale, 3)
        replacement = self._product("Credit replacement", 60, stock=2)
        result = service.settle(
            self.db,
            self.owner,
            note["id"],
            SettleCredit(
                request_key=uuid4(),
                amount=0,
                method="exchange",
                allow_credit=True,
                replacement={"items": [{"product_id": replacement.id, "quantity": 1}]},
            ),
        )
        fresh = self.db.get(Invoice, result["replacement_invoice_id"])
        self.assertEqual(fresh.balance_amount, 60)
        self.assertEqual(replacement.stock, 1)
        self.assertEqual(product.stock, 10)
