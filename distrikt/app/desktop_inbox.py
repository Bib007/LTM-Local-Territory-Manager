"""D23 synthetic P->D reception. Never a production sync/restore authority.

Only a pre-provisioned D20/D21 fixture, its exact D19 TLS socket, and the
separate committed Portal witness may enter this adapter. D24 adds exact lifecycle proofs and ACK adoption at P; D66 owns general
projection/identity flows.
"""
import hashlib
import hmac
import json
import time
import threading
from dataclasses import dataclass
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from desktop_outbox import (DesktopOutbox, OutboxQuarantined, canonical, digest,
                            delivery_config, delivery_high, elapsed, new_uuid,
                            require, checked_uuid)

try:
    from distrikt.app.peer_binding import DesktopPeerStore
except ModuleNotFoundError:
    from peer_binding import DesktopPeerStore

MAX_BODY = 8 * 1024 * 1024
EVENTS = frozenset(("digital.claim", "digital.retain", "digital.return",
                    "physical.retain.request", "digital.revoke.result",
                    "reservation.fence.result", "reservation.surrender"))
PHYSICAL_REJECTIONS = frozenset(("loan_closed","loan_changed","wrong_borrower",
                                 "scope_revoked","stale_card","invalid_date","conflict"))
REVISION_FIELDS = ("generation", "card_revision", "loan_revision", "cycle_revision",
                   "auth_revision")
IB_REQUESTS = frozenset(("ib.address.report", "ib.note.request", "ib.delete.request", "ib.date.request"))
D23_SCHEMA = """
CREATE TABLE main.d23_inbox (
    sequence INTEGER PRIMARY KEY CHECK(sequence>0),
    event_id TEXT NOT NULL UNIQUE,
    request_id TEXT NOT NULL UNIQUE,
    operation_id TEXT NOT NULL UNIQUE,
    envelope TEXT NOT NULL,
    envelope_sha256 TEXT NOT NULL,
    commit_id TEXT NOT NULL UNIQUE,
    watermark INTEGER NOT NULL UNIQUE CHECK(watermark>0),
    local_loan_id TEXT NOT NULL,
    completion_id TEXT UNIQUE);
"""

# Explicit fresh D24 fixture schema. Existing D23/v1 journals are never altered.
D24_SCHEMA = D23_SCHEMA.replace("request_id TEXT NOT NULL UNIQUE", "request_id TEXT NOT NULL").replace(
    "operation_id TEXT NOT NULL UNIQUE", "operation_id TEXT NOT NULL")

# Explicit fresh D66 fixture. Case IDs are unique across the entire P stream.
D66_CONFIG = """CREATE TABLE main.d66_ib_config (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), front BLOB NOT NULL
);"""
D66_CASES = """CREATE TABLE main.d66_ib_cases (
    case_id TEXT PRIMARY KEY NOT NULL,
    sequence INTEGER NOT NULL UNIQUE REFERENCES d23_inbox(sequence),
    actor_id TEXT,
    result_event_id TEXT UNIQUE REFERENCES d20_events(event_id),
    CHECK((actor_id IS NULL) = (result_event_id IS NULL))
);"""


def ib_enabled(db):
    return db.execute("SELECT 1 FROM main.sqlite_master WHERE name='d66_ib_config'").fetchone() is not None


def d24_enabled(db):
    row = db.execute("SELECT sql FROM main.sqlite_master WHERE name='d23_inbox'").fetchone()
    return row is not None and "request_id TEXT NOT NULL UNIQUE" not in row[0]


def has_inbox(db):
    return db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='d23_inbox'").fetchone() is not None


def high(db):
    require(has_inbox(db))
    return db.execute("SELECT coalesce(max(sequence),0) FROM main.d23_inbox").fetchone()[0]


def _integer(value, minimum=0):
    require(type(value) is int and minimum <= value <= 2**53-1)
    return value


def _identity(current, stream):
    return (current["peer_id"], current["installation_id"],
            current["security_epoch_id"], current["contract_version"], stream)


def _event(event, contracts, current, stream, sequence):
    require(type(event) is dict and contracts.event.is_valid(event)
            and event["event_type"] in EVENTS | IB_REQUESTS
            and tuple(event[k] for k in ("installation_id","peer_id","security_epoch_id",
                                        "contract_version","stream_id")) == _identity(current,stream)
            and _integer(event["stream_sequence"],1) == sequence
            and digest(event["payload"]) == event["payload_sha256"])
    payload = event["payload"]
    for key in REVISION_FIELDS:
        if key in event:
            require(_integer(event[key],1) == _integer(payload.get(key),1))
    for key,value in payload.items():
        if key.endswith("_revision") or key == "generation":
            _integer(value,1)
    if event["event_type"] == "digital.claim":
        require(payload["loan_revision"] == payload["cycle_revision"] == 1)
    if event["event_type"] == "digital.retain":
        require(payload["next_cycle_revision"] == payload["expected_cycle_revision"]+1)
    if event["event_type"] == "digital.return":
        if current["contract_version"] == "2.0.0":
            require(not payload["complete"] or payload["completion_date"] <= payload["return_date"])


