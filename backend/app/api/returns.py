from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.deps import require_owner
from app.models.user import User
from app.models.credit_note import CreditNote
from app.schemas.returns import ReturnCreate, SettleCredit
from app.services import return_service, invoice_service, payment_service

router = APIRouter(tags=["Returns and credit notes"])


@router.get("/invoices/{invoice_id}/credit-notes")
def list_notes(
    invoice_id: str, actor: User = Depends(require_owner), db: Session = Depends(get_db)
):
    return_service.invoice(db, actor, invoice_id)
    return [
        return_service.describe(db, x)
        for x in db.scalars(
            select(CreditNote)
            .where(
                CreditNote.business_id == actor.business_id,
                CreditNote.invoice_id == invoice_id,
            )
            .order_by(CreditNote.created_at)
        )
    ]


@router.post("/invoices/{invoice_id}/returns")
def create_return(
    invoice_id: str,
    data: ReturnCreate,
    actor: User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    result = return_service.create(db, actor, invoice_id, data)
    db.commit()
    return result


@router.post("/credit-notes/{note_id}/settle")
def settle(
    note_id: str,
    data: SettleCredit,
    actor: User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    try:
        result = return_service.settle(db, actor, note_id, data)
        db.commit()
        return result
    except (
        invoice_service.ValidationError,
        invoice_service.NotFoundError,
        payment_service.PaymentError,
        payment_service.ValidationError,
    ) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/credit-notes/{note_id}/pdf")
def pdf(
    note_id: str, actor: User = Depends(require_owner), db: Session = Depends(get_db)
):
    from app.services.credit_note_pdf import generate

    note = db.scalar(
        select(CreditNote).where(
            CreditNote.id == note_id, CreditNote.business_id == actor.business_id
        )
    )
    if not note:
        raise HTTPException(404, "Credit note not found.")
    return Response(
        generate(db, note),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{note.number}.pdf"'},
    )
