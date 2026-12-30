"""D19 Desktop-local peer registry and outbound adapter.

This does not import Portal or open a Desktop user database. Provisioning is an
explicit local administrative ceremony, separate from the service credential.
Each concrete store restricts its own private registry and admin secret.
There is no browser endpoint, automatic creation, repair or sync authorization.
"""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import subprocess
import tempfile
import threading
import time
import weakref
from uuid import UUID

if __package__:
    from .peer_tls import connect_local_peer, private_key_path, PeerSocketUnreachable
    from .peer_deadlines import PROCESS_DEADLINES, Window
else:
    from peer_tls import connect_local_peer, private_key_path, PeerSocketUnreachable
    from peer_deadlines import PROCESS_DEADLINES, Window

VERSION = "1.0.0"
SUPPORTED_VERSIONS = (VERSION,"2.0.0")
APPLICATION_ID = 0x4C544D44
DB_NAME = "d19-peer.sqlite3"
OVERLAP_SECONDS = 300
COMMAND_SECONDS = 120


class PeerDenied(PermissionError):
    def __init__(self):
        super().__init__("Peer access denied")


class PeerUnreachable(PeerDenied):
    """A still-current binding could not reach its local TCP listener."""


class PeerQuarantined(PeerDenied):
    """No independently verified local/remote restoreguard evidence."""


def require(condition):
    if not condition:
        raise PeerDenied()


def canonical_uuid(value):
    try:
        require(type(value) is str and str(UUID(value)) == value)
    except (ValueError, TypeError, AttributeError):
        raise PeerDenied() from None
    return value


def fingerprint(value):
    require(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None)
    return value


@dataclass(frozen=True)
class LocalBinding:
    desktop_id: str
    portal_id: str
    epoch_id: str
    credential_id: str
    desktop_pin: str
    portal_pin: str
    port: int
    endpoint: str = "127.0.0.1"
    contract_version: str = VERSION

    def checked(self):
        for value in (self.desktop_id, self.portal_id, self.epoch_id, self.credential_id):
            canonical_uuid(value)
        require(self.desktop_id != self.portal_id and self.contract_version in SUPPORTED_VERSIONS)
        fingerprint(self.desktop_pin)
        fingerprint(self.portal_pin)
        require(self.desktop_pin != self.portal_pin)
        require(type(self.port) is int and 1024 <= self.port <= 65535
                and self.port not in (8787, 8788, 8790))
        require(type(self.endpoint) is str and self.endpoint in ("127.0.0.1", "localhost"))
        return self

    def identity(self):
        return (self.desktop_id, self.portal_id, self.epoch_id, self.contract_version,
                self.port, self.endpoint)

    def fields(self):
        return (*self.identity(), self.credential_id, self.desktop_pin, self.portal_pin)


