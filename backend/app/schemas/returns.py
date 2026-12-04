from decimal import Decimal
from uuid import UUID
from typing import Literal
from pydantic import BaseModel, Field, model_validator
from app.schemas.invoice import InvoiceCreate
from app.schemas.pos import PosPaymentInput


class ReturnLine(BaseModel):
    invoice_item_id: str
    quantity: Decimal = Field(gt=0, max_digits=14, decimal_places=3)
    restock: bool = True


class ReturnCreate(BaseModel):
    request_key: UUID
    reason: str = Field(min_length=1, max_length=1000)
    items: list[ReturnLine] = Field(min_length=1, max_length=1000)


class SettleCredit(BaseModel):
    request_key: UUID
    amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    method: Literal["cash", "upi", "bank_transfer", "exchange"]
    reference: str = Field(default="", max_length=100)
    replacement: InvoiceCreate | None = None
    replacement_payments: list[PosPaymentInput] = Field(
        default_factory=list, max_length=20
    )

    replacement_expected_total: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )
    allow_credit: bool = False

    @model_validator(mode="after")
    def valid_refund(self):
        if self.method != "exchange" and (self.amount <= 0 or self.allow_credit):
            raise ValueError(
                "Refunds require a positive amount and cannot create customer debt."
            )
        return self
