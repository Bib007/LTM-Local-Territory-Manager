"""Calendar rule for a Desktop loan's four-month review deadline."""
from calendar import monthrange
from datetime import date


def review_deadline(cycle_start):
    start = date.fromisoformat(cycle_start)
    year, month = divmod(start.year * 12 + start.month - 1 + 4, 12)
    return date(year, month + 1, min(start.day, monthrange(year, month + 1)[1]))
