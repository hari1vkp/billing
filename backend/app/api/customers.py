from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.common import MessageResponse, Paginated
from app.schemas.customer import (
    CustomerCreate,
    CustomerDetail,
    CustomerLedger,
    CustomerOut,
    CustomerUpdate,
    InteractionCreate,
    InteractionOut,
)
from app.schemas.payment import CustomerPaymentCreate, PaymentOut
from app.services import customer_service, payment_service

router = APIRouter(prefix="/customers", tags=["Customers (CRM)"])


@router.get("", response_model=Paginated[CustomerOut])
def list_customers(
    query: str | None = None,
    has_due_balance: bool | None = Query(default=None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    items, total = customer_service.list_customers(
        db, user.business_id, query, (page - 1) * page_size, page_size, has_due_balance
    )
    return Paginated(
        items=items, total=total, page=page, page_size=page_size,
        pages=max(1, (total + page_size - 1) // page_size),
    )


@router.get("/{customer_id}", response_model=CustomerDetail)
def get_customer(
    customer_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return customer_service.get_customer_detail(db, user.business_id, customer_id)
    except customer_service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{customer_id}/ledger", response_model=CustomerLedger)
def get_customer_ledger(
    customer_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return customer_service.get_ledger(db, user.business_id, customer_id)
    except customer_service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post(
    "/{customer_id}/payments",
    response_model=list[PaymentOut],
    status_code=status.HTTP_201_CREATED,
)
def record_customer_payment(
    customer_id: str,
    data: CustomerPaymentCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Settle one invoice or allocate a collection FIFO across open invoices."""
    try:
        return payment_service.record_customer_payment(
            db, user.business_id, user.id, customer_id, data
        )
    except payment_service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (payment_service.PaymentError, payment_service.ValidationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("", response_model=CustomerOut, status_code=status.HTTP_201_CREATED)
def create_customer(
    data: CustomerCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if data.credit_limit is not None and user.role != "owner":
        raise HTTPException(status_code=403, detail="Only the owner can set customer credit limits")
    return customer_service.create_customer(db, user.business_id, data, user.id)


@router.patch("/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: str,
    data: CustomerUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if "credit_limit" in data.model_fields_set and user.role != "owner":
        raise HTTPException(status_code=403, detail="Only the owner can change customer credit limits")
    try:
        return customer_service.update_customer(db, user.business_id, customer_id, data, user.id)
    except customer_service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/{customer_id}", response_model=MessageResponse)
def delete_customer(
    customer_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        customer_service.delete_customer(db, user.business_id, customer_id, user.id)
    except customer_service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except customer_service.ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return MessageResponse(message="Customer deleted")


@router.post(
    "/{customer_id}/interactions",
    response_model=InteractionOut,
    status_code=status.HTTP_201_CREATED,
)
def add_interaction(
    customer_id: str,
    data: InteractionCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return customer_service.add_interaction(
            db, user.business_id, customer_id, user.id, data
        )
    except customer_service.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
