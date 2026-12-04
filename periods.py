"""Calendar windows for a first-of-month Central Time inspection import."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

CENTRAL = ZoneInfo("America/Chicago")

def closed_months(today=None, count=2):
    """Yield half-open date windows, newest completed month first."""
    if count < 1:
        raise ValueError("count must be at least one")
    today = today if today is not None else datetime.now(CENTRAL).date()
    stop = today.replace(day=1)
    for _ in range(count):
        start = (stop - timedelta(days=1)).replace(day=1)
        yield start, stop
        stop = start

def backfill_months(first, stop):
    """Yield ascending windows from a verified historical lower bound."""
    if first.day != 1 or stop.day != 1 or first >= stop:
        raise ValueError("Expected first-of-month bounds in ascending order")
    while first < stop:
        after = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
        yield first, after
        first = after
