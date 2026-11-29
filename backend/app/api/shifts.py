from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.cash_shift import CashShift
from app.models.user import User
from app.services import shift_service

router = APIRouter(prefix="/shifts", tags=["Cash register"])


class Count(BaseModel):
    amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)


class Movement(BaseModel):
    type: Literal["cash_in", "cash_out"]
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    reason: str = Field(min_length=1, max_length=300)


@router.get("/current")
def current(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    shift = shift_service.active_shift(db, user.business_id, user.id)
    if not shift:
        shift = db.scalar(select(CashShift).where(
            CashShift.business_id == user.business_id, CashShift.user_id == user.id,
        ).order_by(CashShift.closed_at.desc()).limit(1))
    return shift_service.report(db, shift) if shift else None


@router.post("/open", status_code=201)
def open_shift(data: Count, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    shift = CashShift(business_id=user.business_id, user_id=user.id, opening_cash=data.amount)
    db.add(shift)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "A register shift is already open.") from exc
    return shift_service.report(db, shift)


@router.post("/movement")
def movement(data: Movement, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    movement = shift_service.add_movement(db, user.business_id, user.id, data.amount, data.reason.strip(), data.type, "manual")
    return shift_service.report(db, db.get(CashShift, movement.shift_id))


@router.post("/close")
def close_shift(data: Count, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    shift = shift_service.active_shift(db, user.business_id, user.id, lock=True)
    if not shift:
        raise HTTPException(400, "There is no open register shift.")
    return shift_service.close(db, shift, data.amount)
