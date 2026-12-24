"""B62 v1 JOSE codec. No routes, credentials, trust-on-first-use or fallback."""
import base64
import hashlib
import json
import re
from dataclasses import dataclass
from uuid import UUID

import rfc8785
from joserfc import jwe, jws
from joserfc.jwk import ECKey

PROFILE = "ltm-content-v1"
VERSION = "1.0.0"
ENDPOINT = "/v1/content"
LIMIT = 65536
PAYLOAD_LIMIT = 32768
TTL = 30
MAX_INT = 2**53 - 1
B2P, P2B = "browser_to_portal", "portal_to_browser"
FIELDS = frozenset("""profile contract_version origin installation_id security_epoch_id
 direction client_id client_signing_kid client_encryption_kid server_signing_kid
 server_encryption_kid sender_id recipient_id key_id session_id auth_revision
 endpoint operation operation_id request_id nonce_id reply_to issued_at expires_at
 csrf payload_sha256 payload""".split())
JWK_FIELDS = frozenset(("kty", "crv", "x", "y"))
DESCRIPTOR_FIELDS = frozenset(("profile", "contract_version", "origin", "installation_id",
    "security_epoch_id", "signing_jwk", "encryption_jwk", "signing_kid", "encryption_kid"))
B64 = re.compile(r"[A-Za-z0-9_-]+\Z")
HEX = re.compile(r"[0-9a-f]{64}\Z")
OP = re.compile(r"[a-z][a-z0-9.]{0,63}\Z")


class Denied(PermissionError):
    def __init__(self):
        super().__init__("DENIED")


def require(ok):
    if not ok:
        raise Denied()


def b64(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def unb64(value, size=None):
    require(type(value) is str and B64.fullmatch(value) is not None)
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        require(b64(raw) == value and (size is None or len(raw) == size))
        return raw
    except Exception:
        raise Denied() from None


def pairs(items):
    obj = {}
    for k, v in items:
        require(k not in obj)
        obj[k] = v
    return obj


def loads(raw):
    try:
        require(type(raw) is bytes and len(raw) <= LIMIT)
        return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                          parse_constant=lambda _: require(False))
    except Exception:
        raise Denied() from None


def canonical(obj):
    try:
        raw = rfc8785.dumps(obj)
        require(len(raw) <= LIMIT)
        return raw
    except Exception:
        raise Denied() from None


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def uuid(value, *, random=False):
    try:
        require(type(value) is str and str(UUID(value)) == value)
        if random:
            require(UUID(value).version == 4)
        return value
    except Exception:
        raise Denied() from None


def public_key(value):
    try:
        require(type(value) is dict and set(value) == JWK_FIELDS
                and value["kty"] == "EC" and value["crv"] == "P-256")
        unb64(value["x"], 32)
        unb64(value["y"], 32)
        return ECKey.import_key(value)
    except Exception:
        raise Denied() from None


def public_jwk(key):
    try:
        raw = key.as_dict(private=False)
        obj = {name: raw[name] for name in JWK_FIELDS}
        public_key(obj)
        return obj
    except Exception:
        raise Denied() from None


def kid(obj):
    public_key(obj)
    # RFC 7638: required EC members only, lexicographic JCS UTF-8, SHA-256.
    return b64(hashlib.sha256(canonical(obj)).digest())


def validate_descriptor(obj):
    return _validate_descriptor(obj, PROFILE, VERSION)


def _validate_descriptor(obj, profile, version):
    require(type(obj) is dict and set(obj) == DESCRIPTOR_FIELDS
            and obj["profile"] == profile and obj["contract_version"] == version)
    from .session_security import _origin
    _origin(obj["origin"])
    uuid(obj["installation_id"])
    uuid(obj["security_epoch_id"])
    require(obj["signing_kid"] == kid(obj["signing_jwk"])
            and obj["encryption_kid"] == kid(obj["encryption_jwk"])
            and obj["signing_kid"] != obj["encryption_kid"])
    return obj


