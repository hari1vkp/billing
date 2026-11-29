from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_owner
from app.core.pay_period import local_today, period_label, period_start, utc_start
from app.models.staff_payout import StaffPayout
from app.models.user import User
from app.services import analytics_service, audit_service, shift_service

router = APIRouter(tags=["Staff expenses"])
Cycle = Literal["daily", "weekly", "monthly"]
PayoutCycle = Literal["daily", "weekly", "monthly", "one_time"]
Category = Literal["salary", "advance", "allowance", "bonus", "reimbursement"]


class Compensation(BaseModel):
    salary_cycle: Cycle | None
    salary_amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    salary_active: bool | None = None


class Payout(BaseModel):
    staff_user_id: str
    category: Category
    pay_cycle: PayoutCycle
    period_label: str = Field(default="", max_length=120)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    payment_method: Literal["cash_drawer", "upi", "bank_transfer"]
    notes: str | None = Field(default=None, max_length=1000)


def staff_member(db: Session, actor: User, staff_id: str, *, lock: bool = False) -> User:
    query = select(User).where(User.id == staff_id, User.business_id == actor.business_id, User.role == "staff")
    person = db.scalar(query.with_for_update() if lock else query)
    if not person:
        raise HTTPException(404, "Staff member not found.")
    return person


def staff_data(person: User) -> dict:
    return {
        "id": person.id, "full_name": person.full_name, "salary_cycle": person.salary_cycle,
        "salary_amount": person.salary_amount, "salary_active": person.salary_active,
    }


@router.patch("/staff/{user_id}/compensation")
def update_compensation(user_id: str, data: Compensation, actor: User = Depends(require_owner),
                        db: Session = Depends(get_db)):
    person = staff_member(db, actor, user_id, lock=True)
    if data.salary_cycle and not data.salary_amount:
        raise HTTPException(400, "Enter a positive rate for the selected pay cycle.")
    person.salary_cycle = data.salary_cycle
    person.salary_amount = data.salary_amount if data.salary_cycle else None
    if data.salary_active is not None:
        person.salary_active = data.salary_active
    db.flush()
    audit_service.log_activity(db, actor.business_id, user_id=actor.id, action="staff.compensation",
                               category="staff", entity_type="user", entity_id=person.id, reference=person.full_name)
    return staff_data(person)


