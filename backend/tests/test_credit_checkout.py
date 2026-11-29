"""Focused regressions for split-tender POS checkout, credit guard and ledgers.

All tests run against an in-memory SQLite database, mirroring the existing
service-level test style. The two headline scenarios are the ₹670.88 cash/UPI
split and the ₹1000 wholesale partial sale followed by a top-up payment.
"""

import unittest
from datetime import date, timedelta

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401 - register models on the metadata
from app.core.database import Base
from app.core.migration import run_migrations
from app.models.business import Business
from app.models.customer import Customer
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.product import Product
from app.models.stock_movement import StockMovement
from app.models.user import User
from app.schemas.invoice import InvoiceItemCreate
from app.schemas.payment import CustomerPaymentCreate
from app.schemas.pos import PosCartItem, PosCheckoutRequest, PosPaymentInput
from app.services import customer_service, invoice_service, payment_service, pos_service


class CheckoutRegressionTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

        business = Business(
            name="Test business",
            default_gst_rate=0.0,
            upi_id="test@upi",
            upi_name="Test Business",
        )
        self.db.add(business)
        self.db.flush()
        self.business_id = business.id

        self.owner = self._user("Owner", "owner@test.local", "owner")
        self.staff = self._user("Staff", "staff@test.local", "staff")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    # -- helpers -----------------------------------------------------------
    def _user(self, name, email, role):
        user = User(
            business_id=self.business_id,
            full_name=name,
            email=email,
            hashed_password="hashed",
            role=role,
        )
        self.db.add(user)
        self.db.flush()
        return user

    def _customer(self, name="Customer", credit_limit=None):
        customer = Customer(
            business_id=self.business_id, name=name, credit_limit=credit_limit
        )
        self.db.add(customer)
        self.db.flush()
        return customer

    def _product(self, name, price, stock=50, discount=0):
        product = Product(
            business_id=self.business_id,
            name=name,
            price=price,
            gst_rate=0.0,
            stock=stock,
            wholesale_discount_percent=discount,
        )
        self.db.add(product)
        self.db.flush()
        return product

    def _checkout(self, items, payments=None, customer_id=None, user=None, **kwargs):
        mode = kwargs.pop("pricing_mode", "retail")
        ref = kwargs.pop("ref", None)
        return pos_service.complete_checkout(
            self.db,
            self.business_id,
            (user or self.owner).id,
            PosCheckoutRequest(
                customer_id=customer_id,
                items=[PosCartItem.model_validate(i.model_dump()) for i in items],
                discount_percent=0,
                pricing_mode=mode,
                transaction_ref=ref,
                payments=payments,
                **kwargs,
            ),
        )

    def _sale_movements(self, invoice_number):
        return self.db.execute(
            select(StockMovement).where(
                StockMovement.business_id == self.business_id,
                StockMovement.reason == "sale",
                StockMovement.reference == invoice_number,
            )
        ).scalars().all()

    # -- ₹670.88 split -----------------------------------------------------
    def test_checkout_retry_reuses_invoice_and_payments(self):
        from uuid import uuid4

        product = self._product("Retry item", price=100, stock=5)
        items = [InvoiceItemCreate(product_id=product.id, quantity=1)]
        key = uuid4()
        payments = [PosPaymentInput(method="cash", amount=100)]
        sale = self._checkout(items, payments=payments, checkout_key=key, cash_tendered=120)
        self.db.commit()
        retry = self._checkout(items, payments=payments, checkout_key=key, cash_tendered=120)
        self.assertEqual(retry.invoice.id, sale.invoice.id)
        self.assertEqual(retry.payments[0].id, sale.payments[0].id)
        self.assertEqual(retry.receipt.change_given, 20)
        self.assertEqual(retry.payments[0].recorded_by_user_id, self.owner.id)
        self.assertEqual(len(self._sale_movements(sale.invoice.invoice_number)), 1)

    def test_split_670_88_cash_and_upi(self):
        product = self._product("Widget", price=335.44, stock=10)
        customer = self._customer("Split Customer")

        result = self._checkout(
            [InvoiceItemCreate(product_id=product.id, quantity=2)],
            payments=[
                PosPaymentInput(method="cash", amount=470.88),
                PosPaymentInput(method="upi", amount=200.00, reference="UPI123"),
            ],
            customer_id=customer.id,
            expected_total=670.88,
            cash_tendered=500.00,
        )
        self.db.commit()

        self.assertEqual(float(result.invoice.total_amount), 670.88)
        self.assertEqual(float(result.invoice.paid_amount), 670.88)
        self.assertEqual(float(result.invoice.balance_amount), 0.0)
        self.assertEqual(result.invoice.payment_status, "paid")
        self.assertEqual(result.invoice.model_dump()["balance_due"], 0.0)
        self.assertEqual(len(result.payments), 2)
        self.assertIsNotNone(result.payment)
        self.assertEqual(
            [float(p.amount) for p in result.payments], [470.88, 200.00]
        )
        self.assertEqual([p.method for p in result.payments], ["cash", "upi"])
        self.assertEqual(result.receipt.method, "split")
        self.assertEqual(result.receipt.change_given, 29.12)
        self.assertEqual(result.receipt.status, "paid")

        # Two payments, one stock deduction.
        self.db.refresh(product)
        self.assertEqual(float(product.stock), 8.0)
        self.assertEqual(len(self._sale_movements(result.invoice.invoice_number)), 1)

    def test_legacy_single_method_still_works(self):
        product = self._product("Legacy", price=250, stock=4)
        result = self._checkout(
            [InvoiceItemCreate(product_id=product.id, quantity=1)],
            method="cash",
        )
        self.db.commit()
        self.assertEqual(float(result.invoice.total_amount), 250.0)
        self.assertEqual(len(result.payments), 1)
        self.assertEqual(result.payment.method, "cash")
        self.assertEqual(result.receipt.method, "cash")
        self.assertEqual(float(result.invoice.balance_amount), 0.0)

    def test_overpayment_is_rejected_without_side_effects(self):
        product = self._product("Guarded", price=100, stock=7)
        product_id = product.id
        self.db.commit()
        with self.assertRaises(pos_service.ValidationError):
            self._checkout(
                [InvoiceItemCreate(product_id=product.id, quantity=1)],
                payments=[
                    PosPaymentInput(method="cash", amount=60),
                    PosPaymentInput(method="upi", amount=60),
                ],
            )
        self.db.rollback()
        product = self.db.get(Product, product_id)
        self.assertEqual(float(product.stock), 7.0)
        self.assertEqual(
            self.db.execute(select(func.count(Invoice.id))).scalar_one(), 0
        )

    def test_expected_total_mismatch_is_rejected(self):
        product = self._product("Stale UI", price=100, stock=7)
        with self.assertRaises(pos_service.ValidationError):
            self._checkout(
                [InvoiceItemCreate(product_id=product.id, quantity=1)],
                method="cash",
                expected_total=999.0,
            )

    def test_qr_upi_amount_is_validated_against_the_cart_total(self):
        from app.schemas.pos import PosQuoteRequest

        self._product("QR Item", price=100, stock=5)
        quote = PosQuoteRequest(
            customer_id=None,
            items=[InvoiceItemCreate(product_id="missing", quantity=1).model_dump()],
            discount_percent=0,
            upi_amount=101,
        )
        # The item resolution fails first with an unknown product; validation
        # of an over-limit UPI amount happens after a successful quote.
        with self.assertRaises((invoice_service.ValidationError, pos_service.ValidationError)):
            pos_service.build_qr(self.db, self.business_id, quote)

        product = self._product("QR Item 2", price=100, stock=5)
        quote = PosQuoteRequest(
            customer_id=None,
            items=[InvoiceItemCreate(product_id=product.id, quantity=1).model_dump()],
            discount_percent=0,
            upi_amount=101,
        )
        with self.assertRaises(pos_service.ValidationError):
            pos_service.build_qr(self.db, self.business_id, quote)

        quote.upi_amount = 60
        self.assertEqual(pos_service.build_qr(self.db, self.business_id, quote).amount, 60.0)

    def test_cash_tendered_must_cover_cash_leg(self):
        product = self._product("Cash", price=500, stock=5)
        with self.assertRaises(pos_service.ValidationError):
            self._checkout(
                [InvoiceItemCreate(product_id=product.id, quantity=1)],
                payments=[PosPaymentInput(method="cash", amount=500)],
                cash_tendered=400,
            )

    # -- credit guard ------------------------------------------------------
    def test_zero_payment_credit_sale_and_owner_override(self):
        product = self._product("Credit Widget", price=1000, stock=5)
        customer = self._customer("Creditor", credit_limit=500)
        items = [InvoiceItemCreate(product_id=product.id, quantity=1)]

        with self.assertRaises(pos_service.ValidationError):
            self._checkout(items, payments=[], customer_id=customer.id, allow_credit=True)
        with self.assertRaises(pos_service.ForbiddenError):
            self._checkout(
                items, payments=[], customer_id=customer.id,
                allow_credit=True, override_credit_limit=True, user=self.staff,
            )

        result = self._checkout(
            items, payments=[], customer_id=customer.id,
            allow_credit=True, override_credit_limit=True,
        )
        self.db.commit()
        self.assertIsNone(result.payment)
        self.assertEqual(result.payments, [])
        self.assertEqual(float(result.invoice.balance_amount), 1000.0)
        self.assertEqual(result.invoice.payment_status, "unpaid")
        self.assertEqual(result.receipt.status, "unpaid")
        self.db.refresh(product)
        self.assertEqual(float(product.stock), 4.0)
        self.assertEqual(len(self._sale_movements(result.invoice.invoice_number)), 1)

    def test_balance_requires_allow_credit(self):
        product = self._product("Partial", price=1000, stock=5)
        customer = self._customer("No Credit", credit_limit=5000)
        with self.assertRaises(pos_service.ValidationError):
            self._checkout(
                [InvoiceItemCreate(product_id=product.id, quantity=1)],
                payments=[PosPaymentInput(method="cash", amount=400)],
                customer_id=customer.id,
            )

    # -- ₹1000 wholesale partial + follow-up --------------------------------
    def test_wholesale_partial_then_follow_up_payment(self):
        # Derived wholesale price: round2(1250 * (1 - 20%)) = 1000.
        product = self._product("Bulk Pack", price=1250, discount=20, stock=20)
        customer = self._customer("Wholesaler", credit_limit=2000)
        due = date.today() + timedelta(days=7)

        result = self._checkout(
            [InvoiceItemCreate(product_id=product.id, quantity=1)],
            payments=[PosPaymentInput(method="cash", amount=400)],
            customer_id=customer.id,
            allow_credit=True,
            pricing_mode="wholesale",
            due_date=due,
        )
        self.db.commit()
        self.assertEqual(float(result.invoice.total_amount), 1000.0)
        self.assertEqual(float(result.invoice.paid_amount), 400.0)
        self.assertEqual(float(result.invoice.balance_amount), 600.0)
        self.assertEqual(result.invoice.payment_status, "partial")
        self.assertEqual(result.invoice.due_date, due)
        self.assertEqual(result.invoice.model_dump()["balance_due"], 600.0)
        self.assertEqual(result.receipt.status, "partial")

        followups = payment_service.record_customer_payment(
            self.db,
            self.business_id,
            self.owner.id,
            customer.id,
            CustomerPaymentCreate(
                method="upi", amount=600, reference="UTR-2", invoice_id=result.invoice.id
            ),
        )
        self.db.commit()
        self.assertEqual(len(followups), 1)

        settled = invoice_service.get_invoice(
            self.db, self.business_id, result.invoice.id
        )
        self.assertEqual(float(settled.paid_amount), 1000.0)
        self.assertEqual(float(settled.balance_amount), 0.0)
        self.assertEqual(settled.payment_status, "paid")
        self.db.refresh(product)
        self.assertEqual(float(product.stock), 19.0)
        self.assertEqual(len(self._sale_movements(result.invoice.invoice_number)), 1)

    def test_fifo_allocation_across_open_invoices(self):
        product = self._product("FIFO Item", price=1000, stock=10)
        customer = self._customer("FIFO Customer", credit_limit=5000)
        first = self._checkout(
            [InvoiceItemCreate(product_id=product.id, quantity=1)],
            payments=[], customer_id=customer.id, allow_credit=True, ref="FIFO-1",
        )
        second = self._checkout(
            [InvoiceItemCreate(product_id=product.id, quantity=1)],
            payments=[], customer_id=customer.id, allow_credit=True, ref="FIFO-2",
        )
        self.db.commit()

        allocations = payment_service.record_customer_payment(
            self.db,
            self.business_id,
            self.owner.id,
            customer.id,
            CustomerPaymentCreate(method="upi", amount=1200, reference="FIFO-UTR"),
        )
        self.db.commit()
        self.assertEqual(len(allocations), 2)
        self.assertEqual(
            [a.invoice_id for a in allocations], [first.invoice.id, second.invoice.id]
        )
        self.assertEqual([float(a.amount) for a in allocations], [1000.0, 200.0])

        inv1 = invoice_service.get_invoice(self.db, self.business_id, first.invoice.id)
        inv2 = invoice_service.get_invoice(self.db, self.business_id, second.invoice.id)
        self.assertEqual(float(inv1.balance_amount), 0.0)
        self.assertEqual(float(inv2.balance_amount), 800.0)

        # A follow-up is capped by the remaining total, never overpaid.
        with self.assertRaises(payment_service.PaymentError):
            payment_service.record_customer_payment(
                self.db, self.business_id, self.owner.id, customer.id,
                CustomerPaymentCreate(method="cash", amount=900),
            )

    # -- ledger / customer views -------------------------------------------
    def test_ledger_and_due_balance_filter(self):
        product = self._product("Ledger Item", price=600, stock=10)
        owing = self._customer("Owing", credit_limit=5000)
        clear = self._customer("Clear", credit_limit=0)

        sale = self._checkout(
            [InvoiceItemCreate(product_id=product.id, quantity=1)],
            payments=[PosPaymentInput(method="cash", amount=200)],
            customer_id=owing.id,
            allow_credit=True,
        )
        self._checkout(
            [InvoiceItemCreate(product_id=product.id, quantity=1)],
            method="cash",
            customer_id=clear.id,
        )
        self.db.commit()

        ledger = customer_service.get_ledger(self.db, self.business_id, owing.id)
        self.assertEqual(ledger.total_billed, 600.0)
        self.assertEqual(ledger.total_paid, 200.0)
        self.assertEqual(ledger.outstanding_balance, 400.0)
        self.assertEqual([e.kind for e in ledger.entries], ["invoice", "payment"])
        self.assertEqual(ledger.entries[-1].running_balance, 400.0)
        self.assertEqual(len(ledger.open_invoices), 1)
        self.assertEqual(ledger.open_invoices[0].id, sale.invoice.id)
        self.assertEqual(ledger.open_invoices[0].model_dump()["balance_due"], 400.0)
        self.assertEqual(ledger.entries[1].method, "cash")

        items, total = customer_service.list_customers(
            self.db, self.business_id, None, 0, 20, has_due_balance=True
        )
        self.assertEqual(total, 1)
        self.assertEqual(items[0].id, owing.id)
        self.assertEqual(items[0].outstanding_balance, 400.0)

        detail = customer_service.get_customer_detail(
            self.db, self.business_id, owing.id
        )
        self.assertEqual(detail.outstanding_balance, 400.0)

        # A fresh session has never seen the derived attribute: the detail
        # builder must fall back to the schema default, not the ORM row.
        fresh = self.Session()
        try:
            detail = customer_service.get_customer_detail(
                fresh, self.business_id, owing.id
            )
            self.assertEqual(detail.outstanding_balance, 400.0)
        finally:
            fresh.close()


