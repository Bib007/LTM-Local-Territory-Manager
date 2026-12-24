"""D19 local control and transport credential registry, synthetic only.

No browser route, remote admin operation, or sync authorization is provided.
The operator public key is provisioned out of band by the trusted local
process. Commands are signed by a separate local administrator, never by
a service peer. No private key or raw pairing secret is stored in SQLite.
"""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from uuid import uuid4

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .access_policy import AccessDenied, require, uuid, emergency_stopped
from .storage import _check_files, _existing_header
from .contract_version import fixture_contract, V2
from .peer_tls import presented_client_fingerprint, private_key_path
from .peer_deadlines import DeadlineError, PROCESS_DEADLINES

VERSION = "1.0.0"
PAIR_SECONDS = 120
OVERLAP_SECONDS = 300
MAX_ATTEMPTS = 5


class Quarantined(AccessDenied):
    """Authenticated transport is not independent restore authorization."""


def pin(value):
    require(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None)
    return value


@dataclass(frozen=True)
class Binding:
    desktop_id: str
    portal_id: str
    epoch_id: str
    desktop_pin: str
    portal_pin: str
    contract_version: str = VERSION

    def checked(self):
        for value in (self.desktop_id, self.portal_id, self.epoch_id):
            uuid(value)
        require(self.desktop_id != self.portal_id and self.contract_version in (VERSION,V2))
        pin(self.desktop_pin)
        pin(self.portal_pin)
        require(self.desktop_pin != self.portal_pin)
        return self

    def identity(self):
        return (self.desktop_id, self.portal_id, self.epoch_id, self.contract_version)

    def fields(self):
        return (*self.identity(), self.desktop_pin, self.portal_pin)


