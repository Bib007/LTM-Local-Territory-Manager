"""One exact browser action proof used by an isolated catalog successor."""
from dataclasses import dataclass
from hashlib import sha256

from .access_policy import Session,require,uuid
from .card_delivery import ProtectedCardDelivery
from .content_transport import VerifiedEnvelope
from .reservations import Reservations

_EVENTS = {"cards.claim":"digital.claim","loans.retain":"digital.retain","loans.return":"digital.return"}
_SEAL = object()


@dataclass(frozen=True, repr=False)
class _ScopedSuccessor:
    seal: object
    kind: str
    request_id: str
    operation_id: str
    idempotency_key: str
    request_sha256: str
    account_id: str
    publisher_id: str
    installation_id: str
    epoch_id: str
    card_id: str
    generation: int
    card_revision: int
    projection_revision: int
    loan_id: str | None
    loan_revision: int | None
    cycle_revision: int | None

    def value(self):
        require(self.seal is _SEAL)
        return {key:value for key,value in vars(self).items() if key!="seal"}


def reserve_scoped_successor(session,evidence,*, readers):
    """Check original C17 request against one exact acknowledged source."""
    from .haos_reviewed_browser_read import _ReviewedBrowserRead
    from .haos_shared_card_intake import SharedCardIntake

    require(type(session) is Session and type(evidence) is VerifiedEnvelope
            and evidence.operation in _EVENTS and sha256(evidence.body).hexdigest()==evidence.payload_sha256
            and type(readers) is tuple and len(readers)==2
            and all(type(r) is _ReviewedBrowserRead for r in readers))
    first,second = readers
    base,other = first._source,second._source
    require(type(first._inbox) is SharedCardIntake and first._inbox._fixture_followup
            and first._inbox is second._inbox and first._connection is second._connection
            and first._initial == second._initial and base.actor_event==other.actor_event
            and base.snapshot==other.snapshot and base._fixture_followup_commit is not None
            and base._fixture_followup_commit==other._fixture_followup_commit
            and base._fixture_followup[-1] is other._fixture_followup[-1] is True
            and base.group.card_id!=other.group.card_id)
    if evidence.operation=="cards.claim":
        fields = Reservations._claim_body(evidence.body)
    elif evidence.operation=="loans.retain":
        require(first._inbox._allow_browser_return)
        _,fields = ProtectedCardDelivery._retain_body(evidence.body,physical=False)
    else:
        require(first._inbox._allow_browser_return)
        _,fields,_ = ProtectedCardDelivery._return_body(evidence.body)
    keys = ("card_id","generation","card_revision","projection_revision")
    selected = [reader for reader in readers if all(fields[k]==getattr(reader._target,k) for k in keys)]
    require(len(selected)==1)
    reader, = selected
    paired,check = reader._authorize_browser(session,evidence,operations=(evidence.operation,))
    check()
    plan = _ScopedSuccessor(_SEAL,_EVENTS[evidence.operation],uuid(evidence.request_id),
        uuid(evidence.operation_id),uuid(fields["idempotency_key"]),evidence.payload_sha256,
        paired.account_id,paired.publisher_id,paired.installation_id,paired.epoch_id,
        *(fields[k] for k in keys),*(fields.get(k) for k in ("loan_id","loan_revision","cycle_revision")))
    return plan,reader


def verify_scoped_successor(plan,event,*,stream,sequence):
    """An event for another request/card or stale revision cannot settle intent."""
    require(type(plan) is _ScopedSuccessor and plan.seal is _SEAL
            and type(event) is dict and type(sequence) is int and sequence>0
            and (event["event_type"],event["request_id"],event["operation_id"],event["installation_id"],
                 event["security_epoch_id"],event["stream_id"],event["stream_sequence"])==
                (plan.kind,plan.request_id,plan.operation_id,plan.installation_id,plan.epoch_id,stream,sequence))
    payload = event["payload"]
    require((payload["card_id"],payload["generation"])==(plan.card_id,plan.generation))
    if plan.kind=="digital.claim":
        require((payload["account_id"],payload["publisher_id"],
                 payload["loan_revision"],payload["cycle_revision"])==
                (plan.account_id,plan.publisher_id,1,1))
    else:
        require((payload["loan_id"],payload["expected_loan_revision"],payload["expected_cycle_revision"])==
                (plan.loan_id,plan.loan_revision,plan.cycle_revision))
    return uuid(event["event_id"])


