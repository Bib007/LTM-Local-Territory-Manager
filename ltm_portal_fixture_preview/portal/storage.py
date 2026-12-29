"""B08 synthetic SQLite storage. No arbitrary path, import, restore or Desktop access."""
import hashlib
import os
import sqlite3
import stat
import tempfile
import time
import threading
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from .config import validate_slot
from .access_policy import AccessDenied
from .sync_identity import journal_peer
from .contract_version import V1, V2, PILOT_ZONE, fixture_contract
from .fixtures import generate

APPLICATION_ID = 0x4C544D50
MIGRATION = Path(__file__).resolve().parent / "migrations" / "001_initial.sql"
MIGRATIONS = (MIGRATION, MIGRATION.with_name("002_portal_schema.sql"),
              MIGRATION.with_name("003_account_authorization.sql"),
              MIGRATION.with_name("004_content_replay.sql"),
              MIGRATION.with_name("005_passkey_auth.sql"),
              MIGRATION.with_name("006_invitations.sql"),
              MIGRATION.with_name("007_invitation_attempts.sql"),
              MIGRATION.with_name("008_account_recovery.sql"),
              MIGRATION.with_name("009_limited_otp.sql"),
              MIGRATION.with_name("010_mail_delivery.sql"),
              MIGRATION.with_name("011_mail_confirmation.sql"),
              MIGRATION.with_name("012_brevo_budget.sql"),
              MIGRATION.with_name("013_card_assignments.sql"),
              MIGRATION.with_name("014_atomic_reservations.sql"),
              MIGRATION.with_name("015_protected_card_material.sql"),
              MIGRATION.with_name("016_return_receipts.sql"),
              MIGRATION.with_name("017_ib_cases.sql"),
              MIGRATION.with_name("018_peer_pairing.sql"),
              MIGRATION.with_name("019_assignment_sync.sql"),
              MIGRATION.with_name("020_portal_loan_actions.sql"),
              MIGRATION.with_name("021_reconciliation.sql"),
              MIGRATION.with_name("022_sync_directory.sql"),
              MIGRATION.with_name("023_sync_authority.sql"),
              MIGRATION.with_name("024_congregation_statistics.sql"),
              MIGRATION.with_name("025_publisher_proposals.sql"),
              MIGRATION.with_name("026_targeted_reservations.sql"),
              MIGRATION.with_name("027_shared_groups.sql"))
SCHEMA_VERSION = len(MIGRATIONS)
DB_NAME = "portal.sqlite3"
LOCK_NAME = ".service.lock"
HAOS_V2_SLOT = "haos-v2-storage-rehearsal"


def _scripts(contract_version=V1):
    if contract_version not in (V1,V2):
        raise ValueError("Unsupported fixture contract")
    return tuple((path.parent / "a05_v2" / path.name
                  if contract_version == V2 and i in (2,17,18) else path).read_bytes()
                 for i,path in enumerate(MIGRATIONS,1))


def _journal(scripts, version):
    return [(i, hashlib.sha256(raw).hexdigest())
            for i, raw in enumerate(scripts[:version], 1)]


def _execute_script(connection, raw):
    # Trusted numbered DDL and the exact B10 legacy quarantine statement,
    # individually executed inside our transaction.
    # executescript would implicitly commit; transaction control/ATTACH is forbidden.
    statement = ""
    for line in raw.decode("utf-8").splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            if (not statement.lstrip().upper().startswith(
                    ("CREATE TABLE ", "CREATE INDEX ", "CREATE UNIQUE INDEX ", "ALTER TABLE "))
                    and statement.strip() != "UPDATE accounts SET enabled=0 WHERE enabled<>0;"):
                raise ValueError("Unsupported migration statement")
            connection.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError("Incomplete trusted migration")


def _schema(connection):
    return connection.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"
    ).fetchall()


