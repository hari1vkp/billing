"""Schemas for the simplified cashier checkout."""

from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import ORMModel
from app.schemas.invoice import InvoiceItemCreate, InvoiceOut
from app.schemas.payment import PaymentOut


class PosCartItem(InvoiceItemCreate):
    """A cart line — product_id is the normal source for price and GST."""


class PosQuoteRequest(BaseModel):
    customer_id: str | None = None
    items: list[PosCartItem] = Field(min_length=1)
    discount_percent: float = Field(default=0, ge=0, le=100)
    pricing_mode: str = Field(default="retail", pattern="^(retail|wholesale)$")
    transaction_ref: str | None = Field(default=None, max_length=100)
    # Optional authoritative amount for the QR. When supplied it must be a
    # positive value no greater than the computed cart total.
    upi_amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)


class PosQRResponse(BaseModel):
    qr_data_url: str
    qr_matrix: list[str] = Field(default_factory=list)
    upi_uri: str
    amount: float
    upi_id: str
    upi_name: str
    business_name: str
    transaction_ref: str
    currency: str = "INR"
    quote: dict


class PosPaymentInput(BaseModel):
    """One leg of a split tender. Amounts are authoritative and positive."""

    method: str = Field(pattern="^(upi|cash)$")
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    reference: str | None = Field(default=None, max_length=100)

    @field_validator("method")
    @classmethod
    def lower_method(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("reference")
    @classmethod
    def clean_reference(cls, v: str | None) -> str | None:
        return v.strip() or None if v is not None else None


class PosCheckoutRequest(PosQuoteRequest):
    checkout_key: UUID | None = None
    cart_revision: int | None = Field(default=None, ge=0)
    # `method` is the legacy single-payment contract. `payments` is preferred;
    # when both are supplied, `payments` wins. Neither is required: a pure
    # credit sale records no payment at all.
    method: str | None = Field(default=None, pattern="^(upi|cash)$")
    notes: str | None = None
    payments: list[PosPaymentInput] | None = Field(default=None, max_length=20)
    allow_credit: bool = False
    due_date: date | None = None
    override_credit_limit: bool = False
    cash_tendered: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    expected_total: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)

    @field_validator("method")
    @classmethod
    def lower_method(cls, v: str | None) -> str | None:
        return v.strip().lower() if v else v


class PosCheckoutResponse(BaseModel):
    invoice: InvoiceOut
    # Nullable for zero-payment (full credit) sales.
    payment: PaymentOut | None = None
    payments: list[PaymentOut] = []
    receipt: "Receipt"


class Receipt(ORMModel):
    invoice_number: str
    transaction_ref: str | None = None
    business_name: str
    customer_name: str | None = None
    amount: float
    method: str
    reference: str | None = None
    payment_date: date | None = None
    status: str = "paid"
    note: str = "Payment recorded and confirmed manually by the cashier."
    change_given: float | None = None


PosCheckoutResponse.model_rebuild()
