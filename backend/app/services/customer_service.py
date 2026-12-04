from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.customer import Customer, CustomerInteraction
from app.models.credit_note import CreditNote
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.repositories.customer_repo import CustomerRepository
from app.schemas.customer import (
    CustomerCreate,
    CustomerDetail,
    CustomerLedger,
    CustomerLedgerEntry,
    CustomerOut,
    CustomerUpdate,
    InteractionCreate,
)
from app.schemas.invoice import InvoiceListItem
from app.services import audit_service


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    pass


def list_customers(
    db: Session,
    business_id: str,
    query,
    skip,
    limit,
    has_due_balance: bool | None = None,
):
    repo = CustomerRepository(db)
    items, total = repo.search(business_id, query, skip, limit, has_due_balance)
    outstanding = repo.outstanding_by_ids(business_id, [c.id for c in items])
    for customer in items:
        customer.outstanding_balance = outstanding.get(customer.id, 0.0)
    return items, total


def get_customer(db: Session, business_id: str, customer_id: str) -> Customer:
    customer = CustomerRepository(db).get_for_business(business_id, customer_id)
    if not customer:
        raise NotFoundError("Customer not found")
    return customer


def get_customer_detail(db: Session, business_id: str, customer_id: str) -> CustomerDetail:
    repo = CustomerRepository(db)
    customer = get_customer(db, business_id, customer_id)
    stats = repo.stats(business_id, customer_id)
    from app.schemas.customer import CustomerStats, InteractionOut

    # Build explicitly: `stats` is required on CustomerDetail and is not an
    # attribute of the ORM Customer row.
    detail = CustomerDetail(
        **{
            name: getattr(
                customer, name, field.get_default(call_default_factory=True)
            )
            for name, field in CustomerOut.model_fields.items()
        },
        stats=CustomerStats(**stats),
        interactions=[
            InteractionOut.model_validate(i)
            for i in repo.interactions(business_id, customer_id)
        ],
    )
    detail.outstanding_balance = detail.stats.outstanding_balance
    return detail


def get_ledger(db: Session, business_id: str, customer_id: str) -> CustomerLedger:
    """Build a statement of issued invoices and confirmed payments."""
    customer = get_customer(db, business_id, customer_id)
    invoices = db.scalars(
        select(Invoice).where(
            Invoice.business_id == business_id, Invoice.customer_id == customer_id,
            Invoice.status.in_(("paid", "partially_paid", "unpaid")),
        ).order_by(Invoice.issue_date, Invoice.created_at, Invoice.id)
    ).all()
    invoice_by_id = {invoice.id: invoice for invoice in invoices}
    payments = db.scalars(
        select(Payment).where(
            Payment.business_id == business_id, Payment.invoice_id.in_(invoice_by_id),
            Payment.status == "confirmed",
        )
    ).all()

    recorded_by_invoice = defaultdict(lambda: Decimal("0"))
    events = []
    for payment in payments:
        invoice = invoice_by_id[payment.invoice_id]
        amount = Decimal(str(payment.amount))
        recorded_by_invoice[invoice.id] += amount
        events.append((payment.payment_date or payment.created_at.date(), payment.created_at, 1, payment.id, {
            "kind": "payment", "description": "Payment received", "invoice_id": invoice.id,
            "invoice_number": invoice.invoice_number, "amount": amount,
            "method": payment.method, "reference": payment.reference,
        }))

    for note in db.scalars(select(CreditNote).where(CreditNote.business_id==business_id, CreditNote.invoice_id.in_(invoice_by_id))):
        source = invoice_by_id[note.invoice_id]
        events.append((note.issue_date, note.created_at, 2, note.id, {'kind':'credit_note','description':'Credit note '+note.number,'invoice_id':source.id,'invoice_number':source.invoice_number,'amount':Decimal(str(note.total)),'reference':note.number}))

    open_invoices = []
    total_billed = total_paid = outstanding = Decimal("0")
    for invoice in invoices:
        total = Decimal(str(invoice.total_amount)) - Decimal(str(invoice.credited_amount or 0))
        paid = Decimal(str(invoice.paid_amount))
        total_billed += total
        total_paid += recorded_by_invoice[invoice.id]
        events.append((invoice.issue_date, invoice.created_at, 0, invoice.id, {
            "kind": "invoice", "description": f"Invoice {invoice.invoice_number}",
            "invoice_id": invoice.id, "invoice_number": invoice.invoice_number, "amount": Decimal(str(invoice.total_amount)),
        }))
        # Some imported paid invoices store only a settled amount. Represent
        # that opening credit without inventing a Cash or UPI transaction.
        legacy_credit = paid - recorded_by_invoice[invoice.id]
        if legacy_credit > 0:
            total_paid += legacy_credit
            events.append((invoice.issue_date, invoice.created_at, 1, f"{invoice.id}-legacy-credit", {
                "kind": "payment", "description": "Previously settled amount",
                "invoice_id": invoice.id, "invoice_number": invoice.invoice_number, "amount": legacy_credit,
            }))
        if invoice.status in ("unpaid", "partially_paid") and invoice.balance_amount > 0:
            outstanding += Decimal(str(invoice.balance_amount))
            item = InvoiceListItem.model_validate(invoice)
            item.customer_name = customer.name
            open_invoices.append(item)

    running = Decimal("0")
    entries = []
    for event_date, _, _, event_id, details in sorted(events, key=lambda event: event[:4]):
        running += details["amount"] if details["kind"] == "invoice" else -details["amount"]
        entries.append(CustomerLedgerEntry(id=event_id, date=event_date, running_balance=running, **details))

    return CustomerLedger(
        entries=entries, open_invoices=open_invoices, total_billed=total_billed,
        total_paid=total_paid, outstanding_balance=outstanding,
    )