_SIDE_GROUP_REMAP = """CREATE TABLE transfer_group_side_stage (
    account_id TEXT PRIMARY KEY NOT NULL, publisher_id TEXT NOT NULL, epoch_id TEXT NOT NULL,
    old_group_id TEXT NOT NULL, target_group_id TEXT NOT NULL, target_label TEXT NOT NULL,
    retirement_revision INTEGER NOT NULL CHECK(retirement_revision>1),
    credential_digest TEXT NOT NULL CHECK(length(credential_digest)=64)
) STRICT"""


def side_group_remap_table(db):
    from .access_policy import require
    row=db.execute("SELECT sql FROM sqlite_schema WHERE name='transfer_group_side_stage'").fetchone()
    require(row is None or row==(_SIDE_GROUP_REMAP,))
    return row is not None


_D21_TRANSFER_ADMISSION = """CREATE TABLE d21_transfer_admission_fence (
    account_id TEXT NOT NULL, publisher_id TEXT NOT NULL, epoch_id TEXT NOT NULL,
    old_group_id TEXT NOT NULL, source_access_revision INTEGER NOT NULL CHECK(source_access_revision>0),
    card_auth_revision INTEGER NOT NULL CHECK(card_auth_revision>0), target_group TEXT NOT NULL,
    intent_revision INTEGER NOT NULL CHECK(intent_revision>1),
    PRIMARY KEY(account_id,epoch_id)
) STRICT"""


def d21_transfer_admission_table(db):
    from .access_policy import require

    row = db.execute("SELECT sql FROM sqlite_schema WHERE name='d21_transfer_admission_fence'").fetchone()
    require(row is None or row == (_D21_TRANSFER_ADMISSION,))
    return row is not None


_D21_CONGREGATION_OFFERS = """CREATE TABLE d21_congregation_offers (
    card_id TEXT NOT NULL, generation INTEGER NOT NULL CHECK(generation>0),
    offer_sha256 TEXT NOT NULL CHECK(length(offer_sha256)=64),
    PRIMARY KEY(card_id,generation),
    FOREIGN KEY(card_id,generation) REFERENCES c64_reservations(card_id,generation)
) STRICT"""


def congregation_offer_table(db):
    from .access_policy import require

    row = db.execute("SELECT sql FROM sqlite_schema WHERE name='d21_congregation_offers'").fetchone()
    require(row is None or row == (_D21_CONGREGATION_OFFERS,))
    return row is not None


def require_open_d21_admission(db, session):
    """After exact retry, before creating new work. Never restrict returns."""
    from .access_policy import require

    require_open_d21_recipient(db,session.account_id,session.epoch_id)


def require_open_d21_recipient(db,account_id,epoch_id):
    from .access_policy import require

    if d21_transfer_admission_table(db):
        require(db.execute("""SELECT 1 FROM d21_transfer_admission_fence
            WHERE account_id=? AND epoch_id=?""",(account_id,epoch_id)).fetchone() is None)


