"""D21 read-only A05 preflight; neither authentication nor domain intake.

The expected binding, stream IDs and watermarks must come from local trusted
state. Parsing a valid message does NOT prove a guard, a freeze, an ACK, or
an event commit. This module is deliberately not mounted in D19 or the
browser service; G41 and the transactional receiver are still required.
"""
import hashlib
import json

import rfc8785

from .access_policy import AccessDenied, require, uuid
from .peer_listener import MAX_BODY, _invalid_constant, _unique_pairs, _validator
from .peer_pairing import Binding

ENDPOINTS = frozenset(("/v1/sync/hello", "/v1/sync/exchange", "/v1/sync/ack"))
EVENT_TYPES = frozenset(("reservation.freeze", "card.projection.upsert",
                         "reservation.grant", "physical.loan.project",
                         "projection.invalidate"))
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
    seen = set()
    for seq, event in enumerate(events, first):
        _identity(event, expected)
        require(event["stream_id"] == stream
                and _sequence(event["stream_sequence"], minimum=1) == seq
                and event["event_type"] in EVENT_TYPES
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
        require(type(message) is dict and _validator().is_valid(message)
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
