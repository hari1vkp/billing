"""Payment workflows.

Key invariant: a payment is NEVER marked successful on a customer's say-so.
Only two paths can confirm a payment:
  1. An authenticated staff member explicitly confirming with a UTR/reference.
  2. A payment-provider webhook with a valid HMAC-SHA256 signature.
"""

import hashlib
import hmac
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.business import Business
from app.models.customer import Customer
from app.models.invoice import Invoice, InvoiceItem
from app.models.payment import Payment, WebhookEvent
from app.models.product import Product
from app.repositories.customer_repo import CustomerRepository
from app.repositories.invoice_repo import InvoiceRepository
from app.repositories.payment_repo import PaymentRepository
from app.schemas.payment import (
    ConfirmPaymentRequest,
    CustomerPaymentCreate,
    PaymentCreate,
    PublicPaymentSubmit,
)
from app.services import audit_service, invoice_service, inventory_service


class NotFoundError(Exception):
    pass


class ValidationError(Exception):
    pass


class PaymentError(Exception):
    pass


def adjust_stock_for_invoice(
    db: Session, invoice_id: str, user_id: str | None = None, payment_id: str | None = None
) -> None:
    """Decrement stock for an invoice's inventory items exactly once.

    Idempotency is keyed on the *invoice*, not on an individual payment: a
    split tender has several confirmed payments, and a pure credit sale has
    none. The flag, the stock writes and their movement rows all share the
    request transaction, so a failed checkout rolls the whole thing back.
    """
    invoice = db.get(Invoice, invoice_id)
    if not invoice or invoice.stock_adjusted:
        return
    reference = invoice.invoice_number
    actor_name = audit_service.actor_name(db, user_id)
    items = db.execute(
        select(InvoiceItem).where(InvoiceItem.invoice_id == invoice_id).order_by(InvoiceItem.product_id)
    ).scalars().all()
    for item in items:
        if not item.product_id:
            continue
        product = db.scalar(
            select(Product).where(Product.id == item.product_id, Product.business_id == invoice.business_id)
            .with_for_update().execution_options(populate_existing=True)
        )
        if product and product.track_inventory and not product.is_service:
            before = float(product.stock)
            from app.models.credit_note import CreditNoteItem
            from sqlalchemy import func
            returned=db.scalar(select(func.coalesce(func.sum(CreditNoteItem.quantity),0)).where(CreditNoteItem.invoice_item_id==item.id))
            change = -float(Decimal(str(item.quantity))-Decimal(str(returned)))
            if not change:continue
            after = before + change
            product.stock = after
            inventory_service.record_movement(
                db,
                business_id=invoice.business_id,
                product=product,
                quantity_change=change,
                quantity_before=before,
                quantity_after=after,
                reason="sale",
                reference=reference,
                user_id=user_id,
                user_name=actor_name,
                notes=(f"Payment {payment_id}" if payment_id else "POS checkout (credit sale)"),
            )
    invoice.stock_adjusted = True
    if payment_id:
        payment = db.get(Payment, payment_id)
        if payment:
            payment.stock_adjusted = True
    db.flush()


def _adjust_stock_once(db: Session, payment: Payment) -> None:
    """Backward-compatible per-payment entry point (now invoice-idempotent)."""
    adjust_stock_for_invoice(
        db, payment.invoice_id, user_id=payment.confirmed_by, payment_id=payment.id
    )


def _confirm(
    db: Session,
    payment: Payment,
    user_id: str | None,
    reference: str | None = None,
    notes: str | None = None,
) -> Payment:
    invoice = InvoiceRepository(db).lock_for_update(payment.business_id, payment.invoice_id)
    if not invoice:
        raise PaymentError("Invoice is not available for payment")
    db.refresh(payment)
    if payment.status == "confirmed":
        return payment
    if payment.status in ("refunded", "failed") or invoice.status == "cancelled":
        raise PaymentError("Invoice or payment is no longer available for confirmation")
    already_paid = Decimal(str(invoice.paid_amount or 0))
    amount = Decimal(str(payment.amount))
    invoice_total = Decimal(str(invoice.total_amount)) - Decimal(str(invoice.credited_amount or 0))
    if already_paid + amount > invoice_total:
        raise PaymentError(f"Amount cannot exceed the outstanding balance of {invoice_total - already_paid:.2f}")

    payment.status = "confirmed"
    payment.confirmed_at = datetime.now(timezone.utc)
    payment.confirmed_by = user_id
    if reference:
        payment.reference = reference.strip()
    if notes:
        payment.notes = notes
    if not payment.payment_date:
        payment.payment_date = date.today()

    invoice.paid_amount = already_paid + amount
    invoice.balance_amount = invoice_total - invoice.paid_amount
    invoice_service.recompute_status(invoice)
    _adjust_stock_once(db, payment)
    db.flush()
    audit_service.log_activity(
        db,
        payment.business_id,
        user_id=user_id,
        action="payment.confirm",
        category="payment",
        reference=payment.reference or invoice.invoice_number,
        entity_type="payment",
        entity_id=payment.id,
        details={
            "amount": float(payment.amount),
            "method": payment.method,
            "invoice_number": invoice.invoice_number,
        },
    )
    return payment