def record_scoped_portal_intent(plan, *, reader, create=True):
    """Durably reserve the exact approved operation before any writer is called.

    A reservation is not commit authority. Its exact bytes are useful for
    recovery even if the request times out after the independent commit.
    """
    import os
    from .card_assignments import _pack
    from .haos_offer_activation import _stage_owned_bytes
    from .haos_offer_cutover import _bytes
    from .haos_pair_setup import PORTAL
    from .haos_reviewed_browser_read import _ReviewedBrowserRead
    from .haos_shared_card_intake import SharedCardIntake
    from .storage import _slot_lock

    require(type(create) is bool and type(plan) is _ScopedSuccessor and type(reader) is _ReviewedBrowserRead
            and type(reader._inbox) is SharedCardIntake and reader._inbox._fixture_followup
            and reader._inbox.path.parent==PORTAL/"card-journal"
            and reader._target.card_id==plan.card_id and reader._source._fixture_followup_commit is not None)
    root = reader._inbox.path.parent
    path = root/f".catalog-action-{plan.request_id}.intent.json"
    raw = _pack(dict(format="catalog-action-intent-v2",offer_commit=reader._source._fixture_followup_commit,
                     action=plan.value()))
    with _slot_lock(root):
        if create and not os.path.lexists(path):
            _stage_owned_bytes(root,path.name,raw)
        require(_bytes(path)==raw)
    return sha256(raw).hexdigest()


def settle_scoped_portal_intent(plan, *, reader, event, sequence):
    """Recover matching durable Portal receipt; no write/replay of C17 action."""
    from contextlib import closing
    import os
    import sqlite3
    from .assignment_inbox import _mark,_read_guard
    from .card_assignments import _pack
    from .haos_offer_activation import _stage_owned_bytes
    from .haos_offer_cutover import _bytes
    from .storage import _slot_lock
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(plan) is _ScopedSuccessor and plan.seal is _SEAL)
    inbox = reader._inbox
    intent = record_scoped_portal_intent(plan,reader=reader,create=False)
    event_id = verify_scoped_successor(plan,event,stream=inbox.portal_stream,sequence=sequence)
    root = inbox.path.parent
    with _slot_lock(root),closing(sqlite3.connect(inbox.path.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        mark = _mark(db)
        require(not os.path.lexists(inbox.pending) and mark["status"]=="committed"
                and mark==_read_guard(inbox.guard)
                and inbox._shared_marker.participant("portal")("verify",None,mark) is True)
        row = db.execute("""SELECT o.envelope FROM events e JOIN c64_outbox o ON o.event_id=e.event_id
            WHERE e.stream_id=? AND e.stream_sequence=? AND e.event_id=?""",
            (inbox.portal_stream,sequence,event_id)).fetchone()
        require(row in ((_pack(event),),(_pack(event).decode(),)))
        table = {"digital.claim":"c64_receipts","digital.retain":"d22_action_receipts",
                 "digital.return":"c18_return_receipts"}[plan.kind]
        values = db.execute(f"""SELECT idempotency_key,payload_sha256,loan_id FROM {table}
            WHERE account_id=? AND epoch_id=? AND request_id=? AND operation_id=?""",
            (plan.account_id,plan.epoch_id,plan.request_id,plan.operation_id)).fetchone()
        require(values==(plan.idempotency_key,plan.request_sha256,event["payload"]["loan_id"]))
        import json
        from .beta_data_version import _pointer as valid_pointer

        pointer = _pointer("portal",mark)
        outcome = dict(format="catalog-action-outcome-v2",intent=intent,event=sha256(_pack(event)).hexdigest(),
                       sequence=sequence)
        path = root/f".catalog-action-{plan.request_id}.outcome.json"
        if not os.path.lexists(path):
            _stage_owned_bytes(root,path.name,_pack(dict(outcome,portal=pointer)))
        raw = _bytes(path)
        saved = json.loads(raw)
        saved_pointer = saved["portal"]
        require(_pack(saved)==raw and saved==dict(outcome,portal=saved_pointer) and valid_pointer(saved_pointer)
                and (saved_pointer==pointer or saved_pointer["revision"]<pointer["revision"]))
        db.rollback()
        return sha256(raw).hexdigest()
