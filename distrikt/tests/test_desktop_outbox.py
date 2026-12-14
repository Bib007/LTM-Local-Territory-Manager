"""Synthetic D20 tests; contract dependencies are supplied only in integration CI."""
import copy
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from desktop_outbox import (Contracts, OutboxQuarantined, SCHEMA, _Ticket, canonical, digest,
                            durable_replace, guard_path, initial_state, new_uuid, state)
from store import Store, MODULES

CONTRACTS = Path(__file__).resolve().parents[2] / "shared/contracts/v1"
SUPPORTED = sys.platform.startswith("linux") and all(importlib.util.find_spec(name)
              for name in ("rfc8785", "jsonschema", "referencing", "rfc3339_validator"))


def provision(store, cards, projected=()):
    """Fictional provisioning only: real fixture loans + explicit account mapping."""
    store.db.executescript(SCHEMA)
    bindings = {}
    for loan in store.all("loans", deleted=True) + store.all("loans"):
        ident = new_uuid()
        store.db.execute("INSERT INTO main.d20_objects VALUES(?,?,?,?,?)",
                         ("loans", loan["id"], ident, 1, 1))
        bindings[loan["id"]] = ident
    accounts = {}
    for card, ownership in cards:
        loan = store.active_loan(card) if card in projected else None
        if card in projected:
            assert loan and ownership == "desktop"
            publisher = loan["publisher_id"]
            if publisher not in accounts:
                accounts[publisher] = new_uuid()
                store.db.execute("INSERT INTO main.d20_accounts VALUES(?,?,?)",
                                 (publisher, new_uuid(), accounts[publisher]))
        store.db.execute("INSERT INTO main.d20_cards VALUES(?,?,?,?,?,?,?)",
                         (card, new_uuid(), ownership, 1, int(loan is not None),
                          bindings[loan["id"]] if loan else None,
                          accounts[loan["publisher_id"]] if loan else None))
    first = initial_state(store.db, *(new_uuid() for _ in range(4)))
    store.db.execute("INSERT INTO main.d20_state VALUES(1,?)", (canonical(first).decode(),))
    store.db.commit()
    durable_replace(guard_path(store.root), {"status": "committed", "state": first})


def open_fixture(root):
    return Store(root, _d20_test_contracts=CONTRACTS)


def crash_worker(root, phase):
    store = open_fixture(root)
    card = store.all("cards")[0]
    card["name"] = "Fiktiv ændring"
    original_before = _Ticket.before_commit
    original_after = _Ticket.after_commit
    def before(ticket):
        original_before(ticket)
        if phase == "before":
            os._exit(73)
    def after(ticket):
        if phase == "after":
            os._exit(73)
        original_after(ticket)
        os._exit(73)
    with patch.object(_Ticket, "before_commit", before), patch.object(_Ticket, "after_commit", after):
        with store.transaction():
            store.put("cards", card)
    raise AssertionError("crash point not reached")


