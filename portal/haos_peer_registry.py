"""Private HAOS Portal pairing registry. It carries no domain or login data."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .access_policy import AccessDenied, require
from .haos_deployment import HAOSDeployment
from .peer_pairing import Binding, PairingRegistry, VERSION
from .storage import _check_files, _create_file, _execute_script, _private, _safe_ancestors

DEPLOYMENT_ROOT = Path("/config/ltm-deployment")
APPLICATION_ID = 0x4C544850
REGISTRY_VERSION = 18
D19_SCHEMA = Path(__file__).with_name("migrations") / "018_peer_pairing.sql"


class HAOSPortalPeerRegistry(PairingRegistry):
    """App-owned transport credentials; never acts as Portal domain storage."""

    def __init__(self, *, admin_public_key):
        self.deployment = self._settings()
        super().__init__(DEPLOYMENT_ROOT / "portal-peer" / "peer.sqlite3",
                         admin_public_key=admin_public_key)

    @classmethod
    def from_owned_admin_key(cls):
        """Read only the independently installed operator public key."""
        path = DEPLOYMENT_ROOT / "portal-peer" / "admin.pub"
        _safe_ancestors(path.parent)
        _private(path.parent, directory=True)
        _private(path)
        with path.open("rb") as source:
            raw = source.read(2049)
        require(len(raw) <= 2048)
        public = serialization.load_pem_public_key(raw)
        require(isinstance(public, Ed25519PublicKey))
        return cls(admin_public_key=public)

    @staticmethod
    def _settings():
        try:
            settings = HAOSDeployment.load(DEPLOYMENT_ROOT, role="portal")
        except (OSError, ValueError, TypeError):
            raise AccessDenied() from None
        require(settings is not None)
        return settings

    def initialize(self):
        """Create a new registry at explicit local request; never replace one.

        Merely creating it grants no authority. The administrator must still
        sign provision_admin and the original D19 pairing command.
        """
        try:
            require(self._settings() == self.deployment)
            _safe_ancestors(self.path.parent)
            _private(self.path.parent, directory=True)
            _create_file(self.path)
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True,
                                         isolation_level=None)) as db:
                db.execute("PRAGMA journal_mode=DELETE")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={REGISTRY_VERSION}")
                db.execute("CREATE TABLE haos_installation (installation_id TEXT PRIMARY KEY NOT NULL) STRICT")
                db.execute("CREATE TABLE instance (installation_id TEXT PRIMARY KEY NOT NULL,"
                           "epoch_id TEXT NOT NULL) STRICT")
                db.execute("CREATE TABLE c18_emergency_stop (singleton INTEGER PRIMARY KEY"
                           " CHECK(singleton=1)) STRICT")
                _execute_script(db, D19_SCHEMA.read_bytes())
                identity = (str(uuid4()), str(uuid4()))
                db.execute("INSERT INTO haos_installation VALUES (?)", (self.deployment.installation,))
                db.execute("INSERT INTO instance VALUES (?,?)", identity)
                db.execute("COMMIT")
            fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            return identity
        except (OSError, ValueError, sqlite3.Error):
            # Leave any incomplete registry in place for explicit recovery.
            raise AccessDenied() from None

    def installation_identity(self):
        """Read the identity of this Portal's locally provisioned registry."""
        with self._transaction() as db:
            return tuple(db.execute("SELECT installation_id,epoch_id FROM instance").fetchone())

    def _check_registry_file(self):
        require(self._settings() == self.deployment)
        _check_files(self.path)
        with self.path.open("rb") as source:
            header = source.read(100)
        require(len(header) == 100 and header[:16] == b"SQLite format 3\x00"
                and int.from_bytes(header[68:72], "big") == APPLICATION_ID
                and int.from_bytes(header[60:64], "big") == REGISTRY_VERSION)

    def _check_registry_identity(self, db):
        require(db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
                and db.execute("PRAGMA user_version").fetchone()[0] == REGISTRY_VERSION)
        require(db.execute("SELECT installation_id FROM haos_installation").fetchall()
                == [(self.deployment.installation,)])

    def _instance(self, db, binding):
        require(type(binding) is Binding and binding.checked().contract_version == VERSION
                and binding.desktop_id == self.deployment.installation)
        require(db.execute("SELECT installation_id,epoch_id FROM instance").fetchall()
                == [(binding.portal_id, binding.epoch_id)])
