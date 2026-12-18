"""G39 synthetic audit record format. No hooks, storage or HTTP access."""
from dataclasses import dataclass
import hmac
import json
import re
from uuid import UUID


_EVENTS = {
    "session.end": frozenset({"revoked", "expired", "signed_out"}),
    "peer.transport": frozenset({"verified", "denied", "unavailable"}),
    "passkey.verify": frozenset({"accepted", "denied"}),
}
_HEX = re.compile(r"[0-9a-f]{64}")
_MAX_UTC_SECONDS = 253402300799
_MAX_FIXTURE_RETENTION = 30 * 86400  # Not an operational retention policy.


class AuditRecordInvalid(ValueError):
    """Invalid or unverifiable data; never include row contents in the error."""


@dataclass(frozen=True)
class AuditRecord:
    event: str
    outcome: str
    utc_seconds: int
    actor_ref: str | None
    integrity: str


def _utc(value):
    if type(value) is not int or not 0 <= value <= _MAX_UTC_SECONDS:
        raise AuditRecordInvalid("Invalid audit time")
    return value


class TechnicalAudit:
    """Sign minimal entries within one installation using a dedicated secret.

    The caller must enforce trusted local access and provide an explicit
    fixture retention window. Individual edits are detectable; this record
    format alone cannot detect deletion, truncation or database rollback.
    """

    def __init__(self, *, key, retention_seconds, clock):
        if (type(key) is not bytes or len(key) != 32
                or type(retention_seconds) is not int
                or not 1 <= retention_seconds <= _MAX_FIXTURE_RETENTION
                or not callable(clock)):
            raise AuditRecordInvalid("Invalid audit configuration")
        self._key = key
        self._retention = retention_seconds
        self._clock = clock

    def _mac(self, purpose, payload):
        return hmac.digest(self._key, b"LTM/G39/v1/" + purpose + b"\0" + payload, "sha256").hex()

    def _record_mac(self, event, outcome, utc_seconds, actor_ref):
        if (type(event) is not str or event not in _EVENTS
                or type(outcome) is not str or outcome not in _EVENTS[event]
                or (actor_ref is not None
                    and (type(actor_ref) is not str or not _HEX.fullmatch(actor_ref)))):
            raise AuditRecordInvalid("Invalid audit metadata")
        wire = json.dumps([event, outcome, _utc(utc_seconds), actor_ref],
                          ensure_ascii=True, separators=(",", ":")).encode("ascii")
        return self._mac(b"record", wire)

    def issue(self, event, outcome, *, actor_id=None):
        # Only known internal identities are accepted, never user names,
        # addresses, session tokens or values from a failed login request.
        if actor_id is not None and type(actor_id) is not UUID:
            raise AuditRecordInvalid("Invalid audit actor")
        actor_ref = None if actor_id is None else self._mac(b"actor", actor_id.bytes)
        utc_seconds = _utc(self._clock())
        return AuditRecord(event, outcome, utc_seconds, actor_ref,
                           self._record_mac(event, outcome, utc_seconds, actor_ref))

    def verify_current(self, record):
        if (type(record) is not AuditRecord or type(record.integrity) is not str
                or not _HEX.fullmatch(record.integrity)):
            raise AuditRecordInvalid("Invalid audit record")
        expected = self._record_mac(record.event, record.outcome, record.utc_seconds, record.actor_ref)
        if not hmac.compare_digest(record.integrity, expected):
            raise AuditRecordInvalid("Audit integrity verification failed")
        age = _utc(self._clock()) - record.utc_seconds
        if not 0 <= age < self._retention:
            raise AuditRecordInvalid("Audit record outside retention window")
        return record
