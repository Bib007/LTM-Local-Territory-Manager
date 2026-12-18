"""D21 read-only A05 preflight; neither authentication nor domain intake.

The expected binding, stream IDs and watermarks must come from local trusted
state. Parsing a valid message does NOT prove a guard, a freeze, an ACK, or
an event commit. This module is deliberately not mounted in D19 or the
browser service; the separate synthetic receiver does not satisfy G41.
"""
import hashlib
import json

import rfc8785

from .access_policy import AccessDenied, require, uuid
from .peer_listener import MAX_BODY, _invalid_constant, _unique_pairs, _validator
from .peer_pairing import Binding
from .domain_guard import require_sync_domain
from .sync_identity import P_EVENTS
from .contract_version import directory, V2

ENDPOINTS = frozenset(("/v1/sync/hello", "/v1/sync/exchange", "/v1/sync/ack"))
EVENT_TYPES = frozenset(("reservation.freeze", "card.projection.upsert",
                         "reservation.grant", "physical.loan.project",
                         "projection.invalidate", "digital.revoke", "reservation.fence",
                         "reservation.release", "physical.retain.result"))
D66_EVENT_TYPES = frozenset(("ib.case.result", "authorization.snapshot", "authorization.revoke",
                            "account.disable", "account.invite", "group.status.project", "congregation.statistics.project"))
IDENTITY = ("installation_id", "peer_id", "security_epoch_id", "contract_version")
REVISIONS = ("generation", "card_revision", "loan_revision", "cycle_revision", "auth_revision")


def _hash(value):
    return hashlib.sha256(rfc8785.dumps(value)).hexdigest()


def _sequence(value, *, minimum=0):
    # JCS permits equivalent numeric encodings, but sequence fields must
    # actually be integers in this implementation, never bool or float.
    require(type(value) is int and minimum <= value <= 2**53 - 1)
    return value


def _identity(message, expected):
    require(tuple(message[key] for key in IDENTITY) == expected)


def _cursor(cursor, stream, high=None):
    require(cursor["stream_id"] == stream)
    number = _sequence(cursor["sequence"])
    require(high is None or number <= high)
    return number


def _ack_shape(ack, stream, epoch, high):
    require(ack["stream_id"] == stream and ack["security_epoch_id"] == epoch)
    number = _sequence(ack["contiguous_sequence"])
    require(number == _sequence(ack["committed_watermark"]) and number <= high)
    # This is intentionally NOT durable commit-id verification.
    uuid(ack["commit_id"])


def _batch(batch, expected, stream, committed):
    _identity(batch, expected)
    require(batch["stream_id"] == stream)
    first = _sequence(batch["from_sequence"], minimum=1)
    last = _sequence(batch["to_sequence"], minimum=1)
    events = batch["events"]
    require(1 <= len(events) <= 100 and last == first + len(events) - 1)
    # Refuse gaps and mixed old/new ranges. An entirely old range is only a
    # retry candidate: the future inbox must compare every durable receipt.
    require(first == committed + 1 or last <= committed)
    allowed = EVENT_TYPES | D66_EVENT_TYPES if expected[-1] == V2 else EVENT_TYPES
    seen = set()
    for seq, event in enumerate(events, first):
        _identity(event, expected)
        require(event["stream_id"] == stream
                and _sequence(event["stream_sequence"], minimum=1) == seq
                and event["event_type"] in allowed
                and event["event_id"] not in seen
                and _hash(event["payload"]) == event["payload_sha256"])
        seen.add(event["event_id"])
        for key in REVISIONS:
            if key in event:
                require(_sequence(event[key], minimum=1) ==
                        _sequence(event["payload"].get(key), minimum=1))


def parse_request(raw, *, endpoint, binding, desktop_stream, portal_stream,
                  desktop_committed, portal_high):
    """Validate closed schemas and relations, without touching either DB.

    A valid hello/exchange/ack remains just a parsed request. The caller must
    separately authenticate the live socket via D19, verify independent
    restore evidence, and check original deadlines, journal/dedup, and
    domain ownership under a writer lock. No watermark is advanced here.
    """
    try:
        require(type(binding) is Binding and endpoint in ENDPOINTS)
        binding.checked()
        desktop_stream, portal_stream = uuid(desktop_stream), uuid(portal_stream)
        require(desktop_stream != portal_stream)
        desktop_committed = _sequence(desktop_committed)
        portal_high = _sequence(portal_high)
        require(type(raw) is bytes and 0 < len(raw) <= MAX_BODY)
        message = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs,
                             parse_constant=_invalid_constant)
        require(type(message) is dict and _validator(binding.contract_version).is_valid(message)
                and message["endpoint"] == endpoint)
        expected = binding.identity()
        _identity(message, expected)
        body = message["body"]
        require(_hash(body) == message["payload_sha256"])
        if endpoint == "/v1/sync/hello":
            state = body["state"]
            require(_cursor(state["outbound"], desktop_stream) >= desktop_committed)
            _cursor(state["inbound"], portal_stream, portal_high)
            _sequence(state["guard"]["guard_revision"], minimum=1)
            _sequence(state["guard"]["commit_watermark"])
        elif endpoint == "/v1/sync/exchange":
            _cursor(body["receive_after"], portal_stream, portal_high)
            require(1 <= _sequence(body["max_events"], minimum=1) <= 100)
            if "batch" in body:
                _batch(body["batch"], expected, desktop_stream, desktop_committed)
            if "ack" in body:
                _ack_shape(body["ack"], portal_stream, binding.epoch_id, portal_high)
        else:
            _ack_shape(body["ack"], portal_stream, binding.epoch_id, portal_high)
        return message
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError,
            OverflowError, rfc8785.CanonicalizationError):
        raise AccessDenied() from None