def create_customer(
    db: Session, business_id: str, data: CustomerCreate, user_id: str | None = None
) -> Customer:
    customer = Customer(business_id=business_id, **data.model_dump())
    db.add(customer)
    db.flush()
    audit_service.log_activity(
        db,
        business_id,
        user_id=user_id,
        action="customer.create",
        category="customer",
        reference=customer.phone,
        entity_type="customer",
        entity_id=customer.id,
        details={"name": customer.name},
    )
    return customer


def update_customer(
    db: Session,
    business_id: str,
    customer_id: str,
    data: CustomerUpdate,
    user_id: str | None = None,
) -> Customer:
    customer = get_customer(db, business_id, customer_id)
    payload = data.model_dump(exclude_unset=True)
    for key, value in payload.items():
        setattr(customer, key, value)
    db.flush()
    audit_service.log_activity(
        db,
        business_id,
        user_id=user_id,
        action="customer.update",
        category="customer",
        reference=customer.phone,
        entity_type="customer",
        entity_id=customer.id,
        details={"changed_fields": sorted(payload.keys())},
    )
    return customer


def delete_customer(
    db: Session, business_id: str, customer_id: str, user_id: str | None = None
) -> None:
    customer = get_customer(db, business_id, customer_id)
    from app.models.invoice import Invoice

    has_invoices = db.query(Invoice).filter(Invoice.customer_id == customer_id).first()
    if has_invoices:
        raise ConflictError("Customer has invoices and cannot be deleted; deactivate instead")
    name, phone = customer.name, customer.phone
    db.delete(customer)
    db.flush()
    audit_service.log_activity(
        db,
        business_id,
        user_id=user_id,
        action="customer.delete",
        category="customer",
        reference=phone,
        entity_type="customer",
        entity_id=customer_id,
        details={"name": name},
    )


def add_interaction(
    db: Session,
    business_id: str,
    customer_id: str,
    user_id: str,
    data: InteractionCreate,
) -> CustomerInteraction:
    get_customer(db, business_id, customer_id)
    interaction = CustomerInteraction(
        business_id=business_id,
        customer_id=customer_id,
        created_by=user_id,
        type=data.type,
        content=data.content,
    )
    return CustomerRepository(db).add_interaction(interaction)