def verify_inbox(db, current, contracts):
    """Revalidate committed identities and prefix under the D20 guard."""
    if not has_inbox(db):
        return
    stream,_ = delivery_config(db)
    require(stream != current["stream_id"])
    prior_watermark = 0
    sequence = 0
    cases = 0
    for sequence,row in enumerate(db.execute("SELECT * FROM main.d23_inbox ORDER BY sequence"),1):
        (number,event_id,request_id,operation_id,raw,sha,commit_id,watermark,
         local_loan,completion) = tuple(row)
        event = json.loads(raw)
        _event(event,contracts,current,stream,sequence)
        require(number == sequence and canonical(event).decode() == raw and digest(event) == sha
                and (event_id,request_id,operation_id) ==
                    tuple(event[k] for k in ("event_id","request_id","operation_id"))
                and prior_watermark < watermark <= current["commit_watermark"])
        prior_watermark = watermark
        commit = db.execute("SELECT commit_id FROM main.d20_commits WHERE watermark=?",(watermark,)).fetchone()
        require(commit is not None and commit[0] == commit_id)
        from reconciliation import RESULTS
        if event["event_type"] in IB_REQUESTS:
            require(current["contract_version"] == "2.0.0" and ib_enabled(db)
                    and local_loan == "" and completion is None)
            _verify_ib_case(db, event)
            cases += 1
            continue
        if event["event_type"] in RESULTS:
            require(local_loan == "" and completion is None)
            continue
        mapping = db.execute("SELECT object_id FROM main.d20_objects WHERE module='loans' AND local_id=?",
                             (local_loan,)).fetchone()
        require(mapping is not None and mapping[0] == event["payload"]["loan_id"])
        if event["event_type"] == "physical.retain.request":
            # The result is itself part of the same durable D20 commit/outbox.
            # No completion mapping is created for an authenticated rejection.
            results = [json.loads(row[0])["payload"] for row in db.execute(
                "SELECT e.body FROM main.d20_events e JOIN main.d20_commits c "
                "ON json_extract(e.body,'$.operation_id')=c.operation_id "
                "AND json_extract(e.body,'$.request_id')=c.request_id "
                "WHERE c.commit_id=? AND json_extract(e.body,'$.event_type')='physical.retain.result'",
                (commit_id,))]
            require(len(results) == 1)
            result = results[0]
            p = event["payload"]
            require((result["source_request_id"],result["source_payload_sha256"],
                     result["card_id"],result["loan_id"]) ==
                    (event["request_id"],event["payload_sha256"],p["card_id"],p["loan_id"]))
            if completion is None:
                require(result["status"] == "rejected" and result["reason_code"] in PHYSICAL_REJECTIONS
                        and not any(k in result for k in ("completion_id","committed_loan_revision",
                                                           "committed_cycle_revision")))
            else:
                checked_uuid(completion)
                require(result["status"] == "committed" and result["reason_code"] == "none"
                        and result["completion_id"] == completion
                        and result["committed_loan_revision"] == p["expected_loan_revision"]+1
                        and result["committed_cycle_revision"] == p["expected_cycle_revision"]+1)
        else:
            require(completion == event["payload"].get("completion_id"))
        if completion is not None:
            mapped = db.execute("SELECT local_id FROM main.d20_objects WHERE module='completions' AND object_id=?",
                                (completion,)).fetchone()
            require(mapped is not None)
    require(high(db) == sequence)
    if ib_enabled(db):
        require(db.execute("SELECT count(*) FROM main.d66_ib_cases").fetchone()[0] == cases)


def _verify_ib_case(db, event):
    payload = event["payload"]
    require(payload["case_revision"] == 1)
    row = db.execute("SELECT sequence,actor_id,result_event_id FROM main.d66_ib_cases WHERE case_id=?",
                     (payload["case_id"],)).fetchone()
    require(row is not None and row[0] == event["stream_sequence"])
    import desktop_ib_sync as ib
    upgraded = ib.enabled(db)
    if upgraded:
        scope = ib.scope_for_case(db,payload["case_id"])
        ib.verify_scope(db,event,scope)
    if row[2] is not None:
        result = db.execute("SELECT body FROM main.d20_events WHERE event_id=?", (row[2],)).fetchone()
        require(bool(row[1]) and result is not None)
        result = json.loads(result[0])
        decision = result["payload"]
        require(result["event_type"] == "ib.case.result" and decision["case_id"] == payload["case_id"]
                and decision["case_revision"] == 2)
        if upgraded:
            automatic = event["event_type"] == "ib.address.report"
            require((row[1] == ib.AUTOMATIC) == automatic)
            require(decision["status"] in ({"new_in_desktop","conflict"} if automatic else {"approved","conflict","rejected"}))
            revision = db.execute("SELECT card_id,revision,body FROM main.d66_ib_updates WHERE event_id=?",(row[2],)).fetchone()
            require((revision is not None) == (decision["status"] in ("approved","new_in_desktop")))
            if revision is not None:
                snapshot = json.loads(revision[2])
                require(snapshot["card_id"] == scope["card_id"] == revision[0]
                        and snapshot["ib_revision"] == revision[1] == snapshot["previous_ib_revision"]+1
                        and snapshot["result_event_id"] == row[2] and snapshot["result_envelope_sha256"] == digest(result)
                        and snapshot["result_sequence"] == result["stream_sequence"] and snapshot["case_id"] == payload["case_id"])
        else:
            require(event["event_type"] == "ib.note.request" and decision["status"] == "rejected")


