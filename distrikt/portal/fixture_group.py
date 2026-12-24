"""Read-only, exact own-group projection for the disposable Portal launcher."""
from datetime import date, datetime, timedelta, timezone

from . import content_profile as p
from .access_policy import (
    DESKTOP_CALENDAR_RULE, Freshness, OverdueDeadline, Projection, _desktop_deadline,
)
from .content_transport import ProtectedResult, Route, VerifiedEnvelope
from .contract_version import service_day
from .domain_guard import marked
from .fixtures import fixture_id


def compose_group_fixture(db, authority, *, group, installation, epoch, started, valid_until):
    # This object is only constructed in local_fixture_login's owned DB.
    as_of = service_day(db, started).isoformat()
    issued = (date.fromisoformat(as_of) - timedelta(days=155)).isoformat()
    card = fixture_id("card", 2)
    paper_reader = db.execute(
        "SELECT publisher_id FROM publishers WHERE group_id=? ORDER BY label LIMIT 1 OFFSET 1",
        (group,),
    ).fetchone()
    p.require(paper_reader is not None)
    card_number = db.execute("SELECT number FROM cards WHERE card_id=?", (card,)).fetchone()[0]
    freshness = Freshness(installation, epoch, started, valid_until, True, clock_skew_seconds=0)

    def is_current():
        now = datetime.now(timezone.utc)
        return (db.in_transaction and not marked(db) and started <= now < valid_until
                and service_day(db, now).isoformat() == as_of)

    def group_projection(group_id):
        if group_id != group or not is_current():
            return None
        members = [
            {"publisher_id": pid, "display_name": label, "physical_loans": (
                [{"card_id": card, "card_number": card_number, "issued_date": issued,
                  "loan_type": "physical"}] if (pid,) == paper_reader else []
            )}
            for pid, label in db.execute(
                "SELECT publisher_id,label FROM publishers WHERE group_id=? ORDER BY label", (group,)
            )
        ]
        data = {"projection_version": "1.0.0", "group_revision": 1, "group_id": group,
                "as_of": as_of, "overdue_days": 31, "members": members}
        return Projection(data, 1, freshness, True)

    def overdue(group_id, revision, publisher_id, card_id, loan_type, issued_date, day, cycle):
        if (not is_current() or (group_id, revision, publisher_id, card_id, loan_type, issued_date, day, cycle)
                != (group, 1, paper_reader[0], card, "physical", issued, as_of, None)):
            return None
        return OverdueDeadline(group, 1, publisher_id, card, "physical", issued, issued, as_of,
                               _desktop_deadline(date.fromisoformat(issued)).isoformat(),
                               DESKTOP_CALENDAR_RULE, 1, 1, freshness)

    authority.group = group_projection
    authority.overdue_deadline = overdue

    def read(policy, session, evidence):
        p.require(type(evidence) is VerifiedEnvelope and evidence.operation == "groups.mine"
                  and evidence.body == b"{}" and evidence.epoch_id == epoch and is_current())
        result = policy.own_group_status(session)

        def final():
            p.require(is_current() and policy.own_group_status(session) == result)
            return valid_until

        # Visibility is read-only. Number rows within this response for the
        # presentation guard instead of exposing durable publisher/card UUIDs.
        display = []
        loan_ref = 0
        for member_ref, row in enumerate(result, start=1):
            loans = []
            for loan in row["loans"]:
                loan_ref += 1
                loans.append({"row_ref": loan_ref, **{key: loan[key] for key in
                              ("card_number", "loan_type", "age_days", "overdue_boolean")}})
            display.append({"row_ref": member_ref, "display_name": row["display_name"], "loans": loans})
        return ProtectedResult({"members": display}, final)

    return {"groups.mine": Route(lambda raw: raw == b"{}", read, read)}
