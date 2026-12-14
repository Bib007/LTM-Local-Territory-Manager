"""D19 Desktop-local synthetic peer registry and outbound adapter.

This does not import Portal or open a Desktop user database. Provisioning is an
explicit local administrative ceremony, separate from the service credential.
The database and admin secret must live in an already private synthetic root.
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
import time
from uuid import UUID

if __package__:
    from .peer_tls import connect_local_peer, private_key_path
else:
    from peer_tls import connect_local_peer, private_key_path

VERSION = "1.0.0"
APPLICATION_ID = 0x4C544D44
DB_NAME = "d19-peer.sqlite3"
OVERLAP_SECONDS = 300
COMMAND_SECONDS = 120


class PeerDenied(PermissionError):
    def __init__(self):
        super().__init__("Peer access denied")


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
        require(self.desktop_id != self.portal_id and self.contract_version == VERSION)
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


def admin_message(action, binding, nonce, deadline, previous_id=None):
    """Internal local command only; HMAC uses a separate 256-bit admin secret."""
    require(action in ("pair", "rotate", "revoke") and type(binding) is LocalBinding)
    binding.checked()
    canonical_uuid(nonce)
    require(type(deadline) is int)
    if previous_id is not None:
        canonical_uuid(previous_id)
    return json.dumps(["ltm-d19-desktop-local-v1", action, *binding.fields(),
                       nonce, deadline, previous_id],
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")


class DesktopPeerStore:
    def __init__(self, root, *, admin_key_file, clock=time.time):
        self.root = Path(root)
        self.path = self.root / DB_NAME
        self.admin_key_file = Path(admin_key_file)
        self.clock = clock
        # The D19 adapter cannot be attached to a real Desktop profile.
        require(self.root.name.startswith("d19-synthetic-"))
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

    def _verify(self, action, binding, nonce, deadline, signature, previous_id, now):
        require(type(deadline) is int and now < deadline <= now + COMMAND_SECONDS
                and type(signature) is bytes and len(signature) == 32)
        expected = hmac.digest(self._key(),
                               admin_message(action, binding, nonce, deadline, previous_id),
                               "sha256")
        require(hmac.compare_digest(expected, signature))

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
                    if not fresh:
                        require(db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
                                and db.execute("PRAGMA user_version").fetchone()[0] == 1)
                    yield db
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
    def _insert(db, binding, now):
        db.execute("INSERT INTO credentials VALUES (?,?,?,?,NULL,NULL)",
                   (binding.credential_id, binding.desktop_pin, binding.portal_pin, now))

    @staticmethod
    def _identity(db):
        rows = db.execute("SELECT desktop_id,portal_id,epoch_id,version,port,endpoint "
                          "FROM peer").fetchall()
        require(len(rows) == 1)
        return rows[0]

    @staticmethod
    def _active(db, now):
        return db.execute("SELECT credential_id,desktop_pin,portal_pin,overlap_until "
                          "FROM credentials WHERE revoked_at IS NULL AND activated_at<=? "
                          "AND (overlap_until IS NULL OR overlap_until>?)",
                          (now, now)).fetchall()

    def provision(self, binding, *, nonce, deadline, signature):
        """One-time, explicit local provisioning after independent pin comparison."""
        require(type(binding) is LocalBinding)
        now = self._now()
        self._verify("pair", binding, nonce, deadline, signature, None, now)
        self._create()
        with self._transaction(fresh=True) as db:
            db.execute("CREATE TABLE peer(singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
                       "desktop_id TEXT NOT NULL,portal_id TEXT NOT NULL,epoch_id TEXT NOT NULL,"
                       "version TEXT NOT NULL CHECK(version='1.0.0'),port INTEGER NOT NULL,"
                       "endpoint TEXT NOT NULL)")
            db.execute("CREATE TABLE credentials(credential_id TEXT PRIMARY KEY NOT NULL,"
                       "desktop_pin TEXT NOT NULL,portal_pin TEXT NOT NULL,activated_at INTEGER NOT NULL,"
                       "overlap_until INTEGER,revoked_at INTEGER,UNIQUE(desktop_pin,portal_pin))")
            db.execute("CREATE TABLE admin_nonces(nonce TEXT PRIMARY KEY NOT NULL)")
            db.execute(f"PRAGMA application_id={APPLICATION_ID}")
            db.execute("PRAGMA user_version=1")
            db.execute("INSERT INTO admin_nonces VALUES (?)", (nonce,))
            db.execute("INSERT INTO peer VALUES (1,?,?,?,?,?,?)", binding.identity())
            self._insert(db, binding, now)

    def rotate(self, binding, previous_id, *, nonce, deadline, signature):
        require(type(binding) is LocalBinding)
        canonical_uuid(previous_id)
        with self._transaction() as db:
            now = self._now()
            self._verify("rotate", binding, nonce, deadline, signature, previous_id, now)
            require(self._identity(db) == binding.identity())
            active = self._active(db, now)
            require(len(active) == 1 and active[0][0] == previous_id and active[0][3] is None)
            old_d, old_p = active[0][1:3]
            require((old_d, old_p) != (binding.desktop_pin, binding.portal_pin))
            for column, old, new in (("desktop_pin", old_d, binding.desktop_pin),
                                     ("portal_pin", old_p, binding.portal_pin)):
                if old != new:
                    require(db.execute("SELECT 1 FROM credentials WHERE " + column + "=?",
                                       (new,)).fetchone() is None)
            db.execute("INSERT INTO admin_nonces VALUES (?)", (nonce,))
            db.execute("UPDATE credentials SET overlap_until=? WHERE credential_id=?",
                       (now + OVERLAP_SECONDS, previous_id))
            self._insert(db, binding, now)

    def revoke(self, binding, *, nonce, deadline, signature):
        require(type(binding) is LocalBinding)
        with self._transaction() as db:
            now = self._now()
            self._verify("revoke", binding, nonce, deadline, signature, None, now)
            require(self._identity(db) == binding.identity())
            db.execute("INSERT INTO admin_nonces VALUES (?)", (nonce,))
            require(db.execute("UPDATE credentials SET revoked_at=? WHERE credential_id=? "
                               "AND desktop_pin=? AND portal_pin=? AND revoked_at IS NULL",
                               (now, binding.credential_id, binding.desktop_pin, binding.portal_pin)).rowcount == 1)

    def binding(self, credential_id):
        canonical_uuid(credential_id)
        with self._transaction() as db:
            desktop, portal, epoch, version, port, endpoint = self._identity(db)
            rows = [r for r in self._active(db, self._now()) if r[0] == credential_id]
            require(len(rows) == 1)
            _, desktop_pin, portal_pin, _ = rows[0]
            return LocalBinding(desktop, portal, epoch, credential_id, desktop_pin,
                                portal_pin, port, endpoint, version).checked()

    def authorize_transport(self, connection, credential_id):
        """Fresh local credential check, including established connections.

        This only proves the currently selected TLS credential, not domain
        authorization or independent recovery proof.
        """
        binding = self.binding(credential_id)
        require(isinstance(connection, ssl.SSLSocket) and not connection.server_side
                and connection.context.verify_mode == ssl.CERT_REQUIRED
                and connection.context.check_hostname and connection.version() == "TLSv1.3"
                and connection.server_hostname == binding.endpoint)
        cert = connection.getpeercert(binary_form=True)
        info = connection.getpeercert()
        now = time.time()
        require(cert and info and hmac.compare_digest(hashlib.sha256(cert).hexdigest(),
                                                      binding.portal_pin)
                and ssl.cert_time_to_seconds(info["notBefore"]) <= now <
                ssl.cert_time_to_seconds(info["notAfter"]))
        return binding

    def open_transport(self, credential_id, *, ca_file, cert_file, key_file):
        """Only D initiates. No network I/O occurs while holding a DB lock."""
        binding = self.binding(credential_id)
        require(Path(key_file) != self.admin_key_file)
        try:
            pem = Path(cert_file).read_text(encoding="ascii")
            der = ssl.PEM_cert_to_DER_cert(pem)
            require(hmac.compare_digest(hashlib.sha256(der).hexdigest(), binding.desktop_pin))
        except (OSError, ValueError):
            raise PeerDenied() from None
        connection = connect_local_peer(port=binding.port, endpoint=binding.endpoint,
                                        expected_fingerprint=binding.portal_pin,
                                        ca_file=ca_file, cert_file=cert_file, key_file=key_file)
        try:
            require(self.authorize_transport(connection, credential_id) == binding)
            return connection
        except BaseException:
            connection.close()
            raise

    def authorize_sync(self, connection, credential_id):
        self.authorize_transport(connection, credential_id)
        # G41 must prove independent current state and fence older installations.
        # No local flag or remote guard status can substitute for that evidence.
        raise PeerQuarantined()