def _check_ib_submission(db, event):
    payload = event["payload"]
    require(payload["case_revision"] == 1)
    if event["event_type"] in ("ib.date.request", "ib.delete.request"):
        # A05 omits the original scope. Preserve the case, never infer authority
        # from a matching IB ID, a current loan, or a later projection.
        return
    card, loan = payload["card_id"], payload["loan_id"]
    history = [json.loads(row[0]) for row in db.execute("""
        SELECT envelope FROM main.d23_inbox
        WHERE json_extract(envelope,'$.payload.card_id')=?
          AND json_extract(envelope,'$.payload.loan_id')=?
          AND json_extract(envelope,'$.event_type') IN ('digital.claim','digital.return')
        ORDER BY sequence
    """, (card, loan))]
    require(len(history) == 1 and history[0]["event_type"] == "digital.claim")


def pending_ib_reviews(store, accounts, token, *, limit=25):
    """Read the next pending cases in an upgraded synthetic Desktop fixture.

    Local administrator only; this deliberately has no server or Portal route.
    The review binding is for the existing exact-case decision operation.
    """
    from profile_accounts import ProfileAccounts
    import desktop_ib_sync as ib
    require(type(limit) is int and 1 <= limit <= 50)
    require(type(accounts) is ProfileAccounts and accounts.root.resolve() == store.root.resolve())
    owner = store._desktop_outbox
    require(type(owner) is DesktopOutbox)
    with accounts.authorized_session(token) as actor:
        require({"users.manage", "roles.manage", "ib.edit"} <= actor["permissions"])
        with owner.lock:
            current = owner.verify()
            require(current["contract_version"] == "2.0.0" and ib.enabled(owner.db))
            pending = owner.db.execute("""
                SELECT c.case_id,i.envelope FROM main.d66_ib_cases c
                JOIN main.d23_inbox i ON i.sequence=c.sequence
                WHERE c.result_event_id IS NULL ORDER BY c.sequence LIMIT ?
            """, (limit,)).fetchall()
            cases = []
            for case_id, raw in pending:
                original = json.loads(raw)
                kind, payload = original["event_type"], original["payload"]
                require(kind in IB_REQUESTS - {"ib.address.report"} and case_id == payload["case_id"])
                scope = ib.scope_for_case(owner.db,case_id)
                projection = ib.verify_scope(owner.db,original,scope)
                row = {"case_id":case_id,"request_event_id":original["event_id"],
                       "request_payload_sha256":original["payload_sha256"],
                       "kind":kind,"territory_number":projection["card"]["base"]["number"]}
                if kind == "ib.note.request":
                    row.update(note=payload["note"],proposed_date=payload["ib_date"])
                else:
                    # Only the exact live revision on the verified case's card
                    # can appear in the operator's date/delete confirmation.
                    target = owner.db.execute("""
                        SELECT e.ib_date,e.address_id,e.approved_note,a.label
                        FROM main.d66_ib_entries e
                        JOIN main.d20_cards c ON c.card_id=e.card_id
                        LEFT JOIN main.d66_ib_addresses a
                            ON a.local_card_id=c.local_id AND a.address_id=e.address_id
                        WHERE e.card_id=? AND e.ib_id=? AND e.ib_revision=? AND e.deleted=0
                    """, (scope["card_id"],payload["ib_id"],payload["expected_ib_revision"])).fetchone()
                    row["affected_entry"] = None
                    if target is not None:
                        day, address, note, label = target
                        subject = label if address is not None else note
                        if isinstance(subject, str) and subject.strip():
                            row["affected_entry"] = {"date":day,"description":subject}
                    if kind == "ib.date.request":
                        row["proposed_date"]=payload["new_date"]
                cases.append(row)
            return cases


def reject_ib_note(store, accounts, token, *, case_id, request_event_id, request_payload_sha256):
    return decide_ib_case(store,accounts,token,case_id=case_id,request_event_id=request_event_id,
                          request_payload_sha256=request_payload_sha256,approve=False,note_only=True)


def decide_ib_case(store, accounts, token, *, case_id, request_event_id, request_payload_sha256, approve,
                   note_only=False, local_outcome=False):
    """Decide an exact case; optional outcome is a Desktop receipt, not a Portal acknowledgment."""
    from profile_accounts import ProfileAccounts
    import desktop_ib_sync as ib
    require(type(approve) is bool and type(local_outcome) is bool)
    require(type(accounts) is ProfileAccounts and accounts.root.resolve() == store.root.resolve())
    checked_uuid(case_id)
    checked_uuid(request_event_id)
    owner = store._desktop_outbox
    require(type(owner) is DesktopOutbox)
    with accounts.authorized_session(token) as actor:
        require({"users.manage", "roles.manage", "ib.edit"} <= actor["permissions"])
        with owner.lock:
            current = owner.verify()
            require(current["contract_version"] == "2.0.0" and ib_enabled(owner.db))
            row = owner.db.execute("""
                SELECT i.envelope,c.actor_id,c.result_event_id FROM main.d66_ib_cases c
                JOIN main.d23_inbox i ON i.sequence=c.sequence WHERE c.case_id=?
            """, (case_id,)).fetchone()
            require(row is not None)
            original = json.loads(row[0])
            supported = IB_REQUESTS - {"ib.address.report"} if ib.enabled(owner.db) and not note_only else {"ib.note.request"}
            require(original["event_type"] in supported and (original["event_id"],original["payload_sha256"]) ==
                    (request_event_id,request_payload_sha256) and (ib.enabled(owner.db) or not approve))
            if row[2] is not None:
                require(row[1] == actor["id"])
                prior = json.loads(owner.db.execute("SELECT body FROM main.d20_events WHERE event_id=?",(row[2],)).fetchone()[0])
                status = prior["payload"]["status"]
                require((status != "rejected") == approve)
                return status if local_outcome else row[2]
            with store.transaction():
                require(owner.active is not None and owner.active.previous == current)
                owner.active.ib_decision = (original, actor["id"], approve)
            owner.verify()
            result = owner.db.execute("SELECT result_event_id FROM main.d66_ib_cases WHERE case_id=?",
                                      (case_id,)).fetchone()
            require(result is not None and result[0] is not None)
            if local_outcome:
                committed = owner.db.execute("SELECT body FROM main.d20_events WHERE event_id=?",
                                             (result[0],)).fetchone()
                require(committed is not None)
                status = json.loads(committed[0])["payload"]["status"]
                require(status in ("approved", "rejected", "conflict"))
                return status
            return result[0]