# ---------------------------------------------------------------------------
# Staff / authenticated flows
# ---------------------------------------------------------------------------
def list_payments(db, business_id, **kwargs):
    return PaymentRepository(db).list_detailed(business_id, **kwargs)


def get_payment(db, business_id, payment_id) -> Payment:
    payment = PaymentRepository(db).get_for_business(business_id, payment_id)
    if not payment:
        raise NotFoundError("Payment not found")
    return payment


def get_payments_for_invoice(db, business_id, invoice_id) -> list[Payment]:
    return list(
        db.execute(
            select(Payment).where(
                Payment.business_id == business_id, Payment.invoice_id == invoice_id
            )
        ).scalars().all()
    )


def record_payment(db, business_id, user_id, data: PaymentCreate) -> Payment:
    invoice = InvoiceRepository(db).lock_for_update(business_id, data.invoice_id)
    if not invoice:
        raise NotFoundError("Invoice not found")
    if invoice.status == "cancelled":
        raise PaymentError("Cannot record payment against a cancelled invoice")
    if data.amount <= 0:
        raise ValidationError("Amount must be positive")
    if data.confirm and invoice.status == "paid":
        raise PaymentError("Invoice is already fully paid")

    payment = Payment(
        business_id=business_id,
        invoice_id=invoice.id,
        customer_id=invoice.customer_id,
        amount=data.amount,
        method=data.method,
        status="pending",
        recorded_by_user_id=user_id,
        reference=data.reference,
        payer_vpa=data.payer_vpa,
        payment_date=data.payment_date,
        notes=data.notes,
    )
    db.add(payment)
    db.flush()
    if data.confirm:
        _confirm(db, payment, user_id, data.reference, data.notes)
    return payment


def record_customer_payment(
    db: Session,
    business_id: str,
    user_id: str,
    customer_id: str,
    data: CustomerPaymentCreate,
) -> list[Payment]:
    """Collect money from a customer, settling invoices oldest-first.

    The customer row is locked for the whole operation so a simultaneous
    checkout cannot change the outstanding position underneath the FIFO
    allocation. Each allocation becomes its own confirmed Payment row, which
    keeps the ledger and per-invoice balances exact.
    """
    customer = CustomerRepository(db).lock_for_update(business_id, customer_id)
    if not customer:
        raise NotFoundError("Customer not found")

    note = "Collected against customer balance and confirmed by staff."
    open_statuses = ("unpaid", "partially_paid")
    if data.invoice_id:
        invoice = InvoiceRepository(db).lock_for_update(business_id, data.invoice_id)
        if not invoice or invoice.customer_id != customer_id:
            raise NotFoundError("Invoice not found for this customer")
        if invoice.status not in open_statuses or invoice.balance_amount <= 0:
            raise PaymentError("This invoice has no collectible balance")
        invoices = [invoice]
    else:
        invoices = db.scalars(
            select(Invoice).where(
                Invoice.business_id == business_id, Invoice.customer_id == customer_id,
                Invoice.status.in_(open_statuses), Invoice.balance_amount > 0,
            )
            .order_by(Invoice.issue_date, Invoice.created_at, Invoice.id)
            .with_for_update().execution_options(populate_existing=True)
        ).all()

    remaining = data.amount
    total_owing = sum((Decimal(str(invoice.balance_amount)) for invoice in invoices), Decimal("0"))
    if remaining > total_owing:
        raise PaymentError(f"Amount cannot exceed the outstanding balance of {total_owing:.2f}")
    allocations = []
    for invoice in invoices:
        if remaining == 0:
            break
        allocated = min(remaining, Decimal(str(invoice.balance_amount)))
        allocations.append((invoice, allocated))
        remaining -= allocated

    payments: list[Payment] = []
    for invoice, allocated in allocations:
        payment = Payment(
            business_id=business_id,
            invoice_id=invoice.id,
            customer_id=customer_id,
            amount=allocated,
            method=data.method,
            status="pending",
            recorded_by_user_id=user_id,
            reference=data.reference,
            payment_date=date.today(),
            notes=note,
        )
        db.add(payment)
        db.flush()
        _confirm(db, payment, user_id, data.reference, note)
        payments.append(payment)

    audit_service.log_activity(
        db,
        business_id,
        user_id=user_id,
        action="payment.customer_collection",
        category="payment",
        reference=data.reference or customer.name,
        entity_type="customer",
        entity_id=customer_id,
        details={
            "amount": float(data.amount),
            "method": data.method,
            "invoice_count": len(payments),
            "invoice_id": data.invoice_id,
        },
    )
    return payments