def _validate(connection, scripts, version, *, full=False):
    if (version not in range(1, SCHEMA_VERSION + 1)
            or connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
            or connection.execute("PRAGMA user_version").fetchone()[0] != version):
        raise ValueError("Unsupported portal database identity or version")
    with closing(sqlite3.connect(":memory:")) as expected:
        for raw in scripts[:version]:
            _execute_script(expected, raw)
        if d21_transfer_admission_table(connection):
            if (version != SCHEMA_VERSION or fixture_contract(connection) != V2
                    or connection.execute("SELECT count(*) FROM d21_state").fetchone() != (1,)):
                raise ValueError("Unexpected D21 transfer fence")
            expected.execute(_D21_TRANSFER_ADMISSION)
        if side_group_remap_table(connection):
            if version != SCHEMA_VERSION or fixture_contract(connection)!=V2 or not d21_transfer_admission_table(connection):
                raise ValueError("Unexpected side-journal transfer stage")
            expected.execute(_SIDE_GROUP_REMAP)
        if congregation_offer_table(connection):
            if (version < 27 or fixture_contract(connection) != V2
                    or connection.execute("SELECT count(*) FROM d21_state").fetchone() != (1,)):
                raise ValueError("Unexpected D21 congregation offer journal")
            expected.execute(_D21_CONGREGATION_OFFERS)
        if _schema(connection) != _schema(expected):
            raise ValueError("Unknown portal schema")
    if connection.execute("SELECT version,checksum FROM schema_migrations ORDER BY version").fetchall() != _journal(scripts, version):
        raise ValueError("Portal migration checksum or journal mismatch")
    rows = connection.execute("SELECT installation_id,epoch_id,ib_enabled FROM instance").fetchall()
    if len(rows) != 1 or rows[0][2] != 0:
        raise ValueError("Invalid synthetic portal identity")
    for value in rows[0][:2]:
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError("Invalid portal identity")
    try:
        journal_peer(connection)
    except AccessDenied:
        raise ValueError("Inconsistent sync identity history; manual review required") from None
    if full:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Portal database integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("Portal foreign key check failed")
        # A06/B07 fixtures are explicitly synthetic. Do not adopt non-fixture labels.
        for table in ("groups", "publishers", "cards"):
            if connection.execute(
                    f"SELECT 1 FROM {table} WHERE label NOT GLOB 'TEST-*' LIMIT 1").fetchone():
                raise ValueError("Only synthetic portal fixtures are accepted")


def _seed(connection, data):
    connection.execute("INSERT INTO instance VALUES (?,?,0)", (str(uuid4()), str(uuid4())))
    connection.executemany("INSERT INTO groups VALUES (?,?)",
                           [(r["group_id"], r["label"]) for r in data["groups"]])
    connection.executemany("INSERT INTO publishers VALUES (?,?,?)",
                           [(r["publisher_id"], r["group_id"], r["label"]) for r in data["publishers"]])
    connection.executemany("INSERT INTO cards(card_id,number,label,card_revision) VALUES (?,?,?,?)",
                           [(r["card_id"], r["number"], r["label"], r["card_revision"]) for r in data["cards"]])


def _migrate(connection, *, fresh, data=None, target=SCHEMA_VERSION,
             contract_version=V1, service_timezone=None):
    if contract_version == V2:
        if not fresh or target != SCHEMA_VERSION or service_timezone != PILOT_ZONE:
            raise ValueError("V2 requires a fresh explicit synthetic pilot fixture")
    elif contract_version != V1 or service_timezone is not None:
        raise ValueError("Unsupported fixture contract or timezone")
    scripts = _scripts(contract_version)
    if target not in range(1, SCHEMA_VERSION + 1):
        raise ValueError("Unsupported migration target")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=5000")
    # Do not change the journal format of an unrecognized existing database.
    mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
    if mode != "delete" and not (fresh and mode == "memory"):
        raise ValueError("Portal requires DELETE journal mode")
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute("BEGIN IMMEDIATE")
    try:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if fresh:
            if (version != 0 or connection.execute("PRAGMA application_id").fetchone()[0] != 0
                    or _schema(connection)):
                raise ValueError("Fresh initialization requires an empty database")
        else:
            _validate(connection, scripts, version, full=True)
        if version > target:
            raise ValueError("Portal downgrade forbidden")
        for i in range(version + 1, target + 1):
            _execute_script(connection, scripts[i - 1])
            connection.execute("INSERT INTO schema_migrations VALUES (?,?)", _journal(scripts, i)[-1])
            if i == 1:
                connection.execute(f"PRAGMA application_id={APPLICATION_ID}")
                _seed(connection, data)
            if i == 2 and contract_version == V2:
                connection.execute("INSERT INTO a05_v2_fixture VALUES(1,?,?)",
                                   (contract_version,service_timezone))
            connection.execute(f"PRAGMA user_version={i}")
        _validate(connection, scripts, target, full=True)
        connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise


