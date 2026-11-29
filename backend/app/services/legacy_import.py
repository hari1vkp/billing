"""One-time copy of the native prototype store; never rewrite source/history."""
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal
import json
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile

from sqlalchemy import Boolean, Date, DateTime, JSON, select

from app.core.database import Base, create_app_engine
from app.core.numeric import ExactNumeric
import app.models  # register the complete target schema


def convert_legacy(source_path: Path, destination: Path):
    if destination.exists():
        raise ValueError("Migration destination already exists")
    descriptor, temporary = tempfile.mkstemp(prefix="migration-", suffix=".sqlite3", dir=destination.parent)
    os.close(descriptor)
    target = create_app_engine("sqlite:///" + Path(temporary).as_posix())
    counts = {}
    try:
        with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
            source.row_factory = sqlite3.Row
            source.execute("BEGIN")
            if source.execute("PRAGMA application_id").fetchone()[0] != 0:
                raise ValueError("Expected the older native database format")
            tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            required = {"businesses", "users", "customers", "products", "invoices", "invoice_items", "payments"}
            if not required <= tables or tables - set(Base.metadata.tables):
                raise ValueError("Unsupported older database schema; original records were preserved")
            if source.execute("PRAGMA quick_check").fetchone()[0] != "ok" or source.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Older database failed integrity checks")
            Base.metadata.create_all(target)
            with target.begin() as connection:
                businesses = {row["id"]: dict(row) for row in source.execute("SELECT * FROM businesses")}
                payments = [dict(row) for row in source.execute("SELECT * FROM payments")]
                stock_adjusted = {row["invoice_id"] for row in payments if row.get("stock_adjusted")}
                for table in Base.metadata.sorted_tables:
                    if table.name not in tables:
                        continue
                    originals = [dict(row) for row in source.execute(f'SELECT * FROM "{table.name}"')]
                    for original in originals:
                        row = {key: value for key, value in original.items() if key in table.c}
                        if table.name == "businesses":
                            row["gst_registered"] = bool(row.get("gstin"))
                            row["gst_type"] = "regular" if row["gst_registered"] else None
                        if table.name == "invoices":
                            row["public_token"] = secrets.token_urlsafe(24)
                            row["payment_status"] = "paid" if Decimal(str(row["balance_amount"])) <= 0 else "partial" if Decimal(str(row["paid_amount"])) > 0 else "unpaid"
                            row["stock_adjusted"] = row["id"] in stock_adjusted or row["status"] == "paid"
                            row["gst_registered"] = bool(row["tax_amount"])
                            row["gst_type"] = "regular" if row["gst_registered"] else None
                            row["supplier_gstin"] = businesses[row["business_id"]].get("gstin") or None
                        if table.name == "users" and not str(row["hashed_password"]).startswith(("pbkdf2$", "$2")):
                            raise ValueError("Unsupported password format; original accounts were preserved")
                        for column in table.columns:
                            value = row.get(column.name)
                            if value is None:
                                continue
                            if isinstance(column.type, DateTime):
                                row[column.name] = datetime.fromisoformat(value)
                            elif isinstance(column.type, Date):
                                row[column.name] = date.fromisoformat(value)
                            elif isinstance(column.type, Boolean):
                                row[column.name] = bool(value)
                            elif isinstance(column.type, JSON) and isinstance(value, str):
                                try:
                                    row[column.name] = json.loads(value)
                                except ValueError:
                                    row[column.name] = {"legacy_text": value}
                        connection.execute(table.insert().values(**row))
                    copied = connection.execute(select(table)).mappings().all()
                    if len(copied) != len(originals):
                        raise ValueError(f"Migration count mismatch: {table.name}")
                    by_id = {row["id"]: row for row in copied}
                    for old in originals:
                        for column in table.columns:
                            if isinstance(column.type, ExactNumeric) and old.get(column.name) is not None:
                                expected = Decimal(str(old[column.name]))
                                if expected != Decimal(str(by_id[old["id"]][column.name])):
                                    raise ValueError(f"Migration would round a historical value: {table.name}.{column.name}")
                    counts[table.name] = len(copied)
                connection.exec_driver_sql("PRAGMA application_id=1111903319")
                connection.exec_driver_sql("PRAGMA user_version=1")
                connection.exec_driver_sql("CREATE TABLE desktop_preferences (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
        target.dispose()
        from app.api.desktop import validate_backup
        validate_backup(temporary)
        # Publish only a fully reconciled copy; the original path is untouched.
        os.link(temporary, destination)
        return counts
    finally:
        target.dispose()
        for suffix in ("", "-wal", "-shm"):
            Path(temporary + suffix).unlink(missing_ok=True)
