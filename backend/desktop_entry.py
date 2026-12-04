"""Private desktop sidecar. No hosted settings, database server or demo seed."""
from contextlib import closing
import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import sys
import threading
import time

APPLICATION_ID = 0x42464C57
SCHEMA_VERSION = 2


def prepare(data_dir):
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        data_dir.chmod(0o700)
    lock = (data_dir / "desktop.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            lock.write(b"0")
            lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise RuntimeError("BillFlow is already running for this data directory") from None
    key_path = data_dir / "secret.key"
    if not key_path.exists():
        with open(key_path, "x", opener=lambda p, flags: os.open(p, flags, 0o600)) as key:
            key.write(secrets.token_urlsafe(64))
            key.flush()
            os.fsync(key.fileno())
    db_path = data_dir / "desktop.sqlite3"
    if db_path.exists():
        with closing(sqlite3.connect(db_path)) as db:
            tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if tables and db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
                raise RuntimeError("Unrecognized database; existing files were preserved. Import a verified BillFlow backup instead.")
            if db.execute("PRAGMA user_version").fetchone()[0] > SCHEMA_VERSION:
                raise RuntimeError("This database requires a newer BillFlow version")
        if os.name != "nt":
            db_path.chmod(0o600)
    os.environ.update(
        DESKTOP_MODE="true", DESKTOP_DATA_DIR=str(data_dir),
        DATABASE_URL="sqlite:///" + db_path.as_posix(),
        SECRET_KEY=key_path.read_text(), DESKTOP_TOKEN=secrets.token_urlsafe(32),
        PAYMENT_WEBHOOK_SECRET=secrets.token_urlsafe(32), DEBUG="false",
        GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET="",
    )
    return lock, db_path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    args = parser.parse_args()
    data_dir = args.data_dir.resolve()
    lock, db_path = prepare(data_dir)
    os.chdir(data_dir)  # Never read a working-tree .env on installed launches.
    if getattr(sys, 'frozen', False):
        resources = Path(sys._MEIPASS)
        os.environ['PATH'] = str(resources / 'ocr') + os.pathsep + os.environ.get('PATH', '')
        os.environ['TESSDATA_PREFIX'] = str(resources / 'tessdata')
    import uvicorn
    from app.main import app
    from app.core.database import engine
    from app.core.migration import run_migrations

    legacy = data_dir / 'billflow.sqlite3'
    if not db_path.exists() and legacy.exists():
        from app.services.legacy_import import convert_legacy
        convert_legacy(legacy, db_path)
    if not db_path.exists():
        # Mark our empty format before DDL so interrupted first setup can resume.
        with closing(sqlite3.connect(db_path)) as fresh:
            fresh.execute(f"PRAGMA application_id={APPLICATION_ID}")
    run_migrations(engine)
    if os.name != 'nt':
        db_path.chmod(0o600)
    with engine.begin() as connection:
        connection.exec_driver_sql(f"PRAGMA application_id={APPLICATION_ID}")
        connection.exec_driver_sql(f"PRAGMA user_version={SCHEMA_VERSION}")
        connection.exec_driver_sql("CREATE TABLE IF NOT EXISTS desktop_preferences (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, loop="asyncio", http="h11", log_level="warning", access_log=False, lifespan="on"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
    thread.start()
    deadline = time.monotonic() + 45
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            server.should_exit = True
            raise RuntimeError("Local API failed to become ready")
        time.sleep(0.02)
    print(json.dumps({"url": f"http://127.0.0.1:{sock.getsockname()[1]}/api/v1", "token": os.environ["DESKTOP_TOKEN"]}), flush=True)
    try:
        # Parent owns this pipe. EOF also handles an unexpected native-parent exit.
        sys.stdin.buffer.read()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        engine.dispose()
        sock.close()
        lock.close()


if __name__ == "__main__":
    main()
