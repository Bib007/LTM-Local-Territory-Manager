"""C16 synthetic authority only. No listener, real Desktop data or claim engine."""
import copy
import hashlib
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from portal.access_policy import (
    AccessDenied, AccessPolicy, DIGITAL, PHYSICAL, DigitalLoanStatus, Freshness, Session,
)
from portal.account_administration import AccountAdministration, AccountCommand
from portal.card_assignments import CardAssignments, DesktopEvidence, _pack, _load
from portal.fixtures import fixture_id, generate
from portal.contract_version import fixture_contract
from portal.storage import initialize_fresh, _migrate, _validate, _scripts
from test_portal_content_encryption import Fixture, Client

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = json.loads((ROOT / "shared/contracts/v1/examples.json").read_text())
PAYLOADS = {v["event_type"]: v["payload"] for v in EXAMPLES["positive_event_payloads"]}


class SyntheticAuthority:
    """Explicit test substitute for authenticated sync and the future P ledger.

    Exact pre-authorized bytes and independent P states live in separate test
    tables, never assignments. Registration is only a fixture operation.
    This does NOT establish real schema validation, mTLS, freeze or restoreguard.
    """
    def __init__(self, f, db):
        self.f, self.db = f, db
        self.after_projection = None

    def verify_desktop(self, raw):
        assert self.db.in_transaction
        event = _load(raw)
        if (event["installation_id"],event["peer_id"],event["security_epoch_id"],event["stream_id"]) != (
                self.f.peer,self.f.i,self.f.e,self.f.stream):
            return None
        row = self.db.execute("SELECT handover FROM test_c16_events WHERE digest=?",
                              (hashlib.sha256(raw).hexdigest(),)).fetchone()
        return None if row is None else DesktopEvidence(self.f.fresh(), bool(row[0]))

    def projection_freshness(self, raw):
        assert self.db.in_transaction
        row = self.db.execute("SELECT 1 FROM test_c16_proofs WHERE payload=?", (raw,)).fetchone()
        if self.after_projection:
            self.after_projection()
        return self.f.fresh() if row else None

    def digital_loan_status(self, loan):
        assert self.db.in_transaction
        row = self.db.execute("SELECT payload FROM test_c16_loans WHERE loan_id=?", (loan,)).fetchone()
        return None if row is None else DigitalLoanStatus(**_load(row[0]), freshness=self.f.fresh())


