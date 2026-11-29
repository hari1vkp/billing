"""Cashier checkout endpoints — deliberately small and focused."""

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.business import Business
from app.models.user import User
from app.schemas.display import (
    DisplayPushRequest,
    DisplayPushResponse,
    DisplaySessionResponse,
)
from app.schemas.pos import (
    PosCheckoutRequest,
    PosCheckoutResponse,
    PosQRResponse,
    PosQuoteRequest,
)
from app.services import display_service, invoice_service, payment_service, pos_service, upi_service

router = APIRouter(prefix="/pos", tags=["POS Checkout"])


@router.get("/next-number")
def next_invoice_number(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return {"invoice_number": pos_service.preview_invoice_number(db, user.business_id)}


@router.post("/qr", response_model=PosQRResponse)
def checkout_qr(
    data: PosQuoteRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return pos_service.build_qr(db, user.business_id, data)
    except pos_service.ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except invoice_service.ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/quote")
def checkout_quote(
    data: PosQuoteRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Price the cart without requiring a UPI address or creating a sale."""
    try:
        return invoice_service.calculate_quote(
            db, user.business_id, data.items, data.discount_percent, data.pricing_mode,
        )
    except (invoice_service.ValidationError, invoice_service.NotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/checkout", response_model=PosCheckoutResponse)
def complete_checkout(
    data: PosCheckoutRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return pos_service.complete_checkout(db, user.business_id, user.id, data)
    except pos_service.ForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except (
        pos_service.ValidationError,
        invoice_service.ValidationError,
        invoice_service.NotFoundError,
        payment_service.PaymentError,
        payment_service.ValidationError,
    ) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------------------------------------------------------------------
# Customer-facing display
#
# The display is a public screen, so every payload is filtered through
# DisplayPushRequest/DisplayData (strict allow-list) and every code is bound
# to the authenticated tenant + cashier that created it.
# ---------------------------------------------------------------------------


@router.post(
    "/display/session",
    response_model=DisplaySessionResponse,
    response_model_exclude_none=True,
)
def create_display_session(
    terminal: str = Query(default="", max_length=64),
    origin: str | None = Query(default=None, max_length=256),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create or reuse the calling terminal's display room."""
    if origin:
        try:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or origin != f"{parsed.scheme}://{parsed.netloc}"
                or parsed.username is not None
            ):
                raise ValueError
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid display origin") from exc
    business = db.get(Business, user.business_id)
    session = display_service.display_hub.ensure_session(
        user.business_id,
        user.id,
        display_service.initial_data_for_business(business),
        terminal_id=terminal.strip(),
    )
    url = f"/customer-display?code={session.code}"
    return DisplaySessionResponse(
        display_code=session.code,
        url=url,
        connected_clients=display_service.display_hub.connected_clients(session.code),
        pairing_matrix=upi_service.generate_qr_matrix(origin + url) if origin else None,
    )


@router.get("/display/status", response_model=DisplayPushResponse)
def display_status(
    code: str,
    user: User = Depends(get_current_user),
):
    """How many display screens are currently attached to this cashier's room."""
    try:
        connected = display_service.display_hub.owned_clients(
            user.business_id, user.id, code
        )
    except display_service.DisplaySessionNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail="Display session not found or expired",
        ) from exc
    return DisplayPushResponse(connected_clients=connected)


@router.post("/display/push", response_model=DisplayPushResponse)
def push_display_state(
    data: DisplayPushRequest,
    user: User = Depends(get_current_user),
):
    """Relay the current checkout state to this cashier's display."""
    try:
        connected = display_service.display_hub.push(
            user.business_id,
            user.id,
            data.display_code,
            data.state,
            data.data.relay_data(),
        )
    except display_service.DisplaySessionNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail="Display session not found or expired",
        ) from exc
    return DisplayPushResponse(connected_clients=connected)
