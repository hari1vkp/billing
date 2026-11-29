from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

PAYROLL_TZ = ZoneInfo("Asia/Kolkata")


def period_start(cycle: str, day: date) -> date:
    if cycle == "weekly":
        return day - timedelta(days=day.weekday())
    if cycle == "monthly":
        return day.replace(day=1)
    return day


def local_today() -> date:
    return datetime.now(PAYROLL_TZ).date()


def utc_start(day: date) -> datetime:
    return datetime.combine(day, time.min, PAYROLL_TZ).astimezone(timezone.utc)


def period_label(cycle: str, day: date) -> str:
    if cycle == "weekly":
        return f"Week {day.isocalendar().week} ({day:%b %Y})"
    if cycle == "monthly":
        return day.strftime("%b %Y")
    return day.strftime("%d %b %Y")
