"""C13 internal Desktop decision -> B12 verifier. No listener or mail sender."""
import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone

from .access_policy import require, uuid
from .domain_guard import marked, require_domain
from .session_security import VerifiedBinding

PURPOSE = "auth.invitation.verify"
TTL = 600
ATTEMPT_LIMIT = 5
ATTEMPT_WINDOW = 600


@dataclass(frozen=True)
class Decision:
    account_id: str
    publisher_id: str
    installation_id: str
    epoch_id: str
    revision: int
    purpose: str
    sequence: int
    issued: int
    expires: int


def _digest(token):
    return hashlib.sha256(b"ltm2/c13/v1\0" + token.encode("ascii")).digest()


def _token_digest(body):
    require(type(body) is dict and set(body) == {"invitation_token"})
    token = body["invitation_token"]
    require(type(token) is str and re.fullmatch("[0-9a-f]{64}", token))
    return _digest(token)


def charge_invitation(db, payload, request_hash, now):
    """B62 only, after signature and key confirmation, before replay/domain TX."""
    require(db.in_transaction)
    digest = _token_digest(payload)
    row = db.execute("SELECT account_id FROM c13_invitations WHERE token_hash=?",
                     (digest,)).fetchone()
    require(row is not None)
    charge_account(db, row[0], request_hash, now, recovery=False)


def charge_account(db, account, request_hash, now, *, recovery):
    """One bounded sliding window per account and server-selected purpose."""
    require(db.in_transaction)
    if recovery:
        purge = "DELETE FROM c14_attempts WHERE account_id=? AND attempted_at<=?"
        stats = "SELECT count(*),max(attempted_at) FROM c14_attempts WHERE account_id=?"
        insert = "INSERT INTO c14_attempts VALUES(?,?,?) ON CONFLICT(account_id,request_hash) DO NOTHING"
    else:
        purge = "DELETE FROM c13_attempts WHERE account_id=? AND attempted_at<=?"
        stats = "SELECT count(*),max(attempted_at) FROM c13_attempts WHERE account_id=?"
        insert = "INSERT INTO c13_attempts VALUES(?,?,?) ON CONFLICT(account_id,request_hash) DO NOTHING"
    db.execute(purge, (account, now - ATTEMPT_WINDOW))
    count, latest = db.execute(stats, (account,)).fetchone()
    require(count < ATTEMPT_LIMIT and (latest is None or latest <= now))
    # A replay of the exact signed envelope cannot spend a second slot.
    require(db.execute(insert, (account, now, request_hash)).rowcount == 1)


def invitation_credentials_clear(db, account_id, revision, *, allow_revoked_replacement=False):
    """Existing keys are allowed only as irrevocable older tombstones."""
    require(type(allow_revoked_replacement) is bool)
    return db.execute("""SELECT 1 FROM b12_credentials WHERE account_id=?
        AND NOT (?=1 AND revoked=1 AND revision<?) LIMIT 1""",
        (account_id,int(allow_revoked_replacement),revision)).fetchone() is None


