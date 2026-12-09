"""Invoice creation/editing and the amount calculation engine."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import generate_public_invoice_token
from app.core.gst import collects_gst
from app.models.business import Business
from app.models.customer import Customer
from app.models.invoice import Invoice, InvoiceItem
from app.models.product import Product
from app.repositories.invoice_repo import InvoiceRepository
from app.schemas.invoice import InvoiceCreate, InvoiceItemCreate, InvoiceUpdate
from app.services import audit_service


class NotFoundError(Exception):
    pass


class ValidationError(Exception):
    pass


def money(value) -> float:
    """Round to 2 decimals using banker-safe half-up rounding."""
    return float(
        Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    )


def _build_items(
    db,
    business_id,
    item_dtos: list[InvoiceItemCreate],
    pricing_mode: str = "retail",
    *,
    gst_registered: bool,
    gst_type: str | None,
) -> list[InvoiceItem]:
    """Build line items with the price derived from the selected pricing mode.

    For product-backed lines the unit price is authoritative: retail uses the
    product's selling price, wholesale applies the product's wholesale
    discount. A client-supplied ``unit_price`` is therefore ignored for those
    lines when it disagrees with the derived price. Free-text (non-product)
    lines keep the price supplied by the caller.
    """
    items: list[InvoiceItem] = []
    is_wholesale = pricing_mode == "wholesale"
    charge_gst = collects_gst(gst_registered, gst_type)
    for idx, dto in enumerate(item_dtos):
        product = None
        if dto.product_id:
            product = db.query(Product).filter(
                Product.id == dto.product_id, Product.business_id == business_id
            ).first()
            if not product:
                raise ValidationError(f"Product {dto.product_id} not found")
        elif dto.barcode:
            # POS scanners send the barcode instead of an internal product id.
            barcode = str(dto.barcode).strip()
            product = db.execute(
                select(Product).where(
                    Product.business_id == business_id, Product.barcode == barcode
                )
            ).scalars().first()
            if not product:
                raise ValidationError(f"No product found for barcode '{barcode}'")

        if product and not product.is_active:
            raise ValidationError(f"Product '{product.name}' is archived and cannot be sold")

        description = dto.description or (product.name if product else "Item")

        wholesale_discount = 0.0
        if product:
            if is_wholesale:
                wholesale_discount = money(product.wholesale_discount_percent or 0)
                factor = Decimal("1") - (
                    Decimal(str(wholesale_discount)) / Decimal("100")
                )
                unit_price = money(Decimal(str(product.price)) * factor)
            else:
                unit_price = money(product.price)
        else:
            # Non-product lines keep the caller's price (including 0 when absent).
            unit_price = money(dto.unit_price) if dto.unit_price is not None else 0.0

        gst_rate = dto.gst_rate
        if not charge_gst:
            gst_rate = 0
        elif gst_rate is None:
            gst_rate = float(product.gst_rate) if product else 0.0

        base = money(Decimal(str(dto.quantity)) * Decimal(str(unit_price)))
        discount = money(Decimal(str(base)) * Decimal(str(dto.discount_percent)) / 100)
        taxable = money(Decimal(str(base)) - Decimal(str(discount)))
        tax = money(Decimal(str(taxable)) * Decimal(str(gst_rate)) / 100)
        line_total = money(Decimal(str(taxable)) + Decimal(str(tax)))

        items.append(
            InvoiceItem(
                product_id=product.id if product else None,
                description=description,
                hsn_code=product.hsn_code if product and gst_registered else None,
                quantity=dto.quantity,
                unit_price=unit_price,
                wholesale_discount_percent=wholesale_discount,
                discount_percent=dto.discount_percent,
                discount_amount=discount,
                taxable_amount=taxable,
                gst_rate=gst_rate,
                tax_amount=tax,
                line_total=line_total,
                sort_order=idx,
            )
        )
    return items


def recalculate(invoice: Invoice) -> None:
    """Recompute all invoice totals from its line items."""
    discount_percent = invoice.discount_percent or 0
    items = list(invoice.items or [])
    subtotal = money(sum(Decimal(str(i.taxable_amount)) + Decimal(str(i.discount_amount)) for i in items))
    item_discount = money(sum(Decimal(str(i.discount_amount)) for i in items))
    taxable = money(sum(Decimal(str(i.taxable_amount)) for i in items))
    tax = money(sum(Decimal(str(i.tax_amount)) for i in items))
    after_tax = money(Decimal(str(taxable)) + Decimal(str(tax)))
    inv_discount = money(Decimal(str(after_tax)) * Decimal(str(discount_percent)) / 100)
    total = money(Decimal(str(after_tax)) - Decimal(str(inv_discount)))

    invoice.subtotal = subtotal
    invoice.discount_amount = money(Decimal(str(item_discount)) + Decimal(str(inv_discount)))
    invoice.taxable_amount = taxable
    invoice.tax_amount = tax
    invoice.total_amount = total
    invoice.balance_amount = money(Decimal(str(total)) - Decimal(str(invoice.paid_amount)))
    recompute_status(invoice)


def recompute_status(invoice: Invoice) -> None:
    """Keep document `status` and canonical `payment_status` in sync.

    `status` remains the legacy lifecycle enum (draft/unpaid/partially_paid/
    paid/cancelled); `payment_status` is the canonical payment state
    (unpaid/partial/paid) derived solely from paid_amount vs total_amount.
    """
    if invoice.status == "cancelled":
        return
    paid = Decimal(str(invoice.paid_amount or 0))
    total = Decimal(str(invoice.total_amount or 0)) - Decimal(str(invoice.credited_amount or 0))
    if total <= 0:
        invoice.status = invoice.payment_status = "paid"
    elif paid <= 0:
        invoice.status = "draft" if invoice.status == "draft" else "unpaid"
        invoice.payment_status = "unpaid"
    elif paid >= total:
        invoice.status = "paid"
        invoice.payment_status = "paid"
    else:
        invoice.status = "partially_paid"
        invoice.payment_status = "partial"


WALK_IN_CUSTOMER = "Walk-in Customer"


def _resolve_customer(db: Session, business_id: str, customer_id: str | None) -> str:
    """Use the given customer, or get/create a fast-checkout walk-in customer."""
    if customer_id and str(customer_id).strip():
        # Verify the customer belongs to this business.
        customer = db.execute(
            select(Customer.id).where(
                Customer.id == customer_id, Customer.business_id == business_id
            )
        ).first()
        if not customer:
            raise ValidationError(f"Customer {customer_id} not found")
        return customer_id

    customer = db.execute(
        select(Customer)
        .where(
            Customer.business_id == business_id,
            Customer.name == WALK_IN_CUSTOMER,
            Customer.is_active.is_(True),
        )
        .order_by(Customer.created_at)
    ).scalars().first()
    if not customer:
        customer = Customer(
            business_id=business_id, name=WALK_IN_CUSTOMER, phone=None, email=None
        )
        db.add(customer)
        db.flush()
    return customer.id


def calculate_quote(
    db: Session,
    business_id: str,
    items: list[InvoiceItemCreate],
    discount_percent: float = 0,
    pricing_mode: str = "retail",
) -> dict:
    """Compute the payable amounts for a cart without persisting anything.

    Uses the same line-item engine as invoice creation so the amount shown on
    the checkout QR always matches the amount recorded in PostgreSQL.
    """
    business = db.get(Business, business_id)
    if not business:
        raise NotFoundError("Business not found")
    draft = Invoice(
        business_id=business_id,
        status="unpaid",
        paid_amount=0,
        discount_percent=discount_percent,
        pricing_mode=pricing_mode,
        items=[],
    )
    draft.items.extend(_build_items(
        db, business_id, items, pricing_mode,
        gst_registered=business.gst_registered, gst_type=business.gst_type,
    ))
    recalculate(draft)
    return {
        "subtotal": float(draft.subtotal),
        "discount_amount": float(draft.discount_amount),
        "taxable_amount": float(draft.taxable_amount),
        "tax_amount": float(draft.tax_amount),
        "total_amount": float(draft.total_amount),
    }


def create_invoice(db: Session, business_id: str, user_id: str, data: InvoiceCreate) -> Invoice:
    business = db.get(Business, business_id)
    if not business:
        raise NotFoundError("Business not found")

    customer_id = _resolve_customer(db, business_id, data.customer_id)
    customer = db.get(Customer, customer_id)
    repo = InvoiceRepository(db)
    issue_date = data.issue_date or date.today()
    # Default payment terms: 15 days.
    due_date = data.due_date or issue_date + timedelta(days=15)
    if data.invoice_number:
        already_used = db.query(Invoice.id).filter(
            Invoice.business_id == business_id,
            Invoice.invoice_number == data.invoice_number,
        ).first()
        if already_used:
            # The supplied preview number was consumed by another sale. Ask the
            # sequence for a fresh number until we find one that is free.
            invoice_number = repo.next_number(business_id, business.invoice_prefix)
            for _ in range(20):
                clash = db.query(Invoice.id).filter(
                    Invoice.business_id == business_id,
                    Invoice.invoice_number == invoice_number,
                ).first()
                if not clash:
                    break
                invoice_number = repo.next_number(business_id, business.invoice_prefix)
        else:
            invoice_number = data.invoice_number
            # Keep the tenant sequence in sync with a caller-supplied number so
            # a later checkout preview can never hand out this number again.
            suffix = data.invoice_number.rsplit("-", 1)[-1]
            if suffix.isdigit():
                business.invoice_sequence = max(
                    business.invoice_sequence or 0, int(suffix)
                )
                db.flush()
    else:
        invoice_number = repo.next_number(business_id, business.invoice_prefix)

    invoice = Invoice(
        business_id=business_id,
        customer_id=customer_id,
        invoice_number=invoice_number,
        transaction_ref=(data.transaction_ref or invoice_number),
        issue_date=issue_date,
        due_date=due_date,
        status=data.status,
        discount_percent=data.discount_percent,
        pricing_mode=data.pricing_mode,
        notes=data.notes,
        public_token=generate_public_invoice_token(),
        created_by=user_id,
        paid_amount=0,
        gst_registered=business.gst_registered,
        gst_type=business.gst_type if business.gst_registered else None,
        supplier_gstin=business.gstin if business.gst_registered else None,
        customer_gstin=customer.gstin if business.gst_registered else None,
    )
    db.add(invoice)
    db.flush()

    items = _build_items(
        db, business_id, data.items, data.pricing_mode,
        gst_registered=business.gst_registered, gst_type=invoice.gst_type,
    )
    for item in items:
        item.invoice_id = invoice.id
        db.add(item)
    db.flush()
    db.refresh(invoice, ["items"])

    recalculate(invoice)
    db.flush()

    audit_service.log_activity(
        db,
        business_id,
        user_id=user_id,
        action="invoice.create",
        category="invoice",
        reference=invoice_number,
        entity_type="invoice",
        entity_id=invoice.id,
        details={
            "total_amount": float(invoice.total_amount),
            "item_count": len(invoice.items),
            "customer_id": customer_id,
        },
    )
    return repo.get_with_items(business_id, invoice.id)


def update_invoice(
    db: Session,
    business_id: str,
    invoice_id: str,
    data: InvoiceUpdate,
    user_id: str | None = None,
) -> Invoice:
    repo = InvoiceRepository(db)
    invoice = repo.lock_for_update(business_id, invoice_id)
    if not invoice:
        raise NotFoundError("Invoice not found")
    if invoice.status == "cancelled":
        raise ValidationError("Cancelled invoices cannot be edited")

    payload = data.model_dump(exclude_unset=True)
    items_dto = payload.pop("items", None)
    if invoice.stock_adjusted and (
        items_dto is not None or any(
            key in payload and payload[key] != getattr(invoice, key)
            for key in ("customer_id", "pricing_mode", "discount_percent")
        )
    ):
        raise ValidationError("Items, pricing and customer cannot change after completing the sale.")

    if invoice.credited_amount:
        raise ValidationError("Invoices with credit notes cannot be edited. Issue a replacement invoice instead.")

    # Use the invoice's original tax profile when editing existing records.
    registered = invoice.gst_registered if invoice.gst_registered is not None else bool(invoice.tax_amount)
    if payload.get("customer_id") and payload["customer_id"] != invoice.customer_id:
        customer_id = _resolve_customer(db, business_id, payload["customer_id"])
        invoice.customer_gstin = db.get(Customer, customer_id).gstin if registered else None

    for key, value in payload.items():
        setattr(invoice, key, value)

    if items_dto is not None:
        # model_dump() flattens nested DTOs into dicts; rebuild them so the
        # shared line-item engine receives the same shape as at creation.
        item_dtos = [InvoiceItemCreate.model_validate(item) for item in items_dto]
        # Rebuild with the invoice's effective mode (the edit may change it).
        new_items = _build_items(
            db, business_id, item_dtos, invoice.pricing_mode or "retail",
            gst_registered=registered, gst_type=invoice.gst_type,
        )
        repo.replace_items(invoice, new_items)
        db.refresh(invoice, ["items"])

    recalculate(invoice)
    db.flush()
    audit_service.log_activity(
        db,
        business_id,
        user_id=user_id,
        action="invoice.update",
        category="invoice",
        reference=invoice.invoice_number,
        entity_type="invoice",
        entity_id=invoice.id,
        details={"changed_fields": sorted(payload.keys())},
    )
    return repo.get_with_items(business_id, invoice_id)


def set_status(
    db: Session,
    business_id: str,
    invoice_id: str,
    status: str,
    user_id: str | None = None,
) -> Invoice:
    repo = InvoiceRepository(db)
    invoice = repo.get_with_items(business_id, invoice_id)
    if not invoice:
        raise NotFoundError("Invoice not found")
    if status != invoice.status and (invoice.stock_adjusted or invoice.paid_amount or invoice.credited_amount):
        raise ValidationError("Completed sales must use Returns / credit notes; cancellation cannot silently reverse stock or payments.")
    if status != "cancelled" and invoice.status == "cancelled":
        raise ValidationError("Cancelled invoices cannot be reopened.")
    if status == "cancelled":
        invoice.status = "cancelled"
        invoice.cancelled_at = datetime.now(timezone.utc)
    else:
        invoice.status = status
        recompute_status(invoice)
    db.flush()
    audit_service.log_activity(
        db,
        business_id,
        user_id=user_id,
        action="invoice.cancel" if status == "cancelled" else "invoice.status",
        category="invoice",
        reference=invoice.invoice_number,
        entity_type="invoice",
        entity_id=invoice.id,
        details={"status": invoice.status},
    )
    return repo.get_with_items(business_id, invoice_id)


def get_invoice(db: Session, business_id: str, invoice_id: str) -> Invoice:
    invoice = InvoiceRepository(db).get_with_items(business_id, invoice_id)
    if not invoice:
        raise NotFoundError("Invoice not found")
    return invoice


def get_by_public_token(db: Session, token: str) -> Invoice | None:
    return db.query(Invoice).filter(Invoice.public_token == token).first()


def list_invoices(db, business_id, **kwargs):
    return InvoiceRepository(db).list_detailed(business_id, **kwargs)
