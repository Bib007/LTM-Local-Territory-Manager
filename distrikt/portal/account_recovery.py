"""C14 synthetic Desktop reset. No browser issuer, OTP, listener or delivery."""
import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone

from .access_policy import require, uuid
from .account_administration import MAX_REVISION
from .invitations import charge_account
from .session_security import Context, VerifiedBinding

TTL = 600


@dataclass(frozen=True)
class RecoveryDecision:
    """Normalized A05 payload plus verified envelope identity, time and CAS."""
    account_id: str
    publisher_id: str
    installation_id: str
    epoch_id: str
    expected_revision: int
    auth_revision: int
    recovery_id: str
    admin_verification_id: str
    purpose: str
    issued_at: int
    expires_at: int


def _digest(token):
    return hashlib.sha256(b"ltm2/c14/v1\0" + token.encode("ascii")).digest()


def _token_digest(body):
    require(type(body) is dict and set(body) == {"recovery_token"})
    token = body["recovery_token"]
    require(type(token) is str and re.fullmatch("[0-9a-f]{64}", token))
    return _digest(token)


def charge_recovery(db, payload, request_hash, now):
    """Only for confirmed B62 pre-auth, committed before the grant transaction."""
    require(db.in_transaction)
    row = db.execute("SELECT account_id FROM c14_grants WHERE token_hash=?",
                     (_token_digest(payload),)).fetchone()
    require(row is not None)
    charge_account(db, row[0], request_hash, now, recovery=True)


