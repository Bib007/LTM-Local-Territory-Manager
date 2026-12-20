"""Own V2 fixture keys and their guarded database lifetime, before HTTP wiring."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import threading

from . import content_profile as p
from . import fixture_content_v2 as codec
from .access_policy import AccessDenied, require
from .account_administration import AccountAdministration
from . import sync_directory
from .assignment_inbox import SyntheticInbox
from .content_transport import ContentTransport, ServerKeys, VerifiedEnvelope
from .content_replay import ReplayJournal
from .passkey_auth import PasskeyAuth
from .config import PRIVATE_FIXTURE_RP
from .invitations import Decision, Invitations, PURPOSE, TTL as INVITATION_TTL
from .card_assignments import _load, _pack, _time
from .card_delivery import ProtectedCardDelivery
from .ib import IBChanges
from .contract_version import V2, fixture_contract
from .session_security import COOKIE, SessionSecurity, TOKEN, cookie_header, clear_cookie_header

FIXTURE_V2_COOKIE = "__Host-ltm_portal_fixture_v2"
_DESKTOP_INVITE = "account.invite"


@dataclass(frozen=True, repr=False)
class _FixtureV2Channel:
    inbox: SyntheticInbox
    owner: object
    connection: object
    source: object
    origin: str
    keys: ServerKeys

    @contextmanager
    def _transaction(self, *, write):
        with self.inbox._guarded_transaction(connection=self.connection, source=self.source,
                owner=self.owner, write=write) as (db, checks):
            require(fixture_contract(db) == V2)
            yield db, checks

    def _instance(self, db):
        rows = db.execute("SELECT installation_id,epoch_id,ib_enabled FROM instance").fetchall()
        require(len(rows) == 1 and rows[0][2] == 0
                and rows[0][:2] == self.inbox.binding.identity()[1:3])
        return rows[0][:2]

    def _provision(self):
        # No caller-supplied key and no overlap with keys from a previous
        # process. A prior generation remains durably revoked after restart.
        signing, encryption = map(p.kid, self.keys.public())
        with self._transaction(write=True) as (db, _):
            identity = self._instance(db)
            db.execute("UPDATE b62_server_keys SET state='revoked' WHERE state != 'revoked'")
            db.execute("INSERT INTO b62_server_keys VALUES (?,?,?,?,?)",
                       (signing, encryption, *identity, "active"))

    def descriptor(self):
        """Trusted launcher output. Not an online trust source."""
        signing, encryption = self.keys.public()
        with self._transaction(write=False) as (db, _):
            installation, epoch = self._instance(db)
            require(db.execute("""SELECT signing_kid,encryption_kid,installation_id,epoch_id
                                  FROM b62_server_keys WHERE state='active'""").fetchall() ==
                    [(p.kid(signing), p.kid(encryption), installation, epoch)])
            descriptor = codec.validate_descriptor(dict(profile=codec.PROFILE,
                contract_version=codec.VERSION, origin=self.origin, installation_id=installation,
                security_epoch_id=epoch, signing_jwk=signing, encryption_jwk=encryption,
                signing_kid=p.kid(signing), encryption_kid=p.kid(encryption)), origin=self.origin)
        return descriptor


@contextmanager
def _open_fixture_v2_channel(inbox, *, connection, source, origin):
    """Opt-in disposable, paired test slot, with a verified live Desktop witness."""
    require(type(inbox) is SyntheticInbox and inbox.binding.contract_version == V2
            and connection is not None)
    codec.require_origin(origin)
    with inbox._owned_writer() as owner:
        keys = ServerKeys(p.ECKey.generate_key("P-256"), p.ECKey.generate_key("P-256"))
        channel = _FixtureV2Channel(inbox, owner, connection, source, origin, keys)
        channel._provision()
        yield channel


class _GuardedV2Sessions(SessionSecurity):
    """Existing B11 context transitions but no ordinary SQLite commit path."""

    def __init__(self, channel, *, monotonic=None):
        require(type(channel) is _FixtureV2Channel)
        channel.descriptor()  # exact owner, active generation and current witness
        self._channel = channel
        self._guard_checks = None
        db = channel.owner.db
        clock = channel.inbox.clock
        authority = AccountAdministration(db,
            freshness_for=sync_directory.account_freshness(db, channel.source, clock))
        self._initialize(db, authority, origin=channel.origin, monotonic=monotonic, clock=clock)

    @contextmanager
    def _transaction(self, category, origin, token=None):
        with self._lock:
            now = self._now()
            key = self._digest(b"rate:", token) if type(token) is str and TOKEN.fullmatch(token) else None
            if category is not None:
                self._rate(now, category, key)
            require(type(origin) is str and origin == self._origin)
            with self._channel._transaction(write=True) as (db, checks):
                require(db is self._db and self._guard_checks is None)
                try:
                    self._guard_checks = checks
                    now = self._now()
                    db.execute("DELETE FROM temp.b11_sessions WHERE absolute_until<=? OR idle_until<=?",
                               (now, now))
                    yield now
                finally:
                    self._guard_checks = None


class _FixtureV2AuthTransport(ContentTransport):
    """Encrypted, paired fixture authentication and cards, no mounted HTTP route."""

    _AUTH_OPERATIONS = frozenset(("bootstrap.begin", "bootstrap.confirm", PURPOSE,
                            "auth.options", "auth.complete", "session.logout", "session.rotate"))
    _CARD_OPERATIONS = frozenset(("cards.available", "cards.mine", "cards.detail", "cards.s12",
                                  "cards.claim", "loans.retain", "loans.return"))

    def __init__(self, channel, *, monotonic=None, synthetic_ib_display=False, auth_only=False):
        require(type(channel) is _FixtureV2Channel and type(synthetic_ib_display) is bool
                and type(auth_only) is bool and not (auth_only and synthetic_ib_display)
                and (not synthetic_ib_display or channel.inbox._synthetic_ib_enabled))
        self._channel = channel
        self._db = channel.owner.db
        self._active = channel.keys
        self._retiring, self._revoked = {}, set()
        self._origin = channel.origin
        self._clock = channel.inbox.clock
        self._clock_lock = threading.Lock()
        self._last_utc, self._clock_failed = -1, False
        self._otp = self._auth_finalize = self._auth_revoke = None
        self._b11 = _GuardedV2Sessions(channel, monotonic=monotonic)
        self._journal = ReplayJournal(self._db)
        self._approved_invitation = None
        self._desktop_invitation = None
        accounts = self._b11._authority
        self._invitations = Invitations(self._db, accounts,
                                        verify_admin=self._matches_fixture_invitation,
                                        clock=self._clock)
        # Use the exact guarded C17/D21 material provider, including its
        # envelope shape. Only the closed fixture allowlist can be wired.
        self._auth_only = auth_only
        permitted = frozenset() if auth_only else self._CARD_OPERATIONS
        if synthetic_ib_display:
            # Explicitly opted-in fictional own-card read only: no edits,
            # references, case submissions, IB PDFs, or production switch.
            api = IBChanges(self._db, accounts, authority=channel.source,
                stream_id=channel.inbox.portal_stream, clock=self._clock, synthetic_ib_enabled=True,
                authoritative_snapshots=True, synthetic_ib_display=True)
            permitted = permitted | {"ib.entries"}
        else:
            api = channel.inbox._api(self._db, accounts, channel.source, material=True)
        require(isinstance(api, ProtectedCardDelivery))
        routes = api.routes()
        self._routes = {operation: routes[operation] for operation in permitted}
        self._b11._authority = api
        self._auth = PasskeyAuth(self._db, origin=self._origin, rp_id=PRIVATE_FIXTURE_RP,
                                 verify_grant=self._invitations.verify_grant,
                                 clock=self._clock, monotonic=self._b11._mono)
        self._auth_rate = self._auth.charge
        self._auth_finalize = self._finalize_auth
        self._b11._verify_recovery = self._auth.recover
        self._b11._challenge = self._auth.options
        self._b11._verify_passkey = self._auth.complete
        self._b11._verify_client = self._verify_client
        self._b11._request_deadline = self._check_evidence_deadline
        self._db.execute("""CREATE TEMP TABLE b62_bindings (
            session_id TEXT PRIMARY KEY NOT NULL, client_id TEXT UNIQUE NOT NULL,
            signing BLOB NOT NULL, encryption BLOB NOT NULL, server_kid TEXT NOT NULL,
            challenge TEXT, confirmed INTEGER NOT NULL CHECK(confirmed IN (0,1))
        ) STRICT""")

    def _matches_fixture_invitation(self, decision):
        # The test launcher selected one exact decision; this is not proof of
        # F33 Desktop administration or delivery. Nothing in HTTP can call it.
        if type(decision) is not Decision or decision != self._approved_invitation:
            return False
        if self._desktop_invitation is not None:
            verify = getattr(self._channel.source, "verify_invitation_event", None)
            return callable(verify) and verify(self._desktop_invitation, latest=True) is True
        return True

    def _issue_committed_desktop_invitation(self, raw):
        """Mint one local test token from an exact already-committed bound Desktop event."""
        require(self._approved_invitation is None)
        event = _load(raw)
        require(_pack(event) == raw and event["event_type"] == _DESKTOP_INVITE)
        data = event["payload"]
        with self._b11._transaction(None, self._origin):
            installation, epoch = self._b11._instance()
            verified = self._db.execute("""SELECT e.stream_sequence,r.envelope_sha256
                FROM events e JOIN c16_receipts r ON e.event_id=r.event_id
                JOIN d21_inbox d ON d.event_id=e.event_id AND d.sequence=e.stream_sequence
                  AND d.envelope_sha256=r.envelope_sha256
                WHERE e.event_id=? AND e.event_type=? AND e.installation_id=? AND e.peer_id=?
                  AND e.security_epoch_id=? AND e.stream_id=?""",
                (event["event_id"], _DESKTOP_INVITE, self._channel.inbox.binding.desktop_id,
                 installation, epoch, self._channel.inbox.desktop_stream)).fetchone()
            require(verified == (event["stream_sequence"],p.digest(event)))
            self._desktop_invitation = raw
            issued, expires = _time(event["occurred_at"]), _time(data["expires_at"])
            decision = Decision(data["account_id"],data["publisher_id"],installation,epoch,
                data["auth_revision"],PURPOSE,event["stream_sequence"],
                int(issued.timestamp()),int(expires.timestamp()))
            self._approved_invitation = decision
            invitation, deadline = self._invitations._issue_locked(decision)
            self._b11._guard_checks.append(lambda: min(deadline,self._invitations._authorize(decision)))
        return invitation

    def _issue_fixture_invitation(self, account_id):
        """One local token for an existing, currently authorized paired test account."""
        require(self._approved_invitation is None)
        with self._b11._transaction(None, self._origin):
            installation, epoch = self._b11._instance()
            allowed = self._invitations.authority.authorization(account_id)
            require(allowed is not None and allowed.role == "publisher")
            now = self._checked_utc()
            start = int(now.timestamp())
            cutoff = int(allowed.freshness.expires_at.timestamp())
            decision = Decision(account_id, allowed.publisher_id, installation, epoch,
                allowed.revision, PURPOSE, 1, start, min(start + INVITATION_TTL, cutoff))
            self._approved_invitation = decision
            # Even an uncertain commit will not allow another issue through
            # this process: the exact decision remains bound.
            invitation, deadline = self._invitations._issue_locked(decision)
            self._b11._guard_checks.append(lambda: min(deadline, self._invitations._authorize(decision)))
        return invitation

    def _finalize_auth(self, evidence):
        mono_until, utc_until = self._db.execute("""SELECT mono_until,utc_until
            FROM temp.b12_final_deadlines WHERE request_id=?""", (evidence.request_id,)).fetchone()
        self._auth.finalize(evidence)
        def final():
            self._auth._live(mono_until, utc_until)
            utc = self._checked_utc()
            remaining = mono_until - self._b11._now()
            require(remaining > 0)
            return min(datetime.fromtimestamp(utc_until, timezone.utc), utc + timedelta(seconds=remaining))
        self._b11._guard_checks.append(final)

    def _descriptor(self, keys, instance):
        require(keys is self._active and len(instance) == 2)
        signing, encryption = keys.public()
        return codec.validate_descriptor(dict(profile=codec.PROFILE, contract_version=codec.VERSION,
            origin=self._origin, installation_id=instance[0], security_epoch_id=instance[1],
            signing_jwk=signing, encryption_jwk=encryption, signing_kid=p.kid(signing),
            encryption_kid=p.kid(encryption)), origin=self._origin)

    def descriptor(self):
        return self._channel.descriptor()

    def _validate_wire(self, message):
        codec.validate_message(message, self._time(), origin=self._origin, direction=p.B2P)
        p.require(message["operation"] in self._AUTH_OPERATIONS or message["operation"] in self._routes)
        return message

    def _verify_wire(self, parsed, signer):
        message = parsed._verify(signer, self._time(),
            lambda m, at: codec.validate_message(m, at, origin=self._origin, direction=p.B2P))
        p.require(message["operation"] in self._AUTH_OPERATIONS or message["operation"] in self._routes)
        return message

    def _seal_wire(self, message, signer, recipient, now):
        return codec.seal(message, signer, recipient, now, origin=self._origin, direction=p.P2B)

    def _check_evidence_deadline(self, evidence):
        p.require(type(evidence) is VerifiedEnvelope and evidence.contract_version == V2
                  and evidence.origin == self._origin)
        return self._check_deadline(evidence.server_encryption_kid, evidence.issued_at, evidence.expires_at)

    def _hold_original_publication_deadline(self, message, bounds=()):
        def final():
            self._check_message_deadline(message)
            now = self._checked_utc()
            mono = self._b11._now()
            deadlines = [datetime.fromtimestamp(message["expires_at"], timezone.utc)]
            for bound in bounds:
                if bound.utc_until is not None:
                    deadlines.append(bound.utc_until)
                if bound.monotonic_until is not None:
                    require(bound.monotonic_until > mono)
                    deadlines.append(now + timedelta(seconds=bound.monotonic_until - mono))
            return min(deadlines)
        self._b11._guard_checks.append(final)

    def _session_cookie(self, token):
        return cookie_header(token).replace(COOKIE + "=", FIXTURE_V2_COOKIE + "=", 1)

    def _clear_session_cookie(self):
        return clear_cookie_header().replace(COOKIE + "=", FIXTURE_V2_COOKIE + "=", 1)

    def _maintain_keys(self):
        # V2 fixture does not allow overlapping generations. Reopen through
        # the guarded channel to retire and replace the old generation.
        pass

    def rotate_keys(self, *_args, **_kwargs):
        raise AccessDenied()

    def revoke_key(self, *_args, **_kwargs):
        raise AccessDenied()

    def revoke_account(self, *_args, **_kwargs):
        raise AccessDenied()