def initialize_fresh(connection, data, *, target=SCHEMA_VERSION,
                     contract_version=V1, service_timezone=None):
    """Fresh owned synthetic fixture; never migrate a paired installation to v2."""
    _migrate(connection, fresh=True, data=data, target=target,
             contract_version=contract_version,service_timezone=service_timezone)


def _private(path, *, directory=False):
    """Reject symlinks, special files, foreign owners, shared permissions and hardlinks."""
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode):
        raise ValueError("Unsafe portal path")
    if os.name == "posix":
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise ValueError("Portal path must be private and user-owned")
    if not directory and info.st_nlink != 1:
        raise ValueError("Portal hardlinks are forbidden")


def _safe_ancestors(path):
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Invalid portal directory")
    for parent in reversed((path, *path.parents)):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("Portal directory ancestors must not be symlinks")
        if os.name == "posix" and (info.st_mode & 0o022):
            # /tmp may be shared only when protected by the sticky bit.
            if not (info.st_mode & stat.S_ISVTX and info.st_uid == 0):
                raise ValueError("Unsafe writable portal ancestor")


def _private_directory(path):
    _safe_ancestors(path.parent)
    path.mkdir(mode=0o700, exist_ok=True)
    _private(path, directory=True)


def _persistent_root():
    if os.name != "posix":
        raise ValueError("Persistent synthetic storage currently requires POSIX")
    import pwd
    # Do not trust HOME, TMPDIR or Desktop variables.
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    _safe_ancestors(home)
    if home.lstat().st_uid != os.getuid():
        raise ValueError("Portal home must be user-owned")
    return home / ".ltm-portal-synthetic"


def _check_files(path, *, startup=False):
    _safe_ancestors(path.parent)
    _private(path.parent, directory=True)
    _private(path)
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if os.path.lexists(sidecar):
            _private(sidecar)
            if startup or suffix != "-journal":
                raise ValueError("Unexpected portal database sidecar; manual review required")


def _create_file(path):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
    os.close(fd)


def _existing_header(path):
    # Inspect only the fixed portal-owned candidate, before allowing SQLite to open it.
    with path.open("rb") as file:
        header = file.read(100)
    if (len(header) != 100 or header[:16] != b"SQLite format 3\x00"
            or int.from_bytes(header[68:72], "big") != APPLICATION_ID
            or int.from_bytes(header[60:64], "big") not in range(1, SCHEMA_VERSION + 1)):
        raise ValueError("Unrecognized portal database header")


_slot_owners = threading.local()


def _slot_token(folder):
    """Opaque identity of this thread's current lock acquisition, if any."""
    return getattr(_slot_owners, "folders", {}).get(Path(folder))


def _slot_owned(folder):
    return _slot_token(folder) is not None


@contextmanager
def _slot_lock(folder):
    import fcntl
    folder = Path(folder)
    if _slot_owned(folder):
        raise ValueError("Nested portal writer lock")
    lock = folder / LOCK_NAME
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        _private(lock)
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077
                or (info.st_dev, info.st_ino) != (lock.lstat().st_dev, lock.lstat().st_ino)):
            raise ValueError("Unsafe portal lock")
        deadline = time.monotonic() + 5
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise ValueError("Synthetic portal slot already in use") from None
                time.sleep(0.05)
        folders = getattr(_slot_owners, "folders", {})
        _slot_owners.folders = folders
        folders[folder] = object()
        try:
            yield
        finally:
            del folders[folder]
    finally:
        os.close(fd)


