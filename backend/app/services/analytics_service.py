"""Business analytics computed exclusively from persisted records."""

from calendar import monthrange
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.models.credit_note import CreditNote
from app.models.customer import Customer
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.product import Product
from app.models.stock_movement import StockMovement
from app.repositories.invoice_repo import InvoiceRepository
from app.repositories.payment_repo import PaymentRepository
from app.repositories.product_repo import ProductRepository
from app.schemas.analytics import (
    AnalyticsResponse,
    MethodBreakdown,
    OverviewMetrics,
    StatusBreakdown,
    Summary,
    TopCustomer,
    TopProduct,
    TrendPoint,
)


def _f(value) -> float:
    return round(float(value or 0), 2)


def _payment_date_col():
    # Confirmed payments use payment_date when supplied, else creation date.
    return func.coalesce(Payment.payment_date, func.date(Payment.created_at))


def _sales_sum(db, business_id, start: date | None, end: date | None) -> float:
    stmt = select(func.coalesce(func.sum(Invoice.total_amount), 0)).where(
        Invoice.business_id == business_id, Invoice.status.in_(("unpaid", "partially_paid", "paid"))
    )
    if start:
        stmt = stmt.where(Invoice.issue_date >= start)
    if end:
        stmt = stmt.where(Invoice.issue_date <= end)
    credits=select(func.coalesce(func.sum(CreditNote.total),0)).where(CreditNote.business_id==business_id)
    if start:credits=credits.where(CreditNote.issue_date>=start)
    if end:credits=credits.where(CreditNote.issue_date<=end)
    return _f(db.execute(stmt).scalar_one()-db.scalar(credits))


def _invoice_count(db, business_id, start, end) -> int:
    stmt = select(func.count(Invoice.id)).where(
        Invoice.business_id == business_id, Invoice.status.in_(("unpaid", "partially_paid", "paid"))
    )
    if start:
        stmt = stmt.where(Invoice.issue_date >= start)
    if end:
        stmt = stmt.where(Invoice.issue_date <= end)
    return int(db.execute(stmt).scalar_one())


def _collections_sum(db, business_id, start, end) -> float:
    stmt = select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.business_id == business_id, Payment.status == "confirmed"
    )
    if start:
        stmt = stmt.where(_payment_date_col() >= start)
    if end:
        stmt = stmt.where(_payment_date_col() <= end)
    return _f(db.execute(stmt).scalar_one())


def _collection_count(db, business_id, start, end) -> int:
    stmt = select(func.count(Payment.id)).where(
        Payment.business_id == business_id, Payment.status == "confirmed"
    )
    if start:
        stmt = stmt.where(_payment_date_col() >= start)
    if end:
        stmt = stmt.where(_payment_date_col() <= end)
    return int(db.execute(stmt).scalar_one())


def _month_bounds(d: date) -> tuple[date, date]:
    return d.replace(day=1), d.replace(day=monthrange(d.year, d.month)[1])


def build_overview(db: Session, business_id: str) -> OverviewMetrics:
    today = date.today()
    sales = db.scalar(
        select(func.sum(Invoice.total_amount - Invoice.credited_amount)).where(
            Invoice.business_id == business_id,
            Invoice.issue_date == today,
            Invoice.status.in_(("unpaid", "partially_paid", "paid")),
        )
    )

    # Invoice lines do not record cost at the time of sale. Return movements
    # only record quantities, so any activity requiring a cost is unvalued.
    net_sales=_sales_sum(db,business_id,today,today)
    has_unvalued_activity = sales is not None or net_sales!=0
    if not has_unvalued_activity:
        start = datetime.combine(today, time.min).astimezone(timezone.utc)
        end = datetime.combine(today + timedelta(days=1), time.min).astimezone(timezone.utc)
        has_unvalued_activity = db.scalar(
            select(
                exists().where(
                    StockMovement.business_id == business_id,
                    StockMovement.reason == "return",
                    StockMovement.created_at >= start,
                    StockMovement.created_at < end,
                )
            )
        )

    available, low = ProductRepository(db).stock_overview(business_id)
    return OverviewMetrics(
        today_sales=net_sales,
        today_profit=None if has_unvalued_activity else 0,
        available_stock=available,
        low_stock_products=low,
    )


