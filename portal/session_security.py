"""B11 internal session boundary; no HTTP routes, passkey or crypto verifier.

One owned SQLite connection per service lifetime. TEMP state is memory-only
and shares the domain transaction; never serialize it or the process key.
All injected adapters are trusted server code, not browser-supplied callbacks.
"""
import hashlib
import hmac
import re
import secrets
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from math import isfinite
from urllib.parse import urlsplit
from uuid import uuid4

from .access_policy import AccessDenied, AccessPolicy, Session, require, uuid, positive
from .account_administration import AccountAdministration

IDLE = 30 * 60
ABSOLUTE = 12 * 60 * 60
RECOVERY = 10 * 60
PRE_AUTH = 5 * 60
COOKIE = "__Host-ltm_portal_session"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class RateLimited(PermissionError):
    def __init__(self):
        super().__init__("Rate limited")


def _token(value):
    require(type(value) is str and TOKEN.fullmatch(value) is not None)
    return value


def cookie_header(token):
    return f"{COOKIE}={_token(token)}; Path=/; Secure; HttpOnly; SameSite=Strict"


def clear_cookie_header():
    return f"{COOKIE}=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0"


def _origin(value):
    require(type(value) is str and len(value) <= 255)
    try:
        p = urlsplit(value)
        require(p.scheme == "https" and p.hostname is not None
                and p.username is None and p.password is None
                and not p.path and not p.query and not p.fragment
                and p.netloc == p.netloc.lower()
                and value == "https://" + p.netloc)
        _ = p.port
    except ValueError:
        raise AccessDenied() from None
    return value


@dataclass(frozen=True, repr=False)
class Secrets:
    token: str
    csrf: str


@dataclass(frozen=True, repr=False)
class Request:
    origin: str
    token: str
    csrf: str
    evidence: object = None


@dataclass(frozen=True)
class VerifiedBinding:
    """Only B12 verifier output; never instantiate from browser data.

    Verifier must consume the exact context-bound one-use proof in this same
    transaction, validate passkey/origin/RP/UV etc., and establish the client
    binding with B62. For recovery, expires_at is the verified grant deadline.
    """
    account_id: str
    publisher_id: str
    installation_id: str
    epoch_id: str
    revision: int
    client_id: str | None = None
    expires_at: datetime | None = None


@dataclass(frozen=True)
class Context:
    session_id: str
    kind: str
    installation_id: str
    epoch_id: str
    account_id: str | None
    publisher_id: str | None
    revision: int | None
    client_id: str | None


