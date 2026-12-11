"""Fresh private SQLite per lifespan. No path/import/restore API in A06."""
import hashlib
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .fixtures import generate

APPLICATION_ID = 0x4C544D50  # LTMP, not a Desktop schema identifier
MIGRATION = Path(__file__).resolve().parent / "migrations" / "001_initial.sql"


def initialize_fresh(connection, data):
    """Versioned initialization of an empty DB only; never migrate unknown data."""
    raw = MIGRATION.read_bytes()
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA journal_mode=DELETE")
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute("PRAGMA busy_timeout=5000")
    connection.execute("BEGIN IMMEDIATE")
    try:
        if (connection.execute("PRAGMA application_id").fetchone()[0] != 0
                or connection.execute("PRAGMA user_version").fetchone()[0] != 0
                or connection.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone()):
            raise ValueError("A06 accepts only a newly created empty database")
        statement = ""
        for line in raw.decode("utf-8").splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                connection.execute(statement)
                statement = ""
        if statement.strip():
            raise ValueError("Incomplete trusted schema migration")
        connection.execute("INSERT INTO schema_migrations VALUES (1,?)", (hashlib.sha256(raw).hexdigest(),))
        connection.execute(f"PRAGMA application_id={APPLICATION_ID}")
        connection.execute("PRAGMA user_version=1")
        connection.execute("INSERT INTO instance VALUES (?,?,0)", (str(uuid4()), str(uuid4())))
        connection.executemany("INSERT INTO groups VALUES (?,?)", [(r['group_id'], r['label']) for r in data['groups']])
        connection.executemany("INSERT INTO publishers VALUES (?,?,?)", [(r['publisher_id'], r['group_id'], r['label']) for r in data['publishers']])
        connection.executemany("INSERT INTO cards VALUES (?,?,?,?)", [(r['card_id'], r['number'], r['label'], r['card_revision']) for r in data['cards']])
        connection.execute("COMMIT")
    except BaseException:
        connection.execute("ROLLBACK")
        raise


@contextmanager
def development_store(profile):
    data = generate(profile)
    # On POSIX avoid user-provided TMPDIR pointing at a Desktop data folder.
    # Windows is not a verified target; tempfile still creates a fresh directory.
    temp_root = "/tmp" if os.name == "posix" else None
    with tempfile.TemporaryDirectory(prefix="ltm-portal-a06-", dir=temp_root) as folder:
        path = Path(folder) / "portal.sqlite3"
        # Never connect to a caller-supplied path or an existing file.
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        connection = sqlite3.connect(path, isolation_level=None)
        try:
            initialize_fresh(connection, data)
        finally:
            connection.close()
        yield path