@router.get("/staff-expenses/roster")
def roster(actor: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if actor.role != "owner" and not shift_service.active_shift(db, actor.business_id, actor.id):
        raise HTTPException(400, "Open a register shift to log a staff expense.")
    people = db.scalars(select(User).where(
        User.business_id == actor.business_id, User.role == "staff", User.is_active.is_(True),
    ).order_by(User.full_name)).all()
    return {"items": [staff_data(person) for person in people]}


def payout_data(payout: StaffPayout, staff_name: str) -> dict:
    return {**{key: getattr(payout, key) for key in (
        "id", "business_id", "staff_user_id", "category", "pay_cycle", "period_label", "amount",
        "payment_method", "shift_id", "cash_movement_id", "notes", "paid_at", "recorded_by_user_id",
    )}, "staff_name": staff_name}


@router.post("/staff-expenses", status_code=201)
def create_expense(data: Payout, actor: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if actor.role != "owner" and data.payment_method != "cash_drawer":
        raise HTTPException(403, "Only owners can record payouts outside the register.")
    person = staff_member(db, actor, data.staff_user_id)
    if not person.is_active:
        raise HTTPException(400, "Choose an active staff member.")
    today = local_today()
    start = period_start(data.pay_cycle, today) if data.pay_cycle != "one_time" else None
    label = data.period_label.strip() or period_label(data.pay_cycle, today)
    movement = None
    if data.payment_method == "cash_drawer":
        title = data.category.replace("_", " ").title()
        reason = f"{title} — {person.full_name} ({label})"
        movement = shift_service.staff_cash_out(db, actor.business_id, actor.id, data.amount, reason)
    payout = StaffPayout(
        **data.model_dump(exclude={"period_label"}), period_label=label, period_start=start,
        business_id=actor.business_id, paid_at=datetime.now(timezone.utc),
        shift_id=movement.shift_id if movement else None, cash_movement_id=movement.id if movement else None,
        recorded_by_user_id=actor.id,
    )
    db.add(payout)
    db.flush()
    audit_service.log_activity(db, actor.business_id, user_id=actor.id, action="staff.payout",
                               category="staff", entity_type="staff_payout", entity_id=payout.id,
                               reference=person.full_name, details={"amount": float(payout.amount), "method": payout.payment_method})
    return payout_data(payout, person.full_name)


@router.get("/staff-expenses")
def list_expenses(
    staff_user_id: str | None = None, pay_cycle: PayoutCycle | None = None,
    category: Category | None = None, from_date: date | None = None, to_date: date | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
    actor: User = Depends(require_owner), db: Session = Depends(get_db),
):
    if from_date and to_date and from_date > to_date:
        raise HTTPException(400, "Start date must be on or before end date.")
    query = select(StaffPayout, User.full_name).join(User, StaffPayout.staff_user_id == User.id).where(
        StaffPayout.business_id == actor.business_id,
    )
    for value, column in ((staff_user_id, StaffPayout.staff_user_id), (pay_cycle, StaffPayout.pay_cycle),
                          (category, StaffPayout.category)):
        if value:
            query = query.where(column == value)
    if from_date:
        query = query.where(StaffPayout.paid_at >= utc_start(from_date))
    if to_date:
        query = query.where(StaffPayout.paid_at < utc_start(to_date + timedelta(days=1)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    filtered = query.subquery()
    grouped = db.execute(select(filtered.c.category, filtered.c.payment_method, func.sum(filtered.c.amount))
                         .group_by(filtered.c.category, filtered.c.payment_method)).all()
    cash = sum(amount for _, method, amount in grouped if method == "cash_drawer")
    digital = sum(amount for _, method, amount in grouped if method != "cash_drawer")
    advances = sum(amount for kind, _, amount in grouped if kind == "advance")
    month = analytics_service.staff_expense_totals(db, actor.business_id, "month")
    rows = db.execute(query.order_by(StaffPayout.paid_at.desc(), StaffPayout.id.desc())
                      .offset((page - 1) * page_size).limit(page_size))
    return {"items": [payout_data(payout, name) for payout, name in rows], "total": total, "summary": {
        "total_paid_this_month": month["total_paid"], "cash_paid": cash,
        "upi_bank_paid": digital, "advances_given": advances or 0,
    }}


@router.get("/staff-expenses/due")
def expenses_due(actor: User = Depends(require_owner), db: Session = Depends(get_db)):
    today = local_today()
    people = db.scalars(select(User).where(
        User.business_id == actor.business_id, User.role == "staff", User.is_active.is_(True),
        User.salary_active.is_(True), User.salary_amount > 0, User.salary_cycle.is_not(None),
    ).order_by(User.full_name)).all()
    starts = {cycle: period_start(cycle, today) for cycle in ("daily", "weekly", "monthly")}
    paid = {(user_id, cycle, start): total for user_id, cycle, start, total in db.execute(
        select(StaffPayout.staff_user_id, StaffPayout.pay_cycle, StaffPayout.period_start, func.sum(StaffPayout.amount))
        .where(StaffPayout.business_id == actor.business_id, StaffPayout.category == "salary",
               StaffPayout.period_start.in_(set(starts.values())))
        .group_by(StaffPayout.staff_user_id, StaffPayout.pay_cycle, StaffPayout.period_start)
    )}
    items = []
    for person in people:
        cycle = person.salary_cycle
        amount = person.salary_amount - paid.get((person.id, cycle, starts[cycle]), 0)
        if amount > 0:
            items.append({**staff_data(person), "amount_due": amount, "period_label": period_label(cycle, today)})
    return {"items": items}
