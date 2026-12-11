"""Synthetic JOSE experiment only; not a portal endpoint or production protocol."""
import base64
import hashlib
import json
import secrets
from threading import Lock

import rfc8785
from joserfc import jwe, jws
from joserfc.jwk import ECKey

ENC = ["ECDH-ES", "A256GCM"]
SIG = ["ES256"]
FIELDS = set("profile contract_version installation_id security_epoch_id sender_id recipient_id direction session_id request_id operation_id endpoint key_id issued_at expires_at nonce_id payload_sha256 payload".split())


def digest(data):
    return hashlib.sha256(rfc8785.dumps(data)).hexdigest()


def key():
    return ECKey.generate_key("P-256")


def public(k):
    return ECKey.import_key(k.as_dict(private=False))


def header(token, count):
    if not isinstance(token, str) or len(token) > 65536 or len(token.split(".")) != count:
        raise ValueError("invalid envelope")
    return json.loads(base64.urlsafe_b64decode(token.split(".")[0] + "==="))


def seal(message, signing, recipient, recipient_kid="enc-1"):
    signed = jws.serialize_compact({"alg": "ES256", "kid": message["key_id"]},
                                   rfc8785.dumps(message), signing, algorithms=SIG)
    return jwe.encrypt_compact({"alg": "ECDH-ES", "enc": "A256GCM", "kid": recipient_kid},
                               signed, recipient, algorithms=ENC)


def context(direction="browser_to_portal", session="synthetic-session", kid="sig-1"):
    sender, recipient = ("B", "P") if direction == "browser_to_portal" else ("P", "B")
    return dict(profile="jose-poc-v1", contract_version="1.0.0",
                installation_id="synthetic-installation", security_epoch_id="synthetic-epoch",
                sender_id=sender, recipient_id=recipient, direction=direction,
                session_id=session, endpoint="/exchange", key_id=kid)


def message(ctx, now=1000, payload=None):
    if payload is None:
        payload = {"card": "SYNTHETIC_CARD_CANARY", "error": "SYNTHETIC_ERROR_CANARY"}
    return dict(ctx, request_id=secrets.token_hex(16), operation_id=secrets.token_hex(16),
                issued_at=now, expires_at=now+30, nonce_id=secrets.token_hex(16),
                payload_sha256=digest(payload), payload=payload)


class Receiver:
    """Fixed trusted keys supplied out-of-band by test harness; RAM-only replay."""
    def __init__(self, decryption, signing, expected, recipient_kid="enc-1"):
        self.decryption = decryption
        self.signing = signing
        self.expected = expected
        self.recipient_kid = recipient_kid
        self.seen = set()
        self.requests = {}
        self.lock = Lock()
        self.revoked = False

    def open(self, token, now=1000):
        with self.lock:
            try:
                if self.revoked:
                    raise ValueError()
                h = header(token, 5)
                if set(h) != {"alg", "enc", "kid", "epk"} or (
                    h["alg"], h["enc"], h["kid"]) != ("ECDH-ES", "A256GCM", self.recipient_kid):
                    raise ValueError()
                if h["epk"].get("crv") != "P-256" or set(h["epk"]) != {"kty", "crv", "x", "y"}:
                    raise ValueError()
                inner = jwe.decrypt_compact(token, self.decryption, algorithms=ENC).plaintext.decode()
                if header(inner, 3) != {"alg": "ES256", "kid": self.expected["key_id"]}:
                    raise ValueError()
                obj = json.loads(jws.deserialize_compact(inner, self.signing, algorithms=SIG).payload)
                if set(obj) != FIELDS or any(obj[k] != v for k,v in self.expected.items()):
                    raise ValueError()
                if not (type(obj["issued_at"]) is int and type(obj["expires_at"]) is int
                        and obj["issued_at"] <= now < obj["expires_at"]
                        and 0 < obj["expires_at"]-obj["issued_at"] <= 30):
                    raise ValueError()
                if digest(obj["payload"]) != obj["payload_sha256"]:
                    raise ValueError()
                if any(not isinstance(obj[k],str) or not obj[k] for k in ("nonce_id","request_id","operation_id")):
                    raise ValueError()
                if obj["nonce_id"] in self.seen:
                    raise ValueError()
                if obj["request_id"] in self.requests:
                    # No domain commit in this experiment, so never claim idempotent success.
                    raise ValueError()
                self.seen.add(obj["nonce_id"])
                self.requests[obj["request_id"]] = obj["payload_sha256"]
                return obj
            except Exception:
                raise ValueError("DENIED") from None
