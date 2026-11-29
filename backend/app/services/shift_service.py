from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.cash_shift import CashMovement, CashShift


def active_shift(db: Session, business_id: str, user_id: str, *, lock: bool = False):
    query = select(CashShift).where(
        CashShift.business_id == business_id, CashShift.user_id == user_id, CashShift.closed_at.is_(None),
    )
    return db.scalar(query.with_for_update() if lock else query)


def add_movement(db, business_id, user_id, amount, reason, direction, source, *, required=True):
    shift = active_shift(db, business_id, user_id, lock=True)
    if not shift:
        if required:
            raise HTTPException(400, "Open a register shift before taking cash from the drawer.")
        return None
    movement = CashMovement(shift_id=shift.id, type=direction, source=source, amount=amount, reason=reason)
    db.add(movement)
    db.flush()
    return movement


def staff_cash_out(db, business_id, user_id, amount, reason):
    return add_movement(db, business_id, user_id, amount, reason, "cash_out", "staff_expense")


def report(db: Session, shift: CashShift) -> dict:
    movement_totals = db.execute(
        select(CashMovement.type, CashMovement.source, func.sum(CashMovement.amount))
        .where(CashMovement.shift_id == shift.id).group_by(CashMovement.type, CashMovement.source)
    )
    totals = {(direction, source): amount for direction, source, amount in movement_totals}
    staff = totals.pop(("cash_out", "staff_expense"), Decimal("0"))
    cash_sales = totals.pop(("cash_in", "sale"), Decimal("0"))
    cash_in = sum(amount for (direction, _), amount in totals.items() if direction == "cash_in")
    cash_out = sum(amount for (direction, _), amount in totals.items() if direction == "cash_out")
    expected = shift.opening_cash + cash_sales + cash_in - cash_out - staff
    return {
        "id": shift.id, "opened_at": shift.created_at, "closed_at": shift.closed_at,
        "opening_cash": float(shift.opening_cash), "cash_sales": float(cash_sales),
        "cash_in": float(cash_in), "cash_out": float(cash_out), "staff_expenses_cash": float(staff),
        "expected_cash": float(expected),
        "closing_cash": float(shift.closing_cash) if shift.closing_cash is not None else None,
        "difference": float(shift.closing_cash - expected) if shift.closing_cash is not None else None,
    }


def close(db: Session, shift: CashShift, counted: Decimal) -> dict:
    shift.closed_at = datetime.now(timezone.utc)
    shift.closing_cash = counted
    db.flush()
    return report(db, shift)
