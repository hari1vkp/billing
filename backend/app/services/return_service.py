"""Sale reversals preserve invoice snapshots and add signed payment ledger entries."""

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from sqlalchemy import select, func
from fastapi import HTTPException
from app.models.credit_note import CreditNote, CreditNoteItem, CreditSettlement
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.product import Product
from app.models.business import Business
from app.services import (
    invoice_service,
    inventory_service,
    payment_service,
    shift_service,
    audit_service,
)
from app.repositories.invoice_repo import InvoiceRepository
from app.schemas.payment import PaymentCreate

D = lambda x: Decimal(str(x or 0))


def cents(x):
    return D(x).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def lock(db, actor):
    db.scalar(
        select(Business)
        .where(Business.id == actor.business_id)
        .with_for_update(key_share=True)
    )


def invoice(db, actor, invoice_id):
    value = InvoiceRepository(db).lock_for_update(actor.business_id, invoice_id)
    if not value:
        raise HTTPException(404, "Invoice not found.")
    return value


def available(inv):
    return max(
        D(inv.paid_amount) - (D(inv.total_amount) - D(inv.credited_amount)), D(0)
    )


def refresh(inv):
    inv.balance_amount = max(
        D(inv.total_amount) - D(inv.credited_amount) - D(inv.paid_amount), D(0)
    )
    invoice_service.recompute_status(inv)


def describe(db, note):
    inv = db.get(Invoice, note.invoice_id)
    lines = db.scalars(
        select(CreditNoteItem).where(CreditNoteItem.note_id == note.id)
    ).all()
    used = db.scalar(
        select(func.coalesce(func.sum(CreditSettlement.amount), 0)).where(
            CreditSettlement.note_id == note.id
        )
    )
    return {
        "id": note.id,
        "number": note.number,
        "invoice_id": inv.id,
        "invoice_number": inv.invoice_number,
        "date": note.issue_date,
        "reason": note.reason,
        "total": note.total,
        "tax": note.tax,
        "settled": used,
        "available": min(max(D(note.total) - D(used), D(0)), available(inv)),
        "items": [
            {
                "invoice_item_id": x.invoice_item_id,
                "quantity": x.quantity,
                "amount": x.amount,
                "tax": x.tax,
                "restock": x.restock,
            }
            for x in lines
        ],
    }


