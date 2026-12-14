import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from desktop_outbox import (DesktopOutbox, OutboxQuarantined, SCHEMA, canonical, digest,
                            durable_replace, guard_path, initial_state, new_uuid, state)
from store import Store


def provision(store, cards):
    """Only fictional fixtures create the guarded marker; no app activation."""
    store.db.executescript(SCHEMA)
    for ident, ownership in cards:
        store.db.execute("INSERT INTO main.d20_cards VALUES(?,?,?,?,?,?,?)",
                         (ident, new_uuid(), ownership, 1, 1, new_uuid(), new_uuid()))
    first = initial_state(store.db, *(new_uuid() for _ in range(4)))
    store.db.execute("INSERT INTO main.d20_state VALUES(1,?)", (canonical(first).decode(),))
    store.db.commit()
    durable_replace(guard_path(store.root), {"status": "committed", "state": first})
    store._desktop_outbox = DesktopOutbox(store)


def crash_worker(root, phase):
    # This fixture opens the same SQLite files explicitly, not the normal app.
    # No production restart or recovery is implemented here.
    holder = type("Fixture", (), {})()
    holder.root = Path(root)
    holder.lock = threading.RLock()
    holder.db = sqlite3.connect(str(holder.root / "indstillinger.sqlite3"))
    for alias, file in (("cards", "kort"), ("loans", "udleveringer"), ("completions", "gennemgange")):
        holder.db.execute("ATTACH DATABASE ? AS " + alias, (str(holder.root / (file+".sqlite3")),))
    for alias in ("main", "cards", "loans", "completions"):
        holder.db.execute("PRAGMA " + alias + ".synchronous=FULL")
    outbox = DesktopOutbox(holder)
    with outbox.writer() as ticket:
        holder.db.execute("BEGIN IMMEDIATE")
        row = holder.db.execute("SELECT id,payload FROM cards.records").fetchone()
        payload = json.loads(row[1]); payload["name"] = "Fiktiv ændring"
        holder.db.execute("UPDATE cards.records SET payload=? WHERE id=?", (json.dumps(payload), row[0]))
        ticket.before_commit()
        if phase == "before":
            os._exit(73)
        holder.db.commit()
        if phase == "after":
            os._exit(73)
        ticket.after_commit()
        os._exit(73)