class CreditMigrationTests(unittest.TestCase):
    def test_migration_adds_and_backfills_credit_columns_idempotently(self):
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE invoices ("
                "id VARCHAR(36) PRIMARY KEY, invoice_number VARCHAR(50), "
                "business_id VARCHAR(36), customer_id VARCHAR(36), "
                "total_amount NUMERIC(14,2), paid_amount NUMERIC(14,2), "
                "balance_amount NUMERIC(14,2), status VARCHAR(16))"
            ))
            conn.execute(text(
                "CREATE TABLE customers ("
                "id VARCHAR(36) PRIMARY KEY, business_id VARCHAR(36), name VARCHAR(200))"
            ))
            conn.execute(text(
                "CREATE TABLE payments ("
                "id VARCHAR(36) PRIMARY KEY, invoice_id VARCHAR(36), stock_adjusted BOOLEAN)"
            ))
            conn.execute(text(
                "INSERT INTO invoices (id, invoice_number, total_amount, paid_amount, balance_amount, status) "
                "VALUES ('i1', 'INV-1', 100, 40, 60, 'partially_paid')"
            ))
            conn.execute(text(
                "INSERT INTO payments (id, invoice_id, stock_adjusted) VALUES ('p1', 'i1', 1)"
            ))

        run_migrations(engine)
        run_migrations(engine)  # idempotent

        inspector = __import__("sqlalchemy").inspect(engine)
        invoices = {c["name"] for c in inspector.get_columns("invoices")}
        customers = {c["name"] for c in inspector.get_columns("customers")}
        self.assertIn("payment_status", invoices)
        self.assertIn("stock_adjusted", invoices)
        self.assertIn("credit_limit", customers)

        with engine.connect() as conn:
            self.assertEqual(
                conn.execute(text("SELECT payment_status FROM invoices")).scalar_one(),
                "partial",
            )
            self.assertEqual(
                conn.execute(text("SELECT stock_adjusted FROM invoices")).scalar_one(), 1
            )
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
