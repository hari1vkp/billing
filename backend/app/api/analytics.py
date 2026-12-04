import csv
import io
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_owner
from app.models.user import User
from app.schemas.analytics import AnalyticsResponse, OverviewMetrics
from app.services import analytics_service

router = APIRouter(prefix="/analytics", tags=["Business Analytics"])


@router.get("", response_model=AnalyticsResponse)
def analytics(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    return analytics_service.build_analytics(db, user.business_id, from_date, to_date)


@router.get("/dashboard", response_model=AnalyticsResponse)
def dashboard(user: User = Depends(require_owner), db: Session = Depends(get_db)):
    return analytics_service.build_analytics(db, user.business_id)


@router.get("/overview", response_model=OverviewMetrics)
def overview(user: User = Depends(require_owner), db: Session = Depends(get_db)):
    return analytics_service.build_overview(db, user.business_id)


@router.get("/reports/sales.csv")
def sales_report(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    rows = analytics_service.sales_csv_rows(db, user.business_id, from_date, to_date)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Invoice / credit note", "Issue Date", "Customer", "Status", "Subtotal",
            "Discount", "Tax", "Document total", "Current net paid", "Current balance", "Credit issued", "Net sales movement",
        ]
    )
    writer.writerows(rows)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="sales-report.csv"'},
    )


@router.get("/staff-expenses")
def staff_expenses(
    period: Literal["day", "week", "month"] = "month",
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
):
    return analytics_service.staff_expense_totals(db, user.business_id, period)