def persist_ib_decision(ticket, current):
    import desktop_ib_sync as ib
    original, actor, approve = ticket.ib_decision
    if ib.enabled(ticket.db):
        ib.persist_decision(ticket,current,original,actor,approve)
        return
    case = original["payload"]["case_id"]
    ticket._append_event(current, "ib.case.result", dict(case_id=case, case_revision=2, status="rejected"))
    event_id = ticket.db.execute("SELECT event_id FROM main.d20_events WHERE sequence=?",
                                 (current["stream_sequence"],)).fetchone()[0]
    require(ticket.db.execute("""UPDATE main.d66_ib_cases SET actor_id=?,result_event_id=?
        WHERE case_id=? AND result_event_id IS NULL""", (actor,event_id,case)).rowcount == 1)


def _decode(raw):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BODY)
    try:
        value = json.loads(raw)
        require(type(value) is dict and canonical(value) == raw)
        return value
    except (ValueError,TypeError,UnicodeError,RecursionError,OverflowError) as exc:
        raise OutboxQuarantined("Invalid canonical sync envelope") from exc


@dataclass(frozen=True, repr=False)
class _Poll:
    store: object
    peers: object
    socket: object
    binding: object
    request: bytes
    wall: float
    mono: float
    window: object
    witness_key: bytes

    recheck: object = None

    def final_check(self):
        if self.recheck is None:
            require(type(self.peers) is DesktopPeerStore)
        else:
            require(callable(self.recheck))
            self.recheck()
        require(self.wall <= time.time() < self.wall+60
                and self.mono <= elapsed() < self.mono+60)
        self.peers.deadlines.check(self.window,self.peers.clock())
        require(self.peers.authorize_transport(self.socket,self.binding.credential_id) == self.binding)
        self.peers.deadlines.check(self.window,self.peers.clock())
        require(self.wall <= time.time() < self.wall+60
                and self.mono <= elapsed() < self.mono+60)


@dataclass(frozen=True, repr=False)
class _Evidence:
    poll: _Poll
    response: bytes
    witness: bytes
    signature: str


def _request(owner,current,poll):
    require(type(poll) is _Poll and poll.store._desktop_outbox is owner)
    stream,key_hash = delivery_config(owner.db)
    require(type(poll.witness_key) is bytes and len(poll.witness_key) == 32
            and hashlib.sha256(poll.witness_key).hexdigest() == key_hash)
    binding = poll.binding
    require((current["installation_id"],current["peer_id"],current["security_epoch_id"],
             current["contract_version"]) == (binding.desktop_id,binding.portal_id,
                                              binding.epoch_id,binding.contract_version))
    request = _decode(poll.request)
    require(owner.contracts.request.is_valid(request) and request["endpoint"] == "/v1/sync/exchange"
            and all(request[k] == current[k] for k in ("installation_id","peer_id","security_epoch_id","contract_version"))
            and request["payload_sha256"] == digest(request["body"])
            and request["body"].keys() == {"receive_after","max_events"}
            and request["body"]["receive_after"]["stream_id"] == stream
            and _integer(request["body"]["receive_after"]["sequence"]) <= high(owner.db)
            and 1 <= _integer(request["body"]["max_events"],1) <= 100)
    return request,stream


def prepare_portal_poll(store, peers, socket, credential_id, raw, *, witness_key):
    """Capture original deadline and exact pure-poll request BEFORE TLS send.

    As with D21, the synthetic transport harness performs the network exchange
    outside any Store transaction. No arbitrary cursor or combined D batch.
    """
    require(type(peers) is DesktopPeerStore)
    return _prepare_committed_portal_poll(store,peers,socket,credential_id,raw,witness_key=witness_key)


def _prepare_committed_portal_poll(store, peers, socket, credential_id, raw, *, witness_key, recheck=None):
    owner = store._desktop_outbox
    require(type(owner) is DesktopOutbox)
    wall,mono = time.time(),elapsed()
    start = peers.clock()
    window = peers.deadlines.capture(start,int(start)+60)
    binding = peers.authorize_transport(socket,credential_id)
    poll = _Poll(store,peers,socket,binding,raw,wall,mono,window,witness_key,recheck)
    with owner.lock:
        current = owner.verify()
        require(has_inbox(owner.db))
        _request(owner,current,poll)
    poll.final_check()
    return poll


