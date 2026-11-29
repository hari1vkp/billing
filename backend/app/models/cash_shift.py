from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Index, String, text
from app.core.numeric import ExactNumeric as Numeric
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BaseModel


class CashShift(BaseModel):
    __tablename__ = "cash_shifts"
    __table_args__ = (
        Index(
            "uq_cash_shift_open_operator", "business_id", "user_id", unique=True,
            postgresql_where=text("closed_at IS NULL"), sqlite_where=text("closed_at IS NULL"),
        ),
    )

    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    opening_cash: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closing_cash: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))


class CashMovement(BaseModel):
    __tablename__ = "cash_movements"

    shift_id: Mapped[str] = mapped_column(ForeignKey("cash_shifts.id"), index=True)
    type: Mapped[str] = mapped_column(String(12))
    source: Mapped[str] = mapped_column(String(20))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    reason: Mapped[str] = mapped_column(String(320))