def build_analytics(
    db: Session, business_id: str, from_date: date | None = None, to_date: date | None = None
) -> AnalyticsResponse:
    today = date.today()
    month_start, month_end = _month_bounds(today)
    year_start, year_end = date(today.year, 1, 1), date(today.year, 12, 31)

    # Snapshots (independent of the selected report range)
    today_sales = _sales_sum(db, business_id, today, today)
    today_transactions = _invoice_count(db, business_id, today, today)
    today_collections = _collections_sum(db, business_id, today, today)
    week_start = today - timedelta(days=6)
    week_sales = _sales_sum(db, business_id, week_start, today)
    week_collections = _collections_sum(db, business_id, week_start, today)
    month_sales = _sales_sum(db, business_id, month_start, month_end)
    month_collections = _collections_sum(db, business_id, month_start, month_end)
    year_sales = _sales_sum(db, business_id, year_start, year_end)

    prev_month_end = month_start - timedelta(days=1)
    prev_month_start, prev_month_end = _month_bounds(prev_month_end)
    prev_month_sales = _sales_sum(db, business_id, prev_month_start, prev_month_end)
    growth = (
        round(((month_sales - prev_month_sales) / prev_month_sales) * 100, 2)
        if prev_month_sales > 0
        else (100.0 if month_sales > 0 else 0.0)
    )

    # Filtered aggregates
    total_sales = _sales_sum(db, business_id, from_date, to_date)
    total_collections = _collections_sum(db, business_id, from_date, to_date)
    total_invoices = _invoice_count(db, business_id, from_date, to_date)
    total_transactions = _collection_count(db, business_id, from_date, to_date)

    outstanding_row = db.execute(
        select(
            func.coalesce(func.sum(Invoice.balance_amount), 0),
            func.count(Invoice.id),
        ).where(
            Invoice.business_id == business_id,
            Invoice.status.in_(["unpaid", "partially_paid"]),
            Invoice.balance_amount > 0,
        )
    ).one()
    pending_amount, pending_invoices = _f(outstanding_row[0]), int(outstanding_row[1])

    avg_invoice = round(total_sales / total_invoices, 2) if total_invoices else 0.0
    summary = Summary(
        total_sales=total_sales,
        total_collections=total_collections,
        total_invoices=total_invoices,
        total_transactions=total_transactions,
        outstanding=pending_amount,
        growth_percent=growth,
        average_invoice_value=avg_invoice,
    )

    # Monthly sales / collections trend (last 12 months ending at to_date).
    anchor = to_date or today
    trend: list[TrendPoint] = []
    cursor = anchor.replace(day=1)
    for _ in range(12):
        m_start, m_end = _month_bounds(cursor)
        sales = _sales_sum(db, business_id, m_start, m_end)
        collections = _collections_sum(db, business_id, m_start, m_end)
        count = _invoice_count(db, business_id, m_start, m_end)
        trend.append(
            TrendPoint(
                period=cursor.strftime("%b %Y"),
                sales=sales,
                collections=collections,
                invoices=count,
            )
        )
        cursor = (m_start - timedelta(days=1)).replace(day=1)
    trend.reverse()

    # Weekly trend over the last 8 weeks ending today
    weekly_trend = []
    for w in range(8, 0, -1):
        w_end = anchor - timedelta(days=7 * (w - 1))
        w_start = w_end - timedelta(days=6)
        weekly_trend.append(
            TrendPoint(
                period=w_start.strftime("%d %b"),
                sales=_sales_sum(db, business_id, w_start, w_end),
                collections=_collections_sum(db, business_id, w_start, w_end),
                invoices=_invoice_count(db, business_id, w_start, w_end),
            )
        )

    # Payment methods
    methods_raw = PaymentRepository(db).method_breakdown(business_id, from_date, to_date)
    method_total = sum(float(r[1]) for r in methods_raw) or 1
    methods = [
        MethodBreakdown(
            method=r[0],
            amount=_f(r[1]),
            count=int(r[2]),
            percentage=round(float(r[1]) / method_total * 100, 2),
        )
        for r in methods_raw
    ]

    # Top products
    products = [
        TopProduct(
            product_id=r[0],
            name=r[1] or "Item",
            quantity_sold=_f(r[2]),
            revenue=_f(r[3]),
            invoice_count=int(r[4]),
        )
        for r in InvoiceRepository(db).top_products(business_id, from_date, to_date, 5)
    ]

    # Most valuable customers
    cust_stmt = (
        select(
            Customer.id,
            Customer.name,
            func.coalesce(func.sum(Invoice.total_amount - Invoice.credited_amount), 0),
            func.count(Invoice.id),
            func.coalesce(func.sum(Invoice.balance_amount), 0),
        )
        .join(Invoice, Invoice.customer_id == Customer.id)
        .where(Invoice.business_id == business_id, Invoice.status.in_(("unpaid", "partially_paid", "paid")))
        .group_by(Customer.id, Customer.name)
        .order_by(func.sum(Invoice.total_amount - Invoice.credited_amount).desc())
        .limit(5)
    )
    if from_date:
        cust_stmt = cust_stmt.where(Invoice.issue_date >= from_date)
    if to_date:
        cust_stmt = cust_stmt.where(Invoice.issue_date <= to_date)
    top_customers = [
        TopCustomer(
            customer_id=r[0], name=r[1], total_purchases=_f(r[2]),
            invoice_count=int(r[3]), outstanding=_f(r[4]),
        )
        for r in db.execute(cust_stmt).all()
    ]

    # Status breakdown
    statuses = [
        StatusBreakdown(status=r[0], count=int(r[1]), amount=_f(r[2]))
        for r in InvoiceRepository(db).status_breakdown(business_id, from_date, to_date)
    ]

    # Customer / stock KPIs
    total_customers = int(
        db.execute(
            select(func.count(Customer.id)).where(
                Customer.business_id == business_id, Customer.is_active.is_(True)
            )
        ).scalar_one()
    )
    cutoff = today - timedelta(days=90)
    active_customers = int(
        db.execute(
            select(func.count(func.distinct(Invoice.customer_id))).where(
                Invoice.business_id == business_id, Invoice.issue_date >= cutoff
            )
        ).scalar_one()
    )
    low_stock = int(
        db.execute(
            select(func.count(Product.id)).where(
                Product.business_id == business_id,
                Product.track_inventory.is_(True),
                Product.stock <= Product.low_stock_threshold,
            )
        ).scalar_one()
    )

    # Recent activity feed
    recent_invoices = [
        {
            "id": i.id,
            "invoice_number": i.invoice_number,
            "customer_name": cname,
            "total_amount": _f(i.total_amount),
            "status": i.status,
            "issue_date": str(i.issue_date),
        }
        for i, cname in InvoiceRepository(db).list_detailed(
            business_id, skip=0, limit=5
        )[0]
    ]
    payments_rows, _ = PaymentRepository(db).list_detailed(
        business_id, skip=0, limit=5
    )
    recent_payments = [
        {
            "id": p.id,
            "invoice_number": num,
            "customer_name": cname,
            "amount": _f(p.amount),
            "method": p.method,
            "status": p.status,
            "created_at": str(p.created_at),
        }
        for p, num, cname in payments_rows
    ]

    return AnalyticsResponse(
        from_date=from_date,
        to_date=to_date,
        summary=summary,
        today_sales=today_sales,
        today_transactions=today_transactions,
        today_collections=today_collections,
        week_sales=week_sales,
        week_collections=week_collections,
        month_sales=month_sales,
        month_collections=month_collections,
        year_sales=year_sales,
        weekly_trend=weekly_trend,
        pending_amount=pending_amount,
        pending_invoices=pending_invoices,
        low_stock_products=low_stock,
        total_customers=total_customers,
        active_customers=active_customers,
        sales_trend=trend,
        payment_methods=methods,
        top_products=products,
        top_customers=top_customers,
        status_breakdown=statuses,
        recent_invoices=recent_invoices,
        recent_payments=recent_payments,
    )