def admin_message(action, nonce, deadline, binding, credential_id=None, rotation_id=None):
    """Fixed local signing format; NOT an A05 network message."""
    require(action in ("pair", "rotate", "revoke"))
    uuid(nonce)
    require(type(deadline) is int)
    require(type(binding) is Binding)
    binding.checked()
    if credential_id is not None:
        uuid(credential_id)
    if rotation_id is not None:
        require(action == "rotate")
        uuid(rotation_id)
    return json.dumps(["ltm-d19-local-admin-v2", action, nonce, deadline,
                       *binding.fields(), credential_id, rotation_id],
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _admin_pin(key):
    return hashlib.sha256(key.public_bytes(serialization.Encoding.Raw,
                                          serialization.PublicFormat.Raw)).hexdigest()


def admin_root_message(portal_id, epoch_id, nonce, deadline, public_key):
    for value in (portal_id, epoch_id, nonce):
        uuid(value)
    require(type(deadline) is int and isinstance(public_key, Ed25519PublicKey))
    return json.dumps(["ltm-d19-local-admin-root-v1", portal_id, epoch_id,
                       nonce, deadline, _admin_pin(public_key)],
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")


def pairing_message(challenge_id, code, binding):
    """Both service keys sign the exact single-use ceremony, not a wire event."""
    uuid(challenge_id)
    require(type(binding) is Binding and type(code) is str and len(code) == 43 and code.isascii())
    binding.checked()
    return json.dumps(["ltm-d19-pair-possession-v1", challenge_id,
                       hashlib.sha256(code.encode("ascii")).hexdigest(), *binding.fields()],
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")


def rotation_receipt_message(rotation_id, previous_id, credential_id, binding, overlap_until):
    """Local receipt of the original committed P overlap, not an A05 message."""
    for value in (rotation_id, previous_id, credential_id):
        uuid(value)
    require(type(binding) is Binding and type(overlap_until) is int)
    binding.checked()
    return json.dumps(["ltm-d19-rotation-receipt-v1", rotation_id, previous_id,
                       credential_id, *binding.fields(), overlap_until],
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _ec_key(key):
    return isinstance(key, (ec.EllipticCurvePublicKey, ec.EllipticCurvePrivateKey)) and isinstance(
        key.curve, (ec.SECP256R1, ec.SECP384R1))


def _certificates(binding, desktop_certificate, portal_certificate, now):
    """Pin each leaf AND require distinct actual keys and TLS certificate roles.

    Chain validation remains OpenSSL's job at mutual TLS handshake. An
    independently approved fingerprint cannot be substituted by a remote claim.
    """
    keys = []
    instant = datetime.fromtimestamp(now, timezone.utc)
    try:
        for raw, expected, usage, opposite in (
                (desktop_certificate, binding.desktop_pin, ExtendedKeyUsageOID.CLIENT_AUTH,
                 ExtendedKeyUsageOID.SERVER_AUTH),
                (portal_certificate, binding.portal_pin, ExtendedKeyUsageOID.SERVER_AUTH,
                 ExtendedKeyUsageOID.CLIENT_AUTH)):
            require(type(raw) is bytes and 0 < len(raw) <= 65536)
            cert = x509.load_der_x509_certificate(raw)
            require(hmac.compare_digest(cert.fingerprint(hashes.SHA256()).hex(), expected)
                    and cert.not_valid_before_utc <= instant < cert.not_valid_after_utc
                    and not cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
            usages = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
            require(usage in usages and opposite not in usages)
            key = cert.public_key()
            require(_ec_key(key))
            keys.append(key)
        require(keys[0].public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
                != keys[1].public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))
        return keys
    except (ValueError, TypeError, x509.ExtensionNotFound, OverflowError):
        raise AccessDenied() from None


def sign_local_proof(key_file, challenge_id, code, binding):
    """Portal signs locally with its OWN private key; never import a D key."""
    try:
        key = serialization.load_pem_private_key(Path(private_key_path(key_file)).read_bytes(), password=None)
        require(_ec_key(key))
        return key.sign(pairing_message(challenge_id, code, binding), ec.ECDSA(hashes.SHA256()))
    except (OSError, ValueError, TypeError):
        raise AccessDenied() from None


class PairingRegistry:
    def __init__(self, path, *, admin_public_key, clock=time.time, deadlines=None):
        require(isinstance(admin_public_key, Ed25519PublicKey))
        self.path = path
        self.admin = admin_public_key
        self.clock = clock
        self.deadlines = PROCESS_DEADLINES if deadlines is None else deadlines
        self.scope = str(path)

    def prepare_admin(self):
        """Generate the one-time monotone window BEFORE the operator signs."""
        try:
            return self.deadlines.prepare(self.scope, "admin", self.clock(), PAIR_SECONDS)
        except (ValueError, OverflowError):
            raise AccessDenied() from None

    def _now(self):
        return int(self.clock())

    def _check_registry_file(self):
        _check_files(self.path)
        _existing_header(self.path)

    def _check_registry_identity(self, db):
        """The fixture uses the existing Portal database identity."""

    @contextmanager
    def _transaction(self, *, initial=False):
        try:
            self._check_registry_file()
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True,
                                         isolation_level=None, timeout=5)) as db:
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA synchronous=FULL")
                require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
                db.execute("BEGIN IMMEDIATE")
                try:
                    require(db.execute("PRAGMA user_version").fetchone()[0] >= 18)
                    self._check_registry_identity(db)
                    # Reject a regressing/unavailable monotonic source even on
                    # ordinary credential checks; do not make a new time origin.
                    self.deadlines.observe(self.clock())
                    now = self._now()
                    rows = db.execute("SELECT high_water FROM d19_clock").fetchall()
                    if not rows:
                        require(initial and now >= 0 and
                                all(db.execute("SELECT 1 FROM " + table).fetchone() is None
                                    for table in ("d19_admin_root", "d19_peer", "d19_credentials",
                                                  "d19_challenges", "d19_admin_commands")))
                        db.execute("INSERT INTO d19_clock VALUES (1,?)", (now,))
                    else:
                        require(len(rows) == 1 and now >= rows[0][0])
                        db.execute("UPDATE d19_clock SET high_water=? WHERE singleton=1", (now,))
                    db.execute("SAVEPOINT d19_operation")
                    try:
                        if not initial:
                            self._require_root(db)
                        yield db
                    except BaseException:
                        # Keep the observed clock even when an operation is
                        # denied, so an expired code cannot reopen on rollback.
                        if db.in_transaction:
                            db.execute("ROLLBACK TO d19_operation")
                            db.execute("RELEASE d19_operation")
                            db.execute("COMMIT")
                        raise
                    db.execute("RELEASE d19_operation")
                    db.execute("COMMIT")
                except BaseException:
                    if db.in_transaction:
                        db.execute("ROLLBACK")
                    raise
        except (sqlite3.Error, OSError, ValueError):
            raise AccessDenied() from None

    @staticmethod
    def _time(db):
        return db.execute("SELECT high_water FROM d19_clock WHERE singleton=1").fetchone()[0]

    def _require_root(self, db):
        instance = db.execute("SELECT installation_id,epoch_id FROM instance").fetchall()
        require(len(instance) == 1 and
                db.execute("SELECT portal_id,epoch_id,public_key_sha256 FROM d19_admin_root").fetchall()
                == [(*instance[0], _admin_pin(self.admin))])

    def provision_admin(self, portal_id, epoch_id, *, nonce, deadline, signature):
        """One-time local provisioning of an independently installed admin root.

        No listener or constructor ever creates/replaces it. A missing root
        after pairing is a denial; replacing the admin key needs recovery.
        The OS-local provisioning process is the initial trust boundary.
        """
        with self._transaction(initial=True) as db:
            now = self._time(db)
            require(type(deadline) is int and now < deadline <= now + PAIR_SECONDS
                    and type(signature) is bytes and
                    db.execute("SELECT installation_id,epoch_id FROM instance").fetchall()
                    == [(portal_id, epoch_id)] and
                    all(db.execute("SELECT 1 FROM " + table).fetchone() is None
                        for table in ("d19_admin_root", "d19_peer", "d19_credentials",
                                      "d19_challenges", "d19_admin_commands")))
            try:
                self.admin.verify(signature, admin_root_message(portal_id, epoch_id,
                                                                 nonce, deadline, self.admin))
            except (InvalidSignature, ValueError, TypeError):
                raise AccessDenied() from None
            window = self.deadlines.take(self.scope, "admin", nonce, self.clock(),
                                         deadline=deadline)
            db.execute("INSERT INTO d19_admin_root VALUES (1,?,?,?)",
                       (portal_id, epoch_id, _admin_pin(self.admin)))
            db.execute("INSERT INTO d19_admin_commands VALUES (?)", (nonce,))
            self.deadlines.check(window, self.clock())

    @staticmethod
    def _instance(db, binding):
        require(type(binding) is Binding)
        binding.checked()
        require(binding.contract_version == fixture_contract(db))
        require(db.execute("SELECT installation_id,epoch_id FROM instance").fetchall()
                == [(binding.portal_id, binding.epoch_id)])

    @staticmethod
    def _peer(db):
        return db.execute("SELECT desktop_id,portal_id,epoch_id,contract_version FROM d19_peer").fetchone()

    def _active(self, db, now):
        rows = db.execute("SELECT credential_id,desktop_pin,portal_pin,overlap_until "
                          "FROM d19_credentials WHERE revoked_at IS NULL "
                          "AND activated_at<=? AND (overlap_until IS NULL OR overlap_until>?)",
                          (now, now)).fetchall()
        # Missing process-local overlap evidence (including restart) retires
        # only the old overlapping credential, never refreshes its deadline.
        return [row for row in rows if row[3] is None or self.deadlines.find(
            self.scope, "overlap", row[0], self.clock(), deadline=row[3],
            context=row[1:3]) is not None]

    def _admin(self, db, action, nonce, deadline, binding, credential_id, signature, now,
               rotation_id=None):
        require(now < deadline <= now + PAIR_SECONDS and type(signature) is bytes)
        try:
            self.admin.verify(signature, admin_message(action, nonce, deadline,
                                                       binding, credential_id, rotation_id))
        except (InvalidSignature, ValueError, TypeError):
            raise AccessDenied() from None
        window = self.deadlines.take(self.scope, "admin", nonce, self.clock(), deadline=deadline)
        db.execute("INSERT INTO d19_admin_commands VALUES (?)", (nonce,))
        return window

    def issue(self, binding, *, nonce, deadline, signature, desktop_certificate,
              portal_certificate, previous_id=None, rotation_id=None):
        """Explicit local approval of independently compared fingerprints.

        No implicit issuance after loss or restart. A rotation must name the
        currently active, non-overlap credential; a previous peer never resets.
        """
        with self._transaction() as db:
            now = self._time(db)
            self._instance(db, binding)
            _certificates(binding, desktop_certificate, portal_certificate, now)
            require(not emergency_stopped(db))
            window = self._admin(db, "pair" if previous_id is None else "rotate",
                                 nonce, deadline, binding, previous_id, signature, now, rotation_id)
            pending = db.execute("SELECT challenge_id,expires_at FROM d19_challenges WHERE consumed=0 "
                                 "AND expires_at>? AND attempts<?", (now, MAX_ATTEMPTS)).fetchall()
            require(not any(self.deadlines.find(self.scope, "challenge", cid, self.clock(),
                                                deadline=expires) is not None
                            for cid, expires in pending))
            peer = self._peer(db)
            active = self._active(db, now)
            if previous_id is None:
                require(peer is None and not active and
                        db.execute("SELECT 1 FROM d19_credentials").fetchone() is None)
            else:
                require(peer == binding.identity() and len(active) == 1
                        and active[0][0] == previous_id and active[0][3] is None)
                _, old_d, old_p, _ = active[0]
                require((old_d, old_p) != (binding.desktop_pin, binding.portal_pin))
                for column, old, new in (("desktop_pin", old_d, binding.desktop_pin),
                                         ("portal_pin", old_p, binding.portal_pin)):
                    if old != new:
                        require(db.execute("SELECT 1 FROM d19_credentials WHERE " + column + "=?",
                                           (new,)).fetchone() is None)
            challenge_id = rotation_id if rotation_id is not None else str(uuid4())
            code = secrets.token_urlsafe(32)
            digest = hashlib.sha256(code.encode("ascii")).digest()
            db.execute("INSERT INTO d19_challenges(challenge_id,desktop_id,portal_id,epoch_id,"
                       "contract_version,desktop_pin,portal_pin,previous_id,verifier,expires_at) "
                       "VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (challenge_id, *binding.fields(), previous_id, digest, deadline))
            # The pairing code inherits the original ADMIN window. Issuing it
            # later does not buy a second 120 seconds.
            self.deadlines.remember(self.scope, "challenge", challenge_id, window, self.clock())
        return challenge_id, code

    def redeem(self, challenge_id, code, binding, *, desktop_certificate,
               portal_certificate, desktop_proof, portal_proof):
        """Local ceremony only, not a wire endpoint. Each failure is durable.

        The exact key fingerprints were independently approved in issue().
        Each key proves possession by signing the same challenge and binding;
        OpenSSL separately validates the certificate chain at actual mutual TLS.
        Return only after SQLite FULL commit. Never grant sync here.
        """
        uuid(challenge_id)
        result = None
        with self._transaction() as db:
            now = self._time(db)
            row = db.execute("SELECT desktop_id,portal_id,epoch_id,contract_version,"
                             "desktop_pin,portal_pin,previous_id,verifier,expires_at,attempts,consumed "
                             "FROM d19_challenges WHERE challenge_id=?", (challenge_id,)).fetchone()
            require(row is not None and row[8] > now and row[9] < MAX_ATTEMPTS and not row[10])
            window = self.deadlines.find(self.scope, "challenge", challenge_id, self.clock(),
                                         deadline=row[8])
            require(window is not None)
            db.execute("UPDATE d19_challenges SET attempts=attempts+1 WHERE challenge_id=?",
                       (challenge_id,))
            try:
                self._instance(db, binding)
                valid = (binding.fields() == row[:6] and type(code) is str
                         and len(code) == 43 and code.isascii()
                         and hmac.compare_digest(hashlib.sha256(code.encode("ascii")).digest(), row[7])
                         and not emergency_stopped(db))
                if valid:
                    keys = _certificates(binding, desktop_certificate, portal_certificate, now)
                    message = pairing_message(challenge_id, code, binding)
                    for key, proof in zip(keys, (desktop_proof, portal_proof)):
                        require(type(proof) is bytes and 0 < len(proof) <= 256)
                        key.verify(proof, message, ec.ECDSA(hashes.SHA256()))
            except (AccessDenied, InvalidSignature, ValueError, TypeError):
                valid = False
            if valid:
                self.deadlines.check(window, self.clock())
                peer = self._peer(db)
                old = row[6]
                overlap = None
                if old is None:
                    require(peer is None and db.execute("SELECT 1 FROM d19_credentials").fetchone() is None)
                    db.execute("INSERT INTO d19_peer VALUES (1,?,?,?,?)", binding.identity())
                else:
                    active = self._active(db, now)
                    require(peer == binding.identity() and len(active) == 1
                            and active[0][0] == old and active[0][3] is None)
                    wall = self.clock()
                    require(int(wall) >= now)
                    overlap = self.deadlines.capture(wall, now + OVERLAP_SECONDS,
                                                     context=active[0][1:3])
                    db.execute("UPDATE d19_credentials SET overlap_until=? WHERE credential_id=?",
                               (overlap.wall_until, old))
                result = str(uuid4())
                db.execute("INSERT INTO d19_credentials VALUES (?,?,?,?,NULL,NULL)",
                           (result, binding.desktop_pin, binding.portal_pin, now))
                db.execute("UPDATE d19_challenges SET consumed=1 WHERE challenge_id=?", (challenge_id,))
                self.deadlines.check(window, self.clock())
                if overlap is not None:
                    self.deadlines.remember(self.scope, "overlap", old, overlap, self.clock())
        require(result is not None)
        return result

    def rotation_receipt(self, challenge_id, binding, *, key_file):
        """Sign the committed original overlap for D's pre-rotation nonce.

        D must already possess its own monotonic intent for challenge_id.
        A receipt issued late cannot extend either clock, and no receipt is
        produced for an expired/unknown overlap or a revoked new credential.
        """
        uuid(challenge_id)
        with self._transaction() as db:
            self._instance(db, binding)
            row = db.execute("SELECT desktop_id,portal_id,epoch_id,contract_version,"
                             "desktop_pin,portal_pin,previous_id,consumed FROM d19_challenges "
                             "WHERE challenge_id=?", (challenge_id,)).fetchone()
            require(row is not None and row[:6] == binding.fields() and row[6] is not None and row[7] == 1
                    and self._peer(db) == binding.identity() and not emergency_stopped(db))
            active = self._active(db, self._time(db))
            old = [r for r in active if r[0] == row[6] and r[3] is not None]
            new = [r for r in active if r[1:3] == (binding.desktop_pin, binding.portal_pin)
                   and r[3] is None]
            require(len(old) == len(new) == 1)
            previous_id, _, _, overlap_until = old[0]
            credential_id = new[0][0]
            message = rotation_receipt_message(challenge_id, previous_id, credential_id,
                                               binding, overlap_until)
        # No network or private key transfer; the local P signer operates
        # outside SQLite. D checks the signature against the pinned P leaf.
        try:
            key = serialization.load_pem_private_key(Path(private_key_path(key_file)).read_bytes(), password=None)
            require(_ec_key(key))
            return overlap_until, key.sign(message, ec.ECDSA(hashes.SHA256()))
        except (OSError, ValueError, TypeError):
            raise AccessDenied() from None

    def revoke(self, binding, credential_id, *, nonce, deadline, signature):
        uuid(credential_id)
        with self._transaction() as db:
            now = self._time(db)
            self._instance(db, binding)
            require(self._peer(db) == binding.identity())
            window = self._admin(db, "revoke", nonce, deadline, binding, credential_id, signature, now)
            require(db.execute("UPDATE d19_credentials SET revoked_at=? "
                               "WHERE credential_id=? AND desktop_pin=? AND portal_pin=? "
                               "AND revoked_at IS NULL",
                               (now, credential_id, binding.desktop_pin, binding.portal_pin)).rowcount == 1)
            self.deadlines.check(window, self.clock())

    def transport_binding(self, connection, *, local_pin, binding):
        """Re-read current credential state for EVERY operation.

        Only the live socket can supply the client pin. The local pin comes
        from the listener's loaded certificate, not a request field.
        This returns transport evidence, NOT permission to sync.
        """
        require(type(binding) is Binding)
        binding.checked()
        require(pin(local_pin) == binding.portal_pin
                and presented_client_fingerprint(connection) == binding.desktop_pin)
        with self._transaction() as db:
            return self._transport_binding_locked(db, connection, local_pin=local_pin, binding=binding)

    def _transport_binding_locked(self, db, connection, *, local_pin, binding):
        """Transport recheck on an already writer-locked local database.

        No socket reads/writes; TLS metadata only. This never grants sync
        authority. D21 synthetic intake uses it immediately before commit.
        """
        require(db.in_transaction and type(binding) is Binding and connection.fileno() >= 0)
        binding.checked()
        require(pin(local_pin) == binding.portal_pin
                and presented_client_fingerprint(connection) == binding.desktop_pin)
        self._require_root(db)
        self._instance(db, binding)
        self.deadlines.observe(self.clock())
        now = self._now()
        require(now >= self._time(db) and not emergency_stopped(db)
                and self._peer(db) == binding.identity())
        matches = [r[0] for r in self._active(db, now)
                   if r[1:3] == (binding.desktop_pin, binding.portal_pin)]
        require(len(matches) == 1)
        return matches[0]

    def _status_binding(self, db, connection, local_pin):
        peer = self._peer(db)
        require(peer is not None)
        return Binding(peer[0], peer[1], peer[2],
                       presented_client_fingerprint(connection), local_pin, peer[3])

    def authorize_transport_status(self, connection, *, local_pin):
        """One transport-only probe, with no route to data or sync authority."""
        with self._transaction() as db:
            binding = self._status_binding(db, connection, local_pin)
            self._transport_binding_locked(db, connection, local_pin=local_pin, binding=binding)
            return binding

    def authorize_status(self, connection, *, local_pin):
        self.authorize_transport_status(connection, local_pin=local_pin)
        raise Quarantined()

    def authorize_sync(self, connection, *, local_pin, binding):
        self.transport_binding(connection, local_pin=local_pin, binding=binding)
        # G41 must independently verify rollback/fencing evidence for BOTH
        # sides and serialize it with the domain transaction. No provider
        # exists yet: fail closed even if the remote reports an intact guard.
        raise Quarantined()
