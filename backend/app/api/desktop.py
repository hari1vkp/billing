"""Owner-only backup/restore of the authoritative desktop database."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import secrets
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from sqlalchemy.orm import Session
from sqlalchemy import text
from sqlalchemy.schema import CreateTable
from app.models.workspace_state import WorkspaceState
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.database import Base, engine, get_db
from app.core.deps import require_owner
from app.core.numeric import ExactNumeric
from app.models.user import User

router = APIRouter(prefix="/desktop", tags=["Desktop"])
APPLICATION_ID = 0x42464C57
SCHEMA_VERSION = 1
MAX_BACKUP_BYTES = 512 * 1024 * 1024


class Preferences(BaseModel):
    values: dict[str, str] = Field(max_length=500)


@router.post("/preferences")
def save_preferences(data: Preferences, user: User = Depends(require_owner), db: Session = Depends(get_db)):
    payload = json.dumps({k: v for k, v in data.values.items() if k not in {"bf_access_token", "bf_refresh_token"}})
    if len(payload.encode()) > 4 * 1024 * 1024:
        raise HTTPException(400, "Saved preferences exceed 4 MiB")
    db.execute(text("INSERT INTO desktop_preferences (id,payload) VALUES (1,:payload) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload"), {"payload": payload})
    return {"message": "Preferences saved"}


def validate_backup(path):
    with closing(sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)) as source:
        objects = source.execute("SELECT type, sql FROM sqlite_master WHERE type IN ('view','trigger','table')").fetchall()
        if any(kind != 'table' or 'CREATE VIRTUAL TABLE' in (sql or '').upper() for kind, sql in objects):
            raise ValueError("Backup contains unsupported database objects")
        if source.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise ValueError("This is not a BillFlow desktop backup")
        if source.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise ValueError("Backup version is not supported by this application")
        if source.execute("PRAGMA quick_check").fetchall() != [("ok",)] or source.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Backup integrity check failed")
        for table in Base.metadata.sorted_tables:
            columns = {row[1]: row[2] for row in source.execute(f'PRAGMA table_info("{table.name}")')}
            if table.name == "workspace_state" and not columns:
                continue  # Older backups gain the additive draft table during restore.
            if not set(table.columns.keys()) <= columns.keys():
                raise ValueError(f"Backup schema is incomplete: {table.name}")
            for column in table.columns:
                if isinstance(column.type, ExactNumeric):
                    invalid = source.execute(f'SELECT 1 FROM "{table.name}" WHERE "{column.name}" IS NOT NULL AND typeof("{column.name}") != \'integer\' LIMIT 1').fetchone()
                    if columns[column.name].upper() != 'BIGINT' or invalid:
                        raise ValueError(f"Backup financial storage is invalid: {table.name}.{column.name}")
        if not source.execute("SELECT 1 FROM users WHERE role='owner' AND is_active=1").fetchone():
            raise ValueError("Backup has no active owner account")
        if source.execute("SELECT 1 FROM sqlite_master WHERE name='workspace_state'").fetchone():
            from app.api.workspace import validate_value
            from app.services.workspace_service import KEYS
            for key, payload, revision in source.execute('SELECT key,payload,revision FROM workspace_state'):
                try:
                    if key not in KEYS or not isinstance(revision, int) or revision < 1:
                        raise ValueError('Invalid workspace revision/key')
                    validate_value(key, json.loads(payload))
                except (ValueError, TypeError, HTTPException) as exc:
                    raise ValueError('Backup contains invalid saved workspace data') from exc


@router.get("/backup")
def backup(user: User = Depends(require_owner), db: Session = Depends(get_db)):
    db.close()  # Release the auth transaction before acquiring the exclusive pool slot.
    handle, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(handle)
    try:
        with engine.connect() as conn, closing(sqlite3.connect(path)) as target:
            conn.connection.driver_connection.backup(target)
        return FileResponse(path, media_type="application/octet-stream", filename="billflow-backup.sqlite3", background=BackgroundTask(os.unlink, path))
    except Exception:
        os.unlink(path)
        raise


@router.post("/restore")
def restore(file: UploadFile, user: User = Depends(require_owner), db: Session = Depends(get_db)):
    db.close()
    handle, path = tempfile.mkstemp(suffix=".sqlite3")
    try:
        with os.fdopen(handle, "wb") as target:
            size = 0
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BACKUP_BYTES:
                    raise ValueError("Backup exceeds the 512 MiB restore limit")
                target.write(chunk)
        validate_backup(path)
        with closing(sqlite3.connect(path)) as source:
            has_preferences = source.execute("SELECT 1 FROM sqlite_master WHERE name='desktop_preferences'").fetchone()
            row = source.execute("SELECT payload FROM desktop_preferences WHERE id=1").fetchone() if has_preferences else None
            preferences = json.loads(row[0]) if row else {}
            if not isinstance(preferences, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in preferences.items()):
                raise ValueError("Invalid saved preferences")
        recovery_dir = Path(settings.DESKTOP_DATA_DIR) / "backups"
        recovery_dir.mkdir(exist_ok=True)
        recovery = recovery_dir / ("before-restore-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f") + ".sqlite3")
        # The sole pool slot quiesces all API transactions, including reads.
        with engine.connect() as conn:
            live = conn.connection.driver_connection
            with closing(sqlite3.connect(recovery)) as destination:
                live.backup(destination)
            try:
                with closing(sqlite3.connect(path)) as source:
                    source.backup(live)
                live.execute(str(CreateTable(WorkspaceState.__table__, if_not_exists=True).compile(dialect=engine.dialect)))
                live.execute("CREATE TABLE IF NOT EXISTS desktop_preferences (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
                live.execute("DELETE FROM refresh_tokens")
                key = secrets.token_urlsafe(64)
                key_path = Path(settings.DESKTOP_DATA_DIR) / 'secret.key'
                staged_key = key_path.with_suffix('.tmp')
                with open(staged_key, 'w', opener=lambda p, flags: os.open(p, flags, 0o600)) as target:
                    target.write(key)
                    target.flush()
                    os.fsync(target.fileno())
                os.replace(staged_key, key_path)
                settings.SECRET_KEY = key
                live.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                with closing(sqlite3.connect(recovery)) as source:
                    source.backup(live)
                raise
        return {"message": "Backup restored. Sign in with the restored owner's credentials.", "recovery_backup": str(recovery), "preferences": preferences}
    except (ValueError, sqlite3.Error) as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        os.unlink(path)
        file.file.close()