class Setup:
    def __init__(self, db, clock=None):
        self.db = db
        self.now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
        self.clock = clock or (lambda: self.now)
        self.issued = self.clock()
        self.until = self.issued + timedelta(hours=8)
        self.valid_freshness = True
        self.i, self.e, _ = db.execute("SELECT * FROM instance").fetchone()
        self.peer, self.stream = str(uuid4()), str(uuid4())
        self.a, self.pub, self.g = (fixture_id(k, 1) for k in ("account", "publisher", "group"))
        self.a2, self.pub2 = (fixture_id(k, 2) for k in ("account", "publisher"))
        self.seq = 0
        for ddl in ("CREATE TABLE test_c16_events(digest TEXT PRIMARY KEY, handover INTEGER)",
                    "CREATE TABLE test_c16_proofs(payload BLOB PRIMARY KEY)",
                    "CREATE TABLE test_c16_loans(loan_id TEXT PRIMARY KEY,payload BLOB)"):
            db.execute(ddl)
        self.source = SyntheticAuthority(self, db)
        self.api = self.service(db, self.source)
        for account, pub in ((self.a, self.pub), (self.a2, self.pub2)):
            if db.execute("SELECT 1 FROM accounts WHERE account_id=?", (account,)).fetchone():
                continue
            with self.tx():
                self.api._accounts.apply(AccountCommand("create", account, pub, 0, 1))
                group = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?", (pub,)).fetchone()[0]
                self.api._accounts.apply(AccountCommand("snapshot", account, pub, 1, 1,
                                                        role="publisher", group_id=group, enabled=True))

    def fresh(self):
        return Freshness(self.i, self.e, self.issued, self.until,
                         self.valid_freshness, clock_skew_seconds=0)

    def accounts(self, db):
        return AccountAdministration(db, verify_desktop=lambda c,i,e: True,
                                     freshness_for=lambda state,i,e: self.fresh())

    def service(self, db, source):
        return CardAssignments(db, self.accounts(db), authority=source, clock=self.clock)

    @contextmanager
    def tx(self, db=None):
        db = db or self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            yield
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise

    def session(self, other=False, **kw):
        return replace(Session(self.a2 if other else self.a, self.pub2 if other else self.pub,
                               self.i, self.e, 1, "authenticated"), **kw)

    def read(self, session=None, loan_id=None, api=None, db=None):
        api, db = api or self.api, db or self.db
        with self.tx(db):
            return api.mine(AccessPolicy(db, api, clock=self.clock), session or self.session(),
                            loan_id=loan_id)

    def projection(self, physical=False, index=1):
        kind = "physical.loan.project" if physical else "card.projection.upsert"
        data = copy.deepcopy(PAYLOADS[kind])
        data.update(card_id=fixture_id("card", index), projection_revision=1, card_revision=1)
        existing = self.db.execute("SELECT number FROM cards WHERE card_id=?",
                                   (data["card_id"],)).fetchone()
        data["card"]["base"]["number"] = existing[0] if existing else "TEST-C16-" + str(index)
        data["card"]["addresses"] = [{"address_id": str(uuid4()), "address_revision": 1,
                                      "label": "TEST-PRIVATE-ADDRESS-CANARY"}]
        if physical:
            data.update(loan_id=str(uuid4()), account_id=self.a, publisher_id=self.pub,
                        auth_revision=1, loan_revision=1, cycle_revision=1,
                        issued_date="2026-12-01", cycle_start="2026-12-01",
                        expires_at=(self.clock()+timedelta(hours=1)).isoformat().replace("+00:00", "Z"))
        else:
            data.update(generation=1, handover_id=str(uuid4()))
        return data

    def event(self, kind, payload, *, register=True, handover=True, **kw):
        self.seq += 1
        e = dict(contract_version=fixture_contract(self.db), installation_id=self.peer, peer_id=self.i,
                 security_epoch_id=self.e, event_id=str(uuid4()), operation_id=str(uuid4()),
                 request_id=str(uuid4()), occurred_at=self.clock().isoformat().replace("+00:00", "Z"),
                 stream_id=self.stream, stream_sequence=self.seq, event_type=kind,
                 payload=payload, payload_sha256=hashlib.sha256(_pack(payload)).hexdigest())
        e.update(kw)
        raw = _pack(e)
        if register:
            self.db.execute("INSERT OR REPLACE INTO test_c16_events VALUES (?,?)",
                            (hashlib.sha256(raw).hexdigest(), int(handover)))
            if "card" in payload:
                minimal = {k:v for k,v in payload.items() if k != "card"}
                minimal["card"] = {"base": payload["card"]["base"]}
                self.db.execute("INSERT OR IGNORE INTO test_c16_proofs VALUES (?)", (_pack(minimal),))
        return raw

    def ingest(self, kind, payload, **kw):
        raw = self.event(kind, payload, **kw)
        with self.tx():
            self.api.ingest_desktop(raw)
        return raw

    def digital(self, *, index=1, claimed=True):
        data = self.projection(index=index)
        self.ingest("card.projection.upsert", data)
        self.ingest("reservation.grant", {k:data[k] for k in (
            "card_id", "generation", "handover_id", "card_revision", "projection_revision")})
        loan = str(uuid4())
        status = DigitalLoanStatus(loan, data["card_id"], self.pub, self.a, 1, 1, 1, 1,
            "2026-12-01", "2026-12-01", 1, 1, data["handover_id"], True, False, self.fresh())
        if claimed:
            self.status(status)
            with self.tx():
                self.api.index_digital_loan(loan)
        return data, loan, status

    def status(self, status):
        data = asdict(status)
        del data["freshness"]
        self.db.execute("INSERT OR REPLACE INTO test_c16_loans VALUES (?,?)", (status.loan_id, _pack(data)))

    def invalidate(self, data, reason=None):
        physical = data["scope"] == PHYSICAL
        payload = {k:data[k] for k in ("projection_version", "card_id", "scope")}
        payload.update(previous_projection_revision=data["projection_revision"],
                       projection_revision=data["projection_revision"]+1,
                       reason=reason or ("physical_return" if physical else "returned"))
        for k in (("loan_id", "account_id") if physical else ("generation", "handover_id")):
            payload[k] = data[k]
        self.ingest("projection.invalidate", payload)


class AssignmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "portal.sqlite3"
        self.db = self.connect()
        initialize_fresh(self.db, generate("small"))
        self.f = Setup(self.db)

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False, timeout=3)
        db.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(db.close)
        return db

    def denied(self, fn, *args, **kw):
        with self.assertRaisesRegex(AccessDenied, "^Access denied$"):
            fn(*args, **kw)

    def test_owner_digital_and_physical_minimal_summary(self):
        _, loan, _ = self.f.digital()
        physical = self.f.projection(physical=True, index=2)
        self.f.ingest("physical.loan.project", physical)
        rows = self.f.read()["assignments"]
        self.assertEqual({r["loan_type"] for r in rows}, {"physical", "digital"})
        self.assertEqual({r["loan_id"] for r in rows}, {loan, physical["loan_id"]})
        for row in rows:
            self.assertEqual(set(row), set("""card_id number name area visit_count last_completed_date
                loan_id card_revision loan_revision cycle_revision issued_date cycle_start
                projection_revision status loan_type""".split()))
        persisted = str(self.db.execute("SELECT payload FROM c16_projections").fetchall())
        self.assertNotIn("TEST-PRIVATE-ADDRESS-CANARY", persisted)
        self.assertNotIn("s12", persisted)

    def test_other_account_list_and_lookup(self):
        _, loan, _ = self.f.digital()
        self.assertEqual(self.f.read(self.f.session(other=True)), {"assignments": []})
        self.denied(self.f.read, self.f.session(other=True), loan)

    def test_physical_intake_rejects_mismatched_account_publisher_and_revision(self):
        data=self.f.projection(physical=True)
        for change in ({"account_id":self.f.a2},{"publisher_id":self.f.pub2},
                       {"auth_revision":2},{"loan_revision":0},{"cycle_revision":0},
                       {"card_revision":0},{"scope":DIGITAL},{"generation":1},
                       {"ib_count":1}):
            raw=self.f.event("physical.loan.project",dict(data,**change))
            with self.f.tx():self.denied(self.f.api.ingest_desktop,raw)
        self.assertEqual(self.db.execute("SELECT count(*) FROM assignments").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM c16_receipts").fetchone()[0],0)

    def test_invalid_invalidation_cannot_hide_or_close_different_loan(self):
        data=self.f.projection(physical=True)
        self.f.ingest("physical.loan.project",data)
        payload={k:data[k] for k in ("projection_version","card_id","scope","loan_id","account_id")}
        payload.update(previous_projection_revision=1,projection_revision=2,reason="physical_return")
        for change in ({"loan_id":str(uuid4())},{"account_id":self.f.a2},
                       {"card_id":fixture_id("card",2)},{"previous_projection_revision":2},
                       {"projection_revision":1}):
            raw=self.f.event("projection.invalidate",dict(payload,**change))
            with self.f.tx():self.denied(self.f.api.ingest_desktop,raw)
        self.assertEqual(self.f.read()["assignments"][0]["loan_id"],data["loan_id"])

    def test_new_card_is_received_without_preseeded_identity(self):
        data=self.f.projection(physical=True,index=55)
        data["card_id"]=str(uuid4())
        self.f.ingest("physical.loan.project",data)
        self.assertEqual(self.f.read()["assignments"][0]["card_id"],data["card_id"])

    def test_manipulated_session_account_publisher_revision_and_installation(self):
        self.f.digital()
        for fields in ({"account_id": self.f.a2}, {"publisher_id": self.f.pub2},
                       {"auth_revision": 2}, {"installation_id": str(uuid4())},
                       {"epoch_id": str(uuid4())}, {"kind": "pre_auth"},
                       {"kind": "recovery_only"}):
            with self.subTest(fields=fields):
                self.denied(self.f.read, self.f.session(**fields))

    def test_manipulated_index_card_loan_and_publisher_cannot_authorize(self):
        _, loan, _ = self.f.digital()
        for field,value in (("card_id",fixture_id("card", 2)), ("publisher_id",self.f.pub2),
                            ("loan_revision",2), ("cycle_revision",2), ("card_revision",2),
                            ("generation",2), ("auth_revision",2)):
            with self.subTest(field=field), self.f.tx():
                self.db.execute("SAVEPOINT tamper")
                # Disable FK only is forbidden; publisher tampering instead uses
                # a coherent foreign binding to account 2 to exercise ownership.
                if field == "publisher_id":
                    self.db.execute("UPDATE assignments SET account_id=?,publisher_id=? WHERE loan_id=?",
                                    (self.f.a2,value,loan))
                else:
                    self.db.execute("UPDATE assignments SET " + field + "=? WHERE loan_id=?", (value,loan))
                self.denied(self.f.api.mine, self.f.api._policy(), self.f.session(), loan_id=loan)
                self.db.execute("ROLLBACK TO tamper")
                self.db.execute("RELEASE tamper")
        self.denied(self.f.read, loan_id=str(uuid4()))

    def test_deactivated_account_and_auth_revision(self):
        self.f.digital()
        with self.f.tx():
            self.f.api._accounts.apply(AccountCommand("disable",self.f.a,self.f.pub,1,2))
        self.denied(self.f.read)
        self.denied(self.f.read, self.f.session(auth_revision=2))

    def test_closed_revoked_fenced_or_missing_independent_digital_proof(self):
        _, loan, status = self.f.digital()
        for changed in (replace(status,active=False), replace(status,fenced=True),
                        replace(status,handover_id=str(uuid4())), replace(status,generation=2),
                        replace(status,card_revision=2), replace(status,loan_revision=2),
                        replace(status,cycle_revision=2), replace(status,account_id=self.f.a2),
                        replace(status,publisher_id=self.f.pub2)):
            self.f.status(changed)
            self.denied(self.f.read)
        self.db.execute("DELETE FROM test_c16_loans")
        self.denied(self.f.read)
        self.f.status(status)
        self.db.execute("UPDATE assignments SET closed_at='2026-12-13' WHERE loan_id=?",(loan,))
        self.assertEqual(self.f.read(), {"assignments": []})
        self.denied(self.f.read, loan_id=loan)

    def test_freshness_missing_expired_and_physical_expiry(self):
        data = self.f.projection(physical=True)
        self.f.ingest("physical.loan.project", data)
        self.f.valid_freshness = False
        self.denied(self.f.read)
        self.f.valid_freshness = True
        self.db.execute("DELETE FROM test_c16_proofs")
        self.denied(self.f.read)
        minimal = {k:v for k,v in data.items() if k != "card"}
        minimal["card"] = {"base":data["card"]["base"]}
        self.db.execute("INSERT INTO test_c16_proofs VALUES(?)", (_pack(minimal),))
        self.f.now += timedelta(hours=1)
        self.denied(self.f.read)
        self.f.now += timedelta(hours=8)
        self.denied(self.f.read)

    def test_projection_and_grant_without_personal_assignment(self):
        _, loan, _ = self.f.digital(claimed=False)
        self.assertEqual(self.f.read(), {"assignments": []})
        with self.f.tx():
            self.denied(self.f.api.index_digital_loan, loan)
        self.assertEqual(self.db.execute("SELECT count(*) FROM assignments").fetchone()[0],0)

    def test_physical_is_not_digital_claim_and_no_physical_return(self):
        data = self.f.projection(physical=True)
        self.f.ingest("physical.loan.project", data)
        with self.f.tx():
            policy = self.f.api._policy()
            self.denied(policy.claim,self.f.session(),data["card_id"],card_revision=1,
                        projection_revision=1,generation=1)
            self.denied(policy.loan_action,self.f.session(),data["loan_id"],"digital_return",
                        card_revision=1,projection_revision=1,loan_revision=1,cycle_revision=1,auth_revision=1)
        self.assertEqual(len(self.f.read()["assignments"]),1)
        self.assertEqual(set(self.f.api.routes()), {"cards.mine"})

    def test_duplicate_envelope_old_event_and_conflict(self):
        data = self.f.projection(physical=True)
        raw = self.f.ingest("physical.loan.project", data)
        with self.f.tx():
            self.assertFalse(self.f.api.ingest_desktop(raw))
        event = _load(raw)
        event["operation_id"] = str(uuid4())
        changed = _pack(event)
        self.db.execute("INSERT INTO test_c16_events VALUES (?,1)", (hashlib.sha256(changed).hexdigest(),))
        with self.f.tx():
            self.denied(self.f.api.ingest_desktop, changed)
        # New identity at the same or older object revision must not overwrite.
        raw2 = self.f.event("physical.loan.project",data)
        with self.f.tx():
            self.denied(self.f.api.ingest_desktop,raw2)
        self.f.invalidate(data)
        with self.f.tx():
            self.assertFalse(self.f.api.ingest_desktop(raw))
        self.assertEqual(self.f.read(), {"assignments": []})

    def test_wrong_source_direction_hash_stream_and_unknown_fields(self):
        data = self.f.projection()
        for kw in ({"register":False}, {"installation_id":str(uuid4())},
                   {"security_epoch_id":str(uuid4())}, {"payload_sha256":"0"*64},
                   {"event_type":"digital.claim"}, {"auth_revision":9}, {"client_role":"administrator"}):
            event = self.f.event("card.projection.upsert", data, **kw)
            with self.f.tx():
                self.denied(self.f.api.ingest_desktop,event)
        self.f.ingest("card.projection.upsert",data)
        for kw in ({"peer_id":str(uuid4())}, {"stream_id":str(uuid4())}, {"stream_sequence":1}):
            grant = {k:data[k] for k in ("card_id","generation","handover_id","card_revision","projection_revision")}
            raw = self.f.event("reservation.grant",grant,**kw)
            with self.f.tx():
                self.denied(self.f.api.ingest_desktop,raw)

    def test_grant_must_match_projection_and_exclusive_handover(self):
        data = self.f.projection()
        self.f.ingest("card.projection.upsert",data)
        grant = {k:data[k] for k in ("card_id","generation","handover_id","card_revision","projection_revision")}
        for key in ("generation","handover_id","card_revision","projection_revision"):
            changed = dict(grant, **{key:str(uuid4()) if key=="handover_id" else 2})
            raw = self.f.event("reservation.grant",changed)
            with self.f.tx():
                self.denied(self.f.api.ingest_desktop,raw)
        raw = self.f.event("reservation.grant",grant,handover=False)
        with self.f.tx():
            self.denied(self.f.api.ingest_desktop,raw)

    def test_invalidation_exact_binding_and_no_digital_release(self):
        data, loan, _ = self.f.digital()
        self.f.invalidate(data)
        self.denied(self.f.read)
        self.assertIsNone(self.db.execute("SELECT closed_at FROM assignments WHERE loan_id=?",(loan,)).fetchone()[0])
        data.update(projection_revision=3,generation=2,handover_id=str(uuid4()))
        raw = self.f.event("card.projection.upsert",data)
        with self.f.tx():
            self.denied(self.f.api.ingest_desktop,raw)
        self.assertEqual(self.db.execute("SELECT generation_high_water FROM c16_projections").fetchone()[0],1)

    def test_physical_retain_requires_authoritative_desktop_projection(self):
        data = self.f.projection(physical=True)
        self.f.ingest("physical.loan.project",data)
        self.assertEqual(self.f.read()["assignments"][0]["cycle_revision"],1)
        updated = copy.deepcopy(data)
        updated.update(projection_revision=2,loan_revision=2,cycle_revision=2,cycle_start="2026-12-12")
        raw = self.f.event("physical.loan.project",updated,register=False)
        with self.f.tx():
            self.denied(self.f.api.ingest_desktop,raw)
        self.f.ingest("physical.loan.project",updated)
        self.assertEqual(self.f.read()["assignments"][0]["cycle_revision"],2)
        self.f.invalidate(updated)
        self.assertEqual(self.f.read(),{"assignments":[]})
        updated.update(projection_revision=4)
        raw = self.f.event("physical.loan.project",updated)
        with self.f.tx():
            self.denied(self.f.api.ingest_desktop,raw)

    def test_conflicting_card_and_cycle_revisions_cannot_overwrite(self):
        data=self.f.projection(physical=True)
        self.f.ingest("physical.loan.project",data)
        changed=copy.deepcopy(data)
        changed["projection_revision"]=2
        changed["card"]["base"]["name"]="TEST-CONFLICT"
        raw=self.f.event("physical.loan.project",changed)
        with self.f.tx():self.denied(self.f.api.ingest_desktop,raw)
        changed=copy.deepcopy(data)
        changed.update(projection_revision=2,cycle_revision=2)
        raw=self.f.event("physical.loan.project",changed)
        with self.f.tx():self.denied(self.f.api.ingest_desktop,raw)
        self.assertEqual(self.f.read()["assignments"][0]["cycle_revision"],1)

    def domain_snapshot(self):
        return {table: self.db.execute("SELECT * FROM " + table + " ORDER BY 1").fetchall()
                for table in ("cards", "assignments", "c16_projections", "c16_source",
                              "events", "c16_receipts")}

    def test_new_card_revision_updates_number_and_preserves_identity(self):
        data = self.f.projection(physical=True)
        self.f.ingest("physical.loan.project", data)
        identity = self.db.execute("SELECT card_id,label FROM cards WHERE card_id=?",
                                   (data["card_id"],)).fetchone()
        updated = copy.deepcopy(data)
        updated.update(card_revision=2, projection_revision=2)
        updated["card"]["base"]["number"] = "TEST-RENUMBERED"
        self.f.ingest("physical.loan.project", updated)
        self.assertEqual(self.db.execute("SELECT card_revision,number FROM cards WHERE card_id=?",
            (data["card_id"],)).fetchone(), (2, "TEST-RENUMBERED"))
        self.assertEqual(self.db.execute("SELECT card_id,label FROM cards WHERE card_id=?",
                                         (data["card_id"],)).fetchone(), identity)
        row = self.f.read()["assignments"][0]
        self.assertEqual((row["card_id"], row["loan_id"], row["card_revision"], row["number"]),
                         (data["card_id"], data["loan_id"], 2, "TEST-RENUMBERED"))

    def test_same_revision_rejects_number_conflict_with_and_without_projection(self):
        data = self.f.projection(physical=True)
        for projected in (False, True):
            with self.subTest(projected=projected):
                if projected:
                    self.f.ingest("physical.loan.project", data)
                changed = copy.deepcopy(data)
                changed["projection_revision"] = 2 if projected else 1
                changed["card"]["base"]["number"] = "TEST-CONFLICTING-NUMBER"
                raw = self.f.event("physical.loan.project", changed)
                before = self.domain_snapshot()
                with self.f.tx():
                    self.denied(self.f.api.ingest_desktop, raw)
                    self.assertEqual(self.domain_snapshot(), before)
                self.assertEqual(self.domain_snapshot(), before)

    def test_number_uniqueness_conflict_rolls_back_revision_index_and_receipt(self):
        data = self.f.projection(physical=True)
        self.f.ingest("physical.loan.project", data)
        updated = copy.deepcopy(data)
        updated.update(card_revision=2, projection_revision=2, loan_revision=2,
                       cycle_revision=2, cycle_start="2026-12-12")
        updated["card"]["base"]["number"] = self.db.execute(
            "SELECT number FROM cards WHERE card_id=?", (fixture_id("card", 2),)).fetchone()[0]
        raw = self.f.event("physical.loan.project", updated)
        before = self.domain_snapshot()
        with self.f.tx():
            self.denied(self.f.api.ingest_desktop, raw)
            self.assertEqual(self.domain_snapshot(), before)
        self.assertEqual(self.domain_snapshot(), before)

    def test_number_update_rolls_back_with_outer_transaction(self):
        data = self.f.projection(physical=True)
        self.f.ingest("physical.loan.project", data)
        updated = copy.deepcopy(data)
        updated.update(card_revision=2, projection_revision=2)
        updated["card"]["base"]["number"] = "TEST-ROLLED-BACK-NUMBER"
        raw = self.f.event("physical.loan.project", updated)
        before = self.domain_snapshot()
        with self.assertRaisesRegex(RuntimeError, "outer rollback"):
            with self.f.tx():
                self.f.api.ingest_desktop(raw)
                self.assertEqual(self.db.execute("SELECT card_revision,number FROM cards WHERE card_id=?",
                    (data["card_id"],)).fetchone(), (2, "TEST-ROLLED-BACK-NUMBER"))
                raise RuntimeError("outer rollback")
        self.assertEqual(self.domain_snapshot(), before)

    def index_expiry_rollback(self, expiring):
        start = self.f.now
        for indexed in (False, True):
            with self.subTest(indexed=indexed):
                self.f.now = start
                _, loan, status = self.f.digital(index=2 if indexed else 1, claimed=indexed)
                # Exercise both a tentative INSERT and a tentative UPDATE.
                self.f.status(replace(status, loan_revision=2))
                short = replace(self.f.fresh(), expires_at=start + timedelta(seconds=5))
                projection = short if expiring == "projection" else self.f.fresh()
                get_status = self.f.source.digital_loan_status
                authorize = self.f.api._accounts.authorization
                callbacks = []

                def loan_status(lid):
                    current = get_status(lid)
                    return replace(current, freshness=short) if expiring == "status" else current

                def delayed_account(account_id):
                    auth = authorize(account_id)
                    callbacks.append(account_id)
                    if len(callbacks) == 1 and expiring == "account":
                        return replace(auth, freshness=short)
                    if len(callbacks) == 2:
                        # The final account proof remains valid, including when
                        # it replaces a shorter original account proof.
                        self.f.now += timedelta(seconds=5)
                    return auth

                before = self.domain_snapshot()
                with patch.object(self.f.source, "projection_freshness", return_value=projection), \
                        patch.object(self.f.source, "digital_loan_status", side_effect=loan_status), \
                        patch.object(self.f.api._accounts, "authorization", side_effect=delayed_account):
                    with self.f.tx():
                        self.denied(self.f.api.index_digital_loan, loan)
                        self.assertEqual(self.domain_snapshot(), before)
                self.assertEqual(callbacks, [self.f.a, self.f.a])
                self.assertEqual(self.domain_snapshot(), before)
                self.assertLess(self.f.now, self.f.until)

    def test_index_rechecks_original_projection_expiry_after_last_account_callback(self):
        self.index_expiry_rollback("projection")

    def test_index_rechecks_original_status_expiry_after_last_account_callback(self):
        self.index_expiry_rollback("status")

    def test_index_preserves_original_account_deadline_despite_refreshed_proof(self):
        self.index_expiry_rollback("account")

    def test_rollback_of_intake_and_outer_transaction(self):
        data = self.f.projection(physical=True)
        raw = self.f.event("physical.loan.project",data)
        with self.assertRaisesRegex(RuntimeError,"test failure"):
            with self.f.tx():
                self.f.api.ingest_desktop(raw)
                raise RuntimeError("test failure")
        self.assertEqual(self.db.execute("SELECT count(*) FROM c16_receipts").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM assignments").fetchone()[0],0)
        with self.f.tx():
            self.assertTrue(self.f.api.ingest_desktop(raw))

    def test_expiry_during_ingest_rolls_back_domain_and_receipt(self):
        data = self.f.projection(physical=True)
        raw = self.f.event("physical.loan.project",data)
        original = self.f.api._project
        def delayed(*args,**kw):
            proofs = original(*args,**kw)
            self.f.now = self.f.until
            return proofs
        with patch.object(self.f.api,"_project",side_effect=delayed), self.f.tx():
            self.denied(self.f.api.ingest_desktop,raw)
        self.assertEqual(self.db.execute("SELECT count(*) FROM assignments").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0],0)

    def test_expiry_during_read_and_multi_card_final_deadline(self):
        self.f.digital()
        self.f.digital(index=2)
        calls = 0
        def delay():
            nonlocal calls
            calls += 1
            if calls == 2:
                self.f.now = self.f.until
        self.f.source.after_projection = delay
        self.denied(self.f.read)

    def test_restart_preserves_proofs_revisions_and_integrity(self):
        data, loan, _ = self.f.digital()
        db2 = self.connect()
        api2 = self.f.service(db2,SyntheticAuthority(self.f,db2))
        self.assertEqual(self.f.read(api=api2,db=db2)["assignments"][0]["loan_id"],loan)
        self.f.invalidate(data)
        self.denied(self.f.read,api=api2,db=db2)
        self.assertEqual(db2.execute("PRAGMA integrity_check").fetchall(),[("ok",)])
        self.assertEqual(db2.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_concurrent_reads_serialize_before_invalidation(self):
        data = self.f.projection(physical=True)
        self.f.ingest("physical.loan.project",data)
        p = {k:data[k] for k in ("projection_version","card_id","scope","loan_id","account_id")}
        p.update(previous_projection_revision=1,projection_revision=2,reason="physical_return")
        raw = self.f.event("projection.invalidate",p)
        entered, release, attempted, completed = [threading.Event() for _ in range(4)]
        original = self.f.source.projection_freshness
        def held(raw):
            entered.set()
            self.assertTrue(release.wait(2))
            return original(raw)
        self.f.source.projection_freshness = held
        results, errors = [], []
        def reader():
            try:results.append(self.f.read())
            except BaseException as e:errors.append(e)
        thread = threading.Thread(target=reader)
        thread.start()
        self.assertTrue(entered.wait(2))
        def writer():
            try:
                db = sqlite3.connect(self.path,isolation_level=None,timeout=3)
                db.execute("PRAGMA foreign_keys=ON")
                api = self.f.service(db,SyntheticAuthority(self.f,db))
                attempted.set()
                with self.f.tx(db):api.ingest_desktop(raw)
                db.close()
                completed.set()
            except BaseException as e:errors.append(e)
        writer_thread=threading.Thread(target=writer)
        writer_thread.start()
        self.assertTrue(attempted.wait(2))
        self.assertFalse(completed.is_set())
        release.set()
        thread.join(3)
        writer_thread.join(3)
        self.assertEqual(errors,[])
        self.assertTrue(completed.is_set())
        self.assertEqual(len(results[0]["assignments"]),1)
        self.assertEqual(self.f.read(),{"assignments":[]})

    def test_schema_012_upgrade_atomic_and_001_through_012_unchanged(self):
        db = sqlite3.connect(Path(self.temp.name)/"upgrade.sqlite3",isolation_level=None)
        self.addCleanup(db.close)
        initialize_fresh(db,generate("small"),target=12)
        before = db.execute("SELECT * FROM schema_migrations").fetchall()
        _migrate(db,fresh=False,target=13)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],13)
        self.assertEqual(db.execute("SELECT * FROM schema_migrations WHERE version<=12").fetchall(),before)
        _validate(db,_scripts(),13,full=True)

    def test_simultaneous_conflicting_projection_updates_have_one_winner(self):
        data=self.f.projection(physical=True)
        self.f.ingest("physical.loan.project",data)
        update=copy.deepcopy(data)
        update.update(projection_revision=2,loan_revision=2,cycle_revision=2,cycle_start="2026-12-12")
        raws=[self.f.event("physical.loan.project",update) for _ in range(2)]
        barrier=threading.Barrier(2)
        results=[]
        def worker(raw):
            db=sqlite3.connect(self.path,isolation_level=None,timeout=3)
            db.execute("PRAGMA foreign_keys=ON")
            api=self.f.service(db,SyntheticAuthority(self.f,db))
            barrier.wait(timeout=2)
            try:
                with self.f.tx(db):api.ingest_desktop(raw)
                results.append("committed")
            except AccessDenied:results.append("denied")
            finally:db.close()
        threads=[threading.Thread(target=worker,args=(raw,)) for raw in raws]
        for thread in threads:thread.start()
        for thread in threads:thread.join(4)
        self.assertCountEqual(results,["committed","denied"])
        self.assertEqual(self.f.read()["assignments"][0]["cycle_revision"],2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM c16_receipts").fetchone()[0],2)

    def test_schema_upgrade_failure_rolls_back_ddl_and_journal(self):
        db=sqlite3.connect(Path(self.temp.name)/"upgrade-failure.sqlite3",isolation_level=None)
        self.addCleanup(db.close)
        initialize_fresh(db,generate("small"),target=12)
        scripts=_scripts()
        with patch("portal.storage._scripts",return_value=scripts[:12]+(scripts[12]+b"CREATE TABLE broken(;\n",)+scripts[13:]):
            with self.assertRaises(sqlite3.OperationalError):_migrate(db,fresh=False,target=13)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],12)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_schema WHERE name='c16_source'").fetchone())
        _migrate(db,fresh=False,target=13)
        _validate(db,scripts,13,full=True)

    def test_fixture_projections_keep_a05_payload_schema(self):
        try:
            from jsonschema import Draft202012Validator, FormatChecker
        except ImportError:
            self.skipTest("jsonschema unavailable locally; mandatory in portal CI")
        schema=json.loads((ROOT/"shared/contracts/v1/events.schema.json").read_text())
        validator=Draft202012Validator(schema,format_checker=FormatChecker())
        for physical in (True,False):
            data=self.f.projection(physical=physical)
            kind="physical.loan.project" if physical else "card.projection.upsert"
            validator.validate({"event_type":kind,"payload":data})