def _validated(owner,current,evidence):
    require(type(evidence) is _Evidence and type(evidence.poll) is _Poll)
    poll = evidence.poll
    request,stream = _request(owner,current,poll)
    response,witness = _decode(evidence.response),_decode(evidence.witness)
    binding = poll.binding
    require(type(evidence.signature) is str and hmac.compare_digest(
        hmac.digest(poll.witness_key,evidence.witness,"sha256").hex(),evidence.signature))
    require(owner.contracts.sync_response.is_valid(response)
            and response["status"] == "committed"
            and all(response[k] == request[k] for k in ("contract_version","request_id","operation_id","endpoint")))
    result = response["result"]
    batch = result.get("batch")
    remote = result["state"]
    require("ack" not in result and remote["guard"]["state"] == "intact"
            and remote["outbound"]["stream_id"] == stream
            and remote["inbound"]["stream_id"] == current["stream_id"]
            and _integer(remote["inbound"]["sequence"]) <= current["stream_sequence"])
    revision = _integer(remote["guard"]["guard_revision"],1)
    require(_integer(remote["guard"]["commit_watermark"]) == revision-1)
    remote_high = _integer(remote["outbound"]["sequence"])
    submissions = witness.get("ib_submissions",{})
    require(type(submissions) is dict)
    require(witness.keys() - {"ib_submissions"} == {"desktop_id","portal_id","epoch_id","contract_version","credential_id",
            "desktop_pin","portal_pin","request_sha256","response_sha256","batch_sha256",
            "guard_db_sha256","guard_revision"}
            and tuple(witness[k] for k in ("desktop_id","portal_id","epoch_id","contract_version",
                "credential_id","desktop_pin","portal_pin")) ==
                (binding.desktop_id,binding.portal_id,binding.epoch_id,binding.contract_version,
                 binding.credential_id,binding.desktop_pin,binding.portal_pin)
            and witness["request_sha256"] == digest(request) and witness["response_sha256"] == digest(response)
            and witness["batch_sha256"] == digest(batch)
            and _integer(witness["guard_revision"],1) >= revision
            and type(witness["guard_db_sha256"]) is str and len(witness["guard_db_sha256"]) == 64
            and all(c in "0123456789abcdef" for c in witness["guard_db_sha256"]))
    if batch is None:
        require(not submissions and remote_high == request["body"]["receive_after"]["sequence"]
                and result["more_available"] is False)
        return [],remote["inbound"]["sequence"],submissions
    require(tuple(batch[k] for k in ("installation_id","peer_id","security_epoch_id",
                                     "contract_version","stream_id")) == _identity(current,stream))
    events = batch["events"]
    last = _integer(batch["to_sequence"],1)
    first = _integer(batch["from_sequence"],1)
    require(first == request["body"]["receive_after"]["sequence"]+1
            and last == first+len(events)-1 and len(events) <= request["body"]["max_events"]
            and last <= remote_high and result["more_available"] == (last < remote_high))
    require(len({event["event_id"] for event in events}) == len(events))
    for seq,event in enumerate(events,first):
        _event(event,owner.contracts,current,stream,seq)
        if event["event_type"] in IB_REQUESTS:
            require(current["contract_version"] == "2.0.0" and ib_enabled(owner.db))
    import desktop_ib_sync as ib
    cases = {event["event_id"] for event in events if event["event_type"] in IB_REQUESTS}
    require(submissions.keys() == cases if ib.enabled(owner.db) else submissions.keys() <= cases)
    if last <= high(owner.db):
        # A committed historical response is a receipt, never new authority.
        # Both remote high-waters may predate later local journal progress.
        _check_prefix(owner.db,events)
    else:
        require(remote_high >= high(owner.db)
                and remote["inbound"]["sequence"] >= delivery_high(owner.db))
    return events,remote["inbound"]["sequence"],submissions


def _check_prefix(db, events):
    saved = high(db)
    if events:
        require(events[0]["stream_sequence"] <= saved+1)
    for event in events:
        seq = event["stream_sequence"]
        if seq > saved:
            break
        row = db.execute("SELECT event_id,envelope,envelope_sha256 FROM main.d23_inbox WHERE sequence=?",(seq,)).fetchone()
        require(row is not None and tuple(row) == (event["event_id"],canonical(event).decode(),digest(event)))
    return saved


def adopt_portal_poll(poll, response_raw, receipt):
    """Import a contiguous prefix one durable Store commit per new event.

    Exact retries return the existing commit ID. A denied later event leaves
    the earlier committed prefix intact, but this call publishes no ACK.
    A subsequent bounded retry can recover its original exact commit proof.
    P adopts that ACK only through its separate guarded ACK transaction.
    """
    require(type(poll) is _Poll and type(receipt) is dict and receipt.keys() == {"proof","signature"})
    evidence = _Evidence(poll,response_raw,canonical(receipt["proof"]),receipt["signature"])
    owner = poll.store._desktop_outbox
    require(type(owner) is DesktopOutbox)
    with owner.lock:
        poll.final_check()
        current = owner.verify()
        events,_,_ = _validated(owner,current,evidence)
        saved = _check_prefix(owner.db,events)
        last = events[-1]["stream_sequence"] if events else 0
        for seq in range(saved+1,last+1):
            with poll.store.transaction():
                stage_inbound(owner,evidence,seq)
        current = owner.verify()
        poll.final_check()
        require(owner.verify() == current)
        require(_check_prefix(owner.db,events) >= last)
        if not events:
            return None
        row = owner.db.execute("SELECT commit_id FROM main.d23_inbox WHERE sequence=?",(last,)).fetchone()
        require(row is not None)
        return dict(stream_id=delivery_config(owner.db)[0],security_epoch_id=current["security_epoch_id"],
                    contiguous_sequence=last,committed_watermark=last,commit_id=row[0])


