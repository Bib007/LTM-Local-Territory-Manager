"""Closed whole-congregation statistics shapes; validation is not authorization."""

BASE_FIELDS = frozenset({"projection_version", "statistics_revision", "as_of", "periods", "territory_totals"})
ADVANCED_FIELDS = frozenset({"monthly_completions", "rounded_completed_return_days"})
BASE_VERSION = "1.0.0"
REVIEWED_DETAIL_VERSION = "1.1.0"


def _month_indices(as_of):
    end = as_of.year * 12 + as_of.month - 1
    start = (as_of.year - int(as_of.month < 9)) * 12 + 8
    return range(start, end + 1)


def reviewed_statistics_details(value, *, as_of):
    """Return a detached, bounded shape, excluding suppression sample sizes.

    Small nonzero counts and durations without enough records must arrive as
    null. This cannot replace the exact whole-projection disclosure review.
    """
    from .access_policy import require

    require(type(value) is dict and value.keys() == ADVANCED_FIELDS)
    rows = value["monthly_completions"]
    months = _month_indices(as_of)
    require(type(rows) is list and len(rows) == len(months))
    result = []
    for row, index in zip(rows, months):
        stamp = f"{index // 12:04d}-{index % 12 + 1:02d}"
        require(type(row) is dict and row.keys() == {"month", "recorded"} and row["month"] == stamp)
        n = row["recorded"]
        require(n is None or type(n) is int and (n == 0 or 5 <= n <= 100_000))
        result.append({"month": stamp, "recorded": n})
    duration = value["rounded_completed_return_days"]
    require(duration is None or type(duration) is int and 0 <= duration <= 3650 and duration % 5 == 0)
    return {"monthly_completions": result, "rounded_completed_return_days": duration}


def validate_statistics_envelope(value):
    """Accept only a known schema version and exact matching top-level keys."""
    from .access_policy import day, require

    require(type(value) is dict)
    version = value.get("projection_version")
    if version == BASE_VERSION:
        require(value.keys() == BASE_FIELDS)
    else:
        require(version == REVIEWED_DETAIL_VERSION and value.keys() == BASE_FIELDS | {"reviewed_detail"})
        reviewed_statistics_details(value["reviewed_detail"], as_of=day(value["as_of"]))