def admin_message(action, binding, nonce, deadline, previous_id=None, rotation_id=None,
                  overlap_until=None):
    """Internal local command only; HMAC uses a separate 256-bit admin secret."""
    require(action in ("pair", "rotate", "revoke") and type(binding) is LocalBinding)
    binding.checked()
    canonical_uuid(nonce)
    require(type(deadline) is int)
    if previous_id is not None:
        canonical_uuid(previous_id)
    if action == "rotate":
        canonical_uuid(rotation_id)
        require(type(overlap_until) is int)
    else:
        require(rotation_id is None and overlap_until is None)
    return json.dumps(["ltm-d19-desktop-local-v2", action, *binding.fields(),
                       nonce, deadline, previous_id, rotation_id, overlap_until],
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")


def sign_pairing_proof(*, key_file, challenge_id, code, desktop_id, portal_id,
                       epoch_id, desktop_pin, portal_pin, contract_version=VERSION):
    """Local-only ECDSA proof, using the system OpenSSL CLI, not Portal code.

    D's service private key never leaves its local directory. Only the
    signature and public certificate participate in the out-of-band ceremony.
    """
    for value in (challenge_id, desktop_id, portal_id, epoch_id):
        canonical_uuid(value)
    fingerprint(desktop_pin)
    fingerprint(portal_pin)
    require(desktop_id != portal_id and desktop_pin != portal_pin
            and contract_version in SUPPORTED_VERSIONS and type(code) is str
            and len(code) == 43 and code.isascii())
    message = json.dumps(["ltm-d19-pair-possession-v1", challenge_id,
                          hashlib.sha256(code.encode("ascii")).hexdigest(),
                          desktop_id, portal_id, epoch_id, contract_version,
                          desktop_pin, portal_pin], ensure_ascii=True,
                         separators=(",", ":")).encode("ascii")
    try:
        result = subprocess.run(["openssl", "dgst", "-sha256", "-sign", private_key_path(key_file)],
                                input=message, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=5, check=True)
        require(0 < len(result.stdout) <= 256)
        return result.stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        raise PeerDenied() from None


def _certificate_dates(der):
    """Use OpenSSL's public-certificate parser; no private key enters Python."""
    require(type(der) is bytes and 0 < len(der) <= 65536)
    try:
        result = subprocess.run(["openssl", "x509", "-inform", "DER", "-noout",
                                 "-startdate", "-enddate"], input=der,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=5, check=True)
        dates = dict(line.split("=", 1) for line in result.stdout.decode("ascii").splitlines())
        return (int(ssl.cert_time_to_seconds(dates["notBefore"])),
                int(ssl.cert_time_to_seconds(dates["notAfter"])))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise PeerDenied() from None


def _certificate_snapshot(cert_file, expected_pin):
    """Capture the exact public leaf/chain passed to SSLContext.load_cert_chain.

    Do not fingerprint one file and then let OpenSSL load a mutable original.
    Only PEM certificate blocks may be copied; no private key is copied.
    """
    try:
        with Path(cert_file).open("rb") as stream:
            raw = stream.read(262145)
        pattern = rb"\s*-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----\s*"
        require(0 < len(raw) <= 262144 and re.fullmatch(b"(?:" + pattern + b")+", raw))
        end = b"-----END CERTIFICATE-----"
        first = raw.lstrip().split(end, 1)[0] + end
        der = ssl.PEM_cert_to_DER_cert(first.decode("ascii"))
        require(hmac.compare_digest(hashlib.sha256(der).hexdigest(), expected_pin))
        return raw, _certificate_dates(der)
    except (OSError, ValueError, TypeError):
        raise PeerDenied() from None


def _rotation_context(binding, previous_id):
    return (*binding.identity(), previous_id, binding.desktop_pin, binding.portal_pin)


def rotation_intent_message(old_binding, desktop_pin, portal_pin, rotation_id,
                            origin_until, nonce, deadline):
    """Signed local authorization to fence the OLD credential's deadline."""
    require(type(old_binding) is LocalBinding)
    old_binding.checked()
    fingerprint(desktop_pin)
    fingerprint(portal_pin)
    canonical_uuid(rotation_id)
    canonical_uuid(nonce)
    require(desktop_pin != portal_pin and type(origin_until) is int and type(deadline) is int)
    return json.dumps(["ltm-d19-desktop-rotation-intent-v1", *old_binding.fields(),
                       desktop_pin, portal_pin, rotation_id, origin_until, nonce, deadline],
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _rotation_receipt_message(rotation_id, previous_id, binding, overlap_until):
    # The P receipt signs A05 identity order, not D's local endpoint metadata.
    return json.dumps(["ltm-d19-rotation-receipt-v1", rotation_id, previous_id,
                       binding.credential_id, binding.desktop_id, binding.portal_id,
                       binding.epoch_id, binding.contract_version, binding.desktop_pin,
                       binding.portal_pin, overlap_until],
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _verify_rotation_receipt(binding, previous_id, rotation_id, overlap_until,
                             portal_certificate, receipt, now):
    canonical_uuid(rotation_id)
    require(type(overlap_until) is int and type(portal_certificate) is bytes
            and 0 < len(portal_certificate) <= 65536
            and type(receipt) is bytes and 0 < len(receipt) <= 256
            and hmac.compare_digest(hashlib.sha256(portal_certificate).hexdigest(),
                                    binding.portal_pin))
    not_before, not_after = _certificate_dates(portal_certificate)
    require(not_before <= now < not_after)
    message = _rotation_receipt_message(rotation_id, previous_id, binding, overlap_until)
    try:
        result = subprocess.run(["openssl", "x509", "-inform", "DER", "-pubkey", "-noout"],
                                input=portal_certificate, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=5, check=True)
        # Both temporary files are public verification material, not secrets.
        with tempfile.TemporaryDirectory(prefix="ltm-d19-receipt-") as folder:
            public = Path(folder) / "public.pem"
            signature = Path(folder) / "signature.bin"
            public.write_bytes(result.stdout)
            signature.write_bytes(receipt)
            subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(public),
                            "-signature", str(signature)], input=message, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5, check=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise PeerDenied() from None


@dataclass(frozen=True)
class _SocketEvidence:
    binding: LocalBinding
    local_not_before: int
    local_not_after: int
    remote_not_before: int
    remote_not_after: int
    validity: Window
    context: ssl.SSLContext


class _DesktopPeerRegistry:
    application_id = APPLICATION_ID

    def __init__(self, root, *, admin_key_file, clock=time.time, deadlines=None):
        self.root = Path(root)
        self.path = self.root / DB_NAME
        self.admin_key_file = Path(admin_key_file)
        self.clock = clock
        self.deadlines = PROCESS_DEADLINES if deadlines is None else deadlines
        self.scope = str(self.path)
        self._sockets = weakref.WeakKeyDictionary()
        self._socket_lock = threading.RLock()
        self._private_root()
        require(self.admin_key_file.parent == self.root
                and self.admin_key_file.name != DB_NAME)

    def _private_root(self):
        try:
            require(os.name == "posix" and self.root.is_absolute()
                    and self.root.resolve(strict=True) == self.root
                    and self.root.is_dir())
            info = self.root.stat()
            require(info.st_uid == os.getuid() and info.st_mode & 0o077 == 0)
        except (OSError, ValueError):
            raise PeerDenied() from None

    def _key(self):
        try:
            key_path = private_key_path(self.admin_key_file)
            key = Path(key_path).read_bytes()
            require(len(key) == 32)
            return key
        except (OSError, ValueError):
            raise PeerDenied() from None

    def _now(self):
        return int(self.clock())

    def prepare_admin(self):
        """Issue the original bounded command nonce before local signing."""
        try:
            return self.deadlines.prepare(self.scope, "admin", self.clock(), COMMAND_SECONDS)
        except (ValueError, OverflowError):
            raise PeerDenied() from None

    def _verify(self, action, binding, nonce, deadline, signature, previous_id, now,
                rotation_id=None, overlap_until=None):
        require(type(deadline) is int and now < deadline <= now + COMMAND_SECONDS
                and type(signature) is bytes and len(signature) == 32)
        key = self._key()
        expected = hmac.digest(key, admin_message(action, binding, nonce, deadline, previous_id,
                                                 rotation_id, overlap_until), "sha256")
        require(hmac.compare_digest(expected, signature))
        try:
            window = self.deadlines.take(self.scope, "admin", nonce, self.clock(), deadline=deadline)
        except ValueError:
            raise PeerDenied() from None
        return hashlib.sha256(key).hexdigest(), window

    @contextmanager
    def _transaction(self, *, fresh=False):
        try:
            self._private_root()
            private_key_path(self.path)
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True,
                                         isolation_level=None, timeout=5)) as db:
                db.execute("PRAGMA synchronous=FULL")
                require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
                db.execute("BEGIN IMMEDIATE")
                try:
                    self.deadlines.observe(self.clock())
                    if not fresh:
                        require(db.execute("PRAGMA application_id").fetchone()[0] == self.application_id
                                and db.execute("PRAGMA user_version").fetchone()[0] == 1)
                    if not fresh:
                        require(db.execute("SELECT pin FROM admin_root").fetchall()
                                == [(hashlib.sha256(self._key()).hexdigest(),)])
                        now = self._now()
                        rows = db.execute("SELECT high_water FROM clock").fetchall()
                        require(len(rows) == 1 and now >= rows[0][0])
                        db.execute("UPDATE clock SET high_water=? WHERE singleton=1", (now,))
                    db.execute("SAVEPOINT d19_operation")
                    try:
                        yield db
                    except BaseException:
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
        except (OSError, ValueError, sqlite3.Error):
            raise PeerDenied() from None

    def _create(self):
        # O_EXCL deliberately refuses even an empty or corrupted old registry.
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            os.close(fd)
            fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            raise PeerDenied() from None

    @staticmethod
    def _time(db):
        return db.execute("SELECT high_water FROM clock WHERE singleton=1").fetchone()[0]

    @staticmethod
    def _insert(db, binding, now):
        db.execute("INSERT INTO credentials VALUES (?,?,?,?,NULL,NULL)",
                   (binding.credential_id, binding.desktop_pin, binding.portal_pin, now))

    @staticmethod
    def _identity(db):
        rows = db.execute("SELECT desktop_id,portal_id,epoch_id,version,port,endpoint "
                          "FROM peer").fetchall()
        require(len(rows) == 1)
        return rows[0]

    def _active(self, db, now):
        rows = db.execute("SELECT credential_id,desktop_pin,portal_pin,overlap_until "
                          "FROM credentials WHERE revoked_at IS NULL AND activated_at<=? "
                          "AND (overlap_until IS NULL OR overlap_until>?)",
                          (now, now)).fetchall()
        return [row for row in rows if row[3] is None or self.deadlines.find(
            self.scope, "overlap", row[0], self.clock(), deadline=row[3],
            context=row[1:3]) is not None]

    def provision(self, binding, *, nonce, deadline, signature):
        """One-time, explicit local provisioning after independent pin comparison."""
        require(type(binding) is LocalBinding)
        now = self._now()
        admin_pin, window = self._verify("pair", binding, nonce, deadline, signature, None, now)
        self._create()
        with self._transaction(fresh=True) as db:
            self.deadlines.check(window, self.clock())
            db.execute("CREATE TABLE peer(singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
                       "desktop_id TEXT NOT NULL,portal_id TEXT NOT NULL,epoch_id TEXT NOT NULL,"
                       f"version TEXT NOT NULL CHECK(version='{binding.checked().contract_version}'),port INTEGER NOT NULL,"
                       "endpoint TEXT NOT NULL)")
            db.execute("CREATE TABLE credentials(credential_id TEXT PRIMARY KEY NOT NULL,"
                       "desktop_pin TEXT NOT NULL,portal_pin TEXT NOT NULL,activated_at INTEGER NOT NULL,"
                       "overlap_until INTEGER,revoked_at INTEGER,UNIQUE(desktop_pin,portal_pin))")
            db.execute("CREATE TABLE admin_nonces(nonce TEXT PRIMARY KEY NOT NULL)")
            db.execute("CREATE TABLE admin_root(singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
                       "pin TEXT NOT NULL)")
            db.execute("CREATE TABLE clock(singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
                       "high_water INTEGER NOT NULL CHECK(high_water>=0))")
            db.execute("INSERT INTO admin_root VALUES (1,?)", (admin_pin,))
            db.execute("INSERT INTO clock VALUES (1,?)", (now,))
            db.execute(f"PRAGMA application_id={self.application_id}")
            db.execute("PRAGMA user_version=1")
            db.execute("INSERT INTO admin_nonces VALUES (?)", (nonce,))
            db.execute("INSERT INTO peer VALUES (1,?,?,?,?,?,?)", binding.identity())
            self._insert(db, binding, now)
            self.deadlines.check(window, self.clock())

    def prepare_rotation(self, previous_id, *, desktop_pin, portal_pin):
        """Create D's independent upper bound BEFORE P authorizes rotation.

        The unpredictable nonce becomes P's signed challenge ID. A late
        installation cannot manufacture a matching pre-rotation origin.
        """
        canonical_uuid(previous_id)
        fingerprint(desktop_pin)
        fingerprint(portal_pin)
        require(desktop_pin != portal_pin)
        with self._transaction() as db:
            active = self._active(db, self._time(db))
            require(len(active) == 1 and active[0][0] == previous_id and active[0][3] is None)
            old_d, old_p = active[0][1:3]
            require((old_d, old_p) != (desktop_pin, portal_pin))
            for column, old, new in (("desktop_pin", old_d, desktop_pin),
                                     ("portal_pin", old_p, portal_pin)):
                if old != new:
                    require(db.execute("SELECT 1 FROM credentials WHERE " + column + "=?",
                                       (new,)).fetchone() is None)
            context = (*self._identity(db), previous_id, desktop_pin, portal_pin)
            return self.deadlines.prepare(self.scope, "rotation", self.clock(),
                                          OVERLAP_SECONDS, context=context)

    def arm_rotation(self, old_binding, *, desktop_pin, portal_pin, rotation_id,
                     origin_until, nonce, deadline, signature):
        """Explicitly sign and durably fence the old credential before P rotates.

        If installation is interrupted or process evidence is lost, the old
        credential stays bounded/retired. There is deliberately no undo.
        """
        message = rotation_intent_message(old_binding, desktop_pin, portal_pin,
                                          rotation_id, origin_until, nonce, deadline)
        with self._transaction() as db:
            now = self._time(db)
            require(type(signature) is bytes and len(signature) == 32
                    and now < deadline <= now + COMMAND_SECONDS
                    and hmac.compare_digest(hmac.digest(self._key(), message, "sha256"), signature))
            admin_window = self.deadlines.take(self.scope, "admin", nonce, self.clock(),
                                               deadline=deadline)
            active = self._active(db, now)
            require(self._identity(db) == old_binding.identity() and len(active) == 1
                    and active[0] == (old_binding.credential_id, old_binding.desktop_pin,
                                      old_binding.portal_pin, None))
            context = (*old_binding.identity(), old_binding.credential_id, desktop_pin, portal_pin)
            origin = self.deadlines.take(self.scope, "rotation", rotation_id, self.clock(),
                                         deadline=origin_until, context=context)
            old_pins = active[0][1:3]
            overlap = self.deadlines.narrow(origin, self.clock(), origin_until, context=old_pins)
            db.execute("INSERT INTO admin_nonces VALUES (?)", (nonce,))
            require(db.execute("UPDATE credentials SET overlap_until=? WHERE credential_id=? "
                               "AND revoked_at IS NULL AND overlap_until IS NULL",
                               (overlap.wall_until, old_binding.credential_id)).rowcount == 1)
            self.deadlines.check(admin_window, self.clock())
            self.deadlines.remember(self.scope, "overlap", old_binding.credential_id,
                                    overlap, self.clock())
            self.deadlines.remember(self.scope, "armed_rotation", rotation_id, origin, self.clock())

    def rotate(self, binding, previous_id, *, nonce, deadline, signature, rotation_id,
               overlap_until, portal_certificate, receipt):
        require(type(binding) is LocalBinding)
        binding.checked()
        canonical_uuid(previous_id)
        # Verify the original P overlap outside the SQLite writer lock.
        _verify_rotation_receipt(binding, previous_id, rotation_id, overlap_until,
                                 portal_certificate, receipt, self.clock())
        with self._transaction() as db:
            now = self._time(db)
            _, admin_window = self._verify("rotate", binding, nonce, deadline, signature,
                                           previous_id, now, rotation_id, overlap_until)
            origin = self.deadlines.take(self.scope, "armed_rotation", rotation_id, self.clock(),
                                         context=_rotation_context(binding, previous_id))
            require(self._identity(db) == binding.identity())
            active = self._active(db, now)
            require(len(active) == 1 and active[0][0] == previous_id
                    and active[0][3] == origin.wall_until)
            old_d, old_p = active[0][1:3]
            require((old_d, old_p) != (binding.desktop_pin, binding.portal_pin))
            for column, old, new in (("desktop_pin", old_d, binding.desktop_pin),
                                     ("portal_pin", old_p, binding.portal_pin)):
                if old != new:
                    require(db.execute("SELECT 1 FROM credentials WHERE " + column + "=?",
                                       (new,)).fetchone() is None)
            # D takes the earlier of the signed original P deadline and its
            # own pre-rotation origin. Never use installation time + 300.
            armed = self.deadlines.find(self.scope, "overlap", previous_id, self.clock(),
                                        deadline=origin.wall_until, context=active[0][1:3])
            require(armed is not None)
            overlap = self.deadlines.narrow(armed, self.clock(), overlap_until,
                                            context=active[0][1:3])
            db.execute("INSERT INTO admin_nonces VALUES (?)", (nonce,))
            db.execute("UPDATE credentials SET overlap_until=? WHERE credential_id=?",
                       (overlap.wall_until, previous_id))
            self._insert(db, binding, now)
            self.deadlines.check(admin_window, self.clock())
            self.deadlines.replace_shorter(self.scope, "overlap", previous_id, overlap,
                                           self.clock(), previous_deadline=origin.wall_until,
                                           context=active[0][1:3])

    def revoke(self, binding, *, nonce, deadline, signature):
        require(type(binding) is LocalBinding)
        with self._transaction() as db:
            now = self._time(db)
            _, window = self._verify("revoke", binding, nonce, deadline, signature, None, now)
            require(self._identity(db) == binding.identity())
            db.execute("INSERT INTO admin_nonces VALUES (?)", (nonce,))
            require(db.execute("UPDATE credentials SET revoked_at=? WHERE credential_id=? "
                               "AND desktop_pin=? AND portal_pin=? AND revoked_at IS NULL",
                               (now, binding.credential_id, binding.desktop_pin, binding.portal_pin)).rowcount == 1)
            self.deadlines.check(window, self.clock())

    def binding(self, credential_id):
        canonical_uuid(credential_id)
        with self._transaction() as db:
            desktop, portal, epoch, version, port, endpoint = self._identity(db)
            rows = [r for r in self._active(db, self._time(db)) if r[0] == credential_id]
            require(len(rows) == 1)
            _, desktop_pin, portal_pin, _ = rows[0]
            return LocalBinding(desktop, portal, epoch, credential_id, desktop_pin,
                                portal_pin, port, endpoint, version).checked()

    def authorize_transport(self, connection, credential_id):
        """Authorize only the exact socket/credential used at its handshake."""
        require(isinstance(connection, ssl.SSLSocket) and not connection.server_side)
        with self._socket_lock:
            evidence = self._sockets.get(connection)
        require(evidence is not None and evidence.binding.credential_id == credential_id)
        binding = self.binding(credential_id)
        require(binding == evidence.binding)
        try:
            require(connection.fileno() >= 0 and connection.context is evidence.context
                    and connection.context.verify_mode == ssl.CERT_REQUIRED
                    and connection.context.check_hostname and connection.version() == "TLSv1.3"
                    and connection.server_hostname == binding.endpoint
                    and connection.getpeername() == ("127.0.0.1", binding.port))
            cert = connection.getpeercert(binary_form=True)
            now = self.clock()
            self.deadlines.check(evidence.validity, now)
            require(cert and hmac.compare_digest(hashlib.sha256(cert).hexdigest(), binding.portal_pin)
                    and evidence.local_not_before <= now < evidence.local_not_after
                    and evidence.remote_not_before <= now < evidence.remote_not_after)
            return binding
        except (OSError, ValueError):
            raise PeerDenied() from None

    def open_transport(self, credential_id, *, ca_file, cert_file, key_file):
        """Only D initiates. No network I/O occurs while holding a DB lock."""
        binding = self.binding(credential_id)
        require(Path(key_file) != self.admin_key_file)
        raw, (local_before, local_after) = _certificate_snapshot(cert_file, binding.desktop_pin)
        now = self.clock()
        require(local_before <= now < local_after)
        connection = None
        try:
            validity = self.deadlines.capture(now, local_after)
            # Load the exact snapshot whose fingerprint and validity were
            # checked, not the original potentially changed certificate path.
            with tempfile.TemporaryDirectory(prefix="ltm-d19-cert-") as folder:
                snapshot = Path(folder) / "cert-chain.pem"
                snapshot.write_bytes(raw)
                connection = connect_local_peer(port=binding.port, endpoint=binding.endpoint,
                                                expected_fingerprint=binding.portal_pin,
                                                ca_file=ca_file, cert_file=snapshot, key_file=key_file)
            info = connection.getpeercert()
            require(bool(info))
            remote_before = int(ssl.cert_time_to_seconds(info["notBefore"]))
            remote_after = int(ssl.cert_time_to_seconds(info["notAfter"]))
            now = self.clock()
            validity = self.deadlines.narrow(validity, now, remote_after)
            evidence = _SocketEvidence(binding, local_before, local_after,
                                       remote_before, remote_after, validity, connection.context)
            with self._socket_lock:
                self._sockets[connection] = evidence
            require(self.authorize_transport(connection, credential_id) == binding)
            return connection
        except BaseException as exc:
            if connection is not None:
                with self._socket_lock:
                    self._sockets.pop(connection, None)
                connection.close()
            if type(exc) is PeerSocketUnreachable:
                # A revocation, rotation, or local certificate expiry during
                # I/O remains denial, not a transient reachability result.
                require(self.binding(credential_id) == binding)
                now = self.clock()
                require(local_before <= now < local_after)
                self.deadlines.check(validity, now)
                raise PeerUnreachable() from None
            if isinstance(exc, (OSError, ValueError, KeyError)):
                raise PeerDenied() from None
            raise

    def authorize_sync(self, connection, credential_id):
        self.authorize_transport(connection, credential_id)
        # G41 must prove independent current state and fence older installations.
        # No local flag or remote guard status can substitute for that evidence.
        raise PeerQuarantined()


class DesktopPeerStore(_DesktopPeerRegistry):
    """Existing fixture adapter; never attach it to a Desktop user profile."""

    def __init__(self, root, *, admin_key_file, clock=time.time, deadlines=None):
        require(Path(root).name.startswith("d19-synthetic-"))
        super().__init__(root, admin_key_file=admin_key_file, clock=clock, deadlines=deadlines)
