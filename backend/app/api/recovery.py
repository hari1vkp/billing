from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import require_owner
from app.core.security import hash_password
from app.models.user import User
from app.services import account_security, audit_service

router = APIRouter(prefix="/auth", tags=["Account recovery"])


class Generate(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)


class Password(BaseModel):
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def password_bytes(cls, value):
        if len(value.encode()) > 72:
            raise ValueError("Password must be at most 72 UTF-8 bytes.")
        return value


class Recovery(Password):
    email: EmailStr
    recovery_key: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=72)


class StaffReset(Password):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=72)


@router.get("/recovery-key")
def status(actor=Depends(require_owner), db: Session = Depends(get_db)):
    row = account_security.state(db, actor.id)
    return {
        "configured": bool(row and row.recovery_hash),
        "desktop": settings.DESKTOP_MODE,
    }


@router.post("/recovery-key")
def generate(
    data: Generate, actor=Depends(require_owner), db: Session = Depends(get_db)
):
    if not settings.DESKTOP_MODE:
        raise HTTPException(
            404, "Offline recovery is available in the desktop application."
        )
    key = account_security.generate(db, actor, data.current_password)
    db.commit()
    return {"recovery_key": key}


@router.post("/recover-offline")
def recover(data: Recovery, db: Session = Depends(get_db)):
    if not settings.DESKTOP_MODE:
        raise HTTPException(
            404, "Offline recovery is available in the desktop application."
        )
    account_security.recover(db, str(data.email), data.recovery_key, data.new_password)
    db.commit()
    return {
        "message": "Password reset. Sign in with the new password, then generate a new recovery key in Settings."
    }


@router.post("/staff/{staff_id}/reset-password")
def staff_reset(
    staff_id: str,
    data: StaffReset,
    actor=Depends(require_owner),
    db: Session = Depends(get_db),
):
    from app.core.security import verify_password

    if not verify_password(data.current_password, actor.hashed_password):
        raise HTTPException(403, "Current owner password is incorrect.")
    person = db.scalar(
        select(User)
        .where(
            User.id == staff_id,
            User.business_id == actor.business_id,
            User.role == "staff",
        )
        .with_for_update()
    )
    if not person:
        raise HTTPException(404, "Staff member not found.")
    person.hashed_password = hash_password(data.new_password)
    account_security.invalidate(db, person)
    audit_service.log_activity(
        db,
        actor.business_id,
        user_id=actor.id,
        action="staff.password_reset",
        category="auth",
        entity_type="user",
        entity_id=person.id,
    )
    db.commit()
    return {"message": "Staff password reset; previous sessions have been revoked."}
