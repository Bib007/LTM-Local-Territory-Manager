"""Authenticated, read-only view adapters; their caller owns projection authority.

No default data producer, fixture, grant, or deployment flag is defined here.
The composition must supply a live, version-bound source deadline. The normal
HAOS launcher must not register these routes until it has that data source.
"""
from datetime import datetime, timezone

from . import content_profile as p
from .content_transport import ProtectedResult, Route, VerifiedEnvelope


def _group_presentation(rows):
    # Views need row references, not durable publisher or territory UUIDs.
    members = []
    loan_ref = 0
    for member_ref, row in enumerate(rows, start=1):
        loans = []
        for loan in row["loans"]:
            loan_ref += 1
            loans.append({"row_ref": loan_ref, **{key: loan[key] for key in
                          ("card_number", "loan_type", "age_days", "overdue_boolean")}})
        members.append({"row_ref": member_ref, "display_name": row["display_name"], "loans": loans})
    return {"members": members}


def _guarded_read(operation, epoch, current_deadline, read, present):
    """The operation has no selectors and must retain the first source cap."""
    p.require(callable(current_deadline))

    def checked_deadline():
        deadline = current_deadline()
        p.require(type(deadline) is datetime and deadline.tzinfo is timezone.utc
                  and datetime.now(timezone.utc) < deadline)
        return deadline

    def handler(policy, session, evidence):
        p.require(type(evidence) is VerifiedEnvelope and evidence.operation == operation
                  and evidence.body == b"{}" and evidence.epoch_id == epoch)
        deadline = checked_deadline()
        result = read(policy, session)

        def final():
            original = min(deadline, checked_deadline())
            p.require(read(policy, session) == result)
            return min(original, checked_deadline())

        return ProtectedResult(present(result), final)

    return {operation: Route(lambda raw: raw == b"{}", handler, handler)}


def group_view_route(epoch, current_deadline):
    """Expose the current actor's own group via the existing role policy."""
    return _guarded_read("groups.mine", epoch, current_deadline,
                         lambda policy, actor: policy.own_group_status(actor), _group_presentation)


def congregation_statistics_route(epoch, current_deadline):
    """No filters or selectors; AccessPolicy still certifies exact disclosure."""
    return _guarded_read("statistics.congregation", epoch, current_deadline,
                         lambda policy, actor: policy.congregation_statistics(actor), lambda value: value)


def reviewed_roster_calendar_months(value):
    """Versioned fictional HAOS envelope only; A05 overdue_days is not a rule."""
    keys = {"projection_version","group_id","group_revision","as_of","members","physical_cycles"}
    p.require(type(value) is dict and type(value.get("group_revision")) is int
              and 0 < value["group_revision"] < 2**53)
    if value.get("projection_version") == "1.0.0":
        p.require(value.keys() == keys | {"overdue_days"})
        return 4
    p.require(value.get("projection_version") == "1.1.0"
              and value.keys() == keys | {"overdue_policy"})
    policy = value["overdue_policy"]
    p.require(type(policy) is dict and policy.keys() == {"rule","months","group_revision"}
              and policy["rule"] == "calendar_months" and type(policy["months"]) is int
              and 1 <= policy["months"] <= 24 and type(policy["group_revision"]) is int
              and policy["group_revision"] == value["group_revision"])
    return policy["months"]


def reviewed_fictional_paper_roster(value,scope):
    """Minimize the exact witnessed fictional group and prove every paper deadline."""
    from calendar import monthrange
    from datetime import date
    from .access_policy import GROUP_ROLES, day, uuid

    months = reviewed_roster_calendar_months(value)
    p.require(scope.role in GROUP_ROLES and value["group_id"] == scope.group_id
              and type(value["members"]) is list and type(value["physical_cycles"]) is list)
    as_of = day(value["as_of"])
    cycles = {}
    for proof in value["physical_cycles"]:
        p.require(type(proof) is dict and proof.keys() == {
            "card_id","publisher_id","issued_date","cycle_start"})
        key = uuid(proof["card_id"]),uuid(proof["publisher_id"]),day(proof["issued_date"])
        cycle = day(proof["cycle_start"])
        p.require(key not in cycles and key[2] <= cycle <= as_of)
        cycles[key] = cycle
    seen, seen_cards, rows = set(),set(),[]
    for person in value["members"]:
        p.require(type(person) is dict and person.keys() == {"publisher_id","display_name","physical_loans"})
        person_id,name = uuid(person["publisher_id"]),person["display_name"]
        p.require(person_id not in seen and type(name) is str and name.startswith("TEST-")
                  and 0 < len(name) <= 100 and name.isprintable() and type(person["physical_loans"]) is list)
        seen.add(person_id)
        loans = []
        for loan in person["physical_loans"]:
            p.require(type(loan) is dict and loan.keys() == {"card_id","card_number","issued_date","loan_type"}
                      and loan["loan_type"] == "physical")
            card,number = uuid(loan["card_id"]),loan["card_number"]
            issued = day(loan["issued_date"])
            cycle = cycles.pop((card,person_id,issued),None)
            p.require(cycle is not None and card not in seen_cards and type(number) is str
                      and 0 < len(number) <= 40 and number.isprintable())
            seen_cards.add(card)
            y,m = divmod(cycle.year * 12 + cycle.month - 1 + months,12)
            p.require(1 <= y <= 9999)
            deadline = date(y,m+1,min(cycle.day,monthrange(y,m+1)[1]))
            loans.append({"card_number":number,"loan_type":"physical","age_days":(as_of-issued).days,
                           "overdue_boolean":as_of > deadline})
        rows.append({"display_name":name,"loans":loans})
    p.require(scope.publisher_id in seen and not cycles)
    return _group_presentation(rows)