def confirm_payment(
    db, business_id, payment_id, user_id, data: ConfirmPaymentRequest
) -> Payment:
    payment = get_payment(db, business_id, payment_id)
    return _confirm(db, payment, user_id, data.reference, data.notes)


def fail_payment(db, business_id, payment_id) -> Payment:
    payment = get_payment(db, business_id, payment_id)
    if payment.status == "failed":
        return payment
    if payment.status not in ("pending", "submitted"):
        raise PaymentError("Only unconfirmed payment declarations can be marked failed.")
    payment.status = "failed"
    db.flush()
    audit_service.log_activity(
        db,
        business_id,
        action="payment.fail",
        category="payment",
        reference=payment.reference,
        entity_type="payment",
        entity_id=payment.id,
        details={"amount": float(payment.amount)},
    )
    return payment


def refund_payment(db, business_id, payment_id, user_id) -> Payment:
    payment = get_payment(db, business_id, payment_id)
    invoice = InvoiceRepository(db).lock_for_update(business_id, payment.invoice_id)
    db.refresh(payment)
    if invoice and (invoice.credited_amount or payment.amount <= 0 or (payment.extra_data or {}).get("credit_note_id")):
        raise PaymentError("Use the credit-note settlement workflow for return and exchange entries.")
    if not invoice or payment.status != "confirmed":
        raise PaymentError("Only confirmed payments can be refunded")
    invoice.paid_amount = invoice_service.money(
        max(float(invoice.paid_amount) - float(payment.amount), 0)
    )
    invoice.balance_amount = invoice_service.money(
        max(float(invoice.total_amount) - float(invoice.paid_amount), 0)
    )
    invoice_service.recompute_status(invoice)
    if payment.method == "cash":
        from app.services import shift_service
        shift_service.add_movement(db,business_id,user_id,payment.amount,"Payment refund","cash_out","refund")
    payment.status = "refunded"
    payment.confirmed_by = user_id
    db.flush()
    audit_service.log_activity(
        db,
        business_id,
        user_id=user_id,
        action="payment.refund",
        category="payment",
        reference=payment.reference,
        entity_type="payment",
        entity_id=payment.id,
        details={"amount": float(payment.amount), "invoice": invoice.invoice_number},
    )
    return payment


# ---------------------------------------------------------------------------
# Public (customer-facing) flow — deliberately cannot confirm
# ---------------------------------------------------------------------------
def submit_public_payment(db, public_token: str, data: PublicPaymentSubmit) -> Payment:
    invoice = db.execute(
        select(Invoice).where(Invoice.public_token == public_token).with_for_update()
    ).scalar_one_or_none()
    if not invoice or invoice.status in ("cancelled", "draft"):
        raise NotFoundError("Invoice is not available for payment")
    if invoice.status == "paid":
        raise PaymentError("This invoice has already been paid")
    balance = float(invoice.balance_amount)
    if float(data.amount) > balance + 0.01:
        raise PaymentError(f"Amount cannot exceed the outstanding balance of {balance:.2f}")

    payment = Payment(
        business_id=invoice.business_id,
        invoice_id=invoice.id,
        customer_id=invoice.customer_id,
        amount=data.amount,
        method=data.method,
        status="submitted",  # NOT confirmed — awaiting verification
        reference=data.reference,
        payer_vpa=data.payer_vpa,
        payment_date=date.today(),
        notes=(data.notes or "") + " [submitted via public payment link]",
    )
    db.add(payment)
    db.flush()
    audit_service.log_activity(
        db,
        invoice.business_id,
        user_name="customer",
        action="payment.submitted",
        category="payment",
        reference=data.reference,
        entity_type="payment",
        entity_id=payment.id,
        details={"amount": float(payment.amount), "invoice": invoice.invoice_number},
    )
    return payment


