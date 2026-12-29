"""One fixed fictional congregation summary, never derived from member data."""
from datetime import date, datetime, timedelta, timezone

from . import content_profile as p
from .access_policy import Freshness, Projection
from .content_transport import ProtectedResult, Route, VerifiedEnvelope
from .contract_version import service_day
from .domain_guard import marked


def compose_statistics_fixture(db, authority, *, installation, epoch, started, valid_until):
    # All numbers are artificial, independent of the roster, and unchanged on
    # every request. This is NOT a statistical disclosure service for real data.
    as_of = service_day(db, started)
    service_start = date(as_of.year if as_of.month >= 9 else as_of.year - 1, 9, 1)
    periods = {}
    for key, start, completions, covered in (
        ("calendar", date(as_of.year, 1, 1), 88, 72),
        ("service", service_start, 101, 90),
        ("rolling", as_of - timedelta(days=364), 132, 108),
    ):
        missing = 180 - covered
        periods[key] = {"start": start.isoformat(), "end": as_of.isoformat(), "completions": completions,
                        "territories": 180, "completed_territories": covered, "missing": missing,
                        "assigned": 60, "home": 120, "missing_assigned": 36,
                        "missing_home": missing - 36}
    fixed = {"statistics_revision": 1, "as_of": as_of.isoformat(), "periods": periods,
             "territory_totals": {"visit_points": 720, "unknown_visit_cards": 30,
                                  "complete_visit_points": 150, "temporary_cards": 10}}
    fresh = Freshness(installation, epoch, started, valid_until, True, clock_skew_seconds=0)

    def is_current():
        now = datetime.now(timezone.utc)
        return (db.in_transaction and not marked(db) and started <= now < valid_until
                and service_day(db, now) == as_of)

    def statistics():
        return Projection({"projection_version": "1.0.0", **fixed}, 1, fresh, True) if is_current() else None

    def disclose(selection):
        # The approved fixture output is exactly this one summary. No
        # partition/query option, per-recipient arithmetic or raw counts.
        return is_current() and selection == fixed

    authority.statistics = statistics
    authority.disclosure_safe = disclose

    def read(policy, session, evidence):
        p.require(type(evidence) is VerifiedEnvelope and evidence.operation == "statistics.congregation"
                  and evidence.body == b"{}" and evidence.epoch_id == epoch and is_current())
        result = policy.congregation_statistics(session)

        def final():
            p.require(is_current() and policy.congregation_statistics(session) == result)
            return valid_until

        return ProtectedResult(result, final)

    return {"statistics.congregation": Route(lambda raw: raw == b"{}", read, read)}
