"""Periodic local SQLite snapshots; no scheduler dependency or required network."""

import json
import os
import re
import sqlite3
import tempfile
import threading
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path
from app.models.desktop_settings import DesktopSettings

POLICY = "automatic-backup"
PATTERN = re.compile(r"^billflow-auto-\d{8}T\d{12}Z\.sqlite3$")


def defaults(data_dir):
    return {
        "enabled": True,
        "directory": str(Path(data_dir) / "automatic-backups"),
        "interval_hours": 24,
        "retain": 7,
        "last_success": None,
        "last_attempt": None,
        "last_file": None,
        "last_error": None,
    }


def policy(db, data_dir):
    row = db.get(DesktopSettings, POLICY)
    return {**defaults(data_dir), **(json.loads(row.payload) if row else {})}


def save(db, data):
    row = db.get(DesktopSettings, POLICY)
    if not row:
        row = DesktopSettings(id=POLICY)
        db.add(row)
    row.payload = json.dumps(data)
    db.flush()


def snapshot(engine, directory, retain):
    directory = Path(directory).expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    final = directory / f"billflow-auto-{stamp}.sqlite3"
    fd, staged = tempfile.mkstemp(prefix=".billflow-", suffix=".partial", dir=directory)
    os.close(fd)
    try:
        database = engine.url.database
        if not database or database == ":memory:":
            raise RuntimeError(
                "Automatic backups require a file-backed SQLite database."
            )
        # A separate reader leaves the application's single API pool slot free.
        source_uri = Path(database).resolve().as_uri() + "?mode=ro"
        with (
            closing(sqlite3.connect(source_uri, uri=True, timeout=15)) as source,
            closing(sqlite3.connect(staged)) as target,
        ):
            source.backup(target, pages=256, sleep=0.05)
            if (
                target.execute("PRAGMA quick_check").fetchall() != [("ok",)]
                or target.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise RuntimeError("Backup verification failed.")
        with open(staged, "rb") as handle:
            os.fsync(handle.fileno())
        os.replace(staged, final)
        if os.name != "nt":
            descriptor = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        backups = sorted(
            (
                x
                for x in directory.iterdir()
                if x.is_file() and not x.is_symlink() and PATTERN.fullmatch(x.name)
            ),
            key=lambda x: x.name,
            reverse=True,
        )
        for expired in backups[retain:]:
            expired.unlink()
        return str(final)
    finally:
        if os.path.exists(staged):
            os.unlink(staged)


class BackupWorker:
    def __init__(self, engine, session_factory, data_dir):
        self.engine = engine
        self.sessions = session_factory
        self.data_dir = data_dir
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.thread = threading.Thread(
            target=self.loop, name="billflow-local-backup", daemon=True
        )

    def run(self, force=False):
        if not self.lock.acquire(blocking=False):
            return False
        try:
            with self.sessions() as db:
                config = policy(db, self.data_dir)
                from sqlalchemy import select
                from app.models.user import User

                if not db.scalar(
                    select(User.id)
                    .where(User.role == "owner", User.is_active.is_(True))
                    .limit(1)
                ):
                    return False
            attempted = (
                datetime.fromisoformat(config["last_attempt"])
                if config.get("last_attempt")
                else None
            )
            if (
                not force
                and config.get("last_error")
                and attempted
                and datetime.now(timezone.utc) - attempted < timedelta(minutes=15)
            ):
                return False
            last = (
                datetime.fromisoformat(config["last_success"])
                if config["last_success"]
                else None
            )
            if not force and (
                not config["enabled"]
                or last
                and datetime.now(timezone.utc) - last
                < timedelta(hours=config["interval_hours"])
            ):
                return False
            try:
                filename = snapshot(self.engine, config["directory"], config["retain"])
                result = {
                    "last_success": datetime.now(timezone.utc).isoformat(),
                    "last_file": filename,
                    "last_error": None,
                }
            except Exception as error:
                result = {"last_error": str(error)}
            result["last_attempt"] = datetime.now(timezone.utc).isoformat()
            with self.sessions() as db:
                current = policy(db, self.data_dir)
                current.update(result)
                save(db, current)
                db.commit()
            if result.get("last_error"):
                raise RuntimeError(result["last_error"])
            return True
        finally:
            self.lock.release()

    def loop(self):
        while not self.stop_event.is_set():
            try:
                self.run()
            except Exception:
                import logging

                logging.getLogger(__name__).warning(
                    "Automatic backup failed; see Local backups status."
                )
            self.stop_event.wait(60)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=15)