class AccountRecovery:
    def __init__(self, db, authority, *, verify_admin=None, clock=None, invitations=None):
        require(authority._db is db and (invitations is None or invitations.db is db))
        self.db = db
        self.authority = authority
        self.verify_admin = verify_admin
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.invitations = invitations

    def _deadline(self, d, proof):
        now = self.clock()
        require(now.tzinfo is timezone.utc and d.issued_at <= now.timestamp() < d.expires_at)
        require(proof.issued_at <= now < proof.expires_at)
        last = self.db.execute("SELECT last_utc_ms FROM b12_rate_state WHERE singleton=1").fetchone()
        require(last is None or int(now.timestamp()*1000) >= last[0])
        return min(datetime.fromtimestamp(d.expires_at, timezone.utc), proof.expires_at)

    def _check(self, d, *, issuing):
        require(self.db.in_transaction and type(d) is RecoveryDecision)
        require(d.purpose == "passkey_recovery" and self.authority._instance() ==
                (d.installation_id, d.epoch_id))
        require(all(type(v) is int for v in (d.expected_revision, d.auth_revision,
                                              d.issued_at, d.expires_at)))
        require(0 < d.expected_revision < d.auth_revision <= MAX_REVISION)
        require(0 < d.issued_at < d.expires_at <= d.issued_at + TTL)
        uuid(d.recovery_id)
        uuid(d.admin_verification_id)
        require(callable(self.verify_admin) and self.verify_admin(d) is True)
        a = self.authority.authorization(uuid(d.account_id))
        require(a is not None and a.publisher_id == uuid(d.publisher_id)
                and a.revision == (d.expected_revision if issuing else d.auth_revision))
        self._deadline(d, a.freshness)
        return a.freshness

    def authorize(self, transport, decision):
        """Trusted server only. Serialize with B11 and return only after commit."""
        from .content_transport import ContentTransport
        require(type(transport) is ContentTransport and transport._db is self.db
                and transport._b11._authority is self.authority and callable(transport._auth_revoke))
        with transport._b11._transaction(None, transport._origin):
            token = self._authorize_locked(decision, transport._auth_revoke)
        return token

    def _authorize_locked(self, d, revoke):
        db = self.db
        require(db.in_transaction and db.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
        proof = self._check(d, issuing=True)
        require(db.execute("""INSERT INTO c14_decisions VALUES(?,?)
            ON CONFLICT DO NOTHING""", (d.recovery_id, d.admin_verification_id)).rowcount == 1)
        # Only advance the revision. No role, group, enabled or deny changes.
        require(db.execute("""UPDATE accounts SET auth_revision=? WHERE account_id=?
            AND publisher_id=? AND auth_revision=? AND enabled=1""",
            (d.auth_revision, d.account_id, d.publisher_id, d.expected_revision)).rowcount == 1)
        # Assertion challenges belong to pre_auth sessions with no account_id.
        db.execute("""DELETE FROM temp.b62_bindings WHERE session_id IN
            (SELECT session_id FROM temp.b12_challenges WHERE account_id=?)""", (d.account_id,))
        db.execute("""DELETE FROM temp.b11_sessions WHERE session_id IN
            (SELECT session_id FROM temp.b12_challenges WHERE account_id=?)""", (d.account_id,))
        revoke(d.account_id)
        # Invalidate pending invitations while retaining their sequence and budget.
        db.execute("""UPDATE c13_invitations SET token_hash=NULL,redemption_hash=?
            WHERE account_id=? AND token_hash IS NOT NULL""",
            (hashlib.sha256(b"c14-cancel:" + d.recovery_id.encode()).digest(), d.account_id))
        token = secrets.token_hex(32)
        db.execute("""INSERT INTO c14_grants VALUES(:account_id,:publisher_id,:installation_id,
            :epoch_id,:expected_revision,:auth_revision,:recovery_id,:purpose,:issued_at,
            :expires_at,:digest,NULL)
            ON CONFLICT(account_id) DO UPDATE SET publisher_id=excluded.publisher_id,
            installation_id=excluded.installation_id,epoch_id=excluded.epoch_id,
            expected_revision=excluded.expected_revision,auth_revision=excluded.auth_revision,
            recovery_id=excluded.recovery_id,purpose=excluded.purpose,issued_at=excluded.issued_at,
            expires_at=excluded.expires_at,token_hash=excluded.token_hash,redemption_hash=NULL""",
            dict(vars(d), digest=_digest(token)))
        if db.execute("PRAGMA user_version").fetchone()[0] >= 9:
            db.execute("DELETE FROM c15_codes WHERE account_id=?", (d.account_id,))
        self._deadline(d, proof)
        return token

    def verify_grant(self, ctx, evidence):
        """B12 after its _context check. Never a stand-alone authentication API."""
        from . import content_profile as p
        from .content_transport import VerifiedEnvelope
        require(self.db.in_transaction and type(ctx) is Context and ctx.kind == "pre_auth")
        require(type(evidence) is VerifiedEnvelope)
        if evidence.operation == "auth.invitation.verify" and self.invitations is not None:
            return self.invitations.verify_grant(ctx, evidence)
        require(evidence.operation == "auth.recover" and
                (ctx.session_id, ctx.installation_id, ctx.epoch_id, ctx.revision) ==
                (evidence.session_id, evidence.installation_id, evidence.epoch_id,
                 evidence.auth_revision))
        return self._consume(ctx, evidence, _token_digest(p.loads(evidence.body)))

    def _consume(self, ctx, evidence, digest):
        row = self.db.execute("""SELECT g.account_id,g.publisher_id,g.installation_id,
            g.epoch_id,g.expected_revision,g.auth_revision,g.recovery_id,d.admin_verification_id,
            g.purpose,g.issued_at,g.expires_at FROM c14_grants g
            JOIN c14_decisions d USING(recovery_id) JOIN c14_attempts a USING(account_id)
            WHERE g.token_hash=? AND a.request_hash=?""", (digest,evidence.request_hash)).fetchone()
        require(row is not None)
        d = RecoveryDecision(*row)
        require((d.installation_id, d.epoch_id) == (ctx.installation_id, ctx.epoch_id))
        proof = self._check(d, issuing=False)
        # Signed request hash includes the B62 client, keys, session and purpose.
        require(self.db.execute("""UPDATE c14_grants SET token_hash=NULL,redemption_hash=?
            WHERE account_id=? AND token_hash=? AND auth_revision=?""",
            (evidence.request_hash,d.account_id,digest,d.auth_revision)).rowcount == 1)
        return VerifiedBinding(d.account_id,d.publisher_id,d.installation_id,d.epoch_id,
                               d.auth_revision,expires_at=self._deadline(d, proof))
