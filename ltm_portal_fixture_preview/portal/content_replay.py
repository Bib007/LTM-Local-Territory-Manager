"""B62 durable replay journal. Only callable inside the B11 writer transaction.

The domain result journal is owned by the trusted route, not this transport.
No auth payload, OTP verifier, key material, ciphertext or response body is stored.
"""
import sqlite3

from .content_profile import Denied, digest, require

MAX_RECORDS = 100000  # synthetic cap: fail closed; retention policy is not approved.


class ReplayJournal:
    def __init__(self, db):
        self.db = db

    def _transaction(self):
        require(self.db.in_transaction)

    def _space(self, table):
        require(self.db.execute("SELECT count(*) FROM " + table).fetchone()[0] < MAX_RECORDS)

    def reserve(self, message):
        self._transaction()
        self._space("b62_nonces")
        scope = [message[k] for k in ("installation_id", "security_epoch_id",
                                      "client_id", "session_id")]
        try:
            self.db.execute("INSERT INTO b62_nonces VALUES (?,?)",
                            (digest(scope + [message["nonce_id"]]), message["expires_at"]))
        except sqlite3.IntegrityError:
            raise Denied() from None

    def bootstrap(self, message):
        # One-use auth request AND operation identities, including fresh-nonce retries.
        # No digest of invitation/OTP or challenge body is persisted.
        self._transaction()
        self._space("b62_auth_requests")
        scope = [message[k] for k in ("installation_id", "security_epoch_id",
                                      "client_id", "session_id")]
        try:
            self.db.execute("INSERT INTO b62_auth_requests VALUES (?,?)",
                            (digest(scope + [message["request_id"]]),
                             digest(scope + [message["operation_id"]])))
        except sqlite3.IntegrityError:
            raise Denied() from None

    def domain(self, ctx, message, idempotency_key):
        """Return True only for an exact logical retry; never dispatch it again.

        Must run after B11 current authority validation. The route's receipt
        reader must independently revalidate the current object/field scope.
        """
        self._transaction()
        scope = [ctx.installation_id, ctx.epoch_id, ctx.account_id]
        request = digest(scope + [message["request_id"]])
        operation = digest(scope + [message["operation_id"]])
        idem = digest(scope + [idempotency_key]) if idempotency_key is not None else None
        fingerprint = digest([message["operation"], message["payload_sha256"],
                              message["operation_id"], idempotency_key, ctx.revision])
        row = self.db.execute("SELECT operation_hash,idempotency_hash,fingerprint FROM b62_domain_requests "
                              "WHERE request_hash=?", (request,)).fetchone()
        if row is not None:
            require(row == (operation, idem, fingerprint))
            return True
        self._space("b62_domain_requests")
        try:
            self.db.execute("INSERT INTO b62_domain_requests VALUES (?,?,?,?)",
                            (request, operation, idem, fingerprint))
        except sqlite3.IntegrityError:
            raise Denied() from None
        return False
