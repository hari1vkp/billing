"""Simplified cashier checkout service.

The QR shown in the checkout screen and the invoice finally stored in
PostgreSQL are produced from the same cart and the same transaction reference,
so the amount the customer scans is exactly the amount that gets recorded.

No payment is treated as independently verified: the cashier's "Complete Sale"
action creates a confirmed payment record with an explicit manual-confirmation
note. Never claim a bank/UPI verification happened here.
"""

import base64
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.business import Business
from app.models.customer import Customer
from app.models.invoice import Invoice
from app.models.user import User
from app.repositories.customer_repo import CustomerRepository
from app.repositories.invoice_repo import InvoiceRepository
from app.schemas.invoice import InvoiceCreate, InvoiceOut
from app.schemas.payment import PaymentCreate, PaymentOut
from app.schemas.pos import (
    PosCheckoutRequest,
    PosCheckoutResponse,
    PosQRResponse,
    PosQuoteRequest,
    Receipt,
)
from app.repositories.invoice_repo import InvoiceRepository
from app.services import audit_service, invoice_service, payment_service, shift_service, upi_service, workspace_service


class ValidationError(Exception):
    pass


class ForbiddenError(Exception):
    pass


def _transaction_ref(data: PosQuoteRequest) -> str:
    supplied = (data.transaction_ref or "").strip()
    return supplied or f"POS-{uuid.uuid4().hex[:10].upper()}"


def preview_invoice_number(db: Session, business_id: str) -> str:
    """Peek at the invoice number a completed checkout would receive."""
    business = db.get(Business, business_id)
    if not business:
        raise ValidationError("Business not found")
    return InvoiceRepository(db).peek_number(business_id, business.invoice_prefix)


def build_qr(db: Session, business_id: str, data: PosQuoteRequest) -> PosQRResponse:
    business = db.get(Business, business_id)
    if not business or not business.upi_id:
        raise ValidationError("UPI ID is not configured in business settings")

    quote = invoice_service.calculate_quote(
        db, business_id, data.items, data.discount_percent, data.pricing_mode
    )
    total = invoice_service.money(quote["total_amount"])
    if data.upi_amount is not None:
        if data.upi_amount > Decimal(str(total)):
            raise ValidationError(
                f"upi_amount cannot exceed the cart total of {total:.2f}"
            )
        qr_amount = invoice_service.money(data.upi_amount)
        if qr_amount <= 0:
            raise ValidationError("upi_amount must be greater than zero")
    else:
        qr_amount = total

    ref = _transaction_ref(data)
    payee_name = business.upi_name or business.name
    uri = upi_service.build_upi_uri(
        vpa=business.upi_id,
        payee_name=payee_name,
        amount=qr_amount,
        note=f"Payment for {ref}",
        transaction_ref=ref,
        currency=business.currency,
    )
    png = upi_service.generate_qr_png(uri)
    return PosQRResponse(
        qr_data_url="data:image/png;base64," + base64.b64encode(png).decode(),
        qr_matrix=upi_service.generate_qr_matrix(uri),
        upi_uri=uri,
        amount=qr_amount,
        upi_id=business.upi_id,
        upi_name=payee_name,
        business_name=business.name,
        transaction_ref=ref,
        currency=business.currency or "INR",
        quote=quote,
    )


def _checkout_response(
    db: Session, invoice: Invoice, business: Business, customer: Customer, legacy_method: str | None = None,
) -> PosCheckoutResponse:
    payments = sorted(
        (payment for payment in payment_service.get_payments_for_invoice(db, business.id, invoice.id)
         if payment.status == "confirmed"),
        key=lambda payment: (payment.created_at, payment.id),
    )
    items = []
    for payment in payments:
        item = PaymentOut.model_validate(payment)
        item.invoice_number = invoice.invoice_number
        item.customer_name = customer.name
        items.append(item)
    invoice_out = InvoiceOut.model_validate(invoice)
    invoice_out.customer_name = customer.name
    invoice_out.customer_phone = customer.phone
    invoice_out.customer_email = customer.email
    methods = {payment.method for payment in payments}
    method = items[0].method if len(methods) == 1 else "split" if methods else legacy_method or "credit"
    change = next(
        ((payment.extra_data or {}).get("change_given") for payment in payments
         if "change_given" in (payment.extra_data or {})),
        None,
    )
    receipt = Receipt(
        invoice_number=invoice.invoice_number, transaction_ref=invoice.transaction_ref,
        business_name=business.name, customer_name=customer.name, amount=float(invoice.total_amount),
        method=method, reference=invoice.transaction_ref,
        payment_date=items[0].payment_date if items else None,
        status=invoice.payment_status, change_given=change,
        note={
            "paid": "Sale completed.",
            "partial": "Balance recorded as customer credit.",
            "unpaid": "Invoice created on credit.",
        }[invoice.payment_status],
    )
    return PosCheckoutResponse(
        invoice=invoice_out, payment=items[0] if items else None, payments=items, receipt=receipt,
    )


