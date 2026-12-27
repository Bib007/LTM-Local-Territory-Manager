"""D66 synthetic account and group projections under the D21 writer guard."""
import hashlib
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from .access_policy import AccessPolicy, Freshness, OverdueDeadline, Projection, day, require, uuid
from .account_administration import AccountAdministration, AccountCommand
from .card_assignments import DesktopEvidence, _load, _pack, _revision, _time
from .domain_guard import require_sync_domain

GROUP = "group.status.project"
ACCOUNT_EVENTS = frozenset(("authorization.snapshot", "authorization.revoke", "account.disable"))
STATISTICS = "congregation.statistics.project"
INVITE = "account.invite"
EVENTS = ACCOUNT_EVENTS | {GROUP, STATISTICS, INVITE}


def account_freshness(db, source, clock):
    """Apply the persisted lease even when a fresh transport witness arrives."""
    if db.execute("PRAGMA user_version").fetchone()[0] < 23:
        return source.account_freshness

    def checked(state, installation, epoch):
        row = db.execute("SELECT revision,issued_at,expires_at FROM d66_authorization_windows WHERE account_id=?",
                         (state.account_id,)).fetchone()
        if row is None:
            return source.account_freshness(state,installation,epoch)
        revision, issued, expiry = row[0], _time(row[1]), _time(row[2])
        if revision != state.revision or not issued <= clock() < expiry:
            return None
        proof = source.account_freshness(state,installation,epoch)
        if (type(proof) is not Freshness or type(proof.issued_at) is not datetime or type(proof.expires_at) is not datetime
                or proof.issued_at.tzinfo is not timezone.utc or proof.expires_at.tzinfo is not timezone.utc):
            return None
        return replace(proof,issued_at=max(issued,proof.issued_at),expires_at=min(expiry,proof.expires_at))

    return checked


def apply_event(db, api, event, checks, *, reviewed_transfer=None):
    require_sync_domain(db)
    kind, data = event["event_type"], event["payload"]
    raw = _pack(event)
    require(api._contract_version == "2.0.0")
    require(reviewed_transfer is None or (reviewed_transfer is event and kind=="authorization.snapshot"
                                          and data["enabled"] is True and data["role"]=="publisher"))
    evidence = api._source.verify_desktop(raw)
    require(type(evidence) is DesktopEvidence)
    fresh = api._fresh(evidence.freshness)
    api._record_incoming(event,hashlib.sha256(raw).hexdigest())
    original_deadline = None
    if kind == GROUP:
        _apply_group(db, event, raw)
    elif kind == INVITE:
        verify = getattr(api._source,"verify_invitation_event",None)
        require(callable(verify) and verify(raw) is True)
        occurred, expires = _time(event["occurred_at"]), _time(data["expires_at"])
        require(occurred <= api._clock() and timedelta(0) < expires-occurred <= timedelta(seconds=60))
        # A committed invite is only a nonsecret receipt, not a local grant.
        # Expired events may drain through the sequence without issuing anything.
    elif kind == STATISTICS:
        require(db.execute("PRAGMA user_version").fetchone()[0] >= 24)
        revision = _revision(data["statistics_revision"])
        as_of = day(data["as_of"]).isoformat()
        old = db.execute("SELECT revision,as_of FROM d66_statistics_projection WHERE singleton=1").fetchone()
        require(old is None or (revision > old[0] and as_of >= old[1]))
        db.execute("""INSERT INTO d66_statistics_projection VALUES (1,?,?,?,?) ON CONFLICT(singleton)
            DO UPDATE SET revision=excluded.revision,as_of=excluded.as_of,event_id=excluded.event_id,
                          envelope=excluded.envelope""", (revision,as_of,event["event_id"],raw))
    else:
        account = api._accounts._binding(data["account_id"])
        require(account is not None)
        account_id, publisher_id, previous = account[:3]
        revision = _revision(data["auth_revision"])
        if kind == "authorization.snapshot":
            issued, expiry = _time(data["issued_at"]), _time(data["expires_at"])
            require(issued <= api._clock() and timedelta(0) < expiry-issued <= timedelta(seconds=60)
                    and data["publisher_id"] == publisher_id and revision > previous)
            if db.execute("PRAGMA user_version").fetchone()[0] < 23:
                # The pre-R2 fixture has no durable lease table.
                original_deadline = expiry
                require(api._clock() < expiry)
            action="snapshot"
            if reviewed_transfer is not None:
                require(revision==previous+1 and api._clock()<expiry)
                action="reactivate"
                original_deadline=expiry
            command = AccountCommand(action,account_id,publisher_id,previous,revision,
                role=data["role"],group_id=data["group_id"],enabled=data["enabled"])
        else:
            action = "disable" if kind == "account.disable" else "revoke"
            command = AccountCommand(action,account_id,publisher_id,previous,revision,reason=data.get("reason"))
        verify = getattr(api._source,"verify_account_event",None)
        require(callable(verify))
        # A separate committed D administrator command must match exactly.
        administration = AccountAdministration(db,verify_desktop=lambda observed, installation, epoch: (
            observed == command and verify(raw, observed, installation, epoch) is True))
        administration.apply(command)
        if kind == "authorization.snapshot" and original_deadline is None:
            db.execute("""INSERT INTO d66_authorization_windows VALUES (?,?,?,?,?) ON CONFLICT(account_id)
                DO UPDATE SET revision=excluded.revision,event_id=excluded.event_id,
                              issued_at=excluded.issued_at,expires_at=excluded.expires_at""",
                (account_id,revision,event["event_id"],data["issued_at"],data["expires_at"]))
    db.execute("""INSERT INTO c16_source VALUES(1,?,?,?) ON CONFLICT(singleton)
        DO UPDATE SET last_sequence=excluded.last_sequence""",
        (event["installation_id"],event["stream_id"],event["stream_sequence"]))
    checks.append(lambda: api._fresh_all((fresh,),expiry=original_deadline))


