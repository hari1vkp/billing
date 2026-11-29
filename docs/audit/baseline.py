import json
import statistics
import tempfile
import time
from pathlib import Path
from decimal import Decimal

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
import app.models
from app.core.database import Base
from app.core.migration import run_migrations
from app.models.business import Business
from app.models.customer import Customer
from app.models.product import Product
from app.models.user import User
from app.schemas.invoice import InvoiceCreate, InvoiceItemCreate
from app.services import invoice_service, pdf_service, analytics_service

def measure(call, n):
    times = []
    result = None
    for _ in range(n):
        start = time.perf_counter()
        result = call()
        times.append((time.perf_counter() - start) * 1000)
    return {"samples": n, "median_ms": statistics.median(times), "max_ms": max(times)}, result

with tempfile.TemporaryDirectory(prefix="billflow-audit-") as directory:
    engine = create_engine("sqlite:///" + str(Path(directory) / "audit.sqlite3"))
    @event.listens_for(engine, "connect")
    def pragmas(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
    run_migrations(engine)
    run_migrations(engine)
    output = {"scope": "Synthetic file SQLite, foreign_keys=ON; service calls, not HTTP or desktop; default rollback journal; no production data", "tables": sorted(Base.metadata.tables)}
    with Session(engine) as db:
        business = Business(name="Audit", gst_registered=False)
        db.add(business)
        db.flush()
        customer = Customer(business_id=business.id, name="Audit Customer")
        product = Product(business_id=business.id, name="Audit Item", price=100, gst_rate=18, stock=10000)
        db.add_all([customer, product])
        db.commit()
        payload = InvoiceCreate(customer_id=customer.id, items=[InvoiceItemCreate(product_id=product.id, quantity=2)])
        def create():
            invoice = invoice_service.create_invoice(db, business.id, None, payload)
            db.commit()
            assert Decimal(str(invoice.total_amount)) == Decimal("200.00")
            return invoice
        output["create_commit_one_line_1000_records"], invoice = measure(create, 1000)
        output["pdf_one_line"], pdf = measure(lambda: pdf_service.generate_invoice_pdf(invoice, business, customer, []), 20)
        assert pdf.startswith(b"%PDF-")
        output["pdf_bytes"] = len(pdf)
        output["overview_1000_records"], _ = measure(lambda: analytics_service.build_overview(db, business.id), 20)
        output["list_20_of_1000"], rows = measure(lambda: invoice_service.list_invoices(db, business.id, skip=0, limit=20), 20)
        assert rows[1] == 1000
        try:
            invoice_service.list_invoices(db, business.id, skip=0, limit=20, query="Audit")
            output["sqlite_search"] = "passed"
        except Exception as exc:
            output["sqlite_search"] = str(exc).split("[SQL:")[0].strip()
            db.rollback()
    engine.dispose()
print(json.dumps(output, indent=2))
