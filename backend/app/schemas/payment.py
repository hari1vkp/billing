from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, computed_field, field_validator

from app.schemas.common import ORMModel


class PaymentCreate(BaseModel):
    """Staff records an offline/alternate-mode payment (cash, card, UPI with UTR)."""

    invoice_id: str = Field(min_length=1)
    amount: float = Field(gt=0)
    method: str = Field(
        default="upi",
        pattern="^(upi|cash|card|bank_transfer|netbanking|other)$",
    )
    reference: str | None = Field(default=None, max_length=100)
    payer_vpa: str | None = Field(default=None, max_length=120)
    payment_date: date | None = None
    notes: str | None = None
    # Staff recording a payment is trusted; it is confirmed immediately.
    confirm: bool = True


class PaymentOut(ORMModel):
    id: str
    business_id: str
    invoice_id: str
    invoice_number: str | None = None
    customer_id: str
    customer_name: str | None = None
    amount: float
    method: str
    status: str
    reference: str | None = None
    payer_vpa: str | None = None
    payment_date: date | None = None
    notes: str | None = None
    confirmed_at: datetime | None = None
    confirmed_by: str | None = None
    recorded_by_user_id: str | None = None
    created_at: datetime


class CustomerPaymentCreate(BaseModel):
    """Record a collection against a customer.

    With ``invoice_id`` the payment settles that specific invoice. Without it
    the payment is applied oldest-first (FIFO) across the customer's open
    invoices. Staff recording is trusted and confirmed immediately.
    """

    method: str = Field(
        default="upi",
        pattern="^(upi|cash)$",
    )
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    reference: str | None = Field(default=None, max_length=100)
    invoice_id: str | None = None

    @field_validator("method")
    @classmethod
    def lower_method(cls, v: str) -> str:
        return v.strip().lower()


class ConfirmPaymentRequest(BaseModel):
    reference: str = Field(min_length=1, max_length=100)
    notes: str | None = None


class PublicPaymentSubmit(BaseModel):
    """A customer *declares* a payment through the public invoice link.

    This NEVER confirms the payment — it only creates a `submitted` record that
    a staff member or a verified webhook must subsequently confirm."""

    amount: float = Field(gt=0)
    method: str = Field(
        default="upi",
        pattern="^(upi|cash|card|bank_transfer|netbanking|other)$",
    )
    reference: str = Field(min_length=4, max_length=100)
    payer_vpa: str | None = Field(default=None, max_length=120)
    notes: str | None = None

    @field_validator("reference")
    @classmethod
    def clean_ref(cls, v: str) -> str:
        return v.strip()


class PublicInvoiceOut(ORMModel):
    credited_amount: float = 0
    invoice_number: str
    transaction_ref: str | None = None
    issue_date: date
    due_date: date | None = None
    status: str
    total_amount: float
    paid_amount: float
    balance_amount: float
    payment_status: str = "unpaid"

    @computed_field
    @property
    def balance_due(self) -> float:
        """API alias of `balance_amount` (the stored column is unchanged)."""
        return self.balance_amount

    customer_name: str | None = None
    business_name: str = ""
    business_upi_id: str | None = None
    business_upi_name: str | None = None
    currency: str = "INR"
    items: list = []
    payments: list = []