def validate_portal_event(event, *, installation_id, peer_id, epoch_id, stream_id, contract_version='1.0.0'):
    """Validate a new P envelope before persistence, and again on read.

    The A05 event schema uses the closed, event-type-specific payload
    references. Schema validity alone neither establishes domain authority
    nor acknowledges delivery; those remain the dispatcher's responsibility.
    """
    try:
        require(type(event) is dict and event["event_type"] in P_EVENTS)
        _identity(event,(installation_id,peer_id,epoch_id,contract_version))
        require(installation_id != peer_id and event["stream_id"] == stream_id)
        _sequence(event["stream_sequence"],minimum=1)
        require(_hash(event["payload"]) == event["payload_sha256"])
        for key in REVISIONS:
            if key in event:
                require(_sequence(event[key],minimum=1) ==
                        _sequence(event["payload"].get(key),minimum=1))
        validator = _validator(contract_version).evolve(schema={"$ref":
            f"https://localterritorymanager.com/contracts/{directory(contract_version)}/messages.schema.json#/$defs/event"})
        require(validator.is_valid(event))
        if contract_version == V2 and event["event_type"] == "digital.return":
            p = event["payload"]
            require(not p["complete"] or p["completion_date"] <= p["return_date"])
        require(len(rfc8785.dumps(event)) <= MAX_BODY)
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError,
            OverflowError,rfc8785.CanonicalizationError):
        raise AccessDenied() from None


# D22 reads C64/C65's exact immutable envelopes, not a second journal.
_P_COLUMNS = ("event_id","contract_version","installation_id","peer_id",
              "security_epoch_id","operation_id","request_id","occurred_at",
              "stream_id","stream_sequence","event_type","payload_sha256")
_P_SOURCES = (("events","c64_outbox"),("c65_events","c65_outbox"))
_P_ROWS = " UNION ALL ".join(
    "SELECT "+",".join("e."+key for key in _P_COLUMNS)+
    ",o.envelope FROM "+table+" e LEFT JOIN "+outbox+
    " o ON o.event_id=e.event_id WHERE e.installation_id=?"
    for table,outbox in _P_SOURCES)


def portal_outbox_high(db, binding, stream):
    """Check complete journal coverage without writing delivery state.

    The caller checks D21's durable guard and journal_peer under its slot
    lock. This internal metadata check never authorizes envelope disclosure.
    """
    require(type(binding) is Binding and uuid(stream) == stream)
    binding.checked()
    identity = (binding.portal_id,binding.desktop_id,binding.epoch_id,stream)
    saved = db.execute("SELECT installation_id,peer_id,epoch_id,stream_id FROM c64_stream").fetchall()
    count,ids,seqs,low,high,covered = db.execute(
        "SELECT count(*),count(DISTINCT event_id),count(DISTINCT stream_sequence),"
        "coalesce(min(stream_sequence),0),coalesce(max(stream_sequence),0),"
        "count(envelope) FROM ("+_P_ROWS+")",
        (binding.portal_id,)*2).fetchone()
    outboxes = sum(db.execute("SELECT count(*) FROM "+outbox).fetchone()[0]
                   for _,outbox in _P_SOURCES)
    require(count == ids == seqs == high == covered == outboxes
            and low == (1 if high else 0)
            and (saved == [identity] if high else saved in ([],[identity])))
    return _sequence(high)


def read_portal_prefix(db, binding, stream, *, maximum, after=0):
    """Read the first unacknowledged prefix inside a D21 verified scope.

    D24's guarded dispatcher authorizes the cursor against its exact durable
    ACK journal. This reader never deletes history or advances a cursor.
    """
    require_sync_domain(db)
    require(db.in_transaction)
    maximum = _sequence(maximum,minimum=1)
    require(maximum <= 100)
    high = portal_outbox_high(db,binding,stream)
    after = _sequence(after)
    require(after <= high)
    if after == high:
        return None,False
    batch = dict(contract_version=binding.contract_version,
                 installation_id=binding.portal_id,peer_id=binding.desktop_id,
                 security_epoch_id=binding.epoch_id,stream_id=stream,
                 from_sequence=after+1,to_sequence=after,events=[])
    rows = db.execute("SELECT * FROM ("+_P_ROWS+") WHERE stream_sequence>? ORDER BY stream_sequence LIMIT ?",
                      (binding.portal_id,binding.portal_id,after,maximum))
    try:
        for seq,row in enumerate(rows,after+1):
            raw = row[-1]
            require(type(raw) is bytes and 0 < len(raw) <= MAX_BODY)
            event = json.loads(raw.decode("utf-8"),object_pairs_hook=_unique_pairs,
                               parse_constant=_invalid_constant)
            validate_portal_event(event,installation_id=binding.portal_id,
                                  peer_id=binding.desktop_id,epoch_id=binding.epoch_id,
                                  stream_id=stream,contract_version=binding.contract_version)
            require(rfc8785.dumps(event) == raw
                    and tuple(event[k] for k in _P_COLUMNS) == row[:-1]
                    and event["stream_sequence"] == seq)
            batch["events"].append(event)
            batch["to_sequence"] = seq
            # Reserve space for the response envelope and sync state.
            if len(rfc8785.dumps(batch)) > MAX_BODY-16384:
                batch["events"].pop()
                batch["to_sequence"] = seq-1
                require(bool(batch["events"]))
                break
        validator = _validator(binding.contract_version).evolve(schema={"$ref":
            f"https://localterritorymanager.com/contracts/{directory(binding.contract_version)}/messages.schema.json#/$defs/portalBatch"})
        require(bool(batch["events"]) and validator.is_valid(batch))
        return batch,batch["to_sequence"] < high
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError,
            OverflowError,rfc8785.CanonicalizationError):
        raise AccessDenied() from None
