"""NSE session dates in IST, and a check that the prices used are current."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
SETTLED = time(15, 45)  # the day's prices are final from here on


def now_ist() -> datetime:
    return datetime.now(IST)


def expected_session(now: datetime | None = None, ready: time = SETTLED) -> date:
    """Latest weekday that has reached the time `ready`. Holidays are not known here."""
    now = now or now_ist()
    day = now.date() if now.time() >= ready else now.date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def stale_note(got: date, now: datetime | None = None) -> str:
    """Warning text when prices are older than the last finished session, else ''."""
    want = expected_session(now)
    if got >= want:
        return ""
    return (f"Prices are from {got:%a %d %b %Y}, not {want:%a %d %b %Y}: "
            "market holiday, or Yahoo has not published the latest prices.")
