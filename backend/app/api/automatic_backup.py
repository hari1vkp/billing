from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import require_owner
from app.services import backup_service

router = APIRouter(prefix="/desktop/automatic-backup", tags=["Local backups"])


class Policy(BaseModel):
    enabled: bool
    directory: str = Field(min_length=1, max_length=4000)
    interval_hours: int = Field(ge=1, le=168)
    retain: int = Field(ge=1, le=90)


@router.get("")
def read(actor=Depends(require_owner), db: Session = Depends(get_db)):
    return backup_service.policy(db, settings.DESKTOP_DATA_DIR)


@router.patch("")
def update(data: Policy, actor=Depends(require_owner), db: Session = Depends(get_db)):
    directory = Path(data.directory).expanduser()
    if not directory.is_absolute():
        raise HTTPException(422, "Enter a full local backup folder path.")
    state = backup_service.policy(db, settings.DESKTOP_DATA_DIR)
    state.update(data.model_dump())
    backup_service.save(db, state)
    db.commit()
    return state


@router.post("/run")
def run(request: Request, actor=Depends(require_owner), db: Session = Depends(get_db)):
    db.close()
    try:
        worker = request.app.state.backup_worker
        if not worker.run(force=True):
            raise HTTPException(409, "A backup is already running.")
    except RuntimeError as error:
        raise HTTPException(400, str(error)) from error
    with worker.sessions() as session:
        return backup_service.policy(session, settings.DESKTOP_DATA_DIR)
