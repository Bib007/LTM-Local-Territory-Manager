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
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from desktop_outbox import (Contracts, OutboxQuarantined, SCHEMA, D21_SCHEMA, OBJECT_MODULES, _Ticket, canonical, digest,
                            durable_replace, guard_path, initial_state, new_uuid, state)
from store import Store, MODULES

CONTRACTS = Path(__file__).resolve().parents[2] / "shared/contracts/v1"
SUPPORTED = sys.platform.startswith("linux") and all(importlib.util.find_spec(name)
              for name in ("rfc8785", "jsonschema", "referencing", "rfc3339_validator"))


def provision(store, cards, projected=(), *, identity=None, account_mappings=None, delivery=None,
              inbound=False, contract_version='1.0.0', reconciliation=False, ib_front=None,
              directory_groups=(), publisher_ids=None, ib_addresses=(), ib_entries=()):
    """Fictional provisioning only: real fixture loans + explicit account mapping."""
    store.db.executescript(SCHEMA)
    if delivery is not None:
        store.db.executescript(D21_SCHEMA)
        store.db.execute("INSERT INTO main.d21_config VALUES(1,?,?)",delivery)
    if inbound:
        assert delivery is not None
        from desktop_inbox import D23_SCHEMA, D24_SCHEMA
        assert not reconciliation or contract_version == "2.0.0"
        store.db.executescript(D24_SCHEMA if reconciliation else D23_SCHEMA)
    if ib_front is not None:
        from desktop_inbox import D66_CONFIG, D66_CASES
        assert inbound and reconciliation and contract_version == "2.0.0"
        store.db.executescript(D66_CONFIG+D66_CASES)
        store.db.execute("INSERT INTO d66_ib_config VALUES (1,?)", (ib_front,))
    if directory_groups:
        from desktop_directory import SCHEMA as DIRECTORY_SCHEMA, ADMIN_SCHEMA
        assert inbound and reconciliation and contract_version == "2.0.0"
        store.db.executescript(DIRECTORY_SCHEMA+ADMIN_SCHEMA)
        store.db.executemany("INSERT INTO d66_directory_groups VALUES(?,?,?)",directory_groups)
    bindings = {}
    account_mappings = account_mappings or {}
    publisher_ids = (publisher_ids or {}) | {local: binding[0] for local,binding in account_mappings.items()}
    for module in OBJECT_MODULES:
        legacy = "settings" if module == "main" else module
        for record in store.all(legacy, deleted=True) + store.all(legacy):
            ident = publisher_ids.get(record["id"]) if module == "publishers" else None
            ident = ident or new_uuid()
            store.db.execute("INSERT INTO main.d20_objects VALUES(?,?,?,?,?)",
                             (module, record["id"], ident, 1, int(module == "loans")))
            bindings[(module, record["id"])] = ident
    accounts = {}
    for publisher,(publisher_id,account_id) in account_mappings.items():
        assert bindings[("publishers",publisher)] == publisher_id
        store.db.execute("INSERT INTO main.d20_accounts VALUES(?,?,?)",(publisher,publisher_id,account_id))
        accounts[publisher] = account_id
    for card, ownership in cards:
        loan = store.active_loan(card) if card in projected else None
        if card in projected:
            assert loan and ownership == "desktop"
            publisher = loan["publisher_id"]
            if publisher not in accounts:
                accounts[publisher] = new_uuid()
                store.db.execute("INSERT INTO main.d20_accounts VALUES(?,?,?)",
                                 (publisher, bindings[("publishers",publisher)], accounts[publisher]))
        store.db.execute("INSERT INTO main.d20_cards VALUES(?,?,?,?,?,?,?)",
                         (card, new_uuid(), ownership, 1, int(loan is not None),
                          bindings[("loans",loan["id"])] if loan else None,
                          accounts[loan["publisher_id"]] if loan else None))
    if ib_addresses:
        from desktop_ib_sync import TABLES
        assert ib_front is not None
        store.db.executescript("".join(TABLES.values()))
        store.db.executemany("INSERT INTO d66_ib_addresses VALUES(?,?,?,?)",ib_addresses)
    for local_card, address_id, ib_date in ib_entries:
        # Seed explicitly approved synthetic read examples before sealing
        # the initial Desktop state. Do not write to a provisioned fixture.
        assert any(row[:2] == (local_card,address_id) for row in ib_addresses)
        card_id, = store.db.execute("SELECT card_id FROM main.d20_cards WHERE local_id=?",
                                    (local_card,)).fetchone()
        store.db.execute("INSERT INTO main.d66_ib_entries VALUES(?,?,1,?,?,NULL,0)",
                         (new_uuid(),card_id,ib_date,address_id))
    first = initial_state(store.db, *(identity if identity is not None else
                                      (new_uuid() for _ in range(4))),contract_version=contract_version)
    store.db.execute("INSERT INTO main.d20_state VALUES(1,?)", (canonical(first).decode(),))
    store.db.commit()
    durable_replace(guard_path(store.root), {"status": "committed", "state": first})


