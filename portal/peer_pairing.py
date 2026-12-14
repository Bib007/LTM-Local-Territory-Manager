"""D19 local control and transport credential registry, synthetic only.

No browser route, remote admin operation, or sync authorization is provided.
The operator public key is provisioned out of band by the trusted local
process. Commands are signed by a separate local administrator, never by
a service peer. No private key or raw pairing secret is stored in SQLite.
"""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .access_policy import AccessDenied, require, uuid, emergency_stopped
from .storage import _check_files, _existing_header
from .peer_tls import presented_client_fingerprint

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
        require(self.desktop_id != self.portal_id and self.contract_version == VERSION)
        pin(self.desktop_pin)
        pin(self.portal_pin)
        require(self.desktop_pin != self.portal_pin)
        return self

    def identity(self):
        return (self.desktop_id, self.portal_id, self.epoch_id, self.contract_version)

    def fields(self):
        return (*self.identity(), self.desktop_pin, self.portal_pin)


def admin_message(action, nonce, deadline, binding, credential_id=None):
    """Fixed local signing format; NOT an A05 network message."""
    require(action in ("pair", "rotate", "revoke"))
    uuid(nonce)
    require(type(deadline) is int)
    require(type(binding) is Binding)
    binding.checked()
    if credential_id is not None:
        uuid(credential_id)
    return json.dumps(["ltm-d19-local-admin-v1", action, nonce, deadline,
                       *binding.fields(), credential_id],
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")


class PairingRegistry:
    def __init__(self, path, *, admin_public_key, clock=time.time):
        require(isinstance(admin_public_key, Ed25519PublicKey))
        self.path = path
        self.admin = admin_public_key
        self.clock = clock

    def _now(self):
        return int(self.clock())

    @contextmanager
    def _transaction(self):
        try:
            _check_files(self.path)
            _existing_header(self.path)
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True,
                                         isolation_level=None, timeout=5)) as db:
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA synchronous=FULL")
                require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
                db.execute("BEGIN IMMEDIATE")
                try:
                    require(db.execute("PRAGMA user_version").fetchone()[0] >= 18)
                    yield db
                    db.execute("COMMIT")
                except BaseException:
                    if db.in_transaction:
                        db.execute("ROLLBACK")
                    raise
        except (sqlite3.Error, OSError, ValueError):
            raise AccessDenied() from None

    @staticmethod
    def _instance(db, binding):
        require(type(binding) is Binding)
        binding.checked()
        require(db.execute("SELECT installation_id,epoch_id FROM instance").fetchall()
                == [(binding.portal_id, binding.epoch_id)])

    @staticmethod
    def _peer(db):
        return db.execute("SELECT desktop_id,portal_id,epoch_id,contract_version FROM d19_peer").fetchone()

    @staticmethod
    def _active(db, now):
        return db.execute("SELECT credential_id,desktop_pin,portal_pin,overlap_until "
                          "FROM d19_credentials WHERE revoked_at IS NULL "
                          "AND activated_at<=? AND (overlap_until IS NULL OR overlap_until>?)",
                          (now, now)).fetchall()

    def _admin(self, db, action, nonce, deadline, binding, credential_id, signature, now):
        require(now < deadline <= now + PAIR_SECONDS and type(signature) is bytes)
        try:
            self.admin.verify(signature, admin_message(action, nonce, deadline,
                                                       binding, credential_id))
        except (InvalidSignature, ValueError, TypeError):
            raise AccessDenied() from None
        db.execute("INSERT INTO d19_admin_commands VALUES (?)", (nonce,))

    def issue(self, binding, *, nonce, deadline, signature, previous_id=None):
        """Explicit local approval of independently compared fingerprints.

        No implicit issuance after loss or restart. A rotation must name the
        currently active, non-overlap credential; a previous peer never resets.
        """
        with self._transaction() as db:
            now = self._now()
            self._instance(db, binding)
            require(not emergency_stopped(db))
            self._admin(db, "pair" if previous_id is None else "rotate",
                        nonce, deadline, binding, previous_id, signature, now)
            require(db.execute("SELECT 1 FROM d19_challenges WHERE consumed=0 "
                               "AND expires_at>? AND attempts<?",
                               (now, MAX_ATTEMPTS)).fetchone() is None)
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
            challenge_id, code = str(uuid4()), secrets.token_urlsafe(32)
            digest = hashlib.sha256(code.encode("ascii")).digest()
            db.execute("INSERT INTO d19_challenges(challenge_id,desktop_id,portal_id,epoch_id,"
                       "contract_version,desktop_pin,portal_pin,previous_id,verifier,expires_at) "
                       "VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (challenge_id, *binding.fields(), previous_id, digest,
                        min(deadline, now + PAIR_SECONDS)))
        return challenge_id, code

    def redeem(self, challenge_id, code, binding):
        """Local ceremony only, not a wire endpoint. Each failure is durable.

        The exact key fingerprints were independently approved in issue().
        Actual private-key possession is separately proved by mutual TLS.
        Return only after SQLite FULL commit. Never grant sync here.
        """
        uuid(challenge_id)
        result = None
        with self._transaction() as db:
            now = self._now()
            row = db.execute("SELECT desktop_id,portal_id,epoch_id,contract_version,"
                             "desktop_pin,portal_pin,previous_id,verifier,expires_at,attempts,consumed "
                             "FROM d19_challenges WHERE challenge_id=?", (challenge_id,)).fetchone()
            require(row is not None and row[8] > now and row[9] < MAX_ATTEMPTS and not row[10])
            db.execute("UPDATE d19_challenges SET attempts=attempts+1 WHERE challenge_id=?",
                       (challenge_id,))
            try:
                self._instance(db, binding)
                valid = (binding.fields() == row[:6] and type(code) is str
                         and len(code) == 43 and code.isascii()
                         and hmac.compare_digest(hashlib.sha256(code.encode("ascii")).digest(), row[7])
                         and not emergency_stopped(db))
            except AccessDenied:
                valid = False
            if valid:
                peer = self._peer(db)
                old = row[6]
                if old is None:
                    require(peer is None and db.execute("SELECT 1 FROM d19_credentials").fetchone() is None)
                    db.execute("INSERT INTO d19_peer VALUES (1,?,?,?,?)", binding.identity())
                else:
                    active = self._active(db, now)
                    require(peer == binding.identity() and len(active) == 1
                            and active[0][0] == old and active[0][3] is None)
                    db.execute("UPDATE d19_credentials SET overlap_until=? WHERE credential_id=?",
                               (now + OVERLAP_SECONDS, old))
                result = str(uuid4())
                db.execute("INSERT INTO d19_credentials VALUES (?,?,?,?,NULL,NULL)",
                           (result, binding.desktop_pin, binding.portal_pin, now))
                db.execute("UPDATE d19_challenges SET consumed=1 WHERE challenge_id=?", (challenge_id,))
        require(result is not None)
        return result

    def revoke(self, binding, credential_id, *, nonce, deadline, signature):
        uuid(credential_id)
        with self._transaction() as db:
            now = self._now()
            self._instance(db, binding)
            require(self._peer(db) == binding.identity())
            self._admin(db, "revoke", nonce, deadline, binding, credential_id, signature, now)
            require(db.execute("UPDATE d19_credentials SET revoked_at=? "
                               "WHERE credential_id=? AND desktop_pin=? AND portal_pin=? "
                               "AND revoked_at IS NULL",
                               (now, credential_id, binding.desktop_pin, binding.portal_pin)).rowcount == 1)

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
            self._instance(db, binding)
            require(not emergency_stopped(db) and self._peer(db) == binding.identity())
            matches = [r[0] for r in self._active(db, self._now())
                       if r[1:3] == (binding.desktop_pin, binding.portal_pin)]
            require(len(matches) == 1)
            return matches[0]

    def authorize_status(self, connection, *, local_pin):
        # No claimed identity on a GET. Resolve only the authenticated socket
        # against the durable single peer binding, then deny absent guard.
        with self._transaction() as db:
            peer = self._peer(db)
            require(peer is not None)
        binding = Binding(peer[0], peer[1], peer[2],
                          presented_client_fingerprint(connection), local_pin, peer[3])
        self.authorize_sync(connection, local_pin=local_pin, binding=binding)

    def authorize_sync(self, connection, *, local_pin, binding):
        self.transport_binding(connection, local_pin=local_pin, binding=binding)
        # G41 must independently verify rollback/fencing evidence for BOTH
        # sides and serialize it with the domain transaction. No provider
        # exists yet: fail closed even if the remote reports an intact guard.
        raise Quarantined()
