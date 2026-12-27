"""B09 browser authorization boundary. No HTTP, credentials or sync implementation.

All evidence is supplied by trusted server adapters, never deserialized from a
browser request. Construct per operation in the SAME transaction as its read
or mutation; adapters must read the latest committed state under that lock.
Missing evidence is a denial, not an invitation to manufacture test credentials.
"""
from calendar import monthrange
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timezone
from math import isfinite
from types import MappingProxyType
from typing import Protocol
from uuid import UUID

from .domain_guard import require_domain

ROLES = frozenset(("publisher", "group_assistant", "group_overseer", "administrator"))
GROUP_ROLES = frozenset(("group_assistant", "group_overseer"))
DIGITAL = "digital_reservation"
PHYSICAL = "own_physical_loan"
# Internal proof discriminator, NOT a new A05 wire version or a default threshold.
DESKTOP_CALENDAR_RULE = "desktop_four_calendar_months_v1"


class AccessDenied(PermissionError):
    def __init__(self):
        super().__init__("Access denied")


def require(condition):
    if not condition:
        raise AccessDenied()


def uuid(value):
    try:
        require(type(value) is str and str(UUID(value)) == value)
    except (ValueError, TypeError, AttributeError):
        raise AccessDenied() from None
    return value


def positive(value):
    require(type(value) is int and value > 0)
    return value


def string(value, limit, *, empty=False):
    require(type(value) is str and (empty or bool(value)) and len(value) <= limit)
    return value


def day(value):
    try:
        require(type(value) is str)
        result = date.fromisoformat(value)
        require(result.isoformat() == value)
        return result
    except (ValueError, TypeError):
        raise AccessDenied() from None


def number(value, lower, upper):
    require(type(value) in (int, float) and lower <= value <= upper and isfinite(value))
    return value


def position(value):
    require(type(value) in (list, tuple) and len(value) == 2)
    return [number(value[0], -180, 180), number(value[1], -90, 90)]


def sequence(value, maximum, minimum=0):
    require(type(value) in (list, tuple) and minimum <= len(value) <= maximum)
    return value


def fields(obj, keys):
    require(type(obj) is dict and all(k in obj for k in keys))
    return [obj[k] for k in keys]


def nonnegative(value):
    require(type(value) is int and value >= 0)
    return value


@dataclass(frozen=True)
class Session:
    """Verified server session binding (B11/B12); no role/group from session."""
    account_id: str
    publisher_id: str
    installation_id: str
    epoch_id: str
    auth_revision: int
    kind: str


@dataclass(frozen=True)
class Freshness:
    """Adapter-established D challenge/watermark, guard and trusted-clock proof.

    The adapter is responsible for authenticating, persisting, bounding and
    invalidating this proof (A04 section 6). An expiry alone is not proof.
    """
    installation_id: str
    epoch_id: str
    issued_at: datetime
    expires_at: datetime
    verified: bool
    # C18 card authority requires an authenticated measurement from the
    # trusted adapter, not an estimate derived from the client's clock.
    clock_skew_seconds: float | None = None


@dataclass(frozen=True)
class Authorization:
    account_id: str
    publisher_id: str
    group_id: str
    role: str
    revision: int
    enabled: bool
    local_deny: bool
    freshness: Freshness


@dataclass(frozen=True)
class Projection:
    payload: dict
    current_revision: int
    freshness: Freshness
    # Current, not invalidated, with high-water/tombstones checked by adapter.
    active: bool
    # D/P grant verified against freeze, handover and current fencing state.
    grant: dict | None = None
    # S-12 must separately pass actual PDF/content validation, not just schema.
    front_verified: bool = False


@dataclass(frozen=True)
class OverdueDeadline:
    """Internal server proof; D21/E69/F71 require an approved wire revision.

    The provider authenticates the current D configuration and physical cycle,
    ties them to this group snapshot, and reads current_config_revision under
    the same lock. No proof can be derived solely from A05 overdue_days.
    """
    group_id: str
    group_revision: int
    publisher_id: str
    card_id: str
    loan_type: str
    issued_date: str
    cycle_start: str
    as_of: str
    deadline: str
    rule: str
    config_revision: int
    current_config_revision: int
    freshness: Freshness