def _journal(db, card, seen):
    return [event for seq,raw in db.execute("SELECT sequence,body FROM main.d20_events ORDER BY sequence")
            if seq <= seen and (event := json.loads(raw))["payload"].get("card_id") == card]


def _binding(db, card, loan=None):
    row = db.execute("SELECT local_id,ownership,card_revision,projection_revision,projected_loan_id,projected_account_id "
                     "FROM main.d20_cards WHERE card_id=?",(card,)).fetchone()
    require(row is not None)
    if loan is None:
        return tuple(row),None
    mapping = db.execute("SELECT local_id,revision,cycle_revision FROM main.d20_objects "
                         "WHERE module='loans' AND object_id=?",(loan,)).fetchone()
    require(mapping is not None)
    return tuple(row),tuple(mapping)


def _account(db,publisher,account):
    row = db.execute("SELECT local_publisher_id FROM main.d20_accounts WHERE publisher_id=? AND account_id=?",
                     (publisher,account)).fetchone()
    require(row is not None)
    return row[0]


def _date(day,card,loan=None,*,v2=False,completion_floor=True):
    today = (datetime.now(ZoneInfo("Europe/Copenhagen")).date() if v2 else date.today())
    require(type(day) is str and date.fromisoformat(day).isoformat() == day and day <= today.isoformat()
            and (not completion_floor or not card.get("last_completed") or day >= card["last_completed"])
            and (loan is None or day >= loan["cycle_start"]))
    return day


def _physical_rejection(db,store,p,row,mapping,journal,*,v2=False):
    """Classify a known, authenticated historical physical request.

    Unknown targets with no D-issued projection are not accepted as domain
    requests. Only committed local evidence can authorize a mutation. A
    rejection is a terminal result for this request, not ownership release.
    """
    local_card,ownership,card_revision,projection,projected_loan,projected_account = row
    local_loan,revision,cycle = mapping
    # Require the peer to have received a D-issued projection of this exact
    # card/loan before the poll's witnessed D-stream watermark. Never infer
    # physical authority from a P-supplied loan ID alone.
    projected = [e["payload"] for e in journal if e["event_type"] == "physical.loan.project"
                 and e["payload"]["loan_id"] == p["loan_id"]]
    require(bool(projected))
    last = projected[-1]
    if (p["actor_account_id"] != p["account_id"] or
            any(last[k] != p[k] for k in ("publisher_id","account_id"))):
        return "wrong_borrower"
    card = store.get("cards",local_card)
    loan = store.get("loans",local_loan)
    active = store.active_loan(local_card)
    if active and active["id"] != local_loan:
        return "loan_changed"
    if not loan or loan.get("returned") or not active:
        return "loan_closed"
    if loan["card_id"] != local_card or ownership != "desktop":
        return "conflict"
    if not card or card.get("planned") or card.get("archived") or card.get("in_folder"):
        return "stale_card"
    if (revision,cycle) != (p["expected_loan_revision"],p["expected_cycle_revision"]):
        return "loan_changed"
    if card_revision != p["expected_card_revision"] or last["card_revision"] != card_revision:
        return "stale_card"
    if (last["loan_revision"],last["cycle_revision"]) != (revision,cycle):
        return "loan_changed"
    account = db.execute("SELECT local_publisher_id FROM main.d20_accounts "
                         "WHERE publisher_id=? AND account_id=?",(p["publisher_id"],p["account_id"])).fetchone()
    if account is None or account[0] != loan["publisher_id"] or not store.get("publishers",account[0]):
        return "scope_revoked"
    # The fixture has no independent D66/F33 account authority store. A
    # cleared/replaced projection or expired original scope cannot authorize
    # this request, even with an otherwise unchanged loan.
    if (last["auth_revision"] != p["auth_revision"] or projected_account != p["account_id"]
            or projected_loan != p["loan_id"] or last["projection_revision"] != projection
            or datetime.fromisoformat(last["expires_at"].replace("Z","+00:00")) <= datetime.now(timezone.utc)):
        return "scope_revoked"
    try:
        _date(p["completion_date"],card,loan,v2=v2)
    except (OutboxQuarantined,ValueError):
        return "invalid_date"
    return None


