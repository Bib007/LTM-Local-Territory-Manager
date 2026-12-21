"""B08: synthetic persistent storage, migration, path and lifecycle tests."""
import hashlib
import os
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from portal.app import create_app
from portal.config import PortalConfig
from portal.fixtures import generate
from portal.storage import (
    APPLICATION_ID, DB_NAME, MIGRATIONS, SCHEMA_VERSION, database_ready,
    initialize_fresh, persistent_store,
)
from test_portal_service import get_health


def connect(path):
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def snapshot(path):
    with closing(connect(path)) as conn:
        return {name: conn.execute(f"SELECT * FROM {name} ORDER BY 1").fetchall()
                for name in ("instance", "groups", "publishers", "cards")}


@unittest.skipUnless(os.name == "posix", "POSIX-only persistent storage")
class PersistentStorage(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=str(Path("/tmp").resolve()))
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "portal-root"
        self.root.mkdir(mode=0o700)
        self.patcher = patch("portal.storage._persistent_root", return_value=self.root)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def slot(self, name):
        folder = self.root / name
        folder.mkdir(mode=0o700)
        return folder / DB_NAME

    def old_store(self, name, *, target=1):
        path = self.slot(name)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(connect(path)) as conn:
            initialize_fresh(conn, generate("small"), target=target)
        return path

    def test_fresh_restart_and_profile_not_reseeded(self):
        with persistent_store("small", "demo") as path:
            self.assertTrue(database_ready(path))
            initial = snapshot(path)
            with closing(connect(path)) as conn:
                card = initial["cards"][0][0]
                conn.execute("UPDATE cards SET card_revision=7,area='TEST-AREA' WHERE card_id=?", (card,))
                self.assertEqual(conn.execute("PRAGMA application_id").fetchone()[0], APPLICATION_ID)
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
                self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "delete")
                self.assertEqual(conn.execute("PRAGMA synchronous").fetchone()[0], 2)
                self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            changed = snapshot(path)
        self.assertTrue(path.is_file())
        for _ in range(3):
            with persistent_store("load", "demo") as again:
                self.assertEqual(again, path)
                self.assertEqual(snapshot(again), changed)
                self.assertTrue(database_ready(again))
        with persistent_store("small", "other") as other:
            self.assertNotEqual(snapshot(other)["instance"], initial["instance"])

    def test_upgrade_v1_preserves_every_row(self):
        path = self.old_store("upgrade")
        before = snapshot(path)
        self.assertFalse(database_ready(path))
        with persistent_store("load", "upgrade") as upgraded:
            self.assertEqual(path, upgraded)
            self.assertTrue(database_ready(path))
            after = snapshot(path)
            self.assertEqual({k:v for k,v in before.items() if k != "cards"},
                             {k:v for k,v in after.items() if k != "cards"})
            self.assertEqual(before["cards"], [r[:4] for r in after["cards"]])
            with closing(connect(path)) as conn:
                self.assertEqual(conn.execute("SELECT version,checksum FROM schema_migrations ORDER BY version").fetchall(),
                                 [(i, hashlib.sha256(p.read_bytes()).hexdigest()) for i,p in enumerate(MIGRATIONS, 1)])
                for table in ("accounts", "assignments", "events"):
                    self.assertEqual(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
        with persistent_store("small", "upgrade"):
            self.assertEqual(snapshot(path), after)

    def test_failed_upgrade_rolls_back_all_ddl_and_journal(self):
        path = self.old_store("rollback")
        before = path.read_bytes()
        bad = Path(self.temp.name) / "bad.sql"
        bad.write_text("CREATE TABLE partial (id INTEGER);\nCREATE TABLE invalid (id INVALID SYNTAX !!!);\n")
        with patch("portal.storage.MIGRATIONS", (MIGRATIONS[0], bad)):
            with self.assertRaises(sqlite3.Error):
                with persistent_store("small", "rollback"):
                    self.fail("Failed migration must not start")
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(database_ready(path))
        with persistent_store("small", "rollback"):
            self.assertTrue(database_ready(path))

    def test_h48_pre_upgrade_backup_can_be_restored_and_reupgraded(self):
        source = self.old_store("h48-source", target=24)
        with closing(connect(source)) as conn:
            conn.execute("UPDATE cards SET card_revision=7")
        original = snapshot(source)

        # Back up before opening the store with the new application version.
        archive = Path(self.temp.name) / "h48-pre-upgrade.sqlite"
        with closing(connect(source)) as conn, closing(connect(archive)) as backup:
            conn.backup(backup)
        archived_bytes = archive.read_bytes()

        with persistent_store("load", "h48-source"):
            self.assertTrue(database_ready(source))
            self.assertEqual(snapshot(source), original)
            with closing(connect(source)) as conn:
                self.assertEqual(conn.execute(
                    "SELECT count(*) FROM e69_publisher_proposals").fetchone(), (0,))
                # A later edit must not appear when restoring the earlier backup.
                conn.execute("UPDATE cards SET card_revision=8")

        restored = self.slot("h48-restored")
        restored.touch(mode=0o600, exist_ok=False)
        restored.write_bytes(archived_bytes)
        with closing(connect(restored)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone(), (24,))
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertIsNone(conn.execute(
                "SELECT 1 FROM sqlite_schema WHERE name='e69_publisher_proposals'").fetchone())
        self.assertEqual(snapshot(restored), original)
        self.assertNotEqual(snapshot(restored), snapshot(source))

        # A failed retry of the final migration on the restored copy must
        # leave that copy at the old version and preserve the original archive.
        restored_bytes = restored.read_bytes()
        bad = Path(self.temp.name) / "h48-interrupted-final.sql"
        bad.write_text("CREATE TABLE h48_partial (id INTEGER);\n"
                       "CREATE TABLE h48_invalid (id INVALID SYNTAX !!!);\n")
        with patch("portal.storage.MIGRATIONS", (*MIGRATIONS[:-1], bad)):
            with self.assertRaises(sqlite3.Error):
                with persistent_store("load", "h48-restored"):
                    self.fail("An incomplete migration must not start Portal")
        self.assertEqual(restored.read_bytes(), restored_bytes)
        self.assertEqual(archive.read_bytes(), archived_bytes)
        self.assertFalse(database_ready(restored))

        with persistent_store("load", "h48-restored") as path:
            self.assertEqual(path, restored)
            self.assertTrue(database_ready(path))
            self.assertEqual(snapshot(path), original)
        self.assertEqual(archive.read_bytes(), archived_bytes)

    def test_i53_backup_keeps_committed_cards_during_a_pending_edit(self):
        with persistent_store("small", "i53-source") as source:
            with closing(connect(source)) as writer:
                writer.execute("UPDATE cards SET card_revision=7")
                committed = snapshot(source)
                writer.execute("BEGIN IMMEDIATE")
                writer.execute("UPDATE cards SET card_revision=8")
                self.assertEqual(writer.execute(
                    "SELECT DISTINCT card_revision FROM cards").fetchall(), [(8,)])
                archive = Path(self.temp.name) / "i53-during-edit.sqlite"
                with closing(connect(source)) as reader, closing(connect(archive)) as backup:
                    reader.backup(backup)
                writer.execute("COMMIT")
            self.assertNotEqual(snapshot(source)["cards"], committed["cards"])

        restored = self.slot("i53-restored")
        restored.touch(mode=0o600, exist_ok=False)
        restored.write_bytes(archive.read_bytes())
        with persistent_store("load", "i53-restored") as opened:
            self.assertEqual(opened, restored)
            self.assertTrue(database_ready(opened))
            self.assertEqual(snapshot(opened), committed)
            with closing(connect(opened)) as conn:
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_concurrent_fresh_and_upgrade(self):
        self.old_store("concurrent-upgrade")
        for slot in ("concurrent-fresh", "concurrent-upgrade"):
            barrier = threading.Barrier(4)

            def worker():
                barrier.wait(timeout=5)
                with persistent_store("small", slot) as path:
                    self.assertTrue(database_ready(path))
                    return snapshot(path)

            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: worker(), range(4)))
            self.assertTrue(all(result == results[0] for result in results))
            self.assertEqual(len(results[0]["cards"]), 8)

    def test_invalid_identity_schema_checksum_and_version_unchanged(self):
        modifications = {
            "identity": "PRAGMA application_id=1234",
            "future": "PRAGMA user_version=999",
            "checksum": "UPDATE schema_migrations SET checksum='wrong'",
            "unknown": "CREATE TABLE unexpected (id INTEGER)",
            "journal": "INSERT INTO schema_migrations VALUES(99,'extra')",
            "synthetic": "UPDATE groups SET label='NOT-A-FIXTURE'",
        }
        for name, sql in modifications.items():
            with self.subTest(name=name):
                path = self.old_store(name)
                with closing(connect(path)) as conn:
                    conn.execute(sql)
                before = path.read_bytes()
                with self.assertRaises(ValueError):
                    with persistent_store("small", name):
                        self.fail("Invalid database accepted")
                self.assertEqual(path.read_bytes(), before)
        path = self.slot("foreign")
        with closing(connect(path)) as conn:
            conn.execute("CREATE TABLE desktop_canary (id INTEGER)")
        path.chmod(0o600)
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            with persistent_store("small", "foreign"):
                self.fail("Foreign DB accepted")
        self.assertEqual(path.read_bytes(), before)
        empty = self.slot("empty")
        empty.touch(mode=0o600)
        with self.assertRaises(ValueError):
            with persistent_store("small", "empty"):
                self.fail("Pre-existing empty file accepted")
        self.assertEqual(empty.stat().st_size, 0)

    def test_unsafe_paths_and_links(self):
        for slot in ("../desktop", "/tmp/desktop", "a/b", "a\\b", ".", "..",
                     "UPPER", "", "a"*49, 1, True):
            with self.subTest(slot=slot), self.assertRaises(ValueError):
                replace(PortalConfig("test"), persistent_slot=slot)
        target = self.slot("target")
        target.write_bytes(b"SYNTHETIC CANARY")
        target.chmod(0o600)
        (self.root / "linked-slot").symlink_to(target.parent, target_is_directory=True)
        for name, make_link in (("linked-db", lambda p: p.symlink_to(target)),
                                ("hard-db", lambda p: os.link(target, p))):
            make_link(self.slot(name))
        for name in ("linked-slot", "linked-db", "hard-db"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                with persistent_store("small", name):
                    self.fail("Unsafe link accepted")
        self.assertEqual(target.read_bytes(), b"SYNTHETIC CANARY")
        extra = self.slot("extra")
        (extra.parent / "desktop.sqlite3").write_bytes(b"CANARY")
        with self.assertRaises(ValueError):
            with persistent_store("small", "extra"):
                self.fail("Nonempty unknown directory accepted")
        self.assertFalse(extra.exists())
        shared = self.slot("shared")
        shared.parent.chmod(0o777)
        with self.assertRaises(ValueError):
            with persistent_store("small", "shared"):
                self.fail("Shared directory accepted")
        root_link = Path(self.temp.name) / "root-link"
        root_link.symlink_to(self.root, target_is_directory=True)
        with patch("portal.storage._persistent_root", return_value=root_link), self.assertRaises(ValueError):
            with persistent_store("small", "other"):
                self.fail("Linked root accepted")

    def test_sidecar_and_lock_symlinks_rejected(self):
        path = self.old_store("sidecar")
        sidecar = path.with_name(DB_NAME + "-journal")
        sidecar.symlink_to(path)
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            with persistent_store("small", "sidecar"):
                self.fail("Journal symlink accepted")
        self.assertEqual(path.read_bytes(), before)
        lock = self.slot("locked").parent / ".service.lock"
        lock.symlink_to(path)
        with self.assertRaises(OSError):
            with persistent_store("small", "locked"):
                self.fail("Lock symlink accepted")

    def test_constraints_and_persistent_domain_rows(self):
        with persistent_store("small", "constraints") as path:
            with closing(connect(path)) as conn:
                people = conn.execute("SELECT publisher_id FROM publishers ORDER BY publisher_id LIMIT 2").fetchall()
                p, other = (row[0] for row in people)
                card = conn.execute("SELECT card_id FROM cards LIMIT 1").fetchone()[0]
                account = str(uuid4())
                conn.execute("INSERT INTO accounts(account_id,publisher_id,auth_revision) VALUES(?,?,1)", (account,p))
                self.assertEqual(conn.execute("SELECT enabled FROM accounts").fetchone()[0], 0)
                for args in ((str(uuid4()),p,1), (str(uuid4()),str(uuid4()),1), (str(uuid4()),other,0)):
                    with self.assertRaises(sqlite3.IntegrityError):
                        conn.execute("INSERT INTO accounts(account_id,publisher_id,auth_revision) VALUES(?,?,?)",args)
                loan = str(uuid4())
                sql = "INSERT INTO assignments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)"
                row = (loan,card,p,account,"digital_reservation",1,1,1,1,1,"2026-01-01","2026-01-01",None)
                conn.execute(sql,row)
                for invalid in (
                    (str(uuid4()),*row[1:]),
                    (str(uuid4()),card,other,*row[3:]),
                    (str(uuid4()),*row[1:5],None,*row[6:]),
                    (str(uuid4()),*row[1:4],"own_physical_loan",1,*row[6:]),
                ):
                    with self.assertRaises(sqlite3.IntegrityError):
                        conn.execute(sql,invalid)
                conn.execute("UPDATE assignments SET closed_at='2026-01-02' WHERE loan_id=?",(loan,))
                physical = (str(uuid4()),*row[1:4],"own_physical_loan",None,*row[6:])
                conn.execute(sql,physical)
                local,epoch = conn.execute("SELECT installation_id,epoch_id FROM instance").fetchone()
                event = (str(uuid4()),"1.0.0",local,str(uuid4()),epoch,str(uuid4()),str(uuid4()),
                         "2026-01-01T00:00:00Z",str(uuid4()),1,"digital.claim","a"*64)
                event_sql = "INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)"
                conn.execute(event_sql,event)
                for invalid in ((str(uuid4()),*event[1:]),
                                (str(uuid4()),*event[1:9],2,"ib.address.report","a"*64),
                                (str(uuid4()),*event[1:9],0,"digital.claim","a"*64),
                                (str(uuid4()),*event[1:9],2,"digital.claim","z"*64)):
                    with self.assertRaises(sqlite3.IntegrityError):
                        conn.execute(event_sql,invalid)
                before = {t:conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                          for t in ("accounts","assignments","events")}
        with persistent_store("load", "constraints") as path:
            with closing(connect(path)) as conn:
                self.assertEqual(before,{t:conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                                         for t in before})


@unittest.skipUnless(os.name == "posix", "POSIX-only persistent storage")
class PersistentHealth(unittest.IsolatedAsyncioTestCase):
    async def test_health_migration_and_failure(self):
        with tempfile.TemporaryDirectory(dir=str(Path("/tmp").resolve())) as folder:
            root = Path(folder) / "root"
            root.mkdir(mode=0o700)
            slot = root / "health"
            slot.mkdir(mode=0o700)
            path = slot / DB_NAME
            path.touch(mode=0o600)
            with closing(connect(path)) as conn:
                initialize_fresh(conn,generate("small"),target=1)
            app = create_app(config=PortalConfig("test",persistent_slot="health"))
            with patch("portal.storage._persistent_root",return_value=root):
                self.assertEqual((await get_health(app))[0],503)
                async with app.router.lifespan_context(app):
                    self.assertEqual((await get_health(app))[0],200)
                    self.assertTrue(database_ready(path))
                self.assertEqual((await get_health(app))[0],503)
                self.assertTrue(path.exists())
                with closing(connect(path)) as conn:
                    conn.execute("UPDATE schema_migrations SET checksum='wrong' WHERE version=2")
                with self.assertRaises(ValueError):
                    async with app.router.lifespan_context(app):
                        self.fail("Corrupt journal must not start")
                status, _, body = await get_health(app)
                self.assertEqual(status,503)
                self.assertNotIn(str(path).encode(),body)
                self.assertNotIn(b"checksum",body)
