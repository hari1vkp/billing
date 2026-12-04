import hashlib
import secrets
from datetime import datetime, timezone, timedelta
from sqlalchemy import select
from fastapi import HTTPException
from app.models.account_security import AccountSecurity
from app.models.user import User
from app.core import security
from app.services import auth_service, audit_service


def state(db, user_id, lock=False):
    query = select(AccountSecurity).where(AccountSecurity.user_id == user_id)
    return db.scalar(query.with_for_update() if lock else query)


def ensure(db, user_id):
    row = state(db, user_id, True)
    if not row:
        row = AccountSecurity(user_id=user_id, session_version=0, failed_attempts=0)
        db.add(row)
        db.flush()
    return row


def invalidate(db, user):
    row = ensure(db, user.id)
    row.session_version += 1
    auth_service.logout_all(db, user.id)


def generate(db, user, password):
    if not security.verify_password(password, user.hashed_password):
        raise HTTPException(403, "Current password is incorrect.")
    row = ensure(db, user.id)
    raw = secrets.token_hex(32).upper()
    row.recovery_hash = hashlib.sha256(raw.encode()).hexdigest()
    row.failed_attempts = 0
    row.locked_until = None
    audit_service.log_activity(
        db,
        user.business_id,
        user_id=user.id,
        action="auth.recovery_key_created",
        category="auth",
    )
    return "-".join(raw[i : i + 8] for i in range(0, len(raw), 8))


def recover(db, email, key, password):
    user = auth_service.get_user_by_email(db, email)
    row = state(db, user.id, True) if user else None
    now = datetime.now(timezone.utc)
    locked = (
        row.locked_until.replace(tzinfo=timezone.utc)
        if row and row.locked_until and row.locked_until.tzinfo is None
        else row.locked_until
        if row
        else None
    )
    if locked and locked > now:
        raise HTTPException(429, "Recovery is temporarily locked. Try again later.")
    raw = key.replace("-", "").replace(" ", "").strip().upper()
    valid = (
        user
        and user.is_active
        and user.role == "owner"
        and row
        and row.recovery_hash
        and secrets.compare_digest(
            row.recovery_hash, hashlib.sha256(raw.encode()).hexdigest()
        )
    )
    if not valid:
        if row:
            row.failed_attempts = (
                (row.failed_attempts + 1) if locked is None or locked > now else 1
            )
            if row.failed_attempts >= 10:
                row.locked_until = now + timedelta(hours=1)
            db.commit()  # Failed-attempt limits must survive the request error rollback.
        raise HTTPException(
            400, "Recovery details are invalid or this key has already been used."
        )
    user.hashed_password = security.hash_password(password)
    row.recovery_hash = None
    row.failed_attempts = 0
    row.locked_until = None
    invalidate(db, user)
    audit_service.log_activity(
        db,
        user.business_id,
        user_id=user.id,
        action="auth.offline_recovery",
        category="auth",
    )