@dataclass(frozen=True)
class DigitalLoanStatus:
    """Current authoritative P loan/fencing evidence, independent of B08 row.

    The adapter verifies the live grant, loan state and fencing/high-water
    journal; it must not synthesize this proof from assignments alone.
    """
    loan_id: str
    card_id: str
    publisher_id: str
    account_id: str
    card_revision: int
    loan_revision: int
    cycle_revision: int
    auth_revision: int
    issued_date: str
    cycle_start: str
    generation: int
    projection_revision: int
    handover_id: str
    active: bool
    fenced: bool
    freshness: Freshness


def _desktop_deadline(cycle):
    """Validate the known Desktop calendar rule, never infer a days threshold."""
    year, month = divmod(cycle.year * 12 + cycle.month - 1 + 4, 12)
    try:
        return date(year, month + 1, min(cycle.day, monthrange(year, month + 1)[1]))
    except (ValueError, OverflowError):
        raise AccessDenied() from None


def _readonly(value):
    if type(value) is dict:
        return MappingProxyType({key: _readonly(item) for key, item in value.items()})
    if type(value) is list:
        return tuple(_readonly(item) for item in value)
    return value


class Authority(Protocol):
    """Trusted, transaction-bound provider; deliberately no production provider.

    B08 has no durable role, deny, freshness, grant, projection or session
    journal yet. None means unavailable. Implementations must not cache past
    transactions, trust client payloads, or treat synthetic fixtures as proof.
    """
    def authorization(self, account_id: str) -> Authorization | None: ...
    def card(self, card_id: str) -> Projection | None: ...
    def group(self, group_id: str) -> Projection | None: ...
    def overdue_deadline(self, group_id: str, group_revision: int, publisher_id: str,
                         card_id: str, loan_type: str, issued_date: str, as_of: str,
                         cycle_start: str | None) -> OverdueDeadline | None: ...
    def digital_loan_status(self, loan_id: str) -> DigitalLoanStatus | None: ...
    def statistics(self) -> Projection | None: ...
    def disclosure_safe(self, projection: Mapping) -> bool: ...


def _utc(value):
    return isinstance(value, datetime) and value.tzinfo is timezone.utc


def emergency_stopped(db):
    """Durable C18 deny latch, independent of epochs, sessions and D freshness."""
    return (db.execute("PRAGMA user_version").fetchone()[0] >= 16
            and db.execute("SELECT 1 FROM c18_emergency_stop WHERE singleton=1").fetchone() is not None)


