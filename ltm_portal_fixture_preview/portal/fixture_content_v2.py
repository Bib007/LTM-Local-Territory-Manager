"""Private fixture V2 browser codec, not a route or an authority.

Selection is explicit in the trusted caller. No negotiation or conversion of
authenticated V1 material. The ordinary ContentTransport remains V1-only.
"""
import hmac
import re
from . import content_profile as p
from .config import DESKTOP_PORTS, PRIVATE_FIXTURE_RP

PROFILE = "ltm-content-fixture-v2"
VERSION = "2.0.0"
ENDPOINT = "/fixture/v2/content"
_OPERATIONS = frozenset(("bootstrap.begin", "bootstrap.confirm", "auth.options", "auth.complete",
    "auth.invitation.verify", "session.rotate", "session.logout", "cards.available", "cards.mine",
    "cards.detail", "cards.s12", "cards.claim", "loans.retain", "loans.return", "ib.entries"))
_ORIGIN = re.compile(r"https://" + re.escape(PRIVATE_FIXTURE_RP) + r":([1-9][0-9]{3,4})\Z")


def require_origin(origin):
    match = _ORIGIN.fullmatch(origin) if type(origin) is str else None
    p.require(match is not None)
    port = int(match[1])
    p.require(1024 <= port <= 65535 and port not in DESKTOP_PORTS)
    return origin


def validate_descriptor(descriptor, *, origin):
    p._validate_descriptor(descriptor, PROFILE, VERSION)
    p.require(descriptor["origin"] == require_origin(origin))
    return descriptor


def pinned_descriptor(descriptor, fingerprint, *, origin):
    validate_descriptor(descriptor, origin=origin)
    p.require(type(fingerprint) is str and p.HEX.fullmatch(fingerprint) is not None
              and hmac.compare_digest(p.digest(descriptor), fingerprint))
    return descriptor


def validate_message(obj, now, *, origin, direction):
    p._validate_message(obj, now, PROFILE, VERSION, ENDPOINT)
    p.require(direction in (p.B2P, p.P2B) and obj["direction"] == direction
              and obj["origin"] == require_origin(origin) and obj["operation"] in _OPERATIONS)
    return obj


def seal(obj, signer, recipient_jwk, now, *, origin, direction):
    return p._seal(obj, signer, recipient_jwk, now,
                   lambda message, at: validate_message(message, at, origin=origin, direction=direction))


def open_message(token, recipient, signer_jwk, now, *, origin, direction):
    parsed = p.decrypt(token, recipient)
    return parsed._verify(signer_jwk, now,
                          lambda message, at: validate_message(message, at, origin=origin, direction=direction))
