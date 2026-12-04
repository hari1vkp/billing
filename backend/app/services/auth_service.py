"""Authentication and session/token management."""

from datetime import datetime, timezone
from secrets import token_urlsafe
from typing import Optional

import httpx
import jwt
from pydantic import TypeAdapter, EmailStr, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.models.business import Business
from app.models.user import GoogleIdentity, RefreshToken, User
from app.schemas.auth import GoogleSignInRequest, GoogleTokenResponse, RegisterRequest, TokenResponse
from app.services import audit_service


class AuthError(Exception):
    pass


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.execute(select(User).where(User.email == email.strip().lower())).scalar_one_or_none()


def authenticate(db: Session, email: str, password: str) -> User | None:
    user = get_user_by_email(db, email)
    if not user or not user.is_active:
        return None
    if not security.verify_password(password, user.hashed_password):
        return None
    if user.hashed_password.startswith("pbkdf2$") and len(password.encode("utf-8")) <= 72:
        user.hashed_password = security.hash_password(password)
    return user


def _issue_tokens(
    db: Session,
    user: User,
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> TokenResponse:
    from app.services.account_security import state
    account_state=state(db,user.id)
    access = security.create_access_token(
        user.id, extra_claims={"bid": user.business_id, "role": user.role, "sv": account_state.session_version if account_state else 0}
    )
    refresh_raw, expires_at = security.create_refresh_token(user.id)
    token_hash = security.hash_token(refresh_raw)
    rt = RefreshToken(
        user_id=user.id,
        token_hash=token_hash,
        expires_at=expires_at,
        user_agent=user_agent,
        ip_address=ip_address,
    )
    db.add(rt)
    user.last_login_at = datetime.now(timezone.utc)
    db.flush()
    return TokenResponse(
        access_token=access,
        refresh_token=refresh_raw,
        access_token_expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user={
            "id": user.id,
            "business_id": user.business_id,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role,
            "business_name": db.get(Business, user.business_id).name,
        },
    )


def login(
    db: Session,
    email: str,
    password: str,
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> TokenResponse:
    user = authenticate(db, email, password)
    if not user:
        raise AuthError("Invalid email or password")
    tokens = _issue_tokens(db, user, user_agent, ip_address)
    audit_service.log_activity(
        db,
        user.business_id,
        user_id=user.id,
        action="auth.login",
        category="auth",
        reference=user.email,
        entity_type="user",
        entity_id=user.id,
        details={"role": user.role},
    )
    return tokens


def register(db: Session, data: RegisterRequest) -> TokenResponse:
    if get_user_by_email(db, data.email):
        raise AuthError("An account with this email already exists")

    business = Business(
        name=data.business_name.strip(),
        legal_name=data.business_name.strip(),
        email=data.email,
        phone=data.phone,
        gstin=data.gstin,
        gst_registered=bool(data.gstin),
        gst_type="regular" if data.gstin else None,
        upi_id=data.upi_id,
        upi_name=data.business_name.strip() if data.upi_id else None,
    )
    db.add(business)
    db.flush()

    owner = User(
        business_id=business.id,
        full_name=data.owner_name.strip(),
        email=data.email,
        phone=data.phone,
        hashed_password=security.hash_password(data.password),
        role="owner",
    )
    db.add(owner)
    db.flush()
    return _issue_tokens(db, owner)


def _google_profile(code: str, origin: str) -> tuple[str, str]:
    # The one-time code is bound to our client and the browser's authorized origin.
    try:
        with httpx.Client(timeout=8) as client:
            token = client.post("https://oauth2.googleapis.com/token", data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": origin,
                "grant_type": "authorization_code",
            })
            token.raise_for_status()
            profile = client.get("https://openidconnect.googleapis.com/v1/userinfo", headers={
                "Authorization": f"Bearer {token.json()['access_token']}",
            })
            profile.raise_for_status()
            claims = profile.json()
        subject = claims["sub"]
        if not isinstance(subject, str) or not 0 < len(subject) <= 255 or claims.get("email_verified") is not True:
            raise ValueError("Invalid Google profile")
        email = TypeAdapter(EmailStr).validate_python(claims["email"]).lower()
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise AuthError("Google could not verify this account. Try signing in again.") from exc
    return subject, email


def sign_in_with_google(db: Session, data: GoogleSignInRequest, origin: str) -> GoogleTokenResponse:
    subject, email = _google_profile(data.code, origin)
    identity = db.scalar(select(GoogleIdentity).where(GoogleIdentity.subject == subject))
    if identity:
        user = db.get(User, identity.user_id)
        if not user or not user.is_active:
            raise AuthError("This account is inactive")
        return GoogleTokenResponse(**_issue_tokens(db, user).model_dump())

    registration = data.registration
    if not registration or not registration.terms_accepted:
        raise AuthError("Create an account and accept the Terms and Privacy Notice first.")
    # An email match never links Google to an existing password account.
    try:
        session = register(db, RegisterRequest(
            business_name=registration.business_name,
            owner_name=registration.owner_name,
            email=email,
            password=token_urlsafe(32),
        ))
        db.add(GoogleIdentity(subject=subject, user_id=session.user.id))
        db.flush()
    except IntegrityError as exc:
        raise AuthError("An account already exists. Try signing in again.") from exc
    except ValidationError as exc:
        raise AuthError("Google returned an email that BillFlow cannot use.") from exc
    return GoogleTokenResponse(**session.model_dump(), new_account=True)


def refresh(
    db: Session,
    raw_token: str,
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> TokenResponse:
    try:
        payload = security.decode_token(raw_token, expected_type="refresh")
    except jwt.PyJWTError:
        raise AuthError("Invalid or expired refresh token")

    token_hash = security.hash_token(raw_token)
    record = db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    ).scalar_one_or_none()

    if record is None:
        raise AuthError("Refresh token is not recognised")
    if record.revoked:
        # Reuse detection: a revoked token being replayed means it may have been
        # stolen. Revoke every session for that user.
        for t in db.execute(
            select(RefreshToken).where(RefreshToken.user_id == record.user_id)
        ).scalars().all():
            t.revoked = True
        db.flush()
        raise AuthError("Refresh token reuse detected; all sessions revoked")
    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        raise AuthError("Refresh token has expired")

    user = db.get(User, payload["sub"])
    if not user or not user.is_active:
        raise AuthError("User not found or inactive")

    # Rotate: invalidate the presented token, then issue a fresh pair.
    new_tokens = _issue_tokens(db, user, user_agent, ip_address)
    new_hash = security.hash_token(new_tokens.refresh_token)
    record.revoked = True
    record.replaced_by = new_hash
    db.flush()
    return new_tokens


def logout(db: Session, raw_token: str) -> None:
    token_hash = security.hash_token(raw_token)
    record = db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    ).scalar_one_or_none()
    if record:
        record.revoked = True
        db.flush()


def logout_all(db: Session, user_id: str) -> None:
    for record in db.execute(
        select(RefreshToken).where(RefreshToken.user_id == user_id)
    ).scalars().all():
        record.revoked = True
    db.flush()


def change_password(db: Session, user: User, current: str, new: str) -> None:
    if not security.verify_password(current, user.hashed_password):
        raise AuthError("Current password is incorrect")
    user.hashed_password = security.hash_password(new)
    db.flush()
    from app.services.account_security import invalidate
    invalidate(db,user)
