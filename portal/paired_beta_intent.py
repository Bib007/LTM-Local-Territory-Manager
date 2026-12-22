"""Private admission for fictional card actions, not a V2 grant or dispatcher."""
import hashlib
from datetime import datetime, timezone

from . import content_profile as profile
from .access_policy import Session, require, uuid
from .card_delivery import ProtectedCardDelivery
from .content_transport import ProtectedResult, VerifiedEnvelope
from .contract_version import V1
from .paired_beta_read import PairedBetaRead
from .reservations import Reservations

_TABLE = "temp.ltm_paired_beta_intent"
_OPERATIONS = {"cards.claim": "available", "loans.return": "mine"}


class PairedBetaIntentAdmission:
    """Stage an exact V1 action in the owned login transaction.

    A row is neither permission to invoke the D21 writer nor proof of a
    Desktop change. Its in-memory lifetime deliberately cannot survive a
    login process restart. A separate verified dispatcher is still needed.
    """
    def __init__(self, view, db, *, login_instance, login_epoch, origin, clock):
        require(type(view) is PairedBetaRead and not db.in_transaction)
        self._view, self._db = view, db
        self._login_instance, self._login_epoch = uuid(login_instance), uuid(login_epoch)
        self._origin, self._clock = origin, clock
        db.execute(f"""CREATE TABLE {_TABLE} (
            operation_id TEXT PRIMARY KEY NOT NULL,
            request_id TEXT NOT NULL UNIQUE,
            idempotency_key TEXT NOT NULL UNIQUE,
            session_id TEXT NOT NULL,
            account_id TEXT NOT NULL,
            operation TEXT NOT NULL,
            body BLOB NOT NULL,
            digest TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            eligible_until REAL NOT NULL
        ) STRICT""")

    def _candidate(self, session, evidence):
        require(self._db.in_transaction and type(evidence) is VerifiedEnvelope
                and type(session) is Session and evidence.contract_version == V1
                and evidence.origin == self._origin and evidence.operation in _OPERATIONS
                and type(evidence.body) is bytes and 0 < len(evidence.body) <= 4096
                and hashlib.sha256(evidence.body).hexdigest() == evidence.payload_sha256
                and (evidence.installation_id, evidence.epoch_id, evidence.auth_revision)
                    == (session.installation_id, session.epoch_id, session.auth_revision))
        now = self._clock()
        require(type(now) is datetime and now.tzinfo is timezone.utc and evidence.issued_at <= now.timestamp()
                < evidence.expires_at <= evidence.issued_at + 60)
        require(profile.canonical(profile.loads(evidence.body)) == evidence.body)
        if evidence.operation == "cards.claim":
            fields = Reservations._claim_body(evidence.body)
            keys = ("card_id", "card_revision", "projection_revision", "generation")
        else:
            binding, fields, complete = ProtectedCardDelivery._return_body(evidence.body)
            require(binding["auth_revision"] == session.auth_revision and not complete)
            keys = ("card_id", "loan_id", "card_revision", "projection_revision", "loan_revision", "cycle_revision")
        parent = self._view._paired_session(session, login_instance=self._login_instance,
                                           login_epoch=self._login_epoch)
        inbox = self._view._checked_inbox()
        source = self._view.source
        original = min(source.check(), datetime.fromtimestamp(evidence.expires_at, timezone.utc))
        require(now < original)
        result = inbox.domain(_OPERATIONS[evidence.operation], connection=self._view.connection,
                              source=source, session=parent)
        rows = result["cards"] if evidence.operation == "cards.claim" else result["assignments"]
        if evidence.operation == "loans.return":
            require(all(row["loan_type"] == "digital" for row in rows))
        require(len(rows) == 1 and rows[0]["name"].startswith("TEST-D21-") and rows[0]["area"] == "")
        require(tuple(rows[0][key] for key in keys) == tuple(fields[key] for key in keys))
        require(self._clock() < original)
        return fields["idempotency_key"], original

    def stage(self, session, evidence, *, retry=False):
        """Called only beneath the original authenticated B62/B11 guard."""
        idem, original = self._candidate(session, evidence)
        values = (uuid(evidence.operation_id), uuid(evidence.request_id), idem, uuid(evidence.session_id),
                  session.account_id, evidence.operation, evidence.body, evidence.payload_sha256,
                  evidence.expires_at)
        self._db.execute(f"DELETE FROM {_TABLE} WHERE eligible_until<=?", (self._clock().timestamp(),))
        prior = self._db.execute(f"""SELECT * FROM {_TABLE}
            WHERE operation_id=? OR request_id=? OR idempotency_key=?""", values[:3]).fetchall()
        if prior:
            require(len(prior) == 1 and prior[0][:-1] == values)
            original = min(original, datetime.fromtimestamp(prior[0][-1], timezone.utc))
            stored = prior[0]
        else:
            require(not retry and self._db.execute(f"SELECT count(*) FROM {_TABLE}").fetchone()[0] < 16)
            stored = (*values, original.timestamp())
            self._db.execute(f"INSERT INTO {_TABLE} VALUES (?,?,?,?,?,?,?,?,?,?)", stored)

        def final():
            require(self._db.in_transaction and self._db.execute(
                f"SELECT * FROM {_TABLE} WHERE operation_id=?", values[:1]).fetchone() == stored)
            _, fresh = self._candidate(session, evidence)
            cutoff = min(original, fresh)
            require(self._clock() < cutoff)
            return cutoff

        return ProtectedResult({"status": "awaiting_verification", "operation_id": evidence.operation_id}, final)