@unittest.skipUnless(SUPPORTED, "D20 synthetic integration requires Linux and pinned contract dependencies")
class DesktopOutboxTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "data"
        self.store = Store(self.root)
        self.cards = [self.store.mutate("card.save", {"number": str(i+101), "temporary": True,
                                                     "kind": "By"})["id"] for i in range(3)]
        self.publisher = self.store.mutate("publisher.save", {"name": "Fiktiv Person"})["id"]

    def tearDown(self):
        if self.store is not None:
            self.store.close()
        self.temp.cleanup()

    def issue(self, card, **extra):
        return self.store.mutate("loan.issue", {"card_id": card, "publisher_id": self.publisher,
            "date": date.today().isoformat(), "initial": True, **extra})["id"]

    def fixture(self, projected=(), ownership=None):
        for card in projected:
            if not self.store.active_loan(card):
                self.issue(card)
        provision(self.store, list(zip(self.cards, ownership or ("desktop",)*3)), projected)
        self.store.close()
        self.store = open_fixture(self.root)

    def change(self, ident):
        card = self.store.require("cards", ident)
        card["name"] = "Fiktiv ændring"
        self.store.put("cards", card)

    def events(self):
        return [json.loads(row[0]) for row in self.store.db.execute(
            "SELECT body FROM main.d20_events ORDER BY sequence")]

    def read_events(self):
        with sqlite3.connect(self.root / "indstillinger.sqlite3") as db:
            return db.execute("SELECT event_id,body FROM d20_events ORDER BY sequence").fetchall()

    def test_domain_event_commit_rollback_and_restart(self):
        self.fixture(self.cards)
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
        self.store.close()
        self.store = open_fixture(self.root)
        self.assertEqual(self.events(), events)
        self.assertEqual(self.store._desktop_outbox.verify(), committed)
        with self.store.transaction():
            self.change(self.cards[1])
        self.assertEqual([e["stream_sequence"] for e in self.events()], [1, 2])

    def test_actual_batch_and_indirect_write_denials(self):
        self.store.mutate("folder.set", {"ids": self.cards, "in_folder": True})
        self.fixture(ownership=("desktop", "reserved", "unresolved"))
        for blocked in self.cards[1:]:
            before = self.store.require("cards", self.cards[0])
            with self.assertRaises(sqlite3.DatabaseError):
                self.store.mutate("loan.issue", {"card_id": self.cards[0],
                    "additional_card_ids": [blocked], "publisher_id": self.publisher,
                    "date": date.today().isoformat()})
            self.assertIsNone(self.store.active_loan(self.cards[0]))
            self.assertEqual(self.store.require("cards", self.cards[0]), before)
            with self.assertRaises(sqlite3.DatabaseError):
                self.store.mutate("ib.save", {"card_id": blocked, "road":"Fiktiv vej",
                                                "number":"1", "date":date.today().isoformat()})
            with self.assertRaises(sqlite3.DatabaseError):
                with self.store.transaction():
                    self.store.db.execute("DELETE FROM cards.records WHERE id=?", (blocked,))
        for module, item in (("geo", {"id":"fictional-address","entity":"address","lat":55.5,"lng":9.2}),
                             ("publishers", {"id":self.publisher,"name":"Fiktiv ændring"}),
                             ("settings", {"id":"config","congregation":"Fiktiv ændring"}),
                             ("ignored", {"id":"fictional-ignore","address_id":"fictional-address"})):
            with self.subTest(module=module), self.assertRaises(sqlite3.DatabaseError):
                with self.store.transaction():
                    self.store.put(module,item)
        with self.assertRaises(sqlite3.DatabaseError):
            with self.store.transaction():
                self.store.db.execute("DELETE FROM notes.task_images")
        with self.assertRaises(OutboxQuarantined):
            with self.store.transaction():
                self.change(self.cards[0])
                try:
                    self.change(self.cards[1])
                except sqlite3.DatabaseError:
                    pass
        self.assertEqual(self.events(), [])

    def test_loan_revision_same_day_retain_return_and_reissue(self):
        loan = self.issue(self.cards[0])
        self.fixture([self.cards[0]])
        def revision(ident):
            row = self.store.db.execute("SELECT object_id,revision,cycle_revision FROM main.d20_objects "
                                        "WHERE module='loans' AND local_id=?", (ident,)).fetchone()
            return tuple(row)
        first = revision(loan)
        self.store.mutate("loan.finish", {"id":loan, "date":date.today().isoformat(),
                                           "complete":True, "retain":True})
        retained = revision(loan)
        self.assertEqual(retained, (first[0], first[1]+1, first[2]+1))
        self.assertEqual(self.store.active_loan(self.cards[0])["id"], loan)
        self.assertEqual(self.events()[0]["payload"]["loan_id"], first[0])
        self.store.mutate("loan.finish", {"id":loan, "date":date.today().isoformat(),
                                           "complete":False})
        self.assertEqual(revision(loan), (first[0], retained[1]+1, retained[2]))
        new = self.issue(self.cards[0])
        self.assertNotEqual(new, loan)
        self.assertNotEqual(revision(new)[0], first[0])
        self.assertEqual(revision(new)[1:], (1,1))

    def test_concurrent_sequence_and_missing_guard(self):
        self.fixture(self.cards)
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
        with self.assertRaises(OutboxQuarantined):
            self.store.get("cards", self.cards[0])

    def test_guard_io_failure_before_commit(self):
        self.fixture(self.cards)
        with patch("desktop_outbox.durable_replace", side_effect=OSError("fictional disk failure")):
            with self.assertRaises(OSError):
                with self.store.transaction():
                    self.change(self.cards[0])
        self.assertEqual(self.read_events(), [])
        with self.assertRaises(OutboxQuarantined):
            self.store.state()

    def test_guard_io_failure_after_commit_closes_access(self):
        self.fixture(self.cards)
        self.store.geo_state()
        def fail_committed(path, value):
            if value["status"] == "committed":
                raise OSError("fictional guard commit failure")
            durable_replace(path, value)
        with patch("desktop_outbox.durable_replace", side_effect=fail_committed):
            with self.assertRaises(OSError):
                with self.store.transaction():
                    self.change(self.cards[0])
        self.assertEqual(len(self.read_events()), 1)
        for read in (self.store.state, self.store.geo_state, self.store.boundary_report):
            with self.assertRaises(OutboxQuarantined):
                read()
        with self.assertRaises(OutboxQuarantined):
            open_fixture(self.root)

    def test_mismatched_watermark_and_production_startup_refusal(self):
        self.fixture(self.cards)
        stale = state(self.store.db)
        with self.store.transaction():
            self.change(self.cards[0])
        durable_replace(guard_path(self.root), {"status": "committed", "state": stale})
        self.store.close(); self.store = None
        for opener in (Store, open_fixture):
            with self.assertRaises(OutboxQuarantined):
                opener(self.root)
        guard_path(self.root).unlink()
        for opener in (Store, open_fixture):
            with self.assertRaises(OutboxQuarantined):
                opener(self.root)

    def test_selective_restore_and_wal_rejected(self):
        self.fixture(self.cards)
        self.store.close(); self.store = None
        with sqlite3.connect(self.root / "kort.sqlite3") as db:
            db.execute("UPDATE records SET payload=json_set(payload,'$.name','Fiktiv restore')")
        with self.assertRaises(OutboxQuarantined):
            open_fixture(self.root)

    def test_attach_wal_rejected_before_application_writes(self):
        self.fixture(self.cards)
        self.store.close(); self.store = None
        with sqlite3.connect(self.root / "kort.sqlite3") as db:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        with self.assertRaises(OutboxQuarantined):
            open_fixture(self.root)

    def test_backup_restore_disabled_and_paper_flow(self):
        from portable import snapshot, Restores
        loan = self.issue(self.cards[0])
        self.store.mutate("loan.finish", {"id":loan,"date":date.today().isoformat(),"complete":False})
        self.fixture()
        with self.assertRaises(OutboxQuarantined):
            snapshot(self.store,"test")
        with self.assertRaises(OutboxQuarantined):
            Restores(self.store,"test").preview(b"")
        with self.assertRaises(OutboxQuarantined):
            Store(self.root)
        loan = self.issue(self.cards[1])
        self.assertEqual(self.store.active_loan(self.cards[1])["id"], loan)

    def test_jcs_and_exact_schema_direction(self):
        self.fixture(self.cards)
        self.assertEqual(canonical({"z":-0.0,"a":[1e-7,55.1234,1e20]}),
                         b'{"a":[1e-7,55.1234,100000000000000000000],"z":0}')
        with self.store.transaction():
            self.change(self.cards[0])
        event = self.events()[0]
        validator = Contracts(CONTRACTS)
        validator.validate(event)
        invalid = copy.deepcopy(event)
        invalid["payload"]["extra"] = True
        invalid["payload_sha256"] = digest(invalid["payload"])
        with self.assertRaises(OutboxQuarantined):
            validator.validate(invalid)
        invalid = copy.deepcopy(event)
        invalid["event_type"] = "digital.claim"
        with self.assertRaises(OutboxQuarantined):
            validator.validate(invalid)
        invalid = copy.deepcopy(event)
        invalid["payload_sha256"] = "0"*64
        with self.assertRaises(OutboxQuarantined):
            validator.validate(invalid)

    def test_process_crash_windows_and_stable_event_identity(self):
        for phase in ("before", "after", "committed"):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "data"
                s = Store(root)
                card = s.mutate("card.save", {"number":"207","temporary":True,"kind":"By"})["id"]
                person = s.mutate("publisher.save", {"name":"Fiktiv person"})["id"]
                s.mutate("loan.issue", {"card_id":card,"publisher_id":person,
                                         "date":date.today().isoformat(),"initial":True})
                provision(s, [(card, "desktop")], [card]); s.close()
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
                if phase == "committed":
                    reopened = open_fixture(root)
                    try:
                        self.assertEqual(reopened.db.execute("SELECT event_id,body FROM main.d20_events").fetchall()[0][0], events[0][0])
                        reopened._desktop_outbox.verify()
                    finally:
                        reopened.close()
                else:
                    with self.assertRaises(OutboxQuarantined):
                        open_fixture(root)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--crash":
        crash_worker(sys.argv[2], sys.argv[3])
    else:
        unittest.main()