@unittest.skipUnless(sys.platform.startswith("linux"), "candidate guard uses Linux local mount and directory fsync checks")
class DesktopOutboxTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "data"
        self.store = Store(self.root)
        self.cards = [self.store.mutate("card.save", {"number": str(i+101), "temporary": True,
                                                     "kind": "By"})["id"] for i in range(3)]

    def tearDown(self):
        if self.store is not None:
            self.store.close()
        self.temp.cleanup()

    def change(self, ident):
        card = self.store.require("cards", ident)
        card["name"] = "Fiktiv ændring"
        self.store.put("cards", card)

    def events(self):
        return [json.loads(row[0]) for row in self.store.db.execute(
            "SELECT body FROM main.d20_events ORDER BY sequence")]

    def test_domain_event_commit_and_rollback(self):
        provision(self.store, [(card, "desktop") for card in self.cards])
        with self.store.transaction():
            self.change(self.cards[0])
        events = self.events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["payload_sha256"], digest(events[0]["payload"]))
        self.assertEqual(events[0]["stream_sequence"], 1)
        self.assertEqual(events[0]["event_type"], "projection.invalidate")
        committed = self.store._desktop_outbox.verify()
        before = self.store.require("cards", self.cards[1])
        with self.assertRaises(RuntimeError):
            with self.store.transaction():
                self.change(self.cards[1])
                raise RuntimeError("fictional failure")
        self.assertEqual(self.store.require("cards", self.cards[1]), before)
        self.assertEqual(self.events(), events)
        self.assertEqual(self.store._desktop_outbox.verify(), committed)

    def test_reserved_and_unresolved_batch_rollback(self):
        provision(self.store, list(zip(self.cards, ("desktop", "reserved", "unresolved"))))
        for blocked in self.cards[1:]:
            before = self.store.require("cards", self.cards[0])
            with self.assertRaises(sqlite3.DatabaseError):
                with self.store.transaction():
                    self.change(self.cards[0])
                    self.change(blocked)
            self.assertEqual(self.store.require("cards", self.cards[0]), before)
            self.assertEqual(self.events(), [])

    def test_concurrent_sequence_and_missing_guard(self):
        provision(self.store, [(card, "desktop") for card in self.cards])
        def mutate(ident):
            with self.store.transaction():
                self.change(ident)
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(mutate, self.cards))
        self.assertEqual([e["stream_sequence"] for e in self.events()], [1, 2, 3])
        self.assertEqual(len({e["event_id"] for e in self.events()}), 3)
        guard_path(self.root).unlink()
        with self.assertRaises(OutboxQuarantined):
            with self.store.transaction():
                self.change(self.cards[0])

    def test_guard_io_failure_before_and_after_commit(self):
        provision(self.store, [(card, "desktop") for card in self.cards])
        before = self.store.require("cards", self.cards[0])
        with patch("desktop_outbox.durable_replace", side_effect=OSError("fictional disk failure")):
            with self.assertRaises(OSError):
                with self.store.transaction():
                    self.change(self.cards[0])
        self.assertEqual(self.store.require("cards", self.cards[0]), before)
        self.assertEqual(self.events(), [])
        def fail_committed(path, value):
            if value["status"] == "committed":
                raise OSError("fictional guard commit failure")
            durable_replace(path, value)
        with patch("desktop_outbox.durable_replace", side_effect=fail_committed):
            with self.assertRaises(OSError):
                with self.store.transaction():
                    self.change(self.cards[0])
        self.assertEqual(len(self.events()), 1)
        with self.assertRaises(OutboxQuarantined):
            with self.store.transaction():
                self.change(self.cards[1])

    def test_mismatched_watermark_and_startup_refusal(self):
        provision(self.store, [(card, "desktop") for card in self.cards])
        stale = state(self.store.db)
        with self.store.transaction():
            self.change(self.cards[0])
        durable_replace(guard_path(self.root), {"status": "committed", "state": stale})
        with self.assertRaises(OutboxQuarantined):
            with self.store.transaction():
                self.change(self.cards[1])
        self.store.close(); self.store = None
        with self.assertRaises(OutboxQuarantined):
            Store(self.root)
        guard_path(self.root).unlink()
        with self.assertRaises(OutboxQuarantined):
            Store(self.root)

    def test_process_crash_windows_and_stable_event_identity(self):
        # Each phase uses its own fictional isolated dataset.
        for phase in ("before", "after", "committed"):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "data"
                s = Store(root)
                card = s.mutate("card.save", {"number": "207", "temporary": True, "kind": "By"})["id"]
                provision(s, [(card, "desktop")]); s.close()
                run = subprocess.run([sys.executable, __file__, "--crash", str(root), phase],
                                     timeout=20, capture_output=True)
                self.assertEqual(run.returncode, 73, run.stderr.decode())
                with sqlite3.connect(root / "indstillinger.sqlite3") as db:
                    events = db.execute("SELECT event_id,body FROM d20_events").fetchall()
                with sqlite3.connect(root / "kort.sqlite3") as db:
                    row = json.loads(db.execute("SELECT payload FROM records WHERE id=?", (card,)).fetchone()[0])
                guard = json.loads(guard_path(root).read_bytes())
                self.assertEqual(guard["status"], "committed" if phase == "committed" else "pending")
                self.assertEqual(len(events), 0 if phase == "before" else 1)
                self.assertEqual(row.get("name") == "Fiktiv ændring", phase != "before")
                if events:
                    with sqlite3.connect(root / "indstillinger.sqlite3") as db:
                        self.assertEqual(db.execute("SELECT event_id,body FROM d20_events").fetchall(), events)
                with self.assertRaises(OutboxQuarantined):
                    Store(root)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--crash":
        crash_worker(sys.argv[2], sys.argv[3])
    else:
        unittest.main()