def validate_message(obj, now):
    return _validate_message(obj, now, PROFILE, VERSION, ENDPOINT)


def _validate_message(obj, now, profile, version, endpoint):
    require(type(obj) is dict and set(obj) == FIELDS and obj["profile"] == profile
            and obj["contract_version"] == version and obj["endpoint"] == endpoint)
    require(obj["direction"] in (B2P, P2B))
    for k in ("installation_id", "security_epoch_id"):
        uuid(obj[k])
    for k in ("client_id", "request_id", "operation_id", "nonce_id"):
        uuid(obj[k], random=True)
    for k in ("client_signing_kid", "client_encryption_kid", "server_signing_kid",
              "server_encryption_kid", "key_id"):
        unb64(obj[k], 32)
    require(len({obj[k] for k in ("client_signing_kid", "client_encryption_kid",
                     "server_signing_kid", "server_encryption_kid")}) == 4)
    if obj["session_id"] is None:
        require(obj["operation"] == "bootstrap.begin" and obj["auth_revision"] is None)
    else:
        uuid(obj["session_id"])
        require(obj["operation"] != "bootstrap.begin")
    rev = obj["auth_revision"]
    require(rev is None or (type(rev) is int and 0 < rev <= MAX_INT))
    require(type(obj["operation"]) is str and OP.fullmatch(obj["operation"]) is not None)
    require(type(now) is int and type(obj["issued_at"]) is int and type(obj["expires_at"]) is int
            and 0 < obj["issued_at"] <= now < obj["expires_at"] <= MAX_INT
            and 0 < obj["expires_at"] - obj["issued_at"] <= TTL)
    require(type(obj["payload"]) is dict and len(canonical(obj["payload"])) <= PAYLOAD_LIMIT
            and type(obj["payload_sha256"]) is str and HEX.fullmatch(obj["payload_sha256"]) is not None
            and obj["payload_sha256"] == digest(obj["payload"]))
    if obj["direction"] == B2P:
        require((obj["sender_id"], obj["recipient_id"], obj["key_id"]) ==
                (obj["client_id"], obj["installation_id"], obj["client_signing_kid"])
                and obj["reply_to"] is None)
        if obj["session_id"] is None:
            require(obj["csrf"] is None)
        else:
            unb64(obj["csrf"], 32)
    else:
        require((obj["sender_id"], obj["recipient_id"], obj["key_id"]) ==
                (obj["installation_id"], obj["client_id"], obj["server_signing_kid"])
                and obj["csrf"] is None and type(obj["reply_to"]) is str
                and HEX.fullmatch(obj["reply_to"]) is not None)
    return obj


def segments(token, count):
    require(type(token) is str and 0 < len(token) <= LIMIT and token.isascii())
    parts = token.split(".")
    require(len(parts) == count)
    return parts


def outer_header(token):
    parts = segments(token, 5)
    require(parts[1] == "" and len(parts[0]) <= 2048)
    unb64(parts[2], 12)
    unb64(parts[3])
    unb64(parts[4], 16)
    h = loads(unb64(parts[0]))
    require(type(h) is dict and set(h) == {"alg", "enc", "kid", "epk"}
            and h["alg"] == "ECDH-ES" and h["enc"] == "A256GCM")
    unb64(h["kid"], 32)
    public_key(h["epk"])
    return h


@dataclass(frozen=True, repr=False)
class Parsed:
    # Not authenticated until verify() returns. Never dispatch peeked values.
    inner: str
    raw: bytes
    signing_kid: str

    def peek(self):
        return loads(self.raw)

    def verify(self, signer_jwk, now):
        return self._verify(signer_jwk, now, validate_message)

    def _verify(self, signer_jwk, now, validator):
        try:
            require(kid(signer_jwk) == self.signing_kid)
            verified = jws.deserialize_compact(self.inner, public_key(signer_jwk),
                                               algorithms=["ES256"]).payload
            require(verified == self.raw)
            obj = loads(verified)
            require(canonical(obj) == verified)
            validator(obj, now)
            require(obj["key_id"] == self.signing_kid)
            return obj
        except Exception:
            raise Denied() from None