def _validate_unpaired_v2(connection, *, full=False):
    """Refuse an already-used slot rather than adopting it as a storage probe."""
    _validate(connection, _scripts(V2), SCHEMA_VERSION, full=full)
    if fixture_contract(connection) != V2:
        raise ValueError("Expected the HAOS V2 storage rehearsal marker")
    seed_tables = {"instance", "schema_migrations", "a05_v2_fixture", "groups", "publishers", "cards"}
    for kind, name, *_ in _schema(connection):
        if kind == "table" and name not in seed_tables:
            # The schema was matched against the trusted migration set above.
            escaped = '"' + name.replace('"', '""') + '"'
            if connection.execute(f"SELECT 1 FROM {escaped} LIMIT 1").fetchone():
                raise ValueError("HAOS V2 storage rehearsal must remain unpaired and unused")
    if full:
        data = generate("load")
        for table, rows in (
            ("groups", [(r["group_id"], r["label"]) for r in data["groups"]]),
            ("publishers", [(r["publisher_id"], r["group_id"], r["label"]) for r in data["publishers"]]),
            ("cards", [(r["card_id"], r["number"], r["label"], r["card_revision"], "", None, None)
                       for r in data["cards"]]),
        ):
            if sorted(connection.execute(f"SELECT * FROM {table}").fetchall()) != sorted(rows):
                raise ValueError("Unexpected HAOS V2 fictional seed")


@contextmanager
def _persistent_slot(profile, slot, *, rehearsal=False):
    """Fixed private namespace; hold the exclusive slot lock for the entire lifespan."""
    validate_slot(slot)
    if slot is None or os.name != "posix":
        raise ValueError("Explicit POSIX synthetic slot required")
    root = _persistent_root()
    _private_directory(root)
    folder = root / slot
    _private_directory(folder)
    with _slot_lock(folder):
        if set(p.name for p in folder.iterdir()) - {DB_NAME, LOCK_NAME}:
            raise ValueError("Unexpected files in portal slot; manual review required")
        path = folder / DB_NAME
        fresh = not os.path.lexists(path)
        if fresh:
            _create_file(path)
        _check_files(path, startup=True)
        if not fresh:
            _existing_header(path)
        mode = "ro" if rehearsal and not fresh else "rw"
        with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, isolation_level=None)) as connection:
            if rehearsal:
                if fresh:
                    initialize_fresh(connection, generate("load"), contract_version=V2,
                                     service_timezone=PILOT_ZONE)
                connection.execute("BEGIN")
                if connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
                    raise ValueError("Expected the closed rehearsal journal")
                _validate_unpaired_v2(connection, full=True)
            elif fresh:
                initialize_fresh(connection, generate(profile))
            else:
                _migrate(connection, fresh=False)
        yield path


def persistent_store(profile, slot):
    return _persistent_slot(profile, slot)


def persistent_haos_v2_storage_rehearsal():
    """Only the fixed, unpaired HAOS rehearsal slot; no migration or arbitrary path."""
    return _persistent_slot("load", HAOS_V2_SLOT, rehearsal=True)


@contextmanager
def development_store(profile, *, contract_version=V1, service_timezone=None):
    """Safe default: new synthetic DB, latest schema, removed on normal exit."""
    temp_root = str(Path("/tmp").resolve()) if os.name == "posix" else None
    with tempfile.TemporaryDirectory(prefix="ltm-portal-b08-", dir=temp_root) as folder:
        path = Path(folder) / DB_NAME
        _create_file(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None)) as connection:
            initialize_fresh(connection, generate(profile),contract_version=contract_version,
                             service_timezone=service_timezone)
        yield path


def database_ready(path):
    return _database_ready(path)


def haos_v2_storage_ready(path):
    return _database_ready(path, rehearsal=True)


def _database_ready(path, *, rehearsal=False):
    if path is None:
        return False
    try:
        _check_files(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True,
                                     timeout=0.25, isolation_level=None)) as connection:
            connection.execute("BEGIN")
            if connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
                return False
            if rehearsal:
                _validate_unpaired_v2(connection)
            else:
                _validate(connection, _scripts(), SCHEMA_VERSION)
            return True
    except (sqlite3.Error, OSError, ValueError, TypeError, AccessDenied):
        return False
