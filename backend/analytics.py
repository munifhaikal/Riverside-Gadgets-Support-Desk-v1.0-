"""MYT period presets, custom date-range filtering, and adaptive completion chart bucketing."""

from datetime import date, datetime, timedelta

from backend import case_store, order_service, storage

VALID_PERIODS = (
    "Today",
    "This week",
    "This month",
    "This year",
    "All time",
    "Custom date",
)


def resolve_period_dates(
    period: str,
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[date | None, date | None]:
    """Resolve a preset or custom date bounds into an inclusive (start, end) MYT date tuple."""
    today = datetime.now(storage.MYT).date()
    if period == "Today":
        return today, today
    if period == "Yesterday":
        yest = today - timedelta(days=1)
        return yest, yest
    if period == "This week":
        return today - timedelta(days=today.weekday()), today
    if period == "Past 7 days":
        return today - timedelta(days=6), today
    if period == "This month":
        return date(today.year, today.month, 1), today
    if period == "This year":
        return date(today.year, 1, 1), today
    if period == "Custom date":
        if start_date is None and end_date is None:
            return None, None
        s = start_date or end_date
        e = end_date or start_date
        if s and e and s > e:
            s, e = e, s
        return s, e
    return None, None


def matches_period(
    target_date: date | None,
    period: str,
    start_date: date | None = None,
    end_date: date | None = None,
) -> bool:
    """Return True when target_date falls inside the resolved MYT range."""
    lo, hi = resolve_period_dates(period, start_date=start_date, end_date=end_date)
    if lo is None and hi is None:
        return True
    if target_date is None:
        return False
    return (lo is None or target_date >= lo) and (hi is None or target_date <= hi)


def list_cases(
    period: str = "All time",
    customer_email: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[dict]:
    """Return cases filtered by MYT date period/custom range and optional customer email."""
    cases = case_store.ensure_seed_cases()
    target_email = (customer_email or "").strip().lower()
    filtered = [
        c
        for c in cases
        if (not target_email or c.get("customer_email", "").lower() == target_email)
        and matches_period(
            storage.myt_date_from_iso(c.get("created_at")),
            period,
            start_date=start_date,
            end_date=end_date,
        )
    ]
    return sorted(filtered, key=lambda c: c.get("created_at", ""), reverse=True)


def list_orders_by_period(
    period: str = "All time",
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[dict]:
    """Return orders filtered by MYT date period/custom range using created_at or ordered_days_ago."""
    today = datetime.now(storage.MYT).date()
    result: list[dict] = []
    for order in order_service.load_orders():
        order_date = storage.myt_date_from_iso(order.get("created_at"))
        if order_date is None:
            order_date = today - timedelta(days=int(order.get("ordered_days_ago", 0)))
        if matches_period(
            order_date, period, start_date=start_date, end_date=end_date
        ):
            result.append(order)
    return result


def completion_granularity(
    period: str,
    start_date: date | None = None,
    end_date: date | None = None,
) -> str:
    """Choose daily, weekly, or monthly completion chart bucketing for the active period."""
    if period in ("Today", "Yesterday", "This week", "Past 7 days"):
        return "daily"
    if period == "This month":
        return "weekly"
    if period in ("This year", "All time"):
        return "monthly"
    if period == "Custom date":
        lo, hi = resolve_period_dates(period, start_date=start_date, end_date=end_date)
        if lo is not None and hi is not None:
            span_days = (hi - lo).days + 1
            if span_days <= 14:
                return "daily"
            if span_days <= 90:
                return "weekly"
        return "monthly"
    return "monthly"


def completion_bucket(ts: str | None, granularity: str) -> tuple[str, str]:
    """Map an ISO timestamp into a chronological (sort_key, label) bucket in MYT."""
    d = storage.myt_date_from_iso(ts)
    if d is None:
        return "0000-00-00", "-"
    if granularity == "daily":
        return d.isoformat(), d.strftime("%b %d")
    if granularity == "weekly":
        wk_start = d - timedelta(days=d.weekday())
        wk_end = wk_start + timedelta(days=6)
        return (
            wk_start.isoformat(),
            f"{wk_start.strftime('%b %d')}\u2013{wk_end.strftime('%b %d')}",
        )
    return d.strftime("%Y-%m"), d.strftime("%b %Y")