def complete_checkout(
    db: Session, business_id: str, user_id: str, data: PosCheckoutRequest
) -> PosCheckoutResponse:
    """Complete the checkout in the caller's request transaction."""
    # A single tenant lock protects the invoice sequence and key lookup.
    # NO KEY UPDATE allows other requests to reference the business FK.
    business = db.scalar(
        select(Business).where(Business.id == business_id).with_for_update(key_share=True)
    )
    if not business:
        raise ValidationError("Business not found")

    ref = f"POS-{data.checkout_key.hex.upper()}" if data.checkout_key else _transaction_ref(data)
    if data.checkout_key:
        existing = db.scalar(select(Invoice).where(
            Invoice.business_id == business_id, Invoice.transaction_ref == ref,
        ))
        if existing:
            return _checkout_response(db, existing, business, db.get(Customer, existing.customer_id), data.method)

    if data.cart_revision is not None and workspace_service.document(workspace_service.row_for(db, business_id, user_id, "active-cart"))["revision"] != data.cart_revision:
        raise ValidationError("Your cart changed in another window. Reopen POS before completing this sale.")

    quote = invoice_service.calculate_quote(
        db, business_id, data.items, data.discount_percent, data.pricing_mode,
    )
    total = Decimal(str(quote["total_amount"]))
    if data.expected_total is not None and data.expected_total != total:
        raise ValidationError(f"Cart total changed to {total:.2f}. Review the bill before collecting payment.")

    if data.payments is not None:
        legs = [(p.method, p.amount, p.reference) for p in data.payments]
    elif data.method and total > 0:
        legs = [(data.method, total, None)]
    else:
        legs = []
    paid = sum((amount for _, amount, _ in legs), Decimal("0"))
    if paid > total:
        raise ValidationError(f"Payments total {paid:.2f}, which exceeds the invoice total of {total:.2f}")

    cash_paid = sum((amount for method, amount, _ in legs if method == "cash"), Decimal("0"))
    change = None
    if data.cash_tendered is not None:
        if not cash_paid or data.cash_tendered < cash_paid:
            raise ValidationError("Cash tendered requires a cash payment and must cover that payment.")
        change = data.cash_tendered - cash_paid

    balance = total - paid
    if balance > 0 and not data.allow_credit:
        raise ValidationError(f"An unpaid balance of {balance:.2f} remains. Pay in full or use customer credit.")
    if balance > 0 and not data.customer_id:
        raise ValidationError("Select a named customer to complete a sale on credit.")

    customer_id = invoice_service._resolve_customer(db, business_id, data.customer_id)
    repository = CustomerRepository(db)
    customer = repository.lock_for_update(business_id, customer_id)
    if not customer:
        raise ValidationError("Customer not found")
    if balance > 0:
        if not customer.is_active or customer.name.strip().casefold() == invoice_service.WALK_IN_CUSTOMER.casefold():
            raise ValidationError("An active, named customer is required to complete a sale on credit.")
        if data.due_date and data.due_date < date.today():
            raise ValidationError("The due date cannot be in the past.")
        if customer.credit_limit is not None:
            limit = Decimal(str(customer.credit_limit))
            outstanding = Decimal(str(repository.outstanding(business_id, customer_id)))
            if outstanding + balance > limit:
                if not data.override_credit_limit:
                    raise ValidationError(
                        f"Credit limit exceeded. Outstanding {outstanding:.2f} plus "
                        f"the new balance {balance:.2f} exceeds the limit of {limit:.2f}."
                    )
                actor = db.get(User, user_id)
                if not actor or actor.business_id != business_id or actor.role != "owner":
                    raise ForbiddenError("Only the owner can override a customer credit limit.")

    invoice = invoice_service.create_invoice(
        db, business_id, user_id,
        InvoiceCreate(
            customer_id=customer_id, items=data.items, discount_percent=data.discount_percent,
            pricing_mode=data.pricing_mode, invoice_number=None if data.checkout_key else ref, transaction_ref=ref,
            notes=data.notes, status="unpaid", due_date=data.due_date,
        ),
    )
    if Decimal(str(invoice.total_amount)) != total:
        raise ValidationError("Cart pricing changed. Review the bill before collecting payment.")
    if total == 0:
        invoice.status = invoice.payment_status = "paid"

    cash_metadata = (
        {"cash_tendered": float(data.cash_tendered), "change_given": float(change)}
        if change is not None else None
    )
    for method, amount, reference in legs:
        payment = payment_service.record_payment(
            db, business_id, user_id,
            PaymentCreate(
                invoice_id=invoice.id, amount=float(amount), method=method, reference=reference or ref,
                payment_date=date.today(), notes="Payment confirmed manually by the cashier at POS.",
            ),
        )
        if method == "cash" and cash_metadata is not None:
            payment.extra_data = cash_metadata
            cash_metadata = None

    payment_service.adjust_stock_for_invoice(db, invoice.id, user_id=user_id)
    if cash_paid:
        shift_service.add_movement(db, business_id, user_id, cash_paid, invoice.invoice_number,
                                   "cash_in", "sale", required=False)
    db.flush()
    workspace_service.clear_checkout_cart(db, business_id, user_id)
    response = _checkout_response(db, invoice, business, customer, data.method)
    audit_service.log_activity(
        db, business_id, user_id=user_id, action="pos.checkout", category="billing",
        reference=invoice.invoice_number, entity_type="invoice", entity_id=invoice.id,
        details={
            "method": response.receipt.method, "amount": float(total), "paid": float(paid),
            "balance": float(balance), "transaction_ref": ref, "payment_count": len(legs),
            "cash_tendered": float(data.cash_tendered) if data.cash_tendered is not None else None,
            "change_given": float(change) if change is not None else None,
            "override_credit_limit": data.override_credit_limit,
            "manually_confirmed": bool(legs),
        },
    )

    return response
