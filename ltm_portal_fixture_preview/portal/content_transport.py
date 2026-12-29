"""B62 synthetic content boundary. No default app routes or real B12 verifier.

Only trusted server code constructs adapters. Owns one B11 service/connection;
all bootstrap, client binding, replay metadata and domain dispatch share its
BEGIN IMMEDIATE. No plaintext result escapes exchange().
"""
import secrets
import threading
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from . import content_profile as p
from .access_policy import AccessDenied
from .content_replay import ReplayJournal
from .session_security import (SessionSecurity, Request, VerifiedBinding, CommitBounds,
                               RateLimited, cookie_header, clear_cookie_header, _origin)
from .invitations import PURPOSE as INVITATION, charge_invitation
from .invitations import DEVICE_INVITATION, DEVICE_INVITATION_COMPLETE, charge_device_invitation
from .account_recovery import charge_recovery
from .storage import APPLICATION_ID, SCHEMA_VERSION
from .contract_version import fixture_contract, V1
from .domain_guard import marked

AUTH = frozenset(("bootstrap.confirm", "auth.options", "auth.complete",
                  "auth.recover", "auth.invitation.verify", "session.rotate", "session.logout"))
DEVICE_AUTH = frozenset((DEVICE_INVITATION,DEVICE_INVITATION_COMPLETE))
DOMAIN = frozenset(("me", "cards.available", "cards.mine", "cards.detail", "cards.s12",
                    "cards.claim", "loans.retain", "loans.return", "loans.physical.retain",
                    "requests.status", "groups.mine", "groups.proposals", "groups.publisher.propose",
                    "groups.publisher.fixture.receipt", "groups.publisher.receipt", "statistics.congregation", "ib.address.reports", "ib.note.requests",
                    "ib.delete.requests", "ib.date.requests", "ib.cases", "ib.cases.mine", "ib.entries"))
MUTATIONS = frozenset(("cards.claim", "loans.retain", "loans.return", "loans.physical.retain",
                      "groups.proposals", "groups.publisher.propose", "ib.address.reports", "ib.note.requests",
                      "ib.delete.requests", "ib.date.requests"))


@dataclass(frozen=True, repr=False)
class ServerKeys:
    signing: object
    encryption: object

    def public(self):
        s, e = p.public_jwk(self.signing), p.public_jwk(self.encryption)
        # Reject public-only, invalid or reused keys during trusted setup.
        p.require("d" in self.signing.as_dict(private=True)
                  and "d" in self.encryption.as_dict(private=True) and p.kid(s) != p.kid(e))
        return s, e

    @property
    def encryption_kid(self):
        return p.kid(self.public()[1])


@dataclass(frozen=True, repr=False)
class VerifiedEnvelope:
    """Trusted B62 -> B12/B11 handoff. Exact immutable canonical body, no cookie/CSRF."""
    operation: str
    body: bytes
    payload_sha256: str
    request_id: str
    operation_id: str
    client_id: str
    signing_kid: str
    encryption_kid: str
    installation_id: str
    epoch_id: str
    session_id: str
    auth_revision: int | None
    origin: str
    server_signing_kid: str
    server_encryption_kid: str
    nonce_id: str
    issued_at: int
    expires_at: int
    request_hash: str
    contract_version: str = V1


@dataclass(frozen=True, repr=False)
class Route:
    """Trusted domain adapter, never selected/constructed by browser input.

    validate(body)->True: exact operation schema.
    handler(policy, session, evidence)->dict: authorize with B09, commit durable
    domain outcome in this same transaction. retry(...) reads SAME journalled
    outcome and reauthorizes current scope; never mutates or replays handler.
    """
    validate: object
    handler: object
    retry: object


@dataclass(frozen=True, repr=False)
class ProtectedResult:
    """Trusted C17 response plus original-proof guard; never serialized.

    Guard runs after the encrypted response is prepared, under the same
    writer lock and before commit. No result or guard is cached.
    """
    result: dict
    final_check: object


@dataclass(frozen=True, repr=False)
class Binding:
    session_id: str
    client_id: str
    signing: bytes
    encryption: bytes
    server_kid: str
    challenge: str | None
    confirmed: int

    def keys(self):
        return p.loads(self.signing), p.loads(self.encryption)


@dataclass(frozen=True, repr=False)
class Reply:
    status: int
    body: str
    cookie: str | None = None
    encrypted: bool = False
    audit_event: str | None = None  # Internal only; the wire adapter never serializes this.