def stage_inbound(owner,evidence,sequence):
    """Private, one-event Store domain operation; never a generic write scope."""
    ticket = owner.active
    try:
        require(ticket is not None and ticket.thread_id == threading.get_ident()
                and ticket.phase == "domain" and owner.db.in_transaction
                and not ticket.denied and ticket.assignment is None and ticket.delivery is None
                and ticket.inbound is None and not ticket.changes and not ticket.retained)
        evidence.poll.final_check()
        events,seen,submissions = _validated(owner,ticket.previous,evidence)
        require(sequence == _check_prefix(owner.db,events)+1 <= events[-1]["stream_sequence"])
        event = events[sequence-events[0]["stream_sequence"]]
        p,kind = event["payload"],event["event_type"]
        if owner._isolated_v3_progress is not None:
            from haos_normal_catalog_issue import _bind_v3_d23_event

            _bind_v3_d23_event(ticket,evidence,event,events)
        db,store = owner.db,evidence.poll.store
        # Reject reused ID even when a malicious peer moves it to a new sequence.
        require(db.execute("SELECT 1 FROM main.d23_inbox WHERE event_id=?",
                           (event["event_id"],)).fetchone() is None)
        from reconciliation import RESULTS, validate_result, source_command
        if kind in RESULTS:
            require(d24_enabled(db) and ticket.previous["contract_version"] == "2.0.0")
            validate_result(db,event)
            row,_ = _binding(db,p["card_id"])
            require(row[1] == "reserved")
            ticket.inbound = evidence
            ticket.inbound_card = row[0]
            ticket.inbound_result = (event,"",None,False)
            evidence.poll.final_check()
            return
        if kind == "digital.return" and "revoke_request_id" in p:
            commands = [e for e in _journal(db,p["card_id"],seen)
                        if e["event_type"] == "digital.revoke" and e["request_id"] == p["revoke_request_id"]]
            require(len(commands)==1 and all(commands[0]["payload"][k]==p[k]
                                           for k in ("card_id","generation","loan_id")))
        # Request/operation reuse is allowed only for a revoke's exact paired
        # return/result. Ordinary actions keep D23's original uniqueness rule.
        duplicate = db.execute("SELECT envelope FROM main.d23_inbox WHERE request_id=? OR operation_id=?",
                               (event["request_id"],event["operation_id"])).fetchall()
        require(not duplicate)
        if kind in IB_REQUESTS:
            import desktop_ib_sync as ib
            if ib.enabled(db):
                ticket.ib_scope = submissions[event["event_id"]]
                require(type(ticket.ib_scope) is dict and _integer(ticket.ib_scope.get("desktop_sequence"),1) <= seen)
                ib.verify_scope(db,event,ticket.ib_scope)
            else:
                _check_ib_submission(db, event)
            require(db.execute("SELECT 1 FROM main.d66_ib_cases WHERE case_id=?",
                               (p["case_id"],)).fetchone() is None)
            ticket.inbound = evidence
            ticket.inbound_result = (event,"",None,False)
            evidence.poll.final_check()
            return
        physical = kind == "physical.retain.request"
        claim = kind == "digital.claim"
        v2 = event["contract_version"] == "2.0.0"
        portal_return = None
        row,mapping = _binding(db,p["card_id"],None if claim else p["loan_id"])
        local_card,ownership,card_revision,projection,projected_loan,projected_account = row
        journal = _journal(db,p["card_id"],seen)
        if physical:
            reason = _physical_rejection(db,store,p,row,mapping,journal,v2=v2)
            if reason is not None:
                require(reason in PHYSICAL_REJECTIONS)
                ticket.inbound = evidence
                ticket.inbound_card = local_card
                ticket.inbound_rejection = reason
                ticket.inbound_result = (event,mapping[0],None,True)
                evidence.poll.final_check()
                return
        card = store.require("cards",local_card)
        require(not card.get("planned") and not card.get("archived") and not card.get("in_folder"))
        if not physical:
            from reconciliation import generation, generation_proofs
            require(generation(db,p["card_id"])["payload"]["generation"] == p["generation"]
                    and not generation_proofs(db,p["card_id"],p["generation"]))
            require(ownership == "reserved" and projected_loan is None and projected_account is None)
            trio = [e for e in journal if e["event_type"] in
                    ("reservation.freeze","card.projection.upsert","reservation.grant")
                    and e["payload"]["generation"] == p["generation"]]
            require([e["event_type"] for e in trio] ==
                    ["reservation.freeze","card.projection.upsert","reservation.grant"])
            require(all(e["payload"]["generation"] == p["generation"]
                        and e["payload"]["card_revision"] == card_revision for e in trio)
                    and trio[0]["payload"]["paper_removed"] is True
                    and trio[1]["payload"]["projection_revision"] ==
                        trio[2]["payload"]["projection_revision"] == projection
                    and len({e["payload"]["handover_id"] for e in trio}) == 1
                    and len({e["operation_id"] for e in trio}) == 1)
            previous = [json.loads(r[0])["payload"] for r in db.execute(
                "SELECT envelope FROM main.d23_inbox WHERE json_extract(envelope,'$.event_type')='digital.claim' "
                "AND json_extract(envelope,'$.payload.card_id')=? "
                "AND json_extract(envelope,'$.payload.generation')=?",(p["card_id"],p["generation"]))]
            require(not previous if claim else len(previous)==1 and
                    (previous[0]["generation"],previous[0]["loan_id"]) == (p["generation"],p["loan_id"]))
        completion = None
        if claim:
            require(store.active_loan(local_card) is None
                    and db.execute("SELECT 1 FROM main.d20_objects WHERE object_id=?",(p["loan_id"],)).fetchone() is None)
            publisher = _account(db,p["publisher_id"],p["account_id"])
            data = dict(card_id=local_card,publisher_id=publisher,date=_date(p["cycle_date"],card,v2=v2),from_box=True)
            action = "loan.issue"
        else:
            local_loan,revision,cycle = mapping
            loan = store.require("loans",local_loan)
            require(loan["card_id"] == local_card and not loan.get("returned")
                    and (store.active_loan(local_card) or {}).get("id") == local_loan
                    and (revision,cycle) == (p["expected_loan_revision"],p["expected_cycle_revision"]))
            if physical:
                require(loan["publisher_id"] == _account(db,p["publisher_id"],p["account_id"]))
            if kind == "digital.return" and v2:
                day = _date(p["return_date"],card,loan,v2=True,completion_floor=False)
                completed = (_date(p["completion_date"],card,loan,v2=True)
                             if p["complete"] else None)
                require(completed is None or completed <= day)
                portal_return = (day,completed)
                completion = p.get("completion_id")
                data = dict(id=local_loan,date=day,retain=False,complete=p["complete"])
            else:
                # V1 incomplete returns remain fail-closed; no date can be invented.
                require(kind != "digital.return" or p["complete"] is True)
                completion = new_uuid() if physical else p["completion_id"]
                data = dict(id=local_loan,date=_date(p["completion_date"],card,loan,v2=v2),
                            retain=kind != "digital.return",complete=True)
            if completion is not None:
                require(db.execute("SELECT 1 FROM main.d20_objects WHERE object_id=?",(completion,)).fetchone() is None)
            action = "loan.finish"
        ticket.inbound = evidence
        ticket.inbound_card = local_card
        ticket.inbound_mutating = True
        try:
            local_loan = store._mutate(action,data,portal_return=portal_return,
                                       portal_calendar=v2)["id"]
        finally:
            ticket.inbound_mutating = False
        new_completions = [ident for (module,ident),(before,after) in ticket.changes.items()
                           if module == "completions" and before is None and after is not None]
        require(len(new_completions) == int(completion is not None)
                and all(module in ("loans","cards","completions") for module,_ in ticket.changes))
        if claim:
            require(ticket.changes[("loans",local_loan)][0] is None)
            ticket.external_ids[("loans",local_loan)] = p["loan_id"]
        if completion is not None:
            ticket.external_ids[("completions",new_completions[0])] = completion
        ticket.inbound_result = (event,local_loan,completion,physical)
        evidence.poll.final_check()
    except BaseException:
        if ticket is not None:
            ticket.denied = True
        raise