def sales_csv_rows(db, business_id, from_date, to_date):
    """Rows for the downloadable sales report (real invoice records)."""
    rows, _ = InvoiceRepository(db).list_detailed(
        business_id, skip=0, limit=100000, date_from=from_date, date_to=to_date
    )
    out = []
    for invoice, customer_name in rows:
        out.append(
            [
                invoice.invoice_number,
                str(invoice.issue_date),
                customer_name or "",
                invoice.status,
                _f(invoice.subtotal),
                _f(invoice.discount_amount),
                _f(invoice.tax_amount),
                _f(invoice.total_amount),
                _f(invoice.paid_amount),
                _f(invoice.balance_amount),
                0,
                _f(invoice.total_amount),
            ]
        )
    credits=select(CreditNote,Invoice.invoice_number,Customer.name).join(Invoice,Invoice.id==CreditNote.invoice_id).join(Customer,Customer.id==Invoice.customer_id).where(CreditNote.business_id==business_id)
    if from_date:credits=credits.where(CreditNote.issue_date>=from_date)
    if to_date:credits=credits.where(CreditNote.issue_date<=to_date)
    for note,reference,name in db.execute(credits.order_by(CreditNote.issue_date,CreditNote.id)):
        out.append([note.number+' / '+reference,str(note.issue_date),name,'credit_note',-_f(note.total-note.tax),0,-_f(note.tax),-_f(note.total),0,0,_f(note.total),-_f(note.total)])
    return out


def staff_expense_totals(db: Session, business_id: str, period: str) -> dict:
    from app.core.pay_period import local_today, period_start, utc_start
    from app.models.staff_payout import StaffPayout

    today = local_today()
    start = period_start({"day": "daily", "week": "weekly", "month": "monthly"}[period], today)
    rows = db.execute(
        select(StaffPayout.payment_method, func.sum(StaffPayout.amount))
        .where(
            StaffPayout.business_id == business_id,
            StaffPayout.paid_at >= utc_start(start),
            StaffPayout.paid_at < utc_start(today + timedelta(days=1)),
        ).group_by(StaffPayout.payment_method)
    ).all()
    amounts = dict(rows)
    return {
        "total_paid": _f(sum(amounts.values())),
        "cash_paid": _f(amounts.get("cash_drawer")),
        "upi_bank_paid": _f(amounts.get("upi", 0) + amounts.get("bank_transfer", 0)),
    }
