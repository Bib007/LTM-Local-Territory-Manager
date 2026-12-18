"""G39 synthetic audit records and SQLite journal. No runtime or HTTP hooks."""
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
        return self._issue_at(event, outcome, actor_id, _utc(self._clock()))

    def _issue_at(self, event, outcome, actor_id, utc_seconds):
        # Only known internal identities are accepted, never user names,
        # addresses, session tokens or values from a failed login request.
        if actor_id is not None and type(actor_id) is not UUID:
            raise AuditRecordInvalid("Invalid audit actor")
        actor_ref = None if actor_id is None else self._mac(b"actor", actor_id.bytes)
        return AuditRecord(event, outcome, utc_seconds, actor_ref,
                           self._record_mac(event, outcome, utc_seconds, actor_ref))

    def _verify_integrity(self, record):
        if (type(record) is not AuditRecord or type(record.integrity) is not str
                or not _HEX.fullmatch(record.integrity)):
            raise AuditRecordInvalid("Invalid audit record")
        expected = self._record_mac(record.event, record.outcome, record.utc_seconds, record.actor_ref)
        if not hmac.compare_digest(record.integrity, expected):
            raise AuditRecordInvalid("Audit integrity verification failed")

    def verify_current(self, record):
        self._verify_integrity(record)
        age = _utc(self._clock()) - record.utc_seconds
        if not 0 <= age < self._retention:
            raise AuditRecordInvalid("Audit record outside retention window")
        return record


# Explicitly installed by the synthetic fixture; no Portal migration or
# startup hook enables the journal. The connection is provided by its owner.
AUDIT_SCHEMA = """CREATE TABLE technical_audit_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    signed_state BLOB NOT NULL CHECK (length(signed_state) <= 65536),
    integrity TEXT NOT NULL CHECK (length(integrity) = 64)
)"""
_MAX_RECORDS = 256
_MAX_STATE_BYTES = 65536


class AuditJournal:
    """Bounded SQLite journal for trusted local fixture code only.

    The caller owns a single writer transaction and the database lifecycle.
    An authenticated snapshot detects row deletion/edit/truncation inside
    the current snapshot, not restoration of a complete old database.
    """

    def __init__(self, audit, *, stream_id):
        if type(audit) is not TechnicalAudit or type(stream_id) is not UUID:
            raise AuditRecordInvalid("Invalid audit journal configuration")
        self._audit = audit
        self._stream = stream_id.bytes

    def _seal(self, now, rows):
        blob = json.dumps([now, rows], ensure_ascii=True,
                          separators=(",", ":")).encode("ascii")
        if len(blob) > _MAX_STATE_BYTES:
            raise AuditRecordInvalid("Audit journal size limit")
        return blob, self._audit._mac(b"journal", self._stream + blob)

    @staticmethod
    def _require_transaction(db):
        if not db.in_transaction:
            raise AuditRecordInvalid("Audit journal requires an existing transaction")

    def initialize(self, db):
        """For a known new database only; never invoked by read/append."""
        self._require_transaction(db)
        now = _utc(self._audit._clock())
        db.execute("INSERT INTO technical_audit_state VALUES (1, ?, ?)", self._seal(now, []))

    def _load(self, db):
        self._require_transaction(db)
        entry = db.execute(
            "SELECT signed_state, integrity FROM technical_audit_state WHERE id = 1"
        ).fetchone()
        if entry is None:
            raise AuditRecordInvalid("Audit journal state is missing")
        blob, mac = entry
        if (type(blob) is not bytes or len(blob) > _MAX_STATE_BYTES
                or type(mac) is not str or not _HEX.fullmatch(mac)
                or not hmac.compare_digest(mac, self._audit._mac(b"journal", self._stream + blob))):
            raise AuditRecordInvalid("Audit journal integrity verification failed")
        try:
            state = json.loads(blob)
        except (ValueError, RecursionError):
            raise AuditRecordInvalid("Invalid audit journal encoding") from None
        if type(state) is not list or len(state) != 2:
            raise AuditRecordInvalid("Invalid audit journal state")
        previous, rows = state
        if type(rows) is not list or len(rows) > _MAX_RECORDS:
            raise AuditRecordInvalid("Invalid audit journal rows")
        now = _utc(self._audit._clock())
        if _utc(previous) > now:
            raise AuditRecordInvalid("Audit journal clock regressed")
        # Validate even expired entries before pruning or resealing the snapshot.
        current = []
        last_timestamp = 0
        for row in rows:
            if type(row) is not list or len(row) != 5:
                raise AuditRecordInvalid("Invalid audit journal row")
            record = AuditRecord(*row)
            self._audit._verify_integrity(record)
            if not last_timestamp <= record.utc_seconds <= previous:
                raise AuditRecordInvalid("Invalid audit journal chronology")
            last_timestamp = record.utc_seconds
            if now - record.utc_seconds < self._audit._retention:
                current.append(row)
        return now, current

    def _save(self, db, now, rows):
        updated = db.execute("UPDATE technical_audit_state SET signed_state = ?, integrity = ? WHERE id = 1",
                             self._seal(now, rows))
        if updated.rowcount != 1:
            raise AuditRecordInvalid("Audit journal state is missing")

    def current(self, db):
        _, rows = self._load(db)
        return tuple(AuditRecord(*row) for row in rows)

    def prune(self, db):
        now, rows = self._load(db)
        self._save(db, now, rows)

    def append(self, db, event, outcome, *, actor_id=None):
        now, rows = self._load(db)
        if len(rows) >= _MAX_RECORDS:
            raise AuditRecordInvalid("Audit journal capacity reached")
        record = self._audit._issue_at(event, outcome, actor_id, now)
        rows.append([record.event, record.outcome, record.utc_seconds, record.actor_ref, record.integrity])
        self._save(db, now, rows)
        return record