def open_fixture(root, *, contract_version='1.0.0'):
    assert contract_version in ('1.0.0','2.0.0')
    return Store(root, _d20_test_contracts=CONTRACTS if contract_version == '1.0.0' else CONTRACTS.with_name('v2'))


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
        card["last_completed"] = date.today().isoformat()
        self.store.put("cards", card)

    def events(self):
        return [json.loads(row[0]) for row in self.store.db.execute(
            "SELECT body FROM main.d20_events ORDER BY sequence")]

    def read_events(self):
        with closing(sqlite3.connect(self.root / "indstillinger.sqlite3")) as db:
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
        # Repeated no-op UPSERT must not create another revision or event.
        with self.store.transaction():
            self.change(self.cards[0])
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
                card = self.store.require('cards', self.cards[0])
                card['in_folder'] = False
                self.store.put('cards', card)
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
            self.store.get("cards", self.cards[0])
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

    def test_live_external_write_quarantines_before_ordinary_read(self):
        self.fixture(self.cards)
        with closing(sqlite3.connect(self.root / "kort.sqlite3")) as db:
            db.execute("UPDATE records SET payload=json_set(payload,'$.name','Fiktiv external')")
            db.commit()
        with self.assertRaises(OutboxQuarantined):
            self.store.get("cards",self.cards[0])
        with self.assertRaises(OutboxQuarantined):
            self.store.geo_state()

    def test_selective_restore_and_wal_rejected(self):
        self.fixture(self.cards)
        self.store.close(); self.store = None
        with closing(sqlite3.connect(self.root / "kort.sqlite3")) as db:
            db.execute("UPDATE records SET payload=json_set(payload,'$.name','Fiktiv restore')")
            db.commit()
        with self.assertRaises(OutboxQuarantined):
            open_fixture(self.root)

    def test_attach_wal_rejected_before_application_writes(self):
        self.fixture(self.cards)
        self.store.close(); self.store = None
        with closing(sqlite3.connect(self.root / "kort.sqlite3")) as db:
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
        examples = json.loads((CONTRACTS/"examples.json").read_text())
        projection = next(e for e in examples["positive_event_payloads"]
                          if e["event_type"] == "card.projection.upsert")
        projection["payload"]["card"]["base"]["boundary_simplified"][0][0] = [9.12345,55.12345]
        projection["payload"]["card"]["base"]["boundary_simplified"][0][-1] = [9.12345,55.12345]
        projected_event = {**event, **projection, "event_id":new_uuid(),
                           "payload_sha256":digest(projection["payload"])}
        validator.validate(projected_event)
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

    def test_real_history_import_geo_and_undo_paths(self):
        from history_import import csv_text
        day = (date.today()-timedelta(days=30)).isoformat()
        address = dict(id="fictional-a", entity="address", road="Fiktiv vej",
                       number="1", postcode="9999", floor="", door="", lng=9.1, lat=55.2)
        self.store.mutate("geo.import", {"records":[address],"source":"Test","label":"Fiktiv adresse"})
        self.fixture(ownership=("desktop","reserved","unresolved"))
        before = self.store._desktop_outbox.verify()
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.mutate("history.grid.add", {"revision":self.store.revision,
                "card_id":self.cards[1],"publisher_id":self.publisher,"assigned":day,
                "returned":None,"completed":False})
        preview = self.store.mutate("setup.history-import.preview", {
            "name":"fictional.csv","content":csv_text([["101",day],["102",day]])})
        self.assertEqual(preview["errors"], 0)
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.mutate("setup.history-import.apply", {"token":preview["token"],
                                                              "confirm":"IMPORTÉR HISTORIK"})
        self.assertFalse(self.store.all("completions"))
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.mutate("geo.assign", {"card_id":self.cards[0],"address_ids":["fictional-a"]})
        for action, data in (("publisher.save",{"id":self.publisher,"name":"Fiktiv ændring"}),
                             ("settings.save",{"congregation":"Fiktiv ændring"})):
            with self.assertRaises(sqlite3.DatabaseError):
                self.store.mutate(action,data)
        self.assertEqual(self.store._desktop_outbox.verify(), before)
        # Ordinary physical flow remains available on the independently verified
        # D-owned card even though another card is reserved.
        loan = self.issue(self.cards[0])
        self.assertEqual(self.store.active_loan(self.cards[0])["id"], loan)
        # Undo uses DELETE/INSERT for the card row. Conservatively denied while
        # another card is reserved; it must not partially remove the loan.
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.mutate("workflow.undo",{"expected_revision":self.store.revision})
        self.assertEqual(self.store.active_loan(self.cards[0])["id"], loan)

    def test_sqlite_event_insert_failure_rolls_back_both_files(self):
        self.fixture(self.cards)
        with self.store.transaction():
            self.change(self.cards[0])
        events = self.events()
        original = self.store.require("cards", self.cards[1])
        previous = self.store._desktop_outbox.verify()
        with patch("desktop_outbox.new_uuid", return_value=events[0]["event_id"]):
            with self.assertRaises(sqlite3.IntegrityError):
                with self.store.transaction():
                    self.change(self.cards[1])
        self.assertEqual(self.store.require("cards", self.cards[1]), original)
        self.assertEqual(self.events(), events)
        self.assertEqual(self.store._desktop_outbox.verify(), previous)

    def test_actual_sqlite_full_rollback_journal_attach(self):
        # SQLite-level fault injection; not a simulated physical disk/power loss.
        with tempfile.TemporaryDirectory() as root, closing(sqlite3.connect(Path(root)/"main.db")) as db:
            db.execute("ATTACH DATABASE ? AS attached", (str(Path(root)/"second.db"),))
            for alias in ("main","attached"):
                db.execute("PRAGMA "+alias+".journal_mode=DELETE")
                db.execute("PRAGMA "+alias+".synchronous=FULL")
                db.execute("CREATE TABLE "+alias+".items (body BLOB)")
            db.commit()
            pages = db.execute("PRAGMA attached.page_count").fetchone()[0]
            db.execute("PRAGMA attached.max_page_count="+str(pages))
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO main.items VALUES(?)", (b"fictional",))
            with self.assertRaises(sqlite3.OperationalError) as error:
                db.execute("INSERT INTO attached.items VALUES(zeroblob(1048576))")
            self.assertEqual(error.exception.sqlite_errorcode, sqlite3.SQLITE_FULL)
            db.rollback()
            self.assertEqual(db.execute("SELECT COUNT(*) FROM main.items").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM attached.items").fetchone()[0],0)

    def test_unknown_direct_commit_registry_and_function_denied(self):
        self.fixture()
        for sql in ("UPDATE main.d20_state SET body=body",
                    "SELECT d20_record_write('cards',NULL,NULL)",
                    "COMMIT"):
            with self.assertRaises(sqlite3.DatabaseError):
                with self.store.transaction():
                    self.store.db.execute(sql)
        self.assertEqual(self.events(), [])

    def transaction_snapshot(self):
        """Compare every durable domain, revision, event and commit watermark."""
        from desktop_outbox import domain_hash, registry_hash
        return (domain_hash(self.store.db), registry_hash(self.store.db),
                self.store._desktop_outbox.verify(), self.events(),
                guard_path(self.root).read_bytes())

    def test_r2_preserves_unguarded_store_begin_failure_boundary(self):
        # A failed legacy BEGIN was never permission to roll back an outer
        # transaction. Verify normal paper-mode behavior remains unchanged.
        self.assertIsNone(self.store._desktop_outbox)
        with self.store.transaction():
            self.change(self.cards[0])
            with self.assertRaises(sqlite3.OperationalError):
                with self.store.transaction():
                    self.fail("nested SQLite BEGIN must not succeed")
            self.assertTrue(self.store.db.in_transaction)
        self.assertEqual(self.store.require("cards",self.cards[0])["last_completed"],
                         date.today().isoformat())

    def test_r2_direct_rollback_then_begin_cannot_reuse_retain_ticket(self):
        self.fixture(self.cards)
        loan = self.store.active_loan(self.cards[0])["id"]
        before = self.transaction_snapshot()
        with self.assertRaises(OutboxQuarantined):
            with self.store.transaction():
                self.store._mutate("loan.finish", {"id":loan, "date":date.today().isoformat(),
                                                    "complete":True, "retain":True})
                ticket = self.store._desktop_outbox.active
                self.assertIn(loan, ticket.retained)
                self.assertTrue(ticket.changes)
                with self.assertRaises(sqlite3.DatabaseError):
                    self.store.db.execute("ROLLBACK")
                self.assertTrue(self.store.db.in_transaction)
                with self.assertRaises(sqlite3.DatabaseError):
                    self.store.db.execute("BEGIN IMMEDIATE")
                self.assertTrue(ticket.denied)
        self.assertEqual(self.transaction_snapshot(), before)
        self.assertFalse(self.store.all("completions"))
        self.store.close()
        self.store = open_fixture(self.root)
        self.assertEqual(self.transaction_snapshot(), before)
        # A new Store-owned ticket may still commit a valid retain exactly once.
        self.store.mutate("loan.finish", {"id":loan, "date":date.today().isoformat(),
                                           "complete":True, "retain":True})
        row = self.store.db.execute("SELECT revision,cycle_revision FROM main.d20_objects "
                                    "WHERE module='loans' AND local_id=?", (loan,)).fetchone()
        self.assertEqual(tuple(row), (2,2))
        self.assertEqual(len(self.events()), 1)
        self.assertEqual(self.store._desktop_outbox.verify()["commit_watermark"], 1)

    def test_r2_caught_sql_and_connection_transaction_commands_poison_ticket(self):
        self.fixture(self.cards)
        before = self.transaction_snapshot()
        commands = (
            ("begin", lambda: self.store.db.execute("BEGIN")),
            ("rollback", self.store.db.rollback),
            ("commit", self.store.db.commit),
            ("end", lambda: self.store.db.execute("END")),
            ("script", lambda: self.store.db.executescript("ROLLBACK; BEGIN IMMEDIATE;")),
        )
        for name, command in commands:
            with self.subTest(command=name):
                with self.assertRaises(OutboxQuarantined):
                    with self.store.transaction():
                        self.change(self.cards[0])
                        with self.assertRaises(sqlite3.DatabaseError):
                            command()
                        self.assertTrue(self.store._desktop_outbox.active.denied)
                self.assertEqual(self.transaction_snapshot(), before)
        # Ordinary exception rollback and subsequent commit still work.
        with self.assertRaisesRegex(RuntimeError, "fictional"):
            with self.store.transaction():
                self.change(self.cards[0])
                raise RuntimeError("fictional")
        self.assertEqual(self.transaction_snapshot(), before)
        with self.store.transaction():
            self.change(self.cards[0])
        self.assertEqual(len(self.events()), 1)
        self.assertEqual(self.store._desktop_outbox.verify()["commit_watermark"], 1)

    def test_r2_implicit_sqlite_rollback_cannot_restart_or_write(self):
        self.fixture(self.cards)
        before = self.transaction_snapshot()
        for retry in (False, True):
            with self.subTest(retry=retry):
                with self.assertRaises(OutboxQuarantined):
                    with self.store.transaction():
                        self.change(self.cards[0])
                        self.assertTrue(self.store._desktop_outbox.active.changes)
                        # A real SQLite conflict with ROLLBACK resolution ends
                        # the transaction without an explicit SQL ROLLBACK.
                        with self.assertRaises(sqlite3.IntegrityError):
                            self.store.db.execute("INSERT OR ROLLBACK INTO cards.records(id,payload) "
                                "SELECT id,payload FROM cards.records WHERE id=?", (self.cards[1],))
                        self.assertFalse(self.store.db.in_transaction)
                        if retry:
                            with self.assertRaises(sqlite3.DatabaseError):
                                self.store.db.execute("BEGIN IMMEDIATE")
                            with self.assertRaises(sqlite3.DatabaseError):
                                self.store.db.execute("UPDATE cards.records SET payload=payload")
                            self.assertFalse(self.store.db.in_transaction)
                self.assertEqual(self.transaction_snapshot(), before)
        self.store.close()
        self.store = open_fixture(self.root)
        self.assertEqual(self.transaction_snapshot(), before)

    def test_r2_savepoints_denied_even_if_caught(self):
        self.fixture(self.cards)
        before = self.transaction_snapshot()
        for command in ("SAVEPOINT forbidden", "ROLLBACK TO forbidden", "RELEASE forbidden"):
            with self.subTest(command=command), self.assertRaises(OutboxQuarantined):
                with self.store.transaction():
                    self.change(self.cards[0])
                    with self.assertRaises(sqlite3.DatabaseError):
                        self.store.db.execute(command)
                    self.assertTrue(self.store._desktop_outbox.active.denied)
            self.assertEqual(self.transaction_snapshot(), before)

    def test_r2_statement_abort_stale_trigger_delta_cannot_commit(self):
        self.fixture(self.cards)
        before = self.transaction_snapshot()
        seen = []
        def fail_second_row(raw):
            record = json.loads(raw)
            seen.append(record["id"])
            if len(seen) == 2:
                # A scalar SQL evaluation failure before the second row's
                # update, not a denial by the D20 record trigger.
                raise ValueError("fictional statement failure")
            record["last_completed"] = "2000-01-01"
            return json.dumps(record, ensure_ascii=False)

        self.store.db.create_function("r2_fail_second_row", 1, fail_second_row)
        try:
            with self.assertRaises(OutboxQuarantined):
                with self.store.transaction():
                    # SQLite rolls back this statement, but not earlier Python
                    # AFTER-trigger callbacks. The transaction stays open.
                    with self.assertRaises(sqlite3.OperationalError):
                        self.store.db.execute("UPDATE cards.records SET payload=r2_fail_second_row(payload)")
                    self.assertEqual(len(seen), 2)
                    self.assertTrue(self.store.db.in_transaction)
                    ticket = self.store._desktop_outbox.active
                    self.assertIn(("cards",seen[0]), ticket.changes)
                    self.assertFalse(ticket.denied)
                    self.assertEqual(self.store.require("cards",seen[0]).get("last_completed"),
                                     json.loads(ticket.changes[("cards",seen[0])][0][1]).get("last_completed"))
            self.assertEqual(self.transaction_snapshot(), before)
        finally:
            self.store.db.create_function("r2_fail_second_row", 1, None)

    def test_r2_untracked_actual_delta_rejected_before_outbox_persistence(self):
        self.fixture(self.cards)
        before = self.transaction_snapshot()
        with self.assertRaises(OutboxQuarantined):
            with self.store.transaction():
                self.change(self.cards[0])
                # Simulate lost callback evidence, without bypassing the actual
                # SQLite write or changing production authorizer configuration.
                self.store._desktop_outbox.active.changes.clear()
        self.assertEqual(self.transaction_snapshot(), before)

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
                with closing(sqlite3.connect(root / "indstillinger.sqlite3")) as db:
                    events = db.execute("SELECT event_id,body FROM d20_events").fetchall()
                with closing(sqlite3.connect(root / "kort.sqlite3")) as db:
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