class Invitations:
    """One owned connection, as in B11. Serialize issuance with service access.

    verify_admin must authenticate the exact current Desktop decision, including
    its monotone per-account sequence. Never accept a role or flag from B.
    """

    def __init__(self, db, authority, *, verify_admin=None, clock=None, allow_revoked_replacement=False):
        require(authority._db is db)
        self.db = db
        self.authority = authority
        self.verify_admin = verify_admin
        require(type(allow_revoked_replacement) is bool)
        self._allow_revoked_replacement = allow_revoked_replacement
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _authorize(self, d):
        require(self.db.in_transaction and type(d) is Decision and d.purpose == PURPOSE)
        require(all(type(x) is int and 0 < x < 2**63 for x in
                    (d.sequence, d.revision, d.issued, d.expires)))
        require(d.issued < d.expires <= d.issued + TTL)
        require(self.authority._instance() == (d.installation_id, d.epoch_id))
        require(callable(self.verify_admin) and self.verify_admin(d) is True)
        a = self.authority.authorization(uuid(d.account_id))
        require(a is not None and (a.publisher_id, a.revision) == (uuid(d.publisher_id), d.revision))
        require(invitation_credentials_clear(self.db,d.account_id,d.revision,
                                              allow_revoked_replacement=self._allow_revoked_replacement))
        now = self.clock()
        require(now.tzinfo is timezone.utc and d.issued <= now.timestamp() < d.expires)
        require(a.freshness.issued_at <= now < a.freshness.expires_at)
        last = self.db.execute("SELECT last_utc_ms FROM b12_rate_state WHERE singleton=1").fetchone()
        require(last is None or int(now.timestamp()*1000) >= last[0])
        return min(datetime.fromtimestamp(d.expires, timezone.utc), a.freshness.expires_at)

    def issue(self, decision):
        """Desktop-only. Return the secret once, strictly after successful commit."""
        db = self.db
        require(not db.in_transaction and db.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
        db.execute("BEGIN IMMEDIATE")
        try:
            require(not marked(db))
            token, _ = self._issue_locked(decision)
            require(not marked(db))
            db.execute("COMMIT")
            return token
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise

    def _issue_locked(self, decision, *, replace_revoked=False):
        """For the exact owned commit coordinator; never returns a wire response."""
        db = self.db
        require_domain(db)
        deadline = self._authorize(decision)
        require(type(replace_revoked) is bool and (not replace_revoked or self._allow_revoked_replacement))
        # Do not overlap a live reset or its recovery_only session.
        if db.execute("PRAGMA user_version").fetchone()[0] >= 8:
            require(db.execute("""SELECT 1 FROM c14_grants
                WHERE account_id=? AND expires_at>?""",
                (decision.account_id, decision.issued)).fetchone() is None)
        token = secrets.token_hex(32)
        # Supersede unused invitations. Never overlap a redeemed B11 grant.
        changed = db.execute("""INSERT INTO c13_invitations VALUES
            (:account_id,:publisher_id,:installation_id,:epoch_id,:revision,
             :purpose,:sequence,:issued,:expires,:digest,NULL)
            ON CONFLICT(account_id) DO UPDATE SET
                publisher_id=excluded.publisher_id, installation_id=excluded.installation_id,
                epoch_id=excluded.epoch_id, revision=excluded.revision,
                purpose=excluded.purpose, sequence=excluded.sequence, issued=excluded.issued,
                expires=excluded.expires, token_hash=excluded.token_hash, redemption_hash=NULL
            WHERE excluded.sequence>sequence AND excluded.issued>=issued
              AND (redemption_hash IS NULL OR excluded.issued>=expires
                   OR (:replace_revoked=1 AND excluded.revision>revision))""",
            dict(vars(decision), digest=_digest(token), replace_revoked=int(replace_revoked))).rowcount
        require(changed == 1)
        if db.execute("PRAGMA user_version").fetchone()[0] >= 9:
            db.execute("DELETE FROM c15_codes WHERE account_id=?", (decision.account_id,))
        return token, deadline

    def verify_grant(self, ctx, evidence):
        """Only from PasskeyAuth.recover after _context and committed charge."""
        from . import content_profile as p
        from .content_transport import VerifiedEnvelope
        from .session_security import Context

        require(self.db.in_transaction and type(ctx) is Context and ctx.kind == "pre_auth")
        require(type(evidence) is VerifiedEnvelope and evidence.operation == PURPOSE)
        require((ctx.session_id, ctx.installation_id, ctx.epoch_id, ctx.revision) ==
                (evidence.session_id, evidence.installation_id, evidence.epoch_id,
                 evidence.auth_revision))
        body = p.loads(evidence.body)
        return self._consume(ctx, evidence, _token_digest(body))

    def _consume(self, ctx, evidence, digest):
        from . import content_profile as p
        row = self.db.execute("""SELECT account_id,publisher_id,installation_id,epoch_id,
            revision,purpose,sequence,issued,expires FROM c13_invitations
            WHERE token_hash=? AND redemption_hash IS NULL""", (digest,)).fetchone()
        require(row is not None)
        d = Decision(*row)
        require(self.db.execute("""SELECT 1 FROM c13_attempts
            WHERE account_id=? AND request_hash=?""",
            (d.account_id, evidence.request_hash)).fetchone() is not None)
        deadline = self._authorize(d)
        require((d.installation_id, d.epoch_id) == (ctx.installation_id, ctx.epoch_id))
        # Bind at first use. B62 rotates the session and carries both confirmed
        # client keys forward in this transaction. Store no live client material.
        binding = hashlib.sha256(p.canonical(dict(
            decision={k: str(v) for k, v in vars(d).items()}, session=ctx.session_id, client=evidence.client_id,
            signing=evidence.signing_kid, encryption=evidence.encryption_kid,
            origin=evidence.origin, request=evidence.request_hash))).digest()
        require(self.db.execute("""UPDATE c13_invitations SET token_hash=NULL,redemption_hash=?
            WHERE account_id=? AND token_hash=? AND redemption_hash IS NULL""",
            (binding, d.account_id, digest)).rowcount == 1)
        return VerifiedBinding(d.account_id, d.publisher_id, d.installation_id,
                               d.epoch_id, d.revision, expires_at=deadline)


DEVICE_INVITATION = "auth.device.invitation.verify"
DEVICE_INVITATION_COMPLETE = "auth.device.invitation.complete"
MAX_DEVICE_INVITATIONS = 3
DEVICE_CLAIM_TTL = 90

DEVICE_INVITATION_SCHEMA = """CREATE TABLE device_invitations (
    account_id TEXT NOT NULL REFERENCES accounts(account_id),
    publisher_id TEXT NOT NULL, installation_id TEXT NOT NULL, epoch_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>0), purpose TEXT NOT NULL,
    sequence INTEGER NOT NULL CHECK(sequence>0),
    issued INTEGER NOT NULL CHECK(issued>0), expires INTEGER NOT NULL CHECK(expires>issued),
    role TEXT NOT NULL, group_id TEXT NOT NULL,
    token_hash BLOB UNIQUE CHECK(token_hash IS NULL OR length(token_hash)=32),
    claim_binding BLOB UNIQUE CHECK(claim_binding IS NULL OR length(claim_binding)=32),
    claim_until INTEGER, consumed INTEGER NOT NULL DEFAULT 0 CHECK(consumed IN (0,1)),
    PRIMARY KEY (account_id,sequence),
    CHECK((claim_binding IS NULL)=(claim_until IS NULL)),
    CHECK(token_hash IS NULL OR (claim_binding IS NULL AND consumed=0)),
    CHECK(consumed=0 OR token_hash IS NULL)
) STRICT"""

DEVICE_ATTEMPTS_SCHEMA = """CREATE TABLE device_invitation_attempts (
    account_id TEXT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    attempted_at INTEGER NOT NULL CHECK(attempted_at>0),
    request_hash TEXT NOT NULL CHECK(length(request_hash)=64),
    PRIMARY KEY(account_id,request_hash)
) STRICT"""

_DEVICE_COLUMNS = ("account_id,publisher_id,installation_id,epoch_id,revision,"
                   "purpose,sequence,issued,expires")


def _exact_table(db,name,schema):
    row=db.execute("SELECT sql FROM sqlite_schema WHERE name=? AND type='table'",(name,)).fetchone()
    require(row is None or row==(schema,))
    return row is not None


def device_invitation_table(db):
    return _exact_table(db,"device_invitations",DEVICE_INVITATION_SCHEMA)


def device_attempt_table(db):
    return _exact_table(db,"device_invitation_attempts",DEVICE_ATTEMPTS_SCHEMA)


def _device_token_digest(token):
    require(type(token) is str and re.fullmatch("[0-9a-f]{64}",token) is not None)
    return hashlib.sha256(b"ltm2/additional-device/v1\0"+token.encode("ascii")).digest()


def lookup_device_invitation(db, *, payload=None, binding=None):
    """Select a candidate; this is never an access decision."""
    require(db.in_transaction and (payload is None)!=(binding is None) and device_invitation_table(db))
    if binding is None:
        require(type(payload) is dict and payload.keys()=={"account_id","invitation_token"})
        key,value="token_hash",_device_token_digest(payload["invitation_token"])
    else:
        require(type(binding) is bytes and len(binding)==32)
        key,value="claim_binding",binding
    row=db.execute(f"""SELECT {_DEVICE_COLUMNS} FROM device_invitations
                       WHERE {key}=? AND consumed=0""",(value,)).fetchone()
    require(row is not None and (payload is None or row[0]==uuid(payload["account_id"])))
    return Decision(*row)


def charge_device_invitation(db,payload,request_hash,now):
    """Only for the confirmed signed browser envelope, before its writer transaction."""
    decision=lookup_device_invitation(db,payload=payload)
    require(device_attempt_table(db))
    account=decision.account_id
    db.execute("DELETE FROM device_invitation_attempts WHERE account_id=? AND attempted_at<=?",
               (account,now-ATTEMPT_WINDOW))
    count,latest=db.execute("SELECT count(*),max(attempted_at) FROM device_invitation_attempts WHERE account_id=?",
                            (account,)).fetchone()
    require(count<ATTEMPT_LIMIT and (latest is None or latest<=now))
    require(db.execute("""INSERT INTO device_invitation_attempts VALUES(?,?,?)
                ON CONFLICT(account_id,request_hash) DO NOTHING""",(account,now,request_hash)).rowcount==1)


class DeviceInvitations:
    """Additive, registration-only tickets for an existing account.

    Only the owned, witnessed account writer may call these operations.
    A token is not an active login, an account reset or ordinary recovery.
    """
    def __init__(self,db,authority,*,verify_decision,clock=None):
        require(authority._db is db and callable(verify_decision))
        self.db=db
        self.authority=authority
        self.verify_decision=verify_decision
        self.clock=clock or (lambda:datetime.now(timezone.utc))

    def _checked(self,d):
        require(self.db.in_transaction)
        require_domain(self.db)
        require(type(d) is Decision and d.purpose==DEVICE_INVITATION)
        require(all(type(x) is int and 0<x<2**53 for x in (d.sequence,d.revision,d.issued,d.expires))
                and d.issued<d.expires<=d.issued+TTL)
        require(self.authority._instance()==(d.installation_id,d.epoch_id))
        auth=self.authority.authorization(uuid(d.account_id))
        require(auth is not None and auth.enabled is True and auth.local_deny is False
                and (auth.publisher_id,auth.revision)==(uuid(d.publisher_id),d.revision))
        now=self.clock()
        require(type(now) is datetime and now.tzinfo is timezone.utc and d.issued<=now.timestamp()<d.expires
                and auth.freshness.issued_at<=now<auth.freshness.expires_at and self.verify_decision(d) is True)
        deadline=min(d.expires,int(auth.freshness.expires_at.timestamp()))
        require(now.timestamp()<deadline)
        return now.timestamp(),deadline,auth

    def preflight_issue(self,decision):
        """Check expected capacity and stale receipts before taking a version hold."""
        from .passkey_auth import MAX_CREDENTIALS, MAX_TOTAL

        now,_,auth=self._checked(decision)
        count=0
        if device_invitation_table(self.db):
            prior=self.db.execute("""SELECT sequence,issued FROM device_invitations WHERE account_id=?
                                     ORDER BY sequence DESC LIMIT 1""",(decision.account_id,)).fetchone()
            require(prior is None or (decision.sequence>prior[0] and decision.issued>=prior[1]))
            count,=self.db.execute("""SELECT count(*) FROM device_invitations
                WHERE account_id=? AND revision=? AND expires>? AND consumed=0
                  AND (token_hash IS NOT NULL OR claim_until>?)""",
                (decision.account_id,decision.revision,now,now)).fetchone()
        occupied,=self.db.execute("SELECT count(*) FROM b12_credentials WHERE account_id=?",
                                  (decision.account_id,)).fetchone()
        total,=self.db.execute("SELECT count(*) FROM b12_credentials").fetchone()
        require(count<MAX_DEVICE_INVITATIONS and occupied+count<MAX_CREDENTIALS and total<MAX_TOTAL)
        return now,auth

    def issue_locked(self,decision):
        now,auth=self.preflight_issue(decision)
        require(device_invitation_table(self.db))
        token=secrets.token_hex(32)
        self.db.execute(f"""INSERT INTO device_invitations({_DEVICE_COLUMNS},role,group_id,token_hash)
            VALUES(:account_id,:publisher_id,:installation_id,:epoch_id,:revision,:purpose,:sequence,
                   :issued,:expires,:role,:group_id,:token_hash)""",
            dict(vars(decision),role=auth.role,group_id=uuid(auth.group_id),token_hash=_device_token_digest(token)))
        # Retain the newest receipt as a monotonic floor even after expiry.
        self.db.execute("""DELETE FROM device_invitations WHERE account_id=? AND sequence<?
            AND (revision<? OR expires<=? OR consumed=1 OR claim_until<=?)""",
            (decision.account_id,decision.sequence,decision.revision,now,now))
        return token

    def claim_locked(self,token,*,account_id,binding,installation_id,epoch_id):
        """Bind one code to one already verified pre-auth browser context."""
        require(type(binding) is bytes and len(binding)==32)
        decision=lookup_device_invitation(self.db,payload={"account_id":account_id,"invitation_token":token})
        now,deadline,auth=self._checked(decision)
        digest=_device_token_digest(token)
        scope=self.db.execute("SELECT role,group_id FROM device_invitations WHERE token_hash=?",(digest,)).fetchone()
        require(scope==(auth.role,auth.group_id) and (installation_id,epoch_id)==(decision.installation_id,decision.epoch_id))
        until=min(deadline,int(now)+DEVICE_CLAIM_TTL)
        require(now<until and self.db.execute("SELECT 1 FROM device_invitations WHERE claim_binding=?",
                                             (binding,)).fetchone() is None)
        require(self.db.execute("""UPDATE device_invitations SET token_hash=NULL,claim_binding=?,claim_until=?
            WHERE token_hash=? AND consumed=0""",(binding,until,digest)).rowcount==1)
        return decision,until

    def pending_locked(self,*,binding):
        decision=lookup_device_invitation(self.db,binding=binding)
        now,deadline,auth=self._checked(decision)
        row=self.db.execute("SELECT role,group_id,claim_until FROM device_invitations WHERE claim_binding=?",
                            (binding,)).fetchone()
        require(row is not None and row[:2]==(auth.role,auth.group_id))
        until=min(row[2],deadline)
        require(now<until)
        return decision,until

    def complete_locked(self,decision,*,binding):
        checked,_=self.pending_locked(binding=binding)
        require(checked==decision)
        require(self.db.execute("UPDATE device_invitations SET consumed=1 WHERE claim_binding=? AND consumed=0",
                                (binding,)).rowcount==1)
