"""D66 synthetic account and group projections under the D21 writer guard."""
import hashlib

from .access_policy import AccessPolicy, OverdueDeadline, Projection, day, require, uuid
from .account_administration import AccountAdministration, AccountCommand
from .card_assignments import DesktopEvidence, _load, _pack, _revision, _time
from .domain_guard import require_sync_domain

GROUP = "group.status.project"
ACCOUNT_EVENTS = frozenset(("authorization.snapshot", "authorization.revoke", "account.disable"))
EVENTS = ACCOUNT_EVENTS | {GROUP}


def apply_event(db, api, event, checks):
    require_sync_domain(db)
    kind, data = event["event_type"], event["payload"]
    raw = _pack(event)
    require(api._contract_version == "2.0.0")
    evidence = api._source.verify_desktop(raw)
    require(type(evidence) is DesktopEvidence)
    fresh = api._fresh(evidence.freshness)
    api._record_incoming(event,hashlib.sha256(raw).hexdigest())
    expiry = None
    if kind == GROUP:
        _apply_group(db, event, raw)
    else:
        account = api._accounts._binding(data["account_id"])
        require(account is not None)
        account_id, publisher_id, previous = account[:3]
        revision = _revision(data["auth_revision"])
        if kind == "authorization.snapshot":
            issued, expiry = _time(data["issued_at"]), _time(data["expires_at"])
            require(issued <= api._clock() < expiry and issued < expiry
                    and data["publisher_id"] == publisher_id and revision > previous)
            command = AccountCommand("snapshot",account_id,publisher_id,previous,revision,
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
    db.execute("""INSERT INTO c16_source VALUES(1,?,?,?) ON CONFLICT(singleton)
        DO UPDATE SET last_sequence=excluded.last_sequence""",
        (event["installation_id"],event["stream_id"],event["stream_sequence"]))
    checks.append(lambda: api._fresh_all((fresh,), expiry=expiry))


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
        require(publisher not in seen and db.execute("SELECT 1 FROM publishers WHERE publisher_id=? AND group_id=?",
                                                    (publisher,group)).fetchone() is not None)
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


def group_status(api, session, group_id, checks):
    authority = _GroupAuthority(api)
    policy = AccessPolicy(api._db,authority,clock=api._clock)
    result = policy.group_status(session,group_id)
    proofs = tuple(authority.proofs)

    def final():
        authority.proofs.clear()
        require(policy.group_status(session,group_id) == result)
        return api._fresh_all((*proofs,*authority.proofs))

    checks.append(final)
    return result