def persist_inbound(ticket,current):
    """Called only by D20's persisting phase, before its commit evidence."""
    require(ticket.inbound_result is not None and not ticket.inbound_mutating
            and ticket.phase == "persisting" and ticket.owner.internal)
    event,local_loan,completion,physical = ticket.inbound_result
    p,kind = event["payload"],event["event_type"]
    db = ticket.db
    from reconciliation import RESULTS, persist_result
    if kind in RESULTS:
        persist_result(ticket,current)
        return
    if kind in IB_REQUESTS:
        _persist_receipt(ticket,current,event,local_loan,completion)
        db.execute("INSERT INTO main.d66_ib_cases(case_id,sequence) VALUES (?,?)",
                   (p["case_id"], event["stream_sequence"]))
        if ticket.ib_scope is not None:
            import desktop_ib_sync as ib
            db.execute("INSERT INTO main.d66_ib_scopes VALUES (?,?)",(p["case_id"],canonical(ticket.ib_scope).decode()))
            if kind == "ib.address.report":
                ib.persist_decision(ticket,current,event,ib.AUTOMATIC,True)
        return
    mapped = db.execute("SELECT object_id,revision,cycle_revision FROM main.d20_objects "
                        "WHERE module='loans' AND local_id=?",(local_loan,)).fetchone()
    require(mapped is not None and mapped[0] == p["loan_id"])
    reason = ticket.inbound_rejection
    if reason is not None:
        require(physical and kind == "physical.retain.request" and reason in PHYSICAL_REJECTIONS
                and completion is None and not ticket.changes and not ticket.retained
                and not ticket.external_ids)
        ticket._append_event(current,"physical.retain.result",dict(
            source_request_id=event["request_id"],source_payload_sha256=event["payload_sha256"],
            card_id=p["card_id"],loan_id=p["loan_id"],status="rejected",reason_code=reason))
    elif kind == "digital.claim":
        require(tuple(mapped[1:]) == (1,1))
    else:
        require(tuple(mapped[1:]) == (p["expected_loan_revision"]+1,
            p["expected_cycle_revision"]+int(kind != "digital.return")))
    if physical and reason is None:
        # Reuse D21's existing fictional projection builder after D20's
        # invalidation, not a new general D66 projection writer.
        revision = db.execute("SELECT card_revision FROM main.d20_cards WHERE local_id=?",
                              (ticket.inbound_card,)).fetchone()[0]
        poll = ticket.inbound.poll
        ticket._persist_assignment(current,assignment=(ticket.inbound_card,revision,False,
                                   p["auth_revision"],poll.wall,poll.mono))
        ticket._append_event(current,"physical.retain.result",dict(
            source_request_id=event["request_id"],source_payload_sha256=event["payload_sha256"],
            card_id=p["card_id"],loan_id=p["loan_id"],status="committed",reason_code="none",
            committed_loan_revision=mapped[1],committed_cycle_revision=mapped[2],completion_id=completion))
    _persist_receipt(ticket,current,event,local_loan,completion)


def _persist_receipt(ticket,current,event,local_loan,completion):
    ticket.db.execute("INSERT INTO main.d23_inbox VALUES(?,?,?,?,?,?,?,?,?,?)",
        (event["stream_sequence"],event["event_id"],event["request_id"],event["operation_id"],
         canonical(event).decode(),digest(event),ticket.commit_id,current["commit_watermark"]+1,local_loan,completion))