def decrypt(token, recipient):
    try:
        require(outer_header(token)["kid"] == kid(public_jwk(recipient)))
        raw = jwe.decrypt_compact(token, recipient, algorithms=["ECDH-ES", "A256GCM"]).plaintext
        inner = raw.decode("ascii")
        parts = segments(inner, 3)
        require(len(parts[0]) <= 1024)
        h = loads(unb64(parts[0]))
        require(type(h) is dict and set(h) == {"alg", "kid"} and h["alg"] == "ES256")
        unb64(h["kid"], 32)
        unb64(parts[2], 64)
        return Parsed(inner, unb64(parts[1]), h["kid"])
    except Exception:
        raise Denied() from None


def seal(obj, signer, recipient_jwk, now):
    return _seal(obj, signer, recipient_jwk, now, validate_message)


def _seal(obj, signer, recipient_jwk, now, validator):
    try:
        validator(obj, now)
        require(obj["key_id"] == kid(public_jwk(signer)))
        expected = obj["server_encryption_kid"] if obj["direction"] == B2P else obj["client_encryption_kid"]
        require(kid(recipient_jwk) == expected)
        inner = jws.serialize_compact({"alg": "ES256", "kid": obj["key_id"]},
                                      canonical(obj), signer, algorithms=["ES256"])
        token = jwe.encrypt_compact({"alg": "ECDH-ES", "enc": "A256GCM", "kid": expected},
                                    inner, public_key(recipient_jwk), algorithms=["ECDH-ES", "A256GCM"])
        require(outer_header(token)["kid"] == expected)
        return token
    except Exception:
        raise Denied() from None


def response_fits(operation, payload):
    """Conservative size proof for a future authenticated P2B response.

    Account for both nested base64url encodings, the complete signed
    envelope, ES256's 64-byte signature, permitted header lengths, GCM's
    12-byte IV and 16-byte tag, and compact separators. Use maximum allowed
    origin JSON escaping, integer widths and fixed-length identifiers;
    independent of a particular browser key, clock or session. The actual
    seal/decrypt checks remain authoritative and unchanged.
    """
    def encoded(n):
        return (4 * n + 2) // 3

    try:
        require(operation in ("cards.detail", "cards.s12") and type(payload) is dict)
        require(len(canonical(payload)) <= PAYLOAD_LIMIT)
        uid, key = "0" * 36, "A" * 43
        # These are length placeholders, not a valid or transmitted envelope.
        # Each origin code point can take at most six JSON bytes (escape).
        message = dict(profile=PROFILE, contract_version=VERSION, origin="\x00" * 255,
            installation_id=uid, security_epoch_id=uid, direction=P2B,
            client_id=uid, client_signing_kid=key, client_encryption_kid=key,
            server_signing_kid=key, server_encryption_kid=key,
            sender_id=uid, recipient_id=uid, key_id=key, session_id=uid,
            auth_revision=MAX_INT, endpoint=ENDPOINT, operation=operation,
            operation_id=uid, request_id=uid, nonce_id=uid, reply_to="0"*64,
            issued_at=MAX_INT, expires_at=MAX_INT, csrf=None,
            payload_sha256="0"*64, payload=payload)
        require(set(message) == FIELDS)
        # Bound by existing parser header caps, not serialization assumptions.
        inner = 1024 + encoded(len(canonical(message))) + encoded(64) + 2
        outer = 2048 + encoded(12) + encoded(inner) + encoded(16) + 4
        return inner <= LIMIT and outer <= LIMIT
    except Denied:
        return False
