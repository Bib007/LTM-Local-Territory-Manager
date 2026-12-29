"""Private addressed return receipt: exact scope, minimal payload, no release authority."""
from hashlib import sha256
import hmac
import json

from .access_policy import positive, require, uuid
from .card_assignments import _pack
from .card_delivery import NORMAL_CARD_HISTORY_LIMIT
from .haos_targeted_reservation import encode_recipient_binding

_DOMAIN = b"ltm-haos-addressed-return-closure-v1\0"


def _digest(value):
    require(type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value))
    return value


def _message(*, target, desktop, challenge, return_event_digest, ack, stage="return"):
    require(type(desktop) is dict and desktop.keys() == {"digest", "revision"})
    require(type(ack) is dict and ack.keys() == {"stream_id", "security_epoch_id", "contiguous_sequence",
                                               "committed_watermark", "commit_id"})
    cursor = positive(ack["contiguous_sequence"])
    require((stage=="claim" and cursor==1
             or stage in ("return","surrender")
             and 2+int(stage=="surrender") <= cursor <= NORMAL_CARD_HISTORY_LIMIT-int(stage=="return"))
            and positive(ack["committed_watermark"]) == cursor
            and uuid(ack["security_epoch_id"]) == target.epoch_id)
    require(bool(uuid(ack["stream_id"])) and bool(uuid(ack["commit_id"])))
    return dict(desktop={"digest": _digest(desktop["digest"]), "revision": positive(desktop["revision"])},
                target_sha256=sha256(encode_recipient_binding(target)).hexdigest(),
                challenge=uuid(challenge),
                return_event_digest=_digest(return_event_digest), ack=dict(ack), stage=stage)


def _tag(message, key):
    require(type(key) is bytes and len(key) == 32)
    return hmac.digest(key, _DOMAIN + _pack(message), "sha256").hex()


def seal_addressed_return_receipt(*, key, **fields):
    """The Desktop adapter must first read the terminal receipt under its verified Store lock."""
    message = _message(**fields)
    return _pack({"body": message, "tag": _tag(message, key)})


def verify_addressed_return_receipt(raw, *, key, target, desktop, challenge, returned, stage="return"):
    """Compare against the current peer pointer and the Portal's own return record."""
    require(type(raw) is bytes and 0 < len(raw) <= 2048)
    try:
        packet = json.loads(raw)
    except (ValueError, UnicodeError):
        require(False)
    require(type(packet) is dict and packet.keys() == {"body", "tag"} and _pack(packet) == raw)
    claimed = packet["body"]
    expected = {"claim":"digital.claim","return":"digital.return","surrender":"reservation.surrender"}
    require(type(stage) is str and stage in expected and type(claimed) is dict and type(returned) is dict
            and returned.get("event_type") == expected[stage])
    body = _message(target=target, desktop=desktop, challenge=challenge,
                    return_event_digest=sha256(_pack(returned)).hexdigest(), ack=claimed.get("ack"), stage=stage)
    require(claimed == body and hmac.compare_digest(_digest(packet["tag"]), _tag(body, key)))
    ack = body["ack"]
    event = returned.get("payload")
    require(type(event) is dict and (event.get("card_id"), event.get("generation")) == (target.card_id,target.generation)
            and type(returned.get("stream_sequence")) is int
            and (returned.get("stream_id"), returned.get("security_epoch_id"), returned["stream_sequence"])
                == (ack["stream_id"], ack["security_epoch_id"], ack["contiguous_sequence"]))
    if stage=="claim":
        require((event.get("account_id"),event.get("publisher_id"))==(target.account_id,target.publisher_id))
    if stage=="surrender":
        require(event.get("handover_id")==target.handover_id and event.get("tombstone") is True)
    return ack
