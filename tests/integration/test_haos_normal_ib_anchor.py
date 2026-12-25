"""Normal IB handoff must not acquire the Portal card slot recursively."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from portal.access_policy import AccessDenied
from portal.haos_ib_anchor import verify_active_portal_anchor
from portal.storage import _slot_lock
from scripts.ltm2_fictional_pair_marker import _pointer


class NormalIBAnchorTest(unittest.TestCase):
    def test_snapshot_releases_card_lock_before_final_live_pair_check(self):
        scope = SimpleNamespace(role="publisher", enabled=True, epoch_id="epoch",
                                account_id="account", publisher_id="publisher", group_id="group", revision=2)
        anchor = {
            "epoch_id": scope.epoch_id, "account_id": scope.account_id,
            "publisher_id": scope.publisher_id, "auth_revision": scope.revision,
            "handover_id": "handover", "card_revision": 9, "projection_revision": 10,
            "source_sha256": "fictional-checksum", "card_id": "card", "generation": 1, "loan_id": "loan",
        }
        mark = {"state": {"watermark": 4, "revision": 8}}
        marker = SimpleNamespace(_pair={"portal": _pointer("portal",mark)})
        registry, binding = object(), object()

        with TemporaryDirectory() as work:
            folder = Path(work)

            @contextmanager
            def snapshot(registry_arg, binding_arg):
                self.assertIs(registry_arg,registry)
                self.assertIs(binding_arg,binding)
                with _slot_lock(folder):
                    db = Mock()
                    db.execute.side_effect = [
                        Mock(fetchone=lambda: (
                            "handover",9,10,scope.account_id,scope.publisher_id,scope.group_id,2,
                        )),
                        Mock(fetchone=lambda: (1,)),
                        Mock(fetchone=lambda: ("fictional-checksum",)),
                    ]
                    yield db, lambda:mark

            def check_pair(second=binding):
                count = 0

                def authorize():
                    nonlocal count
                    with _slot_lock(folder):
                        count += 1
                        return binding if count == 1 else second
                return authorize

            args = dict(registry=registry,binding=binding,scope=scope,card_marker=marker)
            with patch("portal.haos_card_journal._open_portal_card_snapshot",snapshot):
                self.assertTrue(verify_active_portal_anchor(anchor,authorize=check_pair(),**args))
                with self.assertRaises(AccessDenied):
                    verify_active_portal_anchor(anchor,authorize=check_pair(second=object()),**args)


class FictionalIBDeletionTest(unittest.TestCase):
    def setUp(self):
        from uuid import uuid4

        self.anchor = {"card_number":"TEST-71"}
        self.case_id = str(uuid4())
        self.case = dict(anchor=self.anchor,case_id=self.case_id,request_id=self.case_id,
                         operation_id=str(uuid4()),payload_sha256="e"*64)

    def test_exact_fictional_case_and_unchanged_legacy_slot(self):
        from hashlib import sha256
        from portal import content_profile as p
        from portal.haos_ib_anchor import ib_case_slot,validate_ib_case

        deletion = dict(self.case,kind="delete")
        date = dict(self.case,new_date="2026-12-02")
        self.assertEqual(validate_ib_case(p.canonical(deletion),self.anchor),deletion)
        self.assertEqual(validate_ib_case(p.canonical(date),self.anchor),date)
        for malformed in (dict(deletion,new_date="2026-12-02"),dict(deletion,kind="note")):
            with self.assertRaises(AccessDenied):
                validate_ib_case(p.canonical(malformed),self.anchor)
        with self.assertRaises(AccessDenied):
            validate_ib_case(p.canonical(deletion),{"card_number":"TEST-OTHER"})
        self.assertEqual(ib_case_slot(self.anchor),sha256(p.canonical(self.anchor)).hexdigest())
        self.assertNotEqual(ib_case_slot(self.anchor),ib_case_slot(self.anchor,"delete"))

    def test_deletion_preserves_date_proof_and_rejects_pending_conflict(self):
        import sqlite3
        from portal import content_profile as p
        from portal.haos_directory_portal import PortalDirectoryProjectionJournal
        from portal.haos_ib_anchor import ib_case_slot

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE ib_cases(anchor TEXT PRIMARY KEY,envelope TEXT,status TEXT)")
        journal = object.__new__(PortalDirectoryProjectionJournal)
        journal._live = lambda: None

        @contextmanager
        def open_test_db():
            yield db,object()

        journal._open = open_test_db
        journal._write = lambda _db,_observed,apply: apply()
        guard = lambda: self.anchor
        date = p.canonical(dict(self.case,new_date="2026-12-02"))
        delete = p.canonical(dict(self.case,kind="delete"))
        self.assertEqual(journal.fictional_ib_case(self.anchor,guard=guard,submission=date,
                                                  prove_commit=lambda raw:raw==date)["status"],"pending_admin")
        with self.assertRaises(AccessDenied):
            journal.fictional_ib_case(self.anchor,guard=guard,submission=delete,prove_commit=lambda _: True)
        with self.assertRaises(AccessDenied):
            journal.fictional_ib_case(self.anchor,guard=lambda: {},submission=delete,prove_commit=lambda _: True)
        db.execute("UPDATE ib_cases SET status='approved' WHERE anchor=?",(ib_case_slot(self.anchor),))
        with self.assertRaises(AccessDenied):
            journal.fictional_ib_case(self.anchor,guard=guard,submission=delete,prove_commit=lambda _: False)
        result = journal.fictional_ib_case(self.anchor,guard=guard,submission=delete,prove_commit=lambda raw:raw==delete)
        self.assertEqual(result["status"],"pending_admin")
        self.assertEqual(journal.fictional_ib_case(self.anchor,guard=guard,kind="delete"),result)
        self.assertEqual(journal.fictional_ib_case(self.anchor,guard=guard)["new_date"],"2026-12-02")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM ib_cases").fetchone(),(2,))

    def test_only_exact_fictional_additions_and_no_projection_until_approved(self):
        from portal import content_profile as p
        from portal.haos_ib_anchor import REPORT_ADDRESS,REPORT_NOTE,confirmed_ib_projection,validate_ib_case
        site = {key:REPORT_ADDRESS[key] for key in ("address_id","address_revision")}
        address = dict(self.case,kind="address",ib_date="2026-12-02",**site)
        note = dict(self.case,kind="note",ib_date="2026-12-02",note=REPORT_NOTE)
        for item,expected in ((address,REPORT_ADDRESS["label"]),(note,REPORT_NOTE)):
            self.assertEqual(validate_ib_case(p.canonical(item),self.anchor),item)
            self.assertIsNone(confirmed_ib_projection(item,"pending_admin"))
            self.assertIsNone(confirmed_ib_projection(item,"rejected"))
            self.assertEqual(confirmed_ib_projection(item,"approved"),
                             {"address":expected,"date":"2026-12-02","editable":False})
        for item in (dict(address,address_revision=2),dict(address,address_revision=True),
                     dict(address,address_id="elsewhere"),dict(note,note="not a known sample")):
            with self.assertRaises(AccessDenied):
                validate_ib_case(p.canonical(item),self.anchor)

    def test_portal_refuses_approved_addition_without_exact_desktop_projection(self):
        import sqlite3
        from hashlib import sha256
        from portal import content_profile as p
        from portal.haos_directory_portal import PortalDirectoryProjectionJournal
        from portal.haos_ib_anchor import REPORT_NOTE,confirmed_ib_projection,ib_case_slot

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE ib_cases(anchor TEXT PRIMARY KEY,envelope TEXT,status TEXT)")
        db.execute("CREATE TABLE views(kind TEXT,scope TEXT,revision INT,envelope TEXT,desktop_commit TEXT,desktop_revision INT)")
        journal = object.__new__(PortalDirectoryProjectionJournal)
        pointer = SimpleNamespace(digest="d",revision=1)

        @contextmanager
        def open_test_db():
            yield db,(pointer,None)

        journal._open = open_test_db
        journal._write = lambda _db,_observed,apply: apply()
        journal._pair = lambda db:(pointer,None)
        note = dict(self.case,kind="note",ib_date="2026-12-02",note=REPORT_NOTE)
        raw = p.canonical(note)
        db.execute("INSERT INTO ib_cases VALUES (?,?,'pending_admin')",(ib_case_slot(self.anchor,"note"),raw.decode()))
        db.execute("INSERT INTO views VALUES ('group.status.project','g',1,'group','d',1)")
        scope = SimpleNamespace(role="publisher",group_id="g")
        args = {"reviewed_group_sha256":sha256(b"group").hexdigest(),"verify_active_anchor":lambda anchor:anchor==self.anchor}
        receipt = {"case_id":self.case_id,"digest":sha256(raw).hexdigest(),"status":"approved"}
        with self.assertRaises(AccessDenied):
            journal.adopt_fictional_ib_result(raw,receipt,scope,**args)
        projection = confirmed_ib_projection(note,"approved")
        with self.assertRaises(AccessDenied):
            journal.adopt_fictional_ib_result(raw,dict(receipt,projection=dict(projection,address="wrong")),scope,**args)
        self.assertEqual(db.execute("SELECT status FROM ib_cases").fetchone(),("pending_admin",))
        result = journal.adopt_fictional_ib_result(raw,dict(receipt,projection=projection),scope,**args)
        self.assertEqual(result,{"case_id":self.case_id,"status":"approved"})
        self.assertEqual(db.execute("SELECT status FROM ib_cases").fetchone(),("approved",))
        snapshot = journal.fictional_ib_snapshot(self.anchor,guard=lambda:self.anchor)
        self.assertEqual(snapshot["note"],{**note,"status":"approved"})
        self.assertIsNone(snapshot["address"])
        with self.assertRaises(AccessDenied):
            journal.fictional_ib_snapshot(self.anchor,guard=lambda:{"card_number":"TEST-OTHER"})

    def test_desktop_registers_the_exact_fixture_address_but_requires_note_approval(self):
        import sqlite3
        from hashlib import sha256
        from uuid import uuid4
        from portal import content_profile as p
        from portal.haos_directory_receipts import DesktopDirectoryReceipts
        from portal.haos_ib_anchor import REPORT_ADDRESS, REPORT_NOTE, ib_case_slot

        anchor={**self.anchor,"epoch_id":str(uuid4()),"loan_id":str(uuid4())}
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE ib_cases(anchor TEXT PRIMARY KEY,envelope TEXT,status TEXT,decided_by TEXT)")
        journal=object.__new__(DesktopDirectoryReceipts)
        journal._binding=SimpleNamespace(epoch_id=anchor["epoch_id"])

        @contextmanager
        def open_test_db():
            yield db,object()

        journal._open=open_test_db
        writes=[]
        def append(_db,_observed,apply):
            with _db:
                apply()
            writes.append(1)
        journal._append=append
        guard=lambda candidate:candidate==anchor
        def case(kind,**fields):
            key=str(uuid4())
            return p.canonical(dict(self.case,anchor=anchor,kind=kind,case_id=key,
                                    request_id=key,ib_date="2025-12-02",**fields))

        address=case("address",address_id=REPORT_ADDRESS["address_id"],
                     address_revision=REPORT_ADDRESS["address_revision"])
        note=case("note",note=REPORT_NOTE)
        received=journal.receive_fictional_ib(address,verify_active_anchor=guard)
        self.assertEqual(received["status"],"approved")
        self.assertEqual(received["projection"],{"address":REPORT_ADDRESS["label"],
                                                 "date":"2025-12-02","editable":False})
        self.assertEqual(journal.receive_fictional_ib(address,verify_active_anchor=guard),received)
        pending=journal.receive_fictional_ib(note,verify_active_anchor=guard)
        self.assertEqual(pending["status"],"pending_admin")
        self.assertNotIn("projection",pending)
        decision={"case_id":pending["case_id"],"digest":sha256(note).hexdigest(),
                  "status":"approved","actor":"fixture-admin"}
        for supplied,verifier in ((dict(decision,digest=received["digest"]),guard),
                                  (decision,lambda _:False),
                                  (dict(decision,case_id=received["case_id"]),guard)):
            with self.assertRaises(AccessDenied):
                journal.receive_fictional_ib(note,verify_active_anchor=verifier,decision=supplied)
        self.assertEqual(len(writes),2)
        accepted=journal.receive_fictional_ib(note,verify_active_anchor=guard,decision=decision)
        self.assertEqual(accepted["projection"],{"address":REPORT_NOTE,"date":"2025-12-02","editable":False})
        self.assertEqual(journal.receive_fictional_ib(note,verify_active_anchor=guard,decision=decision),accepted)
        with self.assertRaises(AccessDenied):
            journal.receive_fictional_ib(note,verify_active_anchor=guard,decision=dict(decision,status="rejected"))
        self.assertEqual(len(writes),3)
        self.assertEqual(db.execute("SELECT status,decided_by FROM ib_cases WHERE anchor=?",
                                    (ib_case_slot(anchor,"note"),)).fetchone(),("approved","fixture-admin"))
