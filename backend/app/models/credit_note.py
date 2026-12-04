from datetime import date
from decimal import Decimal
from sqlalchemy import ForeignKey, String, Text, Date, UniqueConstraint, Boolean
from sqlalchemy.orm import Mapped, mapped_column
from app.core.numeric import ExactNumeric as Numeric
from app.models.base import BaseModel


class CreditNote(BaseModel):
    __tablename__ = "credit_notes"
    __table_args__ = (
        UniqueConstraint("business_id", "request_key"),
        UniqueConstraint("business_id", "number"),
    )
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    number: Mapped[str] = mapped_column(String(80))
    request_key: Mapped[str] = mapped_column(String(36))
    request_fingerprint: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)
    issue_date: Mapped[date] = mapped_column(Date, default=date.today)
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    tax: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))


class CreditNoteItem(BaseModel):
    __tablename__ = "credit_note_items"
    note_id: Mapped[str] = mapped_column(ForeignKey("credit_notes.id"), index=True)
    invoice_item_id: Mapped[str] = mapped_column(
        ForeignKey("invoice_items.id"), index=True
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    tax: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    restock: Mapped[bool] = mapped_column(Boolean)


class CreditSettlement(BaseModel):
    __tablename__ = "credit_settlements"
    __table_args__ = (UniqueConstraint("business_id", "request_key"),)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.id"), index=True)
    note_id: Mapped[str] = mapped_column(ForeignKey("credit_notes.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(36))
    request_fingerprint: Mapped[str] = mapped_column(String(64))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    method: Mapped[str] = mapped_column(String(20))
    replacement_invoice_id: Mapped[str | None] = mapped_column(
        ForeignKey("invoices.id")
    )
