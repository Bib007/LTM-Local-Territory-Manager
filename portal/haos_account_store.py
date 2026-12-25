"""Empty, app-owned HAOS beta account slot; never opens the preview login."""
from contextlib import closing, contextmanager
import os
import secrets
import sqlite3

from .access_policy import require
from .haos_peer_registry import HAOSPortalPeerRegistry
from .storage import (_check_files, _create_file, _execute_script, _journal, _private,
                      _safe_ancestors, _schema, _scripts, _slot_lock)

APPLICATION_ID = 0x4C544841
SCHEMA_VERSION = 16  # Account, passkey, invitation and C18 emergency-stop tables.
FILE = "account-store.sqlite3"
_LAST_SIGN_IN = """CREATE TABLE haos_last_sign_in (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES accounts(account_id),
    revision INTEGER NOT NULL CHECK(revision>0),
    utc_stamp INTEGER NOT NULL CHECK(utc_stamp BETWEEN 1 AND 253402300799)
) STRICT"""


def last_sign_in_table(db):
    info = db.execute("SELECT sql FROM sqlite_schema WHERE name='haos_last_sign_in' AND type='table'").fetchone()
    require(info is None or info == (_LAST_SIGN_IN,))
    return info is not None



def _schema_for(db, scripts):
    for raw in scripts[:SCHEMA_VERSION]:
        _execute_script(db, raw)
    db.execute("CREATE TABLE haos_installation (installation_id TEXT PRIMARY KEY NOT NULL) STRICT")
    db.execute("CREATE TABLE haos_account_version (singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
               "revision INTEGER NOT NULL CHECK(revision>0), "
               "digest_key BLOB NOT NULL CHECK(length(digest_key)=32)) STRICT")


class HAOSAccountStore:
    """Use a new private slot clamped to the locally provisioned Portal identity.

    No fixture seeding, account approval, authorization, witness or service
    startup happens here. Existing files are not reset, renamed or migrated.
    """
    def __init__(self, peers):
        require(type(peers) is HAOSPortalPeerRegistry)
        self.peers = peers
        self.folder = peers.path.parent.parent / "portal-accounts"
        self.path = self.folder / FILE

    def _connect(self):
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, isolation_level=None)
        try:
            require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            return db
        except BaseException:
            db.close()
            raise

    def initialize(self):
        """Explicit first setup. An occupied or partial slot needs review."""
        identity = self.peers.installation_identity()
        _safe_ancestors(self.folder.parent)
        self.folder.mkdir(mode=0o700)
        with _slot_lock(self.folder):
            _create_file(self.path)
            with closing(self._connect()) as db:
                db.execute("BEGIN IMMEDIATE")
                _schema_for(db, scripts := _scripts())
                db.executemany("INSERT INTO schema_migrations VALUES (?,?)",
                               _journal(scripts, SCHEMA_VERSION))
                db.execute("INSERT INTO haos_installation VALUES (?)",
                           (self.peers.deployment.installation,))
                db.execute("INSERT INTO instance VALUES (?,?,0)", identity)
                db.execute("INSERT INTO haos_account_version VALUES (1,1,?)", (secrets.token_bytes(32),))
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                db.execute("COMMIT")
            for folder in (self.folder, self.folder.parent):
                fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)

    @contextmanager
    def open(self):
        identity = self.peers.installation_identity()
        _safe_ancestors(self.folder)
        _private(self.folder, directory=True)
        with _slot_lock(self.folder):
            _check_files(self.path, startup=True)
            with self.path.open("rb") as source:
                header = source.read(100)
            require(len(header) == 100 and header[:16] == b"SQLite format 3\x00"
                    and int.from_bytes(header[68:72], "big") == APPLICATION_ID
                    and int.from_bytes(header[60:64], "big") == SCHEMA_VERSION)
            scripts = _scripts()
            with closing(self._connect()) as db, closing(sqlite3.connect(":memory:")) as expected:
                _schema_for(expected, scripts)
                if last_sign_in_table(db):
                    expected.execute(_LAST_SIGN_IN)
                require(_schema(db) == _schema(expected)
                        and db.execute("SELECT version,checksum FROM schema_migrations ORDER BY version"
                                       ).fetchall() == _journal(scripts, SCHEMA_VERSION)
                        and db.execute("SELECT installation_id FROM haos_installation").fetchall()
                        == [(self.peers.deployment.installation,)]
                        and db.execute("SELECT installation_id,epoch_id,ib_enabled FROM instance").fetchall()
                        == [(*identity, 0)])
                yield db
