from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Index, String, Text
from app.core.numeric import ExactNumeric as Numeric
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BaseModel


class StaffPayout(BaseModel):
    __tablename__ = "staff_payouts"
    __table_args__ = (Index("ix_staff_payout_business_date", "business_id", "paid_at"),)

    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.id"))
    staff_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    category: Mapped[str] = mapped_column(String(20))
    pay_cycle: Mapped[str] = mapped_column(String(12))
    period_start: Mapped[date | None] = mapped_column(Date)
    period_label: Mapped[str] = mapped_column(String(120))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    payment_method: Mapped[str] = mapped_column(String(20))
    shift_id: Mapped[str | None] = mapped_column(ForeignKey("cash_shifts.id"), index=True)
    cash_movement_id: Mapped[str | None] = mapped_column(ForeignKey("cash_movements.id"), unique=True)
    notes: Mapped[str | None] = mapped_column(Text)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
