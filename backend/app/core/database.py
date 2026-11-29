from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings

def create_app_engine(url: str):
    sqlite = url.startswith("sqlite:")
    db_engine = create_engine(
        url, pool_pre_ping=True, pool_size=1 if sqlite else 10,
        max_overflow=0 if sqlite else 20,
        **({"connect_args": {"check_same_thread": False, "timeout": 15}} if sqlite else {}),
    )
    if sqlite:
        @event.listens_for(db_engine, "connect")
        def configure(connection, _):
            connection.isolation_level = None
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=FULL")
            connection.execute("PRAGMA busy_timeout=15000")
            # concat() is absent in SQLite versions before 3.44.
            connection.create_function("concat", -1, lambda *args: "".join(str(a) for a in args if a is not None))

        @event.listens_for(db_engine, "begin")
        def begin(connection):
            # Serialize before reading sequence/payment/stock state, not after it.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
    return db_engine


engine = create_app_engine(settings.DATABASE_URL)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def get_db() -> Generator[Session, None, None]:
    """One DB session per request; commit on success, roll back on error."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