class ContentTransport:
    _fixture_audit = None

    def __init__(self, db, authority, *, origin, keys, routes=None,
                 verify_passkey=None, verify_recovery=None, challenge=None,
                 clock=None, monotonic=None, auth_rate=None, auth_finalize=None,
                 auth_revoke=None, otp=None, publisher_proposals=None, fixture_audit=None):
        if fixture_audit is not None:
            from .technical_audit import AuditJournal
            p.require(type(fixture_audit) is AuditJournal)
            self._fixture_audit = fixture_audit
        self._otp = otp
        p.require(type(keys) is ServerKeys)
        self._auth_rate = auth_rate
        self._auth_finalize = auth_finalize
        self._auth_revoke = auth_revoke
        keys.public()
        self._active = keys
        self._retiring = {}
        self._revoked = set()
        self._origin = _origin(origin)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._clock_lock = threading.Lock()
        self._last_utc = -1
        self._clock_failed = False
        self._db = db
        self._routes = dict(routes or {})
        p.require(set(self._routes) <= DOMAIN and all(
            type(r) is Route and all(callable(f) for f in (r.validate, r.handler, r.retry))
            for r in self._routes.values()))
        # This mutation cannot be supplied by an arbitrary route map.
        p.require("groups.publisher.propose" not in self._routes)
        p.require("groups.publisher.fixture.receipt" not in self._routes or publisher_proposals is not None)
        self._publisher_proposal_route = None
        if publisher_proposals is not None:
            from .publisher_proposals import SyntheticPublisherProposalQueue
            p.require(type(publisher_proposals) is SyntheticPublisherProposalQueue
                      and publisher_proposals._db is db)
            self._publisher_proposal_route = publisher_proposals.wire_route()
            self._routes["groups.publisher.propose"] = self._publisher_proposal_route
        self._journal = ReplayJournal(db)

        def passkey(ctx, evidence):
            p.require(callable(verify_passkey))
            result = verify_passkey(ctx, evidence)
            p.require(type(result) is VerifiedBinding and result.client_id == evidence.client_id)
            return result

        self._b11 = SessionSecurity(db, authority, origin=origin, clock=self._clock,
            monotonic=monotonic, verify_passkey=passkey, verify_recovery=verify_recovery,
            challenge=challenge, verify_client=self._verify_client,
            request_deadline=self._check_evidence_deadline)
        # Session expiry can also run through trusted B11 maintenance, not
        # only exchange(). Keep the browser binding's lifetime tied to its
        # session in the same TEMP schema and transaction.
        db.execute("""CREATE TEMP TABLE b62_bindings (
            session_id TEXT PRIMARY KEY NOT NULL REFERENCES b11_sessions(session_id) ON DELETE CASCADE,
            client_id TEXT UNIQUE NOT NULL,
            signing BLOB NOT NULL, encryption BLOB NOT NULL, server_kid TEXT NOT NULL,
            challenge TEXT, confirmed INTEGER NOT NULL CHECK(confirmed IN (0,1))
        ) STRICT""")
        # Validate trusted configuration and obtain the B11-owned connection
        # before committing the public key provision record.
        self._provision_keys(keys)

    def _storage_profile_allowed(self, db):
        """Default B62 mode accepts only its original synthetic store."""
        return (db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
                and db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
                and fixture_contract(db) == V1)

    def _provision_keys(self, keys):
        # Main-DB public generation metadata survives restart. Live private
        # keys are supplied by trusted local setup, never loaded from SQLite.
        db = self._db
        p.require(not db.in_transaction and db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
                  and db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
                  and db.execute("PRAGMA synchronous").fetchone()[0] >= 2
                  and bool(db.execute("PRAGMA database_list").fetchone()[2])
                  and self._storage_profile_allowed(db))
        db.execute("BEGIN IMMEDIATE")
        try:
            p.require(not marked(db))
            instance = db.execute("SELECT installation_id,epoch_id,ib_enabled FROM instance").fetchall()
            p.require(len(instance) == 1 and instance[0][2] == 0)
            i, e = map(p.uuid, instance[0][:2])
            signing, encryption = map(p.kid, keys.public())
            rows = db.execute("SELECT signing_kid,encryption_kid,installation_id,epoch_id,state FROM b62_server_keys").fetchall()
            if not rows:
                db.execute("INSERT INTO b62_server_keys VALUES (?,?,?,?,?)",
                           (signing,encryption,i,e,"active"))
            else:
                p.require([r for r in rows if r[4] == "active"] == [(signing,encryption,i,e,"active")])
            # No retiring private keys survive this process. Never revive them.
            db.execute("UPDATE b62_server_keys SET state='revoked' WHERE state='retiring'")
            self._revoked.update(k for s, e in db.execute(
                "SELECT signing_kid,encryption_kid FROM b62_server_keys WHERE state='revoked'") for k in (s,e))
            p.require(not marked(db))
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise

    def _checked_utc(self):
        with self._clock_lock:
            p.require(not self._clock_failed)
            value = self._clock()
            p.require(isinstance(value, datetime) and value.tzinfo is timezone.utc)
            current = int(value.timestamp())
            if current < self._last_utc:
                self._clock_failed = True
                raise p.Denied()
            self._last_utc = current
            return value

    def _time(self):
        return int(self._checked_utc().timestamp())

    def _descriptor(self, keys, instance):
        s, e = keys.public()
        return p.validate_descriptor(dict(profile=p.PROFILE, contract_version=p.VERSION,
            origin=self._origin, installation_id=instance[0], security_epoch_id=instance[1],
            signing_jwk=s, encryption_jwk=e, signing_kid=p.kid(s), encryption_kid=p.kid(e)))

    def descriptor(self):
        """LOCAL trusted admin export only. Never serve as online trust root."""
        with self._b11._transaction(None, self._origin) as now:
            p.require(self._active is not None)
            self._select(self._active.encryption_kid)
            return self._descriptor(self._active, self._b11._instance())

    def rotate_keys(self, keys, *, overlap_seconds=0):
        """Trusted synthetic operator only. Bounded overlap; no new bootstrap on old key."""
        p.require(type(keys) is ServerKeys and type(overlap_seconds) is int
                  and 0 <= overlap_seconds <= 300)
        keys.public()
        with self._b11._lock:
            now = self._b11._now()
            db = self._db
            self._expire_keys(now)
            db.execute("BEGIN IMMEDIATE")
            try:
                signing, encryption = map(p.kid, keys.public())
                used = {kid for s,e in db.execute("SELECT signing_kid,encryption_kid FROM b62_server_keys") for kid in (s,e)}
                p.require(not (used & {signing,encryption}))
                i,e = self._b11._instance()
                old = self._active
                if old is not None:
                    row = db.execute("SELECT installation_id,epoch_id,state FROM b62_server_keys WHERE encryption_kid=?",
                                     (old.encryption_kid,)).fetchone()
                    p.require(row is not None and row[2] == "active")
                    p.require(not overlap_seconds or row[:2] == (i,e))
                    db.execute("UPDATE b62_server_keys SET state=? WHERE encryption_kid=?",
                               ("retiring" if overlap_seconds else "revoked",old.encryption_kid))
                db.execute("INSERT INTO b62_server_keys VALUES (?,?,?,?,?)",(signing,encryption,i,e,"active"))
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            if old is not None:
                if overlap_seconds:
                    self._retiring[old.encryption_kid] = (old, now + overlap_seconds)
                else:
                    self._revoked.update(p.kid(k) for k in old.public())
            self._active = keys

    def _expire_keys(self, now):
        # Caller holds the B11 lock, OUTSIDE a request/rotation transaction.
        # Publish RAM changes only after the independent durable commit.
        db = self._db
        p.require(not db.in_transaction)
        expired = [(kid, tuple(p.kid(k) for k in keys.public()))
                   for kid, (keys, until) in self._retiring.items() if now >= until]
        if not expired:
            return
        db.execute("BEGIN IMMEDIATE")
        try:
            for kid, _ in expired:
                db.execute("UPDATE b62_server_keys SET state='revoked' WHERE encryption_kid=?", (kid,))
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        for kid, fingerprints in expired:
            self._revoked.update(fingerprints)
            del self._retiring[kid]

    def _maintain_keys(self):
        with self._b11._lock:
            self._expire_keys(self._b11._now())

    def revoke_key(self, kid):
        """Trusted server-only generation revocation, serialized and durable."""
        p.unb64(kid, 32)
        with self._b11._lock:
            db = self._db
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute("SELECT signing_kid,state FROM b62_server_keys WHERE encryption_kid=?",(kid,)).fetchone()
                p.require(row is not None)
                db.execute("UPDATE b62_server_keys SET state='revoked' WHERE encryption_kid=?", (kid,))
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            self._revoked.update((kid,row[0]))
            if self._active is not None and self._active.encryption_kid == kid:
                self._active = None
            self._retiring.pop(kid,None)

    def revoke_account(self, account_id):
        if self._auth_revoke is None:
            self._b11.revoke_account(account_id)
        else:
            with self._b11._transaction(None, self._origin):
                self._auth_revoke(account_id)
                self._cleanup()

    def _select(self, kid):
        # Pure lookup: never mutate DB or RAM within a request transaction.
        p.require(kid not in self._revoked)
        row = self._db.execute("SELECT installation_id,epoch_id,state FROM b62_server_keys WHERE encryption_kid=?",(kid,)).fetchone()
        p.require(row is not None and row[:2] == self._b11._instance())
        if self._active is not None and self._active.encryption_kid == kid:
            p.require(row[2] == "active")
            return self._active
        p.require(kid in self._retiring and row[2] == "retiring")
        keys, until = self._retiring[kid]
        p.require(self._b11._now() < until)
        return keys

    def _check_deadline(self, kid, issued_at, expires_at):
        # A fresh UTC sample after crypto/callback work; _select independently
        # samples monotonic at the retiring-key decision. Never renew a cap.
        p.require(issued_at <= self._time() < expires_at)
        keys = self._select(kid)
        p.require(issued_at <= self._time() < expires_at)
        # UTC sampling itself may take time.
        if kid in self._retiring:
            p.require(self._b11._now() < self._retiring[kid][1])
        return keys

    def _check_evidence_deadline(self, evidence):
        p.require(type(evidence) is VerifiedEnvelope and evidence.contract_version == V1)
        return self._check_deadline(evidence.server_encryption_kid,
                                    evidence.issued_at, evidence.expires_at)

    def _check_message_deadline(self, m):
        return self._check_deadline(m["server_encryption_kid"], m["issued_at"], m["expires_at"])

    def _cleanup(self):
        self._db.execute("""DELETE FROM temp.b62_bindings
            WHERE session_id NOT IN (SELECT session_id FROM temp.b11_sessions)""")

    def _binding(self, sid):
        row = self._db.execute("SELECT * FROM temp.b62_bindings WHERE session_id=?", (sid,)).fetchone()
        p.require(row is not None)
        return Binding(*row)

    def _store(self, binding):
        self._db.execute("INSERT INTO temp.b62_bindings VALUES (?,?,?,?,?,?,?)",
                         (binding.session_id, binding.client_id, binding.signing,
                          binding.encryption, binding.server_kid, binding.challenge, binding.confirmed))

    def _match(self, message, descriptor, signing, encryption, ctx=None):
        p.require(message["direction"] == p.B2P and
            (message["origin"], message["installation_id"], message["security_epoch_id"],
             message["server_signing_kid"], message["server_encryption_kid"],
             message["client_signing_kid"], message["client_encryption_kid"]) ==
            (self._origin, descriptor["installation_id"], descriptor["security_epoch_id"],
             descriptor["signing_kid"], descriptor["encryption_kid"], p.kid(signing), p.kid(encryption)))
        if ctx is not None:
            p.require((message["session_id"], message["auth_revision"]) == (ctx.session_id, ctx.revision))
            if ctx.kind == "authenticated":
                p.require(ctx.client_id == message["client_id"])

    def _verified(self, m):
        return VerifiedEnvelope(m["operation"], p.canonical(m["payload"]), m["payload_sha256"],
            m["request_id"], m["operation_id"], m["client_id"], m["client_signing_kid"],
            m["client_encryption_kid"], m["installation_id"], m["security_epoch_id"],
            m["session_id"], m["auth_revision"], m["origin"], m["server_signing_kid"],
            m["server_encryption_kid"], m["nonce_id"], m["issued_at"], m["expires_at"], p.digest(m), contract_version=m["contract_version"])

    def _verify_client(self, ctx, operation, body, evidence):
        if type(evidence) is not VerifiedEnvelope:
            return False
        expected = {"rotate": "session.rotate", "logout": "session.logout"}.get(operation, operation)
        actual = b"" if expected in ("session.rotate", "session.logout") and evidence.body == b"{}" else evidence.body
        return ((ctx.session_id, ctx.client_id, ctx.installation_id, ctx.epoch_id, ctx.revision,
                 expected, body) == (evidence.session_id, evidence.client_id, evidence.installation_id,
                 evidence.epoch_id, evidence.auth_revision, evidence.operation, actual)
                and self._time() < evidence.expires_at)

    def _new_context(self, secret):
        req = Request(self._origin, secret.token, secret.csrf)
        _, ctx, _ = self._b11._load(req, self._b11._now(),
                                   ("pre_auth", "recovery_only", "authenticated"))
        return ctx

    def _transition(self, old, binding, secret):
        new = self._new_context(secret)
        p.require(new.session_id != old.session_id)
        if new.kind == "authenticated":
            p.require(new.client_id == binding.client_id)
        self._db.execute("DELETE FROM temp.b62_bindings WHERE session_id=?", (old.session_id,))
        self._store(Binding(new.session_id, binding.client_id, binding.signing,
                            binding.encryption, binding.server_kid, None, 1))
        return dict(session_id=new.session_id, auth_revision=new.revision,
                    kind=new.kind, csrf=secret.csrf), self._session_cookie(secret.token)

    def _session_cookie(self, token):
        return cookie_header(token)

    def _clear_session_cookie(self):
        return clear_cookie_header()

    def _validate_wire(self, message):
        return p.validate_message(message, self._time())

    def _verify_wire(self, parsed, signer):
        return parsed.verify(signer, self._time())

    def _seal_wire(self, message, signer, recipient, now):
        return p.seal(message, signer, recipient, now)

    def _hold_original_publication_deadline(self, message, bounds=()):
        # The unpaired V1 transaction already checks its deadline immediately
        # before SQLite commit. A guarded fixture also checks sidecar publication.
        pass

    def _response(self, m, keys, recipient, result, cookie=None, *, audit_event=None):
        now = self._time()
        out = dict(m, direction=p.P2B, sender_id=m["installation_id"], recipient_id=m["client_id"],
            key_id=m["server_signing_kid"], reply_to=p.digest(m), csrf=None,
            nonce_id=str(uuid4()), issued_at=now, expires_at=now+p.TTL,
            payload=result, payload_sha256=p.digest(result))
        return Reply(200, self._seal_wire(out, keys.signing, recipient, now), cookie, True, audit_event)

    def _begin(self, m, keys, signing, encryption, now):
        p.require(keys is self._active and m["auth_revision"] is None and m["session_id"] is None)
        self._journal.reserve(m)
        self._journal.bootstrap(m)
        p.require(self._check_message_deadline(m) is keys)
        secret = self._b11._start_locked(now)
        ctx = self._new_context(secret)
        challenge = secrets.token_urlsafe(32)
        self._store(Binding(ctx.session_id, m["client_id"], p.canonical(signing),
                            p.canonical(encryption), keys.encryption_kid, challenge, 0))
        result = dict(session_id=ctx.session_id, auth_revision=None, kind=ctx.kind,
                      csrf=secret.csrf, client_challenge=m["payload"]["client_challenge"],
                      server_challenge=challenge)
        return result, self._session_cookie(secret.token)

    def _record_fixture_audit(self, event, outcome):
        if self._fixture_audit is None:
            return
        from .technical_audit import AuditRecordInvalid

        try:
            self._fixture_audit.append(self._db, event, outcome)
        except AuditRecordInvalid:
            # An invalid/full fixture journal must not prevent session changes
            # or overwrite prior evidence. No identifying data is logged.
            pass

    def _allows_device_invitation(self):
        return False

    def _dispatch(self, m, ctx, binding, request, evidence, now, final_checks):
        op, payload = m["operation"], m["payload"]
        self._journal.reserve(m)
        if op in AUTH:
            self._journal.bootstrap(m)
        # Retain original request-start 'now' for B11 issuance caps, but
        # re-load the original context using freshly sampled deadlines.
        self._b11._recheck(request, (ctx.kind,), ctx)
        if op == "bootstrap.confirm":
            p.require(ctx.kind == "pre_auth" and not binding.confirmed
                      and set(payload) == {"server_challenge"}
                      and type(payload["server_challenge"]) is str
                      and secrets.compare_digest(payload["server_challenge"], binding.challenge))
            self._db.execute("UPDATE temp.b62_bindings SET challenge=NULL,confirmed=1 WHERE session_id=?",
                             (ctx.session_id,))
            return {"confirmed": True}, None
        p.require(binding.confirmed == 1)
        if op == "auth.options":
            p.require(ctx.kind in ("pre_auth", "recovery_only"))
            return self._b11._options_locked(request, now), None
        if op == "auth.complete":
            p.require(ctx.kind in ("pre_auth", "recovery_only"))
            result, cookie = self._transition(ctx, binding, self._b11._complete_locked(request, now))
            if result["kind"] == "authenticated":
                self._record_fixture_audit("passkey.verify", "accepted")
            return result, cookie
        if op in ("auth.recover", "auth.invitation.verify"):
            # B12 must distinguish purpose and verified one-use grant by operation.
            p.require(ctx.kind == "pre_auth")
            return self._transition(ctx, binding, self._b11._recover_locked(request, now))
        if op == "session.rotate":
            p.require(payload == {} and ctx.kind == "authenticated")
            return self._transition(ctx, binding, self._b11._rotate_locked(request, now))
        if op == "session.logout":
            p.require(payload == {})
            self._b11._logout_locked(request, now)
            self._cleanup()
            if ctx.kind == "authenticated":
                self._record_fixture_audit("session.end", "signed_out")
            return {"closed": True}, self._clear_session_cookie()
        p.require(ctx.kind == "authenticated" and op in self._routes)
        route = self._routes[op]
        if op in ("groups.publisher.propose","groups.publisher.receipt"):
            normal = getattr(self,"_normal_proposals",None)
            if op == "groups.publisher.propose" and route is self._publisher_proposal_route:
                p.require(normal is None)
            else:
                from .haos_publisher_proposals import HAOSNormalProposalRoutes
                p.require(type(normal) is HAOSNormalProposalRoutes and normal.owner is self
                          and normal.routes.get(op) is route)
        if op.startswith("ib."):
            # Preserve B62 default-off, even for an accidentally registered
            # route. Only the exact guarded C65 adapter or approved
            # read-only composition may opt in.
            from .ib import IBChanges
            authority = self._b11._authority
            paired_view = getattr(self, "_paired_beta_request_view", None)
            display = getattr(self, "_reviewed_ib_display", None)
            normal_ib = getattr(self,"_normal_fictional_ib",None)
            if normal_ib is not None:
                from .haos_ib_anchor import HAOSFictionalIBRoutes, IB_MUTATIONS, IB_READS
                p.require(op in (IB_MUTATIONS|IB_READS))
                p.require(type(normal_ib) is HAOSFictionalIBRoutes and normal_ib.owner is self
                          and normal_ib.routes.get(op) is route)
            elif op == "ib.entries" and display is not None:
                from .haos_reviewed_ib import ReviewedIBDisplay
                p.require(type(display) is ReviewedIBDisplay and display.owner is self
                          and display.route is route)
            elif op == "ib.entries" and paired_view is not None:
                from .paired_beta_read import PairedBetaRequestView
                p.require(type(paired_view) is PairedBetaRequestView
                          and paired_view.owns_ib_display(route))
            else:
                p.require(isinstance(authority, IBChanges))
                authority._ib_gate()
                p.require(authority._ib_routes.get(op) is route)
        p.require(route.validate(evidence.body) is True)
        idem = None
        if op in MUTATIONS:
            idem = p.uuid(payload.get("idempotency_key"), random=True)
        def handler(policy, session, body):
            # B11 has checked current B09/B10 authority, revision and expiry under
            # the writer lock. Retry branch never calls the mutating handler.
            p.require(body == evidence.body)
            duplicate = self._journal.domain(ctx, m, idem)
            fn = route.retry if duplicate else route.handler
            self._check_evidence_deadline(evidence)
            result = fn(policy, session, evidence)
            self._check_evidence_deadline(evidence)
            if op in ("groups.publisher.fixture.receipt", "groups.publisher.receipt", "cards.detail", "cards.s12", "loans.retain", "groups.mine", "groups.publisher.propose", "statistics.congregation") or op.startswith("ib."):
                p.require(type(result) is ProtectedResult)
            if type(result) is ProtectedResult:
                p.require((op in ("groups.publisher.fixture.receipt", "groups.publisher.receipt", "cards.detail", "cards.s12", "cards.mine", "cards.available", "cards.claim", "loans.return", "loans.retain",
                                         "groups.mine", "groups.publisher.propose", "statistics.congregation") or op.startswith("ib.")) and callable(result.final_check))
                guard = result.final_check
                def final_check():
                    self._b11._recheck(request, ("authenticated",), ctx)
                    p.require(self._binding(ctx.session_id) == binding)
                    deadline = guard()
                    # Older trusted guards may return None. Card routes
                    # supply the minimum of ALL original UTC proof deadlines.
                    p.require(deadline is None or
                              (isinstance(deadline,datetime) and deadline.tzinfo is timezone.utc))
                    return CommitBounds(utc_until=deadline)
                final_checks.append(final_check)
                result = result.result
            p.require(type(result) is dict)
            return result
        return self._b11._protected_locked(request, now, op, evidence.body, handler,
                                           final_checks=final_checks), None

    def exchange(self, origin, token, compact, *, peer=None):
        """Only wire adapter entry. All untrusted failures are neutral; no logs."""
        with ExitStack() as request_scope:
            return self._exchange_scoped(origin, token, compact, request_scope=request_scope, peer=peer)

    def _exchange_scoped(self, origin, token, compact, *, request_scope, peer=None):
        verified = None
        evidence = None
        try:
            # Charge durable ingress budget in its own committed transaction;
            # failed assertions and rolled-back domain operations cannot refund it.
            if self._auth_rate is not None:
                with self._b11._transaction(None, self._origin):
                    allowed = self._auth_rate(token)
                p.require(allowed is True)
            p.require(type(compact) is str and 0 < len(compact) <= p.LIMIT)
            self._maintain_keys()
            with ExitStack() as transactions:
                now = transactions.enter_context(self._b11._transaction("content", origin, token))
                self._cleanup()
                keys = self._select(p.outer_header(compact)["kid"])
                descriptor = self._descriptor(keys, self._b11._instance())
                parsed = p.decrypt(compact, keys.encryption)
                peek = self._validate_wire(parsed.peek())
                p.require(peek["direction"] == p.B2P
                          and self._check_message_deadline(peek) is keys)
                final_checks = []
                if peek["operation"] == "bootstrap.begin":
                    self._b11._rate(now, "start")
                    p.require(set(peek["payload"]) == {"signing_jwk", "encryption_jwk", "client_challenge"})
                    signing = peek["payload"]["signing_jwk"]
                    encryption = peek["payload"]["encryption_jwk"]
                    p.unb64(peek["payload"]["client_challenge"], 32)
                    m = self._verify_wire(parsed, signing)
                    self._match(m, descriptor, signing, encryption)
                    p.require(self._check_message_deadline(m) is keys)
                    result, cookie = self._begin(m, keys, signing, encryption, now)
                else:
                    # Untrusted decrypted data may select only a B11 lookup.
                    # Nothing is dispatched until verified with the stored keys.
                    req = Request(origin, token, peek["csrf"])
                    _, ctx, _ = self._b11._load(req, self._b11._now(),
                                               ("pre_auth", "recovery_only", "authenticated"))
                    binding = self._binding(ctx.session_id)
                    signing, encryption = binding.keys()
                    m = self._verify_wire(parsed, signing)
                    self._match(m, descriptor, signing, encryption, ctx)
                    p.require(m["client_id"] == binding.client_id
                              and binding.server_kid == keys.encryption_kid)
                    verified = (m, keys, encryption)
                    self._b11._rate(self._b11._now(), "protected" if ctx.kind == "authenticated" else "bootstrap",
                                    self._b11._digest(b"rate:", token))
                    evidence = self._verified(m)
                    req = Request(origin, token, m["csrf"], evidence)
                    charge = None
                    if m["operation"] == INVITATION and "invitation_token" in m["payload"]:
                        charge = charge_invitation
                    elif m["operation"] == "auth.recover" and "recovery_token" in m["payload"]:
                        charge = charge_recovery
                    elif m["operation"]==DEVICE_INVITATION and self._allows_device_invitation():
                        charge=charge_device_invitation
                    limited = self._otp is not None and m["operation"] in (INVITATION, "auth.recover")
                    if limited or charge is not None:
                        p.require(ctx.kind == "pre_auth" and binding.confirmed == 1)
                        self._b11._recheck(req, ("pre_auth",), ctx)
                        if limited:
                            allowed = self._otp.charge(peer, evidence, m["payload"], self._time())
                        else:
                            charge(self._db, m["payload"], evidence.request_hash, self._time())
                        # Only ingress accounting and stale TEMP cleanup so far.
                        # Commit before nonce reservation, verifier or grant changes.
                        transactions.close()
                        if limited:
                            p.require(allowed is True)
                        transactions.enter_context(self._b11._transaction(None, origin, token))
                        # The writer lock was released. Revalidate the exact verified
                        # session and keys, retaining the original start/deadline caps.
                        self._b11._recheck(req, ("pre_auth",), ctx)
                        p.require(self._binding(ctx.session_id) == binding
                                  and self._check_message_deadline(m) is keys)
                    paired_view = getattr(self, "_paired_beta_request_view", None)
                    if paired_view is not None and evidence.operation in (
                            "cards.available", "cards.mine", "cards.detail", "cards.claim", "loans.return", "ib.entries"):
                        from .paired_beta_read import PairedBetaRequestView
                        p.require(type(paired_view) is PairedBetaRequestView and ctx.kind == "authenticated"
                                  and binding.confirmed == 1
                                  and self._verify_client(ctx, evidence.operation, evidence.body, evidence))
                        self._b11._recheck(req, ("authenticated",), ctx)
                        _, actor, _ = self._b11._policy(ctx)
                        from .fixtures import fixture_id
                        p.require((actor.account_id, actor.publisher_id) ==
                                  (fixture_id("account", 1), fixture_id("publisher", 1)))
                        request_scope.enter_context(paired_view.scope(evidence.operation))
                    result, cookie = self._dispatch(m, ctx, binding, req, evidence, now, final_checks)
                # Recheck profile TTL after trusted callbacks; fail closed if
                # encryption/validation cannot finish before request expiry.
                p.require(type(result) is dict and self._check_message_deadline(m) is keys)
                event = None
                if evidence is not None:
                    if evidence.operation == "auth.complete" and result.get("kind") == "authenticated":
                        event = "passkey-accepted"
                    elif evidence.operation == "session.logout" and ctx.kind == "authenticated":
                        event = "signed-out"
                    elif evidence.operation in ("cards.available", "cards.mine") and ctx.kind == "authenticated":
                        event = "card-list-served"
                response = self._response(m, keys, encryption, result, cookie, audit_event=event)
                self._cleanup()
                if self._auth_finalize is not None and evidence is not None and m["operation"] in (DEVICE_AUTH | {
                        "auth.options", "auth.complete", "auth.recover", "auth.invitation.verify"}):
                    self._auth_finalize(evidence)
                bounds = [check() for check in final_checks]
                p.require(self._check_message_deadline(m) is keys)
                if bounds:
                    # All DB/state guards and session-renewal work are done.
                    # One final pair of clock samples checks the original
                    # UTC and monotonic caps together.
                    p.require(all(type(b) is CommitBounds for b in bounds))
                    # Preserve B62's existing clock-rollback latch even at
                    # the new final (sub-second UTC proof) sample.
                    utc = self._checked_utc()
                    mono = self._b11._now()
                    p.require(isinstance(utc,datetime) and utc.tzinfo is timezone.utc
                              and m["issued_at"] <= utc.timestamp() < m["expires_at"]
                              and all(b.utc_until is None or utc < b.utc_until for b in bounds)
                              and all(b.monotonic_until is None or mono < b.monotonic_until for b in bounds))
                    if m["server_encryption_kid"] in self._retiring:
                        p.require(mono < self._retiring[m["server_encryption_kid"]][1])
                self._hold_original_publication_deadline(m, bounds)
                operation = evidence.operation if evidence is not None else None
                from .haos_ib_anchor import IB_MUTATIONS
                if operation == "groups.publisher.propose":
                    intent = getattr(self,"_normal_proposals",None)
                elif operation in IB_MUTATIONS:
                    intent = getattr(self,"_normal_fictional_ib",None)
                else:
                    intent = getattr(self,"_paired_beta_intent",None)
                act_after_commit = (intent is not None
                    and operation in ({"cards.claim","loans.return","loans.retain","groups.publisher.propose"}|IB_MUTATIONS)
                    and result.get("status") == "awaiting_verification")
                if not act_after_commit:
                    return response  # contextmanager commits BEFORE the caller receives it.
            # Only an explicitly composed paired HAOS dispatcher may execute.
            # Keep the original encrypted pending result if guarded execution
            # or resealing cannot prove success; never claim a Desktop receipt.
            from .paired_beta_intent import PairedBetaIntentAdmission
            from .haos_reviewed_browser_intent import ReviewedHAOSIntentAdmission
            if operation == "groups.publisher.propose":
                from .haos_publisher_proposals import HAOSNormalProposalRoutes
                p.require(type(intent) is HAOSNormalProposalRoutes and intent.owner is self)
            elif operation in IB_MUTATIONS:
                from .haos_ib_anchor import HAOSFictionalIBRoutes
                p.require(type(intent) is HAOSFictionalIBRoutes and intent.owner is self)
            else:
                p.require(type(intent) in (PairedBetaIntentAdmission,ReviewedHAOSIntentAdmission)
                          and (operation != "loans.retain" or type(intent) is ReviewedHAOSIntentAdmission))
            try:
                result = (intent.execute(req,operation) if operation in IB_MUTATIONS
                          else intent.execute(req))
                with self._b11._transaction(None, origin, token):
                    _, _, still_fresh = self._b11._policy(ctx)
                    self._b11._recheck(req, ("authenticated",), ctx,
                                       deadlines=(still_fresh,),
                                       caps=tuple(b.monotonic_until for b in bounds if b.monotonic_until is not None))
                    p.require(self._binding(ctx.session_id) == binding
                              and self._check_message_deadline(m) is keys)
                    confirmed = self._response(m, keys, encryption, result)
                    self._b11._recheck(req, ("authenticated",), ctx, deadlines=(still_fresh,),
                                       caps=tuple(b.monotonic_until for b in bounds if b.monotonic_until is not None))
                    utc = self._checked_utc()
                    p.require(self._check_message_deadline(m) is keys
                              and all(b.utc_until is None or utc < b.utc_until for b in bounds))
                    self._hold_original_publication_deadline(m, bounds)
                    return confirmed
            except (p.Denied, AccessDenied, RateLimited, OSError):
                return response
        except (p.Denied, AccessDenied, RateLimited) as error:
            if (evidence is not None and
                    ((evidence.operation in ("auth.invitation.verify","groups.mine")
                      and getattr(self,"_reviewed_card_lease",None) is not None)
                     or (evidence.operation in ("cards.mine","cards.available") and ctx.kind == "authenticated"
                         and getattr(self,"_reviewed_card_lease",None) is not None)
                     or (evidence.operation in ("auth.transfer.redeem","auth.transfer.register")
                         and getattr(self,"_transfer_browser",False) is True))):
                # The normal fictional HAOS service keeps the exact server
                # checkpoint, not a traceback, account, URL, code or payload.
                allowed_modules = {"haos_login.py","haos_access_scope_broker.py","haos_version_gate.py",
                    "haos_publisher_invitation.py","invitations.py","passkey_auth.py",
                    "content_transport.py","session_security.py","access_policy.py","account_administration.py",
                    "content_profile.py","domain_guard.py","haos_congregation_views.py",
                    "haos_directory_portal.py","congregation_view_routes.py","storage.py",
                    "haos_account_version.py","haos_account_store.py","content_replay.py",
                    "haos_reviewed_browser_lease.py","haos_reviewed_browser_read.py",
                    "haos_offer_ack_browser.py","haos_shared_browser_read.py","haos_shared_card_intake.py"}
                trace = error.__traceback__
                checkpoint = None
                while trace is not None:
                    name = trace.tb_frame.f_code.co_filename.rsplit("/",1)[-1]
                    if name in allowed_modules and trace.tb_frame.f_code.co_name != "require":
                        checkpoint = f"{name}:{trace.tb_lineno}"
                    trace = trace.tb_next
                if checkpoint is not None:
                    print(f"LTM-PORTAL-CHECKPOINT {evidence.operation} {checkpoint}",flush=True)
            # No recipient available on unverified/malformed input. If the
            # request was authenticated to a live B11 binding, encrypt even denial.
            try:
                # The failed request has rolled back. Expire generations in a
                # separate committed transaction, even if the request was denied.
                self._maintain_keys()
                if verified is not None:
                    m, keys, encryption = verified
                    with self._b11._transaction(None, origin, token):
                        p.require(self._check_message_deadline(m) is keys)
                        event = None
                        if m["operation"] == "auth.complete":
                            event = "passkey-denied"
                        elif m["operation"] in ("cards.available", "cards.mine") and ctx.kind == "authenticated":
                            event = "card-list-denied"
                        response = self._response(m, keys, encryption,
                            {"status": "rejected", "error": {"code": "DENIED", "message": "Denied",
                             "retryable": False, "correlation_id": m["request_id"]}}, audit_event=event)
                        p.require(self._check_message_deadline(m) is keys)
                        self._hold_original_publication_deadline(m)
                        return response
            except Exception:
                pass
            return Reply(400, "DENIED")
        except Exception:
            # Unknown outcome/commit failure: no success, exception or plaintext details.
            return Reply(503, "UNAVAILABLE")