class AccessPolicy:
    def __init__(self, connection, authority: Authority, *, clock=None):
        self._db = connection
        self._authority = authority
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def _rows(self, sql, args=()):
        require_domain(self._db)
        require(self._db.in_transaction)
        cursor = self._db.execute(sql, args)
        names = [item[0] for item in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]

    def _one(self, sql, args=()):
        rows = self._rows(sql, args)
        require(len(rows) == 1)
        return rows[0]

    def _fresh(self, proof, instance):
        require(type(proof) is Freshness and proof.verified is True)
        now = self._clock()
        require(_utc(now) and _utc(proof.issued_at) and _utc(proof.expires_at))
        require(proof.installation_id == instance["installation_id"]
                and proof.epoch_id == instance["epoch_id"]
                and proof.issued_at <= now < proof.expires_at)

    def _actor(self, session):
        require_domain(self._db)
        require(type(session) is Session and session.kind == "authenticated"
                and not emergency_stopped(self._db))
        uuid(session.account_id)
        uuid(session.publisher_id)
        positive(session.auth_revision)
        instance = self._one("SELECT installation_id,epoch_id,ib_enabled FROM instance")
        require(instance["ib_enabled"] == 0
                and session.installation_id == instance["installation_id"]
                and session.epoch_id == instance["epoch_id"])
        row = self._one("""SELECT a.account_id,a.publisher_id,a.auth_revision,a.enabled,p.group_id
            FROM accounts a JOIN publishers p ON p.publisher_id=a.publisher_id
            WHERE a.account_id=?""", (session.account_id,))
        auth = self._authority.authorization(session.account_id)
        require(type(auth) is Authorization and type(auth.role) is str and auth.role in ROLES
                and auth.enabled is True and auth.local_deny is False and row["enabled"] == 1
                and auth.account_id == row["account_id"] == session.account_id
                and auth.publisher_id == row["publisher_id"] == session.publisher_id
                and positive(auth.revision) == row["auth_revision"] == session.auth_revision
                and uuid(auth.group_id) == row["group_id"])
        self._fresh(auth.freshness, instance)
        return auth, instance

    def _projection(self, projection, instance, revision_key, *, versions=("1.0.0",)):
        require(type(projection) is Projection and projection.active is True)
        self._fresh(projection.freshness, instance)
        data = projection.payload
        version, revision = fields(data, ("projection_version", revision_key))
        require(version in versions and positive(revision) == positive(projection.current_revision))
        return data

    def _card(self, card_id, instance):
        uuid(card_id)
        row = self._one("SELECT card_id,card_revision FROM cards WHERE card_id=?", (card_id,))
        proof = self._authority.card(card_id)
        data = self._projection(proof, instance, "projection_revision")
        require(data.get("card_id") == card_id
                and positive(data.get("card_revision")) == row["card_revision"])
        return proof, data

    @staticmethod
    def _grant(proof, data):
        grant = proof.grant
        keys = ("card_id", "card_revision", "projection_revision", "generation", "handover_id")
        require(data.get("scope") == DIGITAL and fields(grant, keys) == fields(data, keys))
        positive(data["generation"])
        uuid(data["handover_id"])

    @staticmethod
    def _base(data):
        detail, = fields(data, ("card",))
        base, = fields(detail, ("base",))
        name, num, area, boundary, visits, completed = fields(base, (
            "name", "number", "area", "boundary_simplified", "visit_count", "last_completed_date"))
        return {"card_id": uuid(data["card_id"]), "name": string(name, 200, empty=True),
                "number": string(num, 40), "area": string(area, 200, empty=True),
                "boundary_simplified": [[position(p) for p in sequence(ring, 10000, 4)]
                                        for ring in sequence(boundary, 64, 1)],
                "visit_count": None if visits is None else nonnegative(visits),
                "last_completed_date": None if completed is None else day(completed).isoformat()}

    def available(self, session, card_id):
        _, instance = self._actor(session)
        proof, data = self._card(card_id, instance)
        self._grant(proof, data)
        require(not self._rows("SELECT loan_id FROM assignments WHERE card_id=? AND closed_at IS NULL",
                               (card_id,)))
        return self._base(data)

    def claim(self, session, card_id, *, card_revision, projection_revision, generation):
        self.available(session, card_id)
        _, instance = self._actor(session)
        _, data = self._card(card_id, instance)
        require((positive(card_revision), positive(projection_revision), positive(generation))
                == (data["card_revision"], data["projection_revision"], data["generation"]))
        # Authorization only. Claim transaction/CAS belongs to reservation tasks.

    def _loan(self, session, loan_id, *, proofs=None):
        auth, instance = self._actor(session)
        if proofs is not None:
            proofs.append(auth.freshness)
        uuid(loan_id)
        row = self._one("SELECT * FROM assignments WHERE loan_id=? AND closed_at IS NULL", (loan_id,))
        require(row["account_id"] == auth.account_id and row["publisher_id"] == auth.publisher_id
                and row["auth_revision"] == auth.revision)
        proof, data = self._card(row["card_id"], instance)
        if proofs is not None:
            proofs.append(proof.freshness)
        require(row["card_revision"] == data["card_revision"] and row["scope"] == data.get("scope"))
        if row["scope"] == DIGITAL:
            self._grant(proof, data)
            require(row["generation"] == data["generation"])
        elif row["scope"] == PHYSICAL:
            keys = ("loan_id", "account_id", "publisher_id", "auth_revision",
                    "loan_revision", "cycle_revision", "issued_date", "cycle_start")
            require(proof.grant is None and row["generation"] is None
                    and fields(data, keys) == [row[k] for k in keys])
            # Wire expiry is additional to the verified freshness deadline.
            try:
                expiry = datetime.fromisoformat(data["expires_at"])
            except (KeyError, ValueError, TypeError):
                raise AccessDenied() from None
            require(_utc(expiry) and self._clock() < expiry)
        else:
            raise AccessDenied()
        issued, cycle = day(row["issued_date"]), day(row["cycle_start"])
        require(issued <= cycle)
        for key in ("loan_revision", "cycle_revision"):
            positive(row[key])
        return row, proof, data

    def own_card(self, session, loan_id):
        row, _, data = self._loan(session, loan_id)
        result = self._base(data)
        addresses, streets = fields(data["card"], ("addresses", "street_lines"))
        result["addresses"] = []
        for address in sequence(addresses, 10000):
            aid, revision, label = fields(address, ("address_id", "address_revision", "label"))
            item = {"address_id": uuid(aid), "address_revision": positive(revision),
                    "label": string(label, 300)}
            if "position" in address:
                item["position"] = position(address["position"])
            result["addresses"].append(item)
        result["street_lines"] = [string(line, 300) for line in sequence(streets, 10000)]
        result.update(issued_date=row["issued_date"], cycle_start=row["cycle_start"],
                      loan_type="digital" if row["scope"] == DIGITAL else "physical")
        return result

    def own_front(self, session, loan_id):
        _, proof, data = self._loan(session, loan_id)
        require(proof.front_verified is True)
        asset, = fields(data["card"], ("s12_front",))
        keys = ("asset_id", "asset_revision", "media_type", "content_sha256", "content_b64", "byte_length")
        # No raw container passthrough. Actual sanitization/format/hash checked by adapter.
        values = fields(asset, keys)
        require(values[2] == "application/pdf")
        uuid(values[0])
        positive(values[1])
        require(0 < positive(values[5]) <= 2097152)
        string(values[3], 64)
        string(values[4], 2796204)
        return dict(zip(keys, values))

    def loan_action(self, session, loan_id, action, *, card_revision, loan_revision,
                    cycle_revision, auth_revision, projection_revision):
        row, _, data = self._loan(session, loan_id)
        require(type(action) is str and action in (
            ("digital_retain", "digital_return") if row["scope"] == DIGITAL
            else ("physical_retain_request",)))
        require(tuple(positive(v) for v in (card_revision, loan_revision, cycle_revision, auth_revision,
                                           projection_revision))
                == (row["card_revision"], row["loan_revision"], row["cycle_revision"],
                    row["auth_revision"], data["projection_revision"]))
        # Caller must commit only the permitted operation inside this transaction.

    def _group(self, session, group_id):
        auth, instance = self._actor(session)
        require(uuid(group_id) == auth.group_id)
        return self._group_scope(auth, instance)

    def _group_scope(self, auth, instance, *, proof=None):
        require(auth.role in GROUP_ROLES)
        if proof is None:
            proof = self._authority.group(auth.group_id)
        data = self._projection(proof, instance, "group_revision")
        require(data.get("group_id") == auth.group_id)
        day(data.get("as_of"))
        positive(data.get("overdue_days"))
        return auth, instance, data

    def _group_digital(self, loan, instance):
        # The group role is authorized to see status, not the borrower's card
        # details. Validate the same current grant/projection without exposing it.
        proof, data = self._card(loan["card_id"], instance)
        self._grant(proof, data)
        require(positive(loan["generation"]) == data["generation"]
                and positive(loan["card_revision"]) == data["card_revision"])
        getter = getattr(self._authority, "digital_loan_status", None)
        current = getter(loan["loan_id"]) if callable(getter) else None
        require(type(current) is DigitalLoanStatus and current.active is True
                and current.fenced is False)
        self._fresh(current.freshness, instance)
        for key in ("loan_id", "card_id", "publisher_id", "account_id"):
            require(uuid(getattr(current, key)) == loan[key])
        for key in ("card_revision", "loan_revision", "cycle_revision", "auth_revision", "generation"):
            require(positive(getattr(current, key)) == loan[key])
        require(current.issued_date == loan["issued_date"] and current.cycle_start == loan["cycle_start"]
                and positive(current.projection_revision) == data["projection_revision"]
                and uuid(current.handover_id) == data["handover_id"])
        return proof.freshness, current.freshness

    def _overdue(self, group, instance, publisher_id, card_id, loan_type, issued_date, cycle_start):
        getter = getattr(self._authority, "overdue_deadline", None)
        require(callable(getter))
        evidence = getter(group["group_id"], group["group_revision"], publisher_id,
                          card_id, loan_type, issued_date, group["as_of"], cycle_start)
        require(type(evidence) is OverdueDeadline)
        self._fresh(evidence.freshness, instance)
        require(evidence.group_id == group["group_id"]
                and positive(evidence.group_revision) == group["group_revision"]
                and evidence.publisher_id == publisher_id and evidence.card_id == card_id
                and evidence.loan_type == loan_type and evidence.issued_date == issued_date
                and evidence.as_of == group["as_of"]
                and evidence.rule == DESKTOP_CALENDAR_RULE
                and positive(evidence.config_revision) == positive(evidence.current_config_revision))
        issued, cycle, as_of = day(issued_date), day(evidence.cycle_start), day(evidence.as_of)
        require(issued <= cycle <= as_of)
        require(cycle_start is None or cycle == day(cycle_start))
        deadline = day(evidence.deadline)
        require(deadline == _desktop_deadline(cycle))
        # Strict Desktop predicate: the deadline day itself is not overdue.
        return as_of > deadline

    def own_group_status(self, session):
        # Resolve membership from current, validated authority, not a request ID.
        auth, _ = self._actor(session)
        return self.group_status(session, auth.group_id)

    def group_status(self, session, group_id):
        auth, instance, data = self._group(session, group_id)
        as_of = day(data["as_of"])
        bound_members = getattr(self._authority, "group_members", None)
        if callable(bound_members):
            expected = bound_members(auth,data)
        else:
            members = self._rows("SELECT publisher_id FROM publishers WHERE group_id=?", (auth.group_id,))
            expected = {r["publisher_id"] for r in members}
        result, seen, cards = [], set(), set()

        def status(publisher_id, card_id, card_number, issued_date, loan_type, cycle_start=None):
            uuid(card_id)
            require(card_id not in cards)
            cards.add(card_id)
            age = (as_of - day(issued_date)).days
            require(age >= 0)
            overdue = self._overdue(data, instance, publisher_id, card_id, loan_type,
                                    issued_date, cycle_start)
            return {"card_id": card_id, "card_number": string(card_number, 40),
                    "issued_date": issued_date, "loan_type": loan_type, "age_days": age,
                    "overdue_boolean": overdue}

        for member in sequence(data.get("members"), 1000):
            pid, name, physical = fields(member, ("publisher_id", "display_name", "physical_loans"))
            require(uuid(pid) in expected and pid not in seen)
            seen.add(pid)
            loans = []
            for item in sequence(physical, 1000):
                cid, num, issued, kind = fields(item, ("card_id", "card_number", "issued_date", "loan_type"))
                require(kind == "physical")
                uuid(cid)
                card = self._one("SELECT number,card_revision FROM cards WHERE card_id=?", (cid,))
                require(card["number"] == num)
                active = self._rows("""SELECT publisher_id,scope,card_revision,issued_date,cycle_start
                    FROM assignments WHERE card_id=? AND closed_at IS NULL""", (cid,))
                # Paper-only members need no account. If an active B08 assignment
                # exists, however, the authoritative group row must agree with it.
                require(not active or (len(active) == 1 and active[0]["publisher_id"] == pid
                    and active[0]["scope"] == PHYSICAL and active[0]["card_revision"] == card["card_revision"]
                    and active[0]["issued_date"] == issued))
                cycle = active[0]["cycle_start"] if active else None
                if active:
                    day(cycle)
                loans.append(status(pid, cid, num, issued, kind, cycle))
            digital = self._rows("""SELECT a.*,c.number FROM assignments a
                JOIN cards c ON c.card_id=a.card_id WHERE a.publisher_id=? AND a.scope=?
                AND a.closed_at IS NULL""", (pid, DIGITAL))
            for loan in digital:
                self._group_digital(loan, instance)
                loans.append(status(pid, loan["card_id"], loan["number"], loan["issued_date"],
                                    "digital", loan["cycle_start"]))
            result.append({"publisher_id": pid, "display_name": string(name, 200),
                           "group_id": auth.group_id, "loans": loans})
        require(seen == expected)
        return result

    def group_proposal(self, session, group_id, request):
        auth, _, _ = self._group(session, group_id)
        require(type(request) is dict and set(request) == {"proposal_kind", "description"})
        kind, description = fields(request, ("proposal_kind", "description"))
        require(type(kind) is str and kind in ("contact_correction", "card_followup"))
        return {"actor_account_id": auth.account_id, "group_id": auth.group_id,
                "proposal_kind": kind, "description": string(description, 500)}
        # Proposal only; never perform the suggested domain mutation.

    def publisher_proposal_candidate(self, session, request):
        """Authorize a minimal synthetic E69 proposal, not a publisher write.

        The trusted caller still needs an approved delivery and Desktop review
        boundary. This does not extend the existing A05 proposal types.
        """
        proposal, _, _ = self._publisher_proposal(session, request)
        return proposal

    def _publisher_proposal(self, session, request):
        require(type(request) is dict and request.keys() == {"name", "reason"})
        name, reason = fields(request, ("name", "reason"))
        clean = []
        for value, limit in ((name,100),(reason,240)):
            value = string(value,limit)
            require(not any(not ch.isprintable() for ch in value))
            value = value.strip()
            require(bool(value))
            clean.append(value)
        auth, instance = self._actor(session)
        require(auth.role in GROUP_ROLES)
        proof = self._authority.group(auth.group_id)
        require(type(proof) is Projection)
        auth, _, group = self._group_scope(auth, instance, proof=proof)
        return ({"actor_account_id":auth.account_id,"auth_revision":auth.revision,
                 "group_id":auth.group_id,"group_revision":group["group_revision"],
                 "name":clean[0],"reason":clean[1]}, instance, (auth.freshness,proof.freshness))

    def congregation_statistics(self, session, *, filters=None):
        _, instance = self._actor(session)
        require(filters is None)  # No group/person/time/filter or alternate query shape.
        from .congregation_stats_contract import (BASE_VERSION, REVIEWED_DETAIL_VERSION,
                                                  reviewed_statistics_details, validate_statistics_envelope)
        data = self._projection(self._authority.statistics(), instance, "statistics_revision",
                                versions=(BASE_VERSION, REVIEWED_DETAIL_VERSION))
        if data["projection_version"] == REVIEWED_DETAIL_VERSION:
            validate_statistics_envelope(data)
        period_keys = ("start", "end", "completions", "territories", "completed_territories",
                       "missing", "assigned", "home", "missing_assigned", "missing_home")
        totals_keys = ("visit_points", "unknown_visit_cards", "complete_visit_points", "temporary_cards")
        periods, totals = fields(data, ("periods", "territory_totals"))
        output = {"statistics_revision": data["statistics_revision"],
                  "as_of": day(data.get("as_of")).isoformat(), "periods": {},
                  "territory_totals": dict(zip(totals_keys, map(nonnegative, fields(totals, totals_keys))))}
        for name in ("calendar", "service", "rolling"):
            period, = fields(periods, (name,))
            start, end, *counts = fields(period, period_keys)
            require(day(start) <= day(end))
            output["periods"][name] = dict(zip(period_keys, (start, end, *map(nonnegative, counts))))
        if data["projection_version"] == REVIEWED_DETAIL_VERSION:
            output["reviewed_detail"] = reviewed_statistics_details(
                data["reviewed_detail"], as_of=day(output["as_of"]))
        # Exact totals can identify a person by subtraction, even without filters.
        # Fail closed unless the trusted disclosure service explicitly certifies
        # this exact minimized output against small cells, complements, all prior
        # releases and the own-group/own-loan information visible to any recipient.
        guard = getattr(self._authority, "disclosure_safe", None)
        require(callable(guard))
        # E69 gets a detached, recursively read-only snapshot. It cannot append
        # forbidden fields, alter counts, or keep a reference to the response.
        try:
            approved = guard(_readonly(output))
        except (TypeError, AttributeError):
            raise AccessDenied() from None
        require(approved is True)
        return output