def fingerprint(data):
    return hashlib.sha256(
        json.dumps(
            data.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def create(db, actor, invoice_id, data):
    lock(db, actor)
    previous = db.scalar(
        select(CreditNote).where(
            CreditNote.business_id == actor.business_id,
            CreditNote.request_key == str(data.request_key),
        )
    )
    if previous:
        if previous.request_fingerprint != fingerprint(data):
            raise HTTPException(
                409, "Return key was already used for a different request."
            )
        if previous.invoice_id != invoice_id:
            raise HTTPException(409, "Return key belongs to another invoice.")
        return describe(db, previous)
    inv = invoice(db, actor, invoice_id)
    if inv.status in ("draft", "cancelled"):
        raise HTTPException(400, "Only issued, active invoices can be returned.")
    if not data.reason.strip():
        raise HTTPException(422, "Enter a return reason.")
    ids = [x.invoice_item_id for x in data.items]
    if len(ids) != len(set(ids)):
        raise HTTPException(422, "Choose each invoice line once.")
    originals = {x.id: x for x in inv.items}
    prepared = []
    # Allocate cumulative rounded amounts; the final return gets the exact remaining cents.
    weight = sum((D(x.line_total) for x in inv.items), D(0))
    allocations = {}
    tax_allocations = {}
    cumulative = D(0)
    allocated = D(0)
    for item in inv.items:
        cumulative += D(item.line_total)
        target = cents(D(inv.total_amount) * cumulative / weight) if weight else D(0)
        allocations[item.id] = target - allocated
        allocated = target
        tax_allocations[item.id] = D(item.tax_amount)
    for entry in data.items:
        item = originals.get(entry.invoice_item_id)
        if not item:
            raise HTTPException(422, "Return line is not on this invoice.")
        used_qty, used_amount, used_tax = db.execute(
            select(
                func.coalesce(func.sum(CreditNoteItem.quantity), 0),
                func.coalesce(func.sum(CreditNoteItem.amount), 0),
                func.coalesce(func.sum(CreditNoteItem.tax), 0),
            ).where(CreditNoteItem.invoice_item_id == item.id)
        ).one()
        quantity = D(used_qty) + entry.quantity
        if quantity > D(item.quantity):
            raise HTTPException(409, "Returned quantity exceeds the original sale.")
        amount = cents(allocations[item.id] * quantity / D(item.quantity)) - D(
            used_amount
        )
        tax = cents(tax_allocations[item.id] * quantity / D(item.quantity)) - D(
            used_tax
        )
        prepared.append((entry, item, amount, tax))
    number = (
        "CN-"
        + str(date.today().year)
        + "-"
        + hashlib.sha256((actor.business_id + str(data.request_key)).encode())
        .hexdigest()[:16]
        .upper()
    )
    note = CreditNote(
        business_id=actor.business_id,
        invoice_id=inv.id,
        number=number,
        request_key=str(data.request_key),
        request_fingerprint=fingerprint(data),
        reason=data.reason.strip(),
        total=sum((x[2] for x in prepared), D(0)),
        tax=sum((x[3] for x in prepared), D(0)),
        created_by=actor.id,
    )
    db.add(note)
    db.flush()
    for entry, item, amount, tax in prepared:
        db.add(
            CreditNoteItem(
                note_id=note.id,
                invoice_item_id=item.id,
                quantity=entry.quantity,
                amount=amount,
                tax=tax,
                restock=entry.restock,
            )
        )
        if entry.restock and inv.stock_adjusted and item.product_id:
            product = db.scalar(
                select(Product)
                .where(
                    Product.id == item.product_id,
                    Product.business_id == actor.business_id,
                )
                .with_for_update()
            )
            if product and product.track_inventory and not product.is_service:
                before = D(product.stock)
                product.stock = before + entry.quantity
                inventory_service.record_movement(
                    db,
                    business_id=actor.business_id,
                    product=product,
                    quantity_change=entry.quantity,
                    quantity_before=before,
                    quantity_after=product.stock,
                    reason="return",
                    reference=number,
                    user_id=actor.id,
                    user_name=actor.full_name,
                    notes=data.reason,
                )
    inv.credited_amount = D(inv.credited_amount) + note.total
    refresh(inv)
    db.flush()
    audit_service.log_activity(
        db,
        actor.business_id,
        user_id=actor.id,
        action="invoice.return",
        category="invoice",
        entity_type="credit_note",
        entity_id=note.id,
        reference=number,
        details={"invoice": inv.invoice_number, "amount": str(note.total)},
    )
    return describe(db, note)


def settle(db, actor, note_id, data):
    lock(db, actor)
    prior = db.scalar(
        select(CreditSettlement).where(
            CreditSettlement.business_id == actor.business_id,
            CreditSettlement.request_key == str(data.request_key),
        )
    )
    if prior:
        if prior.request_fingerprint != fingerprint(data):
            raise HTTPException(
                409, "Settlement key was already used for a different request."
            )
        if prior.note_id != note_id:
            raise HTTPException(409, "Settlement key belongs to another credit note.")
        return {"id": prior.id, "replacement_invoice_id": prior.replacement_invoice_id}
    note = db.scalar(
        select(CreditNote).where(
            CreditNote.id == note_id, CreditNote.business_id == actor.business_id
        )
    )
    if not note:
        raise HTTPException(404, "Credit note not found.")
    inv = invoice(db, actor, note.invoice_id)
    if data.amount > D(describe(db, note)["available"]):
        raise HTTPException(
            400,
            "Amount exceeds available credit. Unpaid balances are reduced before money can be refunded.",
        )
    replacement = None
    if data.method == "exchange":
        if not data.replacement:
            raise HTTPException(422, "Choose replacement items.")
        payload = data.replacement.model_copy(
            update={
                "customer_id": inv.customer_id,
                "invoice_number": None,
                "transaction_ref": None,
                "status": "unpaid",
            }
        )
        replacement = invoice_service.create_invoice(
            db, actor.business_id, actor.id, payload
        )
        if (
            data.replacement_expected_total is not None
            and D(replacement.total_amount) != data.replacement_expected_total
        ):
            raise HTTPException(
                400,
                "Replacement total changed. Refresh the quote before completing the exchange.",
            )
        if data.amount > D(replacement.total_amount):
            raise HTTPException(
                400,
                "Credit exceeds replacement total; refund or retain the difference separately.",
            )
        difference = D(replacement.total_amount) - data.amount
        extra_paid = sum((leg.amount for leg in data.replacement_payments), D(0))
        remaining = difference - extra_paid
        if remaining < 0 or (remaining > 0 and not data.allow_credit):
            raise HTTPException(
                400,
                f"Collect exactly {difference:.2f} in additional payments, or explicitly use customer credit.",
            )
        if data.amount > 0:
            transferred = payment_service.record_payment(
                db,
                actor.business_id,
                actor.id,
                PaymentCreate(
                    invoice_id=replacement.id,
                    amount=float(data.amount),
                    method="other",
                    reference=note.number,
                    notes="Exchange credit; no new cash received.",
                ),
            )
            transferred.extra_data = {"credit_note_id": note.id}
        for leg in data.replacement_payments:
            payment_service.record_payment(
                db,
                actor.business_id,
                actor.id,
                PaymentCreate(
                    invoice_id=replacement.id,
                    amount=float(leg.amount),
                    method=leg.method,
                    reference=leg.reference,
                    notes="Additional payment for exchange " + note.number,
                ),
            )
            if leg.method == "cash":
                shift_service.add_movement(
                    db,
                    actor.business_id,
                    actor.id,
                    leg.amount,
                    replacement.invoice_number,
                    "cash_in",
                    "sale",
                    required=False,
                )
        if remaining > 0:
            from app.repositories.customer_repo import CustomerRepository

            customer = CustomerRepository(db).lock_for_update(
                actor.business_id, inv.customer_id
            )
            if (
                not customer.is_active
                or customer.name.strip().casefold()
                == invoice_service.WALK_IN_CUSTOMER.casefold()
            ):
                raise HTTPException(
                    400,
                    "An active, named customer is required for an exchange on credit.",
                )
            if replacement.due_date and replacement.due_date < date.today():
                raise HTTPException(400, "Credit due date cannot be in the past.")
            outstanding = D(
                CustomerRepository(db).outstanding(actor.business_id, customer.id)
            )
            if customer.credit_limit is not None and outstanding > D(
                customer.credit_limit
            ):
                raise HTTPException(400, "Customer credit limit would be exceeded.")
        payment_service.adjust_stock_for_invoice(db, replacement.id, user_id=actor.id)
    elif data.replacement or data.replacement_payments:
        raise HTTPException(422, "Replacement items require exchange settlement.")
    if data.method == "cash":
        shift_service.add_movement(
            db,
            actor.business_id,
            actor.id,
            data.amount,
            note.number,
            "cash_out",
            "refund",
        )
    if data.amount > 0:
        payment = Payment(
            business_id=actor.business_id,
            invoice_id=inv.id,
            customer_id=inv.customer_id,
            amount=-data.amount,
            method="other" if replacement else data.method,
            status="confirmed",
            reference=note.number,
            payment_date=date.today(),
            notes="Exchange credit transferred."
            if replacement
            else "Refund recorded manually. " + data.reference,
            recorded_by_user_id=actor.id,
            confirmed_by=actor.id,
            confirmed_at=datetime.now(timezone.utc),
            extra_data={
                "credit_note_id": note.id,
                "replacement_invoice_id": replacement.id if replacement else None,
            },
        )
        db.add(payment)
    inv.paid_amount = D(inv.paid_amount) - data.amount
    refresh(inv)
    entry = CreditSettlement(
        business_id=actor.business_id,
        note_id=note.id,
        request_key=str(data.request_key),
        request_fingerprint=fingerprint(data),
        amount=data.amount,
        method=data.method,
        replacement_invoice_id=replacement.id if replacement else None,
    )
    db.add(entry)
    db.flush()
    audit_service.log_activity(
        db,
        actor.business_id,
        user_id=actor.id,
        action="credit_note.settle",
        category="payment",
        reference=note.number,
        entity_type="credit_settlement",
        entity_id=entry.id,
        details={"amount": str(data.amount), "method": data.method},
    )
    return {"id": entry.id, "replacement_invoice_id": entry.replacement_invoice_id}