def _apply_group(db, event, raw):
    data = event["payload"]
    group, revision = uuid(data["group_id"]), _revision(data["group_revision"])
    require(db.execute("SELECT 1 FROM groups WHERE group_id=?",(group,)).fetchone() is not None)
    previous = db.execute("SELECT revision FROM d66_group_projections WHERE group_id=?",(group,)).fetchone()
    require(previous is None or revision > previous[0])
    as_of = day(data["as_of"])
    seen, cards = set(), set()
    for member in data["members"]:
        publisher = uuid(member["publisher_id"])
        require(publisher not in seen and db.execute("SELECT 1 FROM publishers WHERE publisher_id=?",
                                                    (publisher,)).fetchone() is not None)
        seen.add(publisher)
        for loan in member["physical_loans"]:
            card = uuid(loan["card_id"])
            require(card not in cards and day(loan["issued_date"]) <= as_of)
            cards.add(card)
    # Account group changes belong to B10. A roster cannot change authorization.
    db.execute("""INSERT INTO d66_group_projections VALUES (?,?,?,?) ON CONFLICT(group_id)
        DO UPDATE SET revision=excluded.revision,event_id=excluded.event_id,envelope=excluded.envelope""",
        (group,revision,event["event_id"],raw))


class _GroupAuthority:
    def __init__(self, api):
        self.api = api
        self.proofs = []

    def _record(self, proof):
        if proof is not None:
            self.proofs.append(proof.freshness)
        return proof

    def authorization(self, account_id):
        return self._record(self.api.authorization(account_id))

    def card(self, card_id):
        return self._record(self.api.card(card_id))

    def digital_loan_status(self, loan_id):
        return self._record(self.api.digital_loan_status(loan_id))

    def overdue_deadline(self, *binding):
        getter = getattr(self.api._source,"overdue_deadline",None)
        require(callable(getter))
        proof = getter(*binding)
        require(type(proof) is OverdueDeadline)
        return self._record(proof)

    def statistics(self):
        db = self.api._db
        require_sync_domain(db)
        row = db.execute("SELECT revision,envelope FROM d66_statistics_projection WHERE singleton=1").fetchone()
        require(row is not None)
        revision, raw = row
        event = _load(raw)
        verify = getattr(self.api._source,"verify_statistics_projection",None)
        require(callable(verify))
        evidence = verify(raw)
        require(type(evidence) is DesktopEvidence and event["event_type"] == STATISTICS
                and event["payload"]["statistics_revision"] == revision)
        return self._record(Projection(event["payload"],revision,self.api._fresh(evidence.freshness),True))

    def disclosure_safe(self, minimized):
        guard = getattr(self.api._source,"disclosure_safe",None)
        return callable(guard) and guard(minimized) is True

    def group(self, group_id):
        db = self.api._db
        require_sync_domain(db)
        row = db.execute("SELECT revision,envelope FROM d66_group_projections WHERE group_id=?",
                         (uuid(group_id),)).fetchone()
        require(row is not None)
        revision, raw = row
        event = _load(raw)
        verify = getattr(self.api._source,"verify_group_projection",None)
        require(callable(verify))
        evidence = verify(raw)
        require(type(evidence) is DesktopEvidence and event["event_type"] == GROUP
                and (event["payload"]["group_id"],event["payload"]["group_revision"]) == (group_id,revision))
        return self._record(Projection(event["payload"],revision,self.api._fresh(evidence.freshness),True))

    def group_members(self, auth, projection):
        db = self.api._db
        expected = {member["publisher_id"] for member in projection["members"]}
        require(auth.publisher_id in expected)
        # A move may arrive in either roster first. Suppress both views while
        # the member appears in both committed rosters.
        for (raw,) in db.execute("SELECT envelope FROM d66_group_projections WHERE group_id<>?",(auth.group_id,)):
            other = _load(raw)["payload"]["members"]
            require(expected.isdisjoint(member["publisher_id"] for member in other))
        # B10 remains authoritative for members with an active account. Paper
        # members can move solely through the two authenticated replacements.
        active = db.execute("""SELECT a.publisher_id,p.group_id FROM accounts a
            JOIN publishers p ON p.publisher_id=a.publisher_id WHERE a.enabled=1""").fetchall()
        require(all((publisher in expected) == (group == auth.group_id) for publisher,group in active))
        return expected


def congregation_statistics(api, session, checks):
    authority = _GroupAuthority(api)
    policy = AccessPolicy(api._db,authority,clock=api._clock)
    result = policy.congregation_statistics(session)
    proofs = tuple(authority.proofs)

    def final():
        authority.proofs.clear()
        require(policy.congregation_statistics(session) == result)
        return api._fresh_all((*proofs,*authority.proofs))

    checks.append(final)
    return result


def group_status(api, session, group_id, checks):
    authority = _GroupAuthority(api)
    policy = AccessPolicy(api._db,authority,clock=api._clock)
    def read():
        if group_id is None:
            return policy.own_group_status(session)
        return policy.group_status(session,group_id)

    result = read()
    proofs = tuple(authority.proofs)

    def final():
        authority.proofs.clear()
        require(read() == result)
        return api._fresh_all((*proofs,*authority.proofs))

    checks.append(final)
    return result