class EncryptedAssignmentTests(unittest.TestCase):
    def setUp(self):
        self.transport_fixture=Fixture()
        self.addCleanup(self.transport_fixture.close)
        self.f=Setup(self.transport_fixture.db,clock=self.transport_fixture.clock)
        self.transport_fixture.transport._b11._authority=self.f.api
        self.transport_fixture.transport._routes=self.f.api.routes()

    def test_protected_b11_b62_own_read_replay_and_account_manipulation(self):
        _,loan,_=self.f.digital()
        c=Client(self.transport_fixture).login()
        self.assertEqual(c.send("cards.mine",{})["assignments"][0]["loan_id"],loan)
        message=c.prepare("cards.mine",{})
        first=c.wire(message)
        self.assertEqual(c.open(first,message)["assignments"][0]["loan_id"],loan)
        self.assertEqual(c.open(c.wire(message),message)["status"],"rejected")
        for payload in ({"account_id":self.f.a2},{"publisher_id":self.f.pub2},
                        {"loan_id":loan},{"card_id":fixture_id("card",1)}, {"role":"administrator"}):
            self.assertEqual(c.send("cards.mine",payload)["status"],"rejected")
        # A separately verified session for the other real synthetic account.
        self.transport_fixture.a,self.transport_fixture.pub=self.f.a2,self.f.pub2
        other=Client(self.transport_fixture).login()
        self.assertEqual(other.send("cards.mine",{}),{"assignments":[]})

    def test_logout_keeps_digital_ownership_and_generation(self):
        data,loan,_=self.f.digital()
        c=Client(self.transport_fixture).login()
        self.assertEqual(c.send("session.logout",{}),{"closed":True})
        self.assertIsNone(self.f.db.execute("SELECT closed_at FROM assignments WHERE loan_id=?",(loan,)).fetchone()[0])
        self.assertEqual(self.f.db.execute("SELECT generation_high_water,active FROM c16_projections WHERE card_id=?",
                                          (data["card_id"],)).fetchone(),(1,1))

    def test_preauth_recovery_and_revocation_fail_closed(self):
        self.f.digital()
        c=Client(self.transport_fixture)
        c.begin()
        self.assertEqual(c.send("cards.mine",{})["status"],"rejected")
        c.send("auth.recover",{"otp":"SYNTHETIC_OTP_CANARY"})
        self.assertEqual(c.send("cards.mine",{})["status"],"rejected")
        other=Client(self.transport_fixture).login()
        with self.f.tx():
            self.f.api._accounts.apply(AccountCommand("disable",self.f.a,self.f.pub,1,2))
        out=other.send("cards.mine",{})
        self.assertTrue(out is None or out.get("status")=="rejected")

    def test_b62_deadline_during_handler_rolls_back_replay(self):
        self.f.digital()
        c=Client(self.transport_fixture).login()
        before=self.f.db.execute("SELECT count(*) FROM b62_nonces").fetchone()[0]
        original=self.f.api.mine
        def slow(*args,**kw):
            result=original(*args,**kw)
            self.transport_fixture.advance(31)
            return result
        with patch.object(self.f.api,"mine",side_effect=slow):
            out=c.send("cards.mine",{})
        self.assertTrue(out is None or out.get("status")=="rejected")
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM b62_nonces").fetchone()[0],before)


if __name__ == "__main__":
    unittest.main()
