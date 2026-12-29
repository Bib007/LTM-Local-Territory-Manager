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


_GROUP_QUARANTINE = """CREATE TABLE haos_group_quarantine (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES accounts(account_id),
    publisher_id TEXT NOT NULL, old_group_id TEXT NOT NULL, target_group TEXT NOT NULL,
    access_revision INTEGER NOT NULL CHECK(access_revision>1),
    desktop_revision INTEGER NOT NULL CHECK(desktop_revision>1)
) STRICT"""


def group_quarantine_table(db):
    info = db.execute("SELECT sql FROM sqlite_schema WHERE name='haos_group_quarantine'").fetchone()
    require(info is None or info == (_GROUP_QUARANTINE,))
    return info is not None


_GROUP_TARGET_READY = """CREATE TABLE haos_group_target_ready (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES haos_group_quarantine(account_id),
    target_group_id TEXT NOT NULL REFERENCES groups(group_id), target_label TEXT NOT NULL,
    access_revision INTEGER NOT NULL CHECK(access_revision>1),
    desktop_revision INTEGER NOT NULL CHECK(desktop_revision>1)
) STRICT"""


def group_target_ready_table(db):
    info=db.execute("SELECT sql FROM sqlite_schema WHERE name='haos_group_target_ready' AND type='table'").fetchone()
    require(info is None or info == (_GROUP_TARGET_READY,))
    return info is not None


_GROUP_RECOVERY_TICKET = """CREATE TABLE haos_group_recovery_ticket (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES haos_group_target_ready(account_id),
    target_group_id TEXT NOT NULL REFERENCES groups(group_id),
    revision INTEGER NOT NULL CHECK(revision>1), sequence INTEGER NOT NULL CHECK(sequence>0),
    issued INTEGER NOT NULL, expires INTEGER NOT NULL CHECK(expires>issued),
    state TEXT NOT NULL CHECK(state IN ('issued','redeemed'))
) STRICT"""


def group_recovery_ticket_table(db):
    info=db.execute("SELECT sql FROM sqlite_schema WHERE name='haos_group_recovery_ticket' AND type='table'").fetchone()
    require(info is None or info == (_GROUP_RECOVERY_TICKET,))
    return info is not None


_GROUP_REGISTRATION = """CREATE TABLE haos_group_registration (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES haos_group_recovery_ticket(account_id),
    challenge BLOB NOT NULL CHECK(length(challenge)=32),
    client_context TEXT NOT NULL CHECK(length(client_context)=64), expiry INTEGER NOT NULL,
    credential_id BLOB UNIQUE, public_key BLOB, sign_count INTEGER,
    CHECK((credential_id IS NULL AND public_key IS NULL AND sign_count IS NULL)
          OR (credential_id IS NOT NULL AND public_key IS NOT NULL AND sign_count IS NOT NULL
              AND length(credential_id) BETWEEN 1 AND 1023 AND length(public_key) BETWEEN 1 AND 4096
              AND sign_count BETWEEN 0 AND 4294967295))
) STRICT"""


def group_registration_table(db):
    info=db.execute("SELECT sql FROM sqlite_schema WHERE name='haos_group_registration' AND type='table'").fetchone()
    require(info is None or info == (_GROUP_REGISTRATION,))
    return info is not None


_GROUP_PENDING_REMAP = """CREATE TABLE haos_group_pending_remap (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES haos_group_registration(account_id),
    target_group_id TEXT NOT NULL REFERENCES groups(group_id),
    credential_digest TEXT NOT NULL CHECK(length(credential_digest)=64),
    retired_access_revision INTEGER NOT NULL CHECK(retired_access_revision>1)
) STRICT"""


def group_pending_remap_table(db):
    entry=db.execute("SELECT sql FROM sqlite_schema WHERE name='haos_group_pending_remap'").fetchone()
    require(entry is None or entry==(_GROUP_PENDING_REMAP,))
    return entry is not None


_PASSKEY_LABELS = """CREATE TABLE haos_passkey_labels (
    credential_id BLOB PRIMARY KEY NOT NULL REFERENCES b12_credentials(credential_id) ON DELETE CASCADE,
    label TEXT NOT NULL CHECK(length(label) BETWEEN 1 AND 48)
) STRICT"""


def passkey_labels_table(db):
    info = db.execute("SELECT sql FROM sqlite_schema WHERE name='haos_passkey_labels'").fetchone()
    require(info is None or info == (_PASSKEY_LABELS,))
    return info is not None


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
        with _slot_lock(self.folder), self._validated_connection(identity) as db:
            yield db

    @contextmanager
    def _local_stop_snapshot(self):
        """Private local stop adapter only; must never yield a writable connection."""
        identity = self.peers.installation_identity()
        with self._validated_connection(identity, stop_review=True) as db:
            try:
                yield db
            finally:
                db.rollback()

    @contextmanager
    def _validated_connection(self, identity, *, stop_review=False):
        _safe_ancestors(self.folder)
        _private(self.folder, directory=True)
        _check_files(self.path, startup=not stop_review)
        with self.path.open("rb") as source:
            header = source.read(100)
        require(len(header) == 100 and header[:16] == b"SQLite format 3\x00"
                and int.from_bytes(header[68:72], "big") == APPLICATION_ID
                and int.from_bytes(header[60:64], "big") == SCHEMA_VERSION)
        scripts = _scripts()
        with closing(self._connect()) as db, closing(sqlite3.connect(":memory:")) as expected:
            if stop_review:
                # The live account worker owns the slot lock for its whole
                # lifetime. Reserve the SQLite writer instead. This exact
                # transaction never writes account data; it serializes the
                # check and separate stop marker against role changes.
                db.execute("BEGIN IMMEDIATE")
                db.execute("PRAGMA query_only=ON")
            _schema_for(expected, scripts)
            from .invitations import (DEVICE_ATTEMPTS_SCHEMA, DEVICE_INVITATION_SCHEMA,
                                      device_attempt_table, device_invitation_table)

            if device_invitation_table(db):
                expected.execute(DEVICE_INVITATION_SCHEMA)
            if device_attempt_table(db):
                require(device_invitation_table(db))
                expected.execute(DEVICE_ATTEMPTS_SCHEMA)
            if passkey_labels_table(db):
                expected.execute(_PASSKEY_LABELS)
            if last_sign_in_table(db):
                expected.execute(_LAST_SIGN_IN)
            if group_quarantine_table(db):
                expected.execute(_GROUP_QUARANTINE)
            if group_target_ready_table(db):
                expected.execute(_GROUP_TARGET_READY)
            if group_recovery_ticket_table(db):
                expected.execute(_GROUP_RECOVERY_TICKET)
            if group_registration_table(db):
                expected.execute(_GROUP_REGISTRATION)
            if group_pending_remap_table(db):
                expected.execute(_GROUP_PENDING_REMAP)
            require(_schema(db) == _schema(expected)
                    and db.execute("SELECT version,checksum FROM schema_migrations ORDER BY version"
                                   ).fetchall() == _journal(scripts, SCHEMA_VERSION)
                    and db.execute("SELECT installation_id FROM haos_installation").fetchall()
                    == [(self.peers.deployment.installation,)]
                    and db.execute("SELECT installation_id,epoch_id,ib_enabled FROM instance").fetchall()
                    == [(*identity, 0)])
            yield db