class SessionSecurity:
    """Internal service for future trusted route/B12/B62 adapters.

    authority: B09 Authority, reading the current database under this lock.
    verify_passkey(context, evidence): B12 one-use assertion/registration
        verification and credential binding; returns VerifiedBinding or None.
    verify_recovery(context, evidence): B12 verified one-use recovery grant.
    challenge(context, evidence): B12 options only (no domain access).
    verify_client(context, operation, body, evidence): B62 must authenticate
        exact request, context, epoch, origin, replay/nonce and payload.
        No verifier means no authenticated operation, including rotation.
    Callbacks run inside the owned transaction, must not commit or open routes.
    The service owns the connection, requires one instance per process/DB and
    must never be instantiated per request. Other DB writers use BEGIN IMMEDIATE.
    """

    def __init__(self, db, authority, *, origin, verify_passkey=None,
                 verify_recovery=None, challenge=None, verify_client=None,
                 monotonic=None, clock=None):
        self._origin = _origin(origin)
        require(not db.in_transaction and db.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
        self._db = db
        self._authority = authority
        self._verify_passkey = verify_passkey
        self._verify_recovery = verify_recovery
        self._challenge = challenge
        self._verify_client = verify_client
        self._mono = monotonic or time.monotonic
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._key = secrets.token_bytes(32)
        self._lock = threading.Lock()
        self._last = -1.0
        self._window = None
        self._counts = {}
        # No live session data in main DB, its rollback journal or backup.
        db.execute("PRAGMA temp_store=MEMORY")
        require(db.execute("PRAGMA temp_store").fetchone()[0] == 2)
        db.execute("""CREATE TEMP TABLE b11_sessions (
            token_hash BLOB PRIMARY KEY NOT NULL, csrf_hash BLOB NOT NULL,
            session_id TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
            installation_id TEXT NOT NULL, epoch_id TEXT NOT NULL,
            account_id TEXT, publisher_id TEXT, revision INTEGER, client_id TEXT,
            absolute_until REAL NOT NULL, idle_until REAL NOT NULL
        ) STRICT""")

    def _now(self):
        now = self._mono()
        require(type(now) in (int, float) and isfinite(now) and now >= self._last)
        self._last = now
        return now

    def _digest(self, purpose, value):
        return hmac.digest(self._key, purpose + _token(value).encode("ascii"), hashlib.sha256)

    def _rate(self, now, category, key=None):
        # Independent of rollback; a failed assertion still consumes budget.
        # Global limits prevent unbounded attacker-created buckets. Synthetic
        # values only; deployment needs audited proxy/edge and per-account policy.
        window = int(now // 60)
        if self._window != window:
            self._window, self._counts = window, {}
        global_key = (category, None)
        limit = 30 if category == "start" else 120 if category == "bootstrap" else 1200
        if self._counts.get(global_key, 0) >= limit:
            raise RateLimited()
        self._counts[global_key] = self._counts.get(global_key, 0) + 1
        if key is not None:
            bucket = (category, key)
            if self._counts.get(bucket, 0) >= (5 if category == "bootstrap" else 120):
                raise RateLimited()
            self._counts[bucket] = self._counts.get(bucket, 0) + 1

    @contextmanager
    def _transaction(self, category, origin, token=None):
        with self._lock:
            now = self._now()
            # Charge malformed origin/token too, with no raw credentials in keys.
            key = self._digest(b"rate:", token) if type(token) is str and TOKEN.fullmatch(token) else None
            if category is not None:
                self._rate(now, category, key)
            require(type(origin) is str and origin == self._origin)
            require(not self._db.in_transaction)
            self._db.execute("BEGIN IMMEDIATE")
            try:
                # Deadline sampled after acquiring the database writer lock.
                now = self._now()
                self._db.execute("DELETE FROM temp.b11_sessions WHERE absolute_until<=? OR idle_until<=?",
                                 (now, now))
                yield now
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def _instance(self):
        rows = self._db.execute("SELECT installation_id,epoch_id,ib_enabled FROM instance").fetchall()
        require(len(rows) == 1 and rows[0][2] == 0)
        return uuid(rows[0][0]), uuid(rows[0][1])

    def _policy(self, ctx):
        # The B10 durable state is checked separately, even if an Authority
        # adapter accidentally caches a B09 proof. No bootstrap context escapes
        # as an authenticated session; this is solely internal binding validation.
        state = AccountAdministration(self._db).state(ctx.account_id)
        require(state is not None and state.enabled and not state.local_deny
                and (state.publisher_id, state.revision) == (ctx.publisher_id, ctx.revision))
        session = Session(ctx.account_id, ctx.publisher_id, ctx.installation_id,
                          ctx.epoch_id, ctx.revision, "authenticated")
        policy = AccessPolicy(self._db, self._authority, clock=self._clock)
        auth, _ = policy._actor(session)
        require((auth.role, auth.group_id) == (state.role, state.group_id))
        return policy, session, auth.freshness.expires_at

    def _remaining(self, deadline):
        now = self._clock()
        require(isinstance(now, datetime) and now.tzinfo is timezone.utc
                and isinstance(deadline, datetime) and deadline.tzinfo is timezone.utc)
        remaining = (deadline - now).total_seconds()
        require(remaining > 0)
        return remaining

    def _issue(self, ctx, now, until):
        require(until > now)
        # Bound resource consumption even if a trusted client starts repeatedly.
        require(self._db.execute("SELECT count(*) FROM temp.b11_sessions").fetchone()[0] < 4096)
        result = Secrets(secrets.token_urlsafe(32), secrets.token_urlsafe(32))
        self._db.execute("""INSERT INTO temp.b11_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (self._digest(b"session:", result.token), self._digest(b"csrf:", result.csrf),
             ctx.session_id, ctx.kind, ctx.installation_id, ctx.epoch_id,
             ctx.account_id, ctx.publisher_id, ctx.revision, ctx.client_id,
             until, min(now + IDLE, until)))
        return result

    def _load(self, request, now, kinds):
        require(type(request) is Request)
        digest = self._digest(b"session:", request.token)
        row = self._db.execute("SELECT * FROM temp.b11_sessions WHERE token_hash=?", (digest,)).fetchone()
        require(row is not None and hmac.compare_digest(row[1], self._digest(b"csrf:", request.csrf)))
        ctx = Context(*row[2:10])
        require(ctx.kind in kinds and (ctx.installation_id, ctx.epoch_id) == self._instance()
                and now < row[10] and now < row[11])
        return digest, ctx, row[10]

    def _delete(self, digest):
        self._db.execute("DELETE FROM temp.b11_sessions WHERE token_hash=?", (digest,))

    def start(self, origin):
        """Anonymous assertion-only context, not a login or recovery grant."""
        with self._transaction("start", origin) as now:
            i, e = self._instance()
            return self._issue(Context(str(uuid4()), "pre_auth", i, e, None, None, None, None),
                               now, now + PRE_AUTH)

    def _binding(self, result, old, kind):
        require(type(result) is VerifiedBinding
                and (result.installation_id, result.epoch_id) == self._instance())
        uuid(result.account_id)
        uuid(result.publisher_id)
        positive(result.revision)
        if old.account_id is not None:
            require((result.account_id, result.publisher_id, result.revision) ==
                    (old.account_id, old.publisher_id, old.revision))
        if kind == "authenticated":
            uuid(result.client_id)
            require(result.expires_at is None)
        else:
            require(result.client_id is None)
        return Context(str(uuid4()), kind, result.installation_id, result.epoch_id,
                       result.account_id, result.publisher_id, result.revision, result.client_id)

    def recover(self, request):
        require(type(request) is Request)
        with self._transaction("bootstrap", request.origin, request.token) as now:
            digest, old, _ = self._load(request, now, ("pre_auth",))
            require(callable(self._verify_recovery))
            result = self._verify_recovery(old, request.evidence)
            ctx = self._binding(result, old, "recovery_only")
            _, _, fresh = self._policy(ctx)
            until = min(now + RECOVERY, now + self._remaining(result.expires_at),
                        now + self._remaining(fresh))
            # Verified recovery revokes all old account contexts in this TX.
            # B12 owns durable credential/challenge revocation as well.
            self._db.execute("DELETE FROM temp.b11_sessions WHERE account_id=?", (ctx.account_id,))
            self._delete(digest)
            return self._issue(ctx, now, until)

    def options(self, request):
        require(type(request) is Request)
        with self._transaction("bootstrap", request.origin, request.token) as now:
            _, ctx, _ = self._load(request, now, ("pre_auth", "recovery_only"))
            if ctx.kind == "recovery_only":
                self._policy(ctx)
            require(callable(self._challenge))
            # This adapter must return only B12 challenge options, never domain data.
            return self._challenge(ctx, request.evidence)

    def complete(self, request):
        require(type(request) is Request)
        with self._transaction("bootstrap", request.origin, request.token) as now:
            digest, old, _ = self._load(request, now, ("pre_auth", "recovery_only"))
            if old.kind == "recovery_only":
                self._policy(old)
            require(callable(self._verify_passkey) and callable(self._verify_client))
            result = self._verify_passkey(old, request.evidence)
            ctx = self._binding(result, old, "authenticated")
            _, _, fresh = self._policy(ctx)
            self._delete(digest)
            # Absolute deadline is anchored to the new verified passkey.
            return self._issue(ctx, now, min(now + ABSOLUTE, now + self._remaining(fresh)))

    def _authenticated(self, request, now, operation, body):
        digest, ctx, until = self._load(request, now, ("authenticated",))
        policy, session, fresh = self._policy(ctx)
        require(type(operation) is str and 0 < len(operation) <= 100
                and type(body) is bytes and len(body) <= 8 * 1024 * 1024
                and callable(self._verify_client)
                and self._verify_client(ctx, operation, body, request.evidence) is True)
        return digest, ctx, min(until, now + self._remaining(fresh)), policy, session

    def protected(self, request, operation, body, handler):
        """Trusted route selects handler + operation; immutable exact body.

        Handler MUST use the supplied B09 policy for object/field/operation
        checks, then perform domain mutation on this same connection before
        return. No Session or policy may escape the transaction.
        """
        require(type(request) is Request and callable(handler)
                and operation not in ("rotate", "logout"))
        with self._transaction("protected", request.origin, request.token) as now:
            digest, _, until, policy, session = self._authenticated(request, now, operation, body)
            result = handler(policy, session, body)
            self._db.execute("""UPDATE temp.b11_sessions SET absolute_until=?,idle_until=?
                WHERE token_hash=?""", (until, min(now + IDLE, until), digest))
            return result

    def rotate(self, request):
        require(type(request) is Request)
        with self._transaction("protected", request.origin, request.token) as now:
            digest, ctx, until, _, _ = self._authenticated(request, now, "rotate", b"")
            self._delete(digest)
            # New context ID, independent token/CSRF; same verified client key,
            # no TTL reset. B62 must bind each proof to the NEW context ID.
            return self._issue(replace(ctx, session_id=str(uuid4())), now, until)

    def logout(self, request):
        require(type(request) is Request)
        with self._transaction("protected", request.origin, request.token) as now:
            digest, ctx, _ = self._load(request, now, ("pre_auth", "recovery_only", "authenticated"))
            if ctx.kind == "authenticated":
                self._authenticated(request, now, "logout", b"")
            self._delete(digest)
        return clear_cookie_header()

    def revoke_account(self, account_id):
        """Trusted server-only revocation (B12), no browser route or user input.

        B10 changes on ANY connection invalidate at their own commit through
        current state/revision/epoch checks. This explicit purge is for trusted
        lifecycle callers; they must never expose it to browser dispatch.
        """
        uuid(account_id)
        # Server revocation must not be throttled by browser abuse.
        with self._transaction(None, self._origin):
            self._db.execute("DELETE FROM temp.b11_sessions WHERE account_id=?", (account_id,))