# ---------------------------------------------------------------------------
# Provider webhook flow
# ---------------------------------------------------------------------------
def verify_webhook_signature(
    raw_body: bytes, signature: str | None, secret: str | None = None
) -> bool:
    if not signature:
        return False
    secret = secret or settings.PAYMENT_WEBHOOK_SECRET
    supplied = signature.strip()
    if supplied.lower().startswith("sha256="):
        supplied = supplied.split("=", 1)[1]
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, supplied.strip().lower())


def process_webhook(
    db: Session,
    provider: str,
    event_id: str,
    payload: dict,
    raw_body: bytes,
    signature: str | None,
    secret: str | None = None,
) -> WebhookEvent:
    secret = secret or settings.PAYMENT_WEBHOOK_SECRET
    repo = PaymentRepository(db)

    if not verify_webhook_signature(raw_body, signature, secret):
        raise PaymentError("Invalid webhook signature")

    # Idempotency: record/return the event once.
    existing = repo.get_webhook_event(provider, event_id)
    if existing:
        return existing

    event = WebhookEvent(
        provider=provider, event_id=event_id, payload=payload, processed=False
    )
    repo.add_webhook_event(event)

    data = payload.get("data") or payload
    status = str(data.get("status", "")).lower()
    reference = data.get("reference") or data.get("utr") or data.get("transaction_ref")
    invoice_number = data.get("invoice_number")
    amount = data.get("amount")

    successful = status in ("success", "successful", "captured", "paid", "confirmed")
    # A signature authenticates the sender; it does not prove that a smaller
    # transfer settled the amount declared by the customer. Use exact amounts
    # and every supplied identifier, and never guess among multiple tenants
    # or split-tender legs sharing a reference.
    if amount is not None or successful:
        try:
            amount = Decimal(str(amount))
            if not amount.is_finite() or amount <= 0 or amount > Decimal("999999999999.99"):
                raise ValueError
            if amount != amount.quantize(Decimal("0.01")):
                raise ValueError
        except (InvalidOperation, ValueError):
            event.error = "A valid positive amount with at most two decimal places is required"
            db.flush()
            return event

    q = select(Payment).join(Invoice, Invoice.id == Payment.invoice_id).where(
        Payment.status.in_(["pending", "submitted"]),
    )
    if reference:
        q = q.where(Payment.reference == str(reference))
    if invoice_number:
        q = q.where(Invoice.invoice_number == str(invoice_number))
    if amount is not None:
        q = q.where(Payment.amount == amount)
    matches = db.scalars(q.limit(2)).all() if reference or invoice_number else []
    if len(matches) > 1:
        event.error = "Ambiguous pending payment match; no payment was changed"
        db.flush()
        return event
    payment = matches[0] if matches else None

    try:
        if payment is None:
            event.error = "No matching pending payment found"
        elif successful:
            _confirm(db, payment, None, str(reference) if reference else None,
                     f"Confirmed via {provider} webhook")
            event.processed = True
        elif status in ("failed", "failure", "declined"):
            payment.status = "failed"
            event.processed = True
        else:
            event.error = f"Unhandled payment status: {status}"
    except PaymentError as exc:
        event.error = str(exc)

    db.flush()

    if payment:
        audit_service.log_activity(
            db,
            payment.business_id,
            user_name="system",
            action="payment.webhook",
            category="payment",
            reference=event_id,
            entity_type="webhook",
            entity_id=event.id,
            details={
                "provider": provider,
                "status": status,
                "processed": bool(event.processed),
                "error": event.error,
                "payment_id": payment.id,
            },
        )
        if event.processed and status in ("failed", "failure", "declined"):
            audit_service.log_activity(
                db,
                payment.business_id,
                user_name="system",
                action="payment.fail",
                category="payment",
                reference=payment.reference,
                entity_type="payment",
                entity_id=payment.id,
                details={"amount": float(payment.amount), "provider": provider},
            )
    return event
