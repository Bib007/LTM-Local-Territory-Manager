"""C65 synthetic fixtures only. D proof callbacks are NOT production sync."""
import hashlib
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import test_portal_card_assignments as c16
import test_portal_card_delivery as c17
from portal.access_policy import AccessDenied, AccessPolicy
from portal.account_administration import AccountCommand, EmergencyStopCommand
from portal.card_assignments import _load, _pack
from portal.ib import IBChanges, IBResultApproval
from portal.reservations import ClosingAckEvidence
from portal.fixtures import generate
from portal.storage import initialize_fresh, _migrate, _scripts, _validate, MIGRATIONS

NOTE = "TEST-C65-PRIVATE-NOTE"
TABLES = ("c65_cases","c65_results","c65_projection_ib","c65_events","c65_outbox","c65_inbound_receipts","events","c64_outbox",
          "c64_loans","c64_reservations","assignments","c16_source","c16_receipts",
          "c17_material","b62_domain_requests","b62_nonces")


class Setup(c17.Setup):
    def __init__(self, db, clock=None):
        self.result_admin = True
        self.result_verified = True
        self.enabled = True
        super().__init__(db,clock)

    def service(self, db, source):
        super().service(db,source)  # install exact C17 front verification fixture
        def verify(raw, original):
            assert db.in_transaction
            if not self.result_verified:
                return None
            event = _load(original)
            return IBResultApproval(hashlib.sha256(raw).hexdigest(),
                                    event["event_id"],event["payload_sha256"],
                                    self.result_admin,self.fresh())
        source.verify_ib_result = verify
        return IBChanges(db,self.accounts(db),authority=source,stream_id=self.pstream,
                         clock=self.clock,synthetic_ib_enabled=self.enabled,
                         synthetic_ib_display=getattr(self,"display_enabled",False),
                         synthetic_ib_edit=getattr(self,"edit_enabled",False),
                         synthetic_ib_case_list=getattr(self,"case_list_enabled",False))

    def today(self):
        return self.clock().astimezone(ZoneInfo("Europe/Copenhagen")).date()

    def projection(self, physical=False, index=1):
        data = super().projection(physical=physical,index=index)
        if not physical:
            second = {"address_id":str(uuid4()),"address_revision":1,"label":"TEST-C65-SECOND-ADDRESS"}
            data["card"]["addresses"].append(second)
            data["ib_entries"] = [dict(ib_id=str(uuid4()),ib_revision=1,
                address_id=second["address_id"],ib_date=(self.today()-timedelta(days=2)).isoformat())]
            data["ib_count"] = 1
        return data

    def event(self, kind, payload, **kw):
        raw = super().event(kind,payload,**kw)
        if "ib_entries" in payload and kw.get("register",True):
            minimal = {k:v for k,v in payload.items() if k not in ("card","ib_entries","ib_count")}
            minimal["card"] = {"base":payload["card"]["base"]}
            self.db.execute("INSERT OR IGNORE INTO test_c16_proofs VALUES (?)",(_pack(minimal),))
        return raw

    def outgoing(self):
        return [_load(row[0]) for row in self.db.execute("""SELECT o.envelope,e.stream_sequence
            FROM c64_outbox o JOIN events e ON e.event_id=o.event_id
            UNION ALL SELECT o.envelope,e.stream_sequence
            FROM c65_outbox o JOIN c65_events e ON e.event_id=o.event_id ORDER BY stream_sequence""")]

    def apply_event(self, raw):
        with self.tx():
            checks = []
            applied = self.api.ingest_desktop(raw,final_checks=checks)
            for check in checks:
                assert self.clock() < check()
            return applied

    def ingest(self, kind, payload, **kw):
        raw = self.event(kind,payload,**kw)
        self.apply_event(raw)
        return raw


class IBTests(unittest.TestCase):
    def setUp(self):
        self.fixture = c16.Fixture()
        self.addCleanup(self.fixture.close)
        self.f = Setup(self.fixture.db,clock=self.fixture.clock)
        self.bind()
        self.data,_,_ = self.f.digital(claimed=False)
        self.client = c16.Client(self.fixture).login()
        claim = self.client.send("cards.claim",self.f.body(self.data))
        self.assertIsInstance(claim,dict,"C64 claim must still work with C65 installed")
        self.assertIn("loan_id",claim)
        self.binding = self.f.request(self.data,claim["loan_id"])
        self.entry = self.data["ib_entries"][0]

    def bind(self):
        self.fixture.transport._b11._authority = self.f.api
        self.fixture.transport._routes = self.f.api.routes()

    def body(self, **kw):
        return dict(self.binding,idempotency_key=str(uuid4()),**kw)

    def address(self, **kw):
        a = self.data["card"]["addresses"][0]
        args = dict(address_id=a["address_id"],address_revision=a["address_revision"],ib_date=self.f.today().isoformat())
        args.update(kw)
        return self.body(**args)

    def note(self, **kw):
        args = dict(note=NOTE,ib_date=self.f.today().isoformat())
        args.update(kw)
        return self.body(**args)

    def target(self, **kw):
        args = dict(ib_id=self.entry["ib_id"],expected_ib_revision=self.entry["ib_revision"])
        args.update(kw)
        return self.body(**args)

    def snapshot(self):
        return {t:self.f.db.execute("SELECT * FROM "+t+" ORDER BY rowid").fetchall() for t in TABLES}

    def reject(self, op, body, client=None, **kw):
        client = client or self.client
        msg = client.prepare(op,body,**kw)
        reply = client.wire(msg)
        self.assertNotIn(NOTE,reply.body)
        self.assertNotIn(c17.ADDRESS,reply.body)
        if reply.encrypted:
            result = client.open(reply,msg)
            self.assertEqual(result["status"],"rejected")
            self.assertEqual(result["error"]["message"],"Denied")
        else:
            self.assertEqual((reply.status,reply.body),(400,"DENIED"))

    def read_list(self, session=None, binding=None):
        with self.f.tx():
            checks = []
            api = self.f.api
            result = api.list_entries(AccessPolicy(self.f.db,api,clock=self.f.clock),
                                      session or self.f.session(),binding or self.binding,final_checks=checks)
            self.assertEqual(len(checks),1)
            self.assertLess(self.f.clock(),checks[0]())
            return result

    def display(self, session=None, binding=None):
        with self.f.tx():
            checks = []
            api = self.f.api
            result = api.display_entries(AccessPolicy(self.f.db,api,clock=self.f.clock),
                                         session or self.f.session(),binding or self.binding,
                                         final_checks=checks)
            self.assertEqual(len(checks),1)
            self.assertLess(self.f.clock(),checks[0]())
            return result

    def test_e68_display_only_verified_addresses_and_dates(self):
        before = self.snapshot()
        self.assertEqual(self.display(),{"state":"ready","entries":[
            {"address":"TEST-C65-SECOND-ADDRESS","date":self.entry["ib_date"]}]})
        self.assertNotIn(c17.ADDRESS,repr(self.display()))
        with patch.object(self.f.api,"_ib_projection",wraps=self.f.api._ib_projection) as ib_read:
            with self.assertRaises(AccessDenied):
                self.display(self.f.session(other=True))
            ib_read.assert_not_called()
        self.assertEqual(self.snapshot(),before)
        self.assertNotIn("ib.entries",self.f.api.routes())
        self.f.api._synthetic_ib_enabled=False
        with self.assertRaises(AccessDenied):
            self.display()

    def test_e68_display_excludes_approved_free_text(self):
        data = self.f.projection(index=9)
        data["ib_entries"].append(dict(ib_id=str(uuid4()),ib_revision=1,
                                       ib_date=self.f.today().isoformat(),approved_note=NOTE))
        data["ib_count"] = 2
        self.f.ingest("card.projection.upsert",data)
        self.f.ingest("reservation.grant",{k:data[k] for k in
            ("card_id","generation","handover_id","card_revision","projection_revision")})
        claim = self.client.send("cards.claim",self.f.body(data))
        binding = self.f.request(data,claim["loan_id"])
        self.assertEqual(self.display(binding=binding),{"state":"ready","entries":[
            {"address":"TEST-C65-SECOND-ADDRESS","date":data["ib_entries"][0]["ib_date"]}]})

    def test_e68_display_distinguishes_refresh_from_empty(self):
        request = self.client.send("ib.date.requests",self.target(new_date=self.f.today().isoformat()))
        self.f.apply_event(self.result(request["case_id"],"approved"))
        self.assertEqual(self.display(),{"state":"unavailable"})

    def test_e68_encrypted_display_requires_explicit_synthetic_composition(self):
        self.reject("ib.entries",self.binding)
        self.f.display_enabled = True
        self.f.api = self.f.service(self.f.db,self.f.source)
        self.bind()
        expected = {"state":"ready","entries":[
            {"address":"TEST-C65-SECOND-ADDRESS","date":self.entry["ib_date"]}]}
        msg = self.client.prepare("ib.entries",self.binding)
        reply = self.client.wire(msg)
        self.assertTrue(reply.encrypted)
        self.assertNotIn("TEST-C65-SECOND-ADDRESS",reply.body)
        self.assertEqual(self.client.open(reply,msg),expected)
        self.reject("ib.entries",dict(self.binding,include_notes=True))
        self.fixture.a,self.fixture.pub = self.f.a2,self.f.pub2
        other = c16.Client(self.fixture).login()
        self.reject("ib.entries",self.binding,client=other)
        self.f.api._synthetic_ib_display=False
        self.reject("ib.entries",self.binding)

    def editable(self):
        self.f.display_enabled = self.f.edit_enabled = True
        self.f.api = self.f.service(self.f.db,self.f.source)
        self.bind()
        result = self.client.send("ib.entries",self.binding)
        self.assertNotIn(self.entry["ib_id"],str(result))
        self.assertEqual(set(result["entries"][0]),{"address","date","entry_ref"})
        return result["entries"][0]["entry_ref"]

    def test_e68_ref_is_session_bound_and_rejects_raw_ids(self):
        ref = self.editable()
        self.reject("ib.delete.requests",self.target())
        self.reject("ib.delete.requests",self.body(entry_ref=ref[:-1]+("1" if ref[-1]=="0" else "0")))
        other = c16.Client(self.fixture).login()
        self.reject("ib.delete.requests",self.body(entry_ref=ref),client=other)
        receipt = self.client.send("ib.delete.requests",self.body(entry_ref=ref))
        self.assertEqual(self.case(receipt["case_id"])["status"],"pending_admin")
        self.reject("ib.delete.requests",self.body(entry_ref=ref))

    def test_e68_ref_date_and_stale_reference(self):
        ref = self.editable()
        self.reject("ib.date.requests",self.body(entry_ref=ref,new_date=self.entry["ib_date"]))
        receipt = self.client.send("ib.date.requests",self.body(entry_ref=ref,new_date=self.f.today().isoformat()))
        self.assertTrue(receipt["accepted"])
        self.assertNotIn(self.entry["ib_id"],str(receipt))

    def test_e68_ref_expiry_and_restart(self):
        ref = self.editable()
        with patch.object(self.f.api,"_clock",return_value=self.fixture.clock()+timedelta(seconds=300)):
            with self.assertRaises(AccessDenied):
                self.f.api._resolve_ref(None,None,self.binding,[self.entry],ref)
        self.f.api=self.f.service(self.f.db,self.f.source)
        self.bind()
        self.reject("ib.delete.requests",self.body(entry_ref=ref))

    def test_synthetic_own_case_counts_after_fresh_sign_in(self):
        self.reject("ib.cases.mine", self.binding)
        self.f.display_enabled = self.f.case_list_enabled = True
        self.f.api = self.f.service(self.f.db,self.f.source)
        self.bind()
        self.assertEqual(self.client.send("ib.cases.mine",self.binding),{"statuses":[]})
        receipt = self.client.send("ib.note.requests",self.note())
        self.assertTrue(receipt["accepted"])
        self.assertEqual(self.client.send("session.logout",{}),{"closed":True})
        self.client = c16.Client(self.fixture).login()
        actual = self.client.send("ib.cases.mine",self.binding)
        self.assertEqual(actual,{"statuses":[{"status":"pending_admin","count":1}]})
        self.assertNotIn(receipt["case_id"],str(actual))
        self.assertNotIn(NOTE,str(actual))
        self.reject("ib.cases.mine",dict(self.binding,case_id=receipt["case_id"]))
        self.fixture.a,self.fixture.pub = self.f.a2,self.f.pub2
        other = c16.Client(self.fixture).login()
        self.reject("ib.cases.mine",self.binding,client=other)

    def case(self, case):
        return self.client.send("ib.cases",dict(self.binding,case_id=case))

    def result(self, case, status, *, revision=2, identity=None, **kw):
        return self.f.event("ib.case.result",dict(case_id=case,case_revision=revision,status=status,**kw),
                            **(identity or {}))

    def restart(self):
        self.fixture.restart()
        self.f.db = self.fixture.db
        self.f.source = c16.SyntheticAuthority(self.f,self.f.db)
        self.f.api = self.f.service(self.f.db,self.f.source)
        self.bind()
        self.client = c16.Client(self.fixture).login()

    def reject_result(self, raw):
        before = self.snapshot()
        with self.assertRaises(AccessDenied):
            self.f.apply_event(raw)
        self.assertEqual(self.snapshot(),before)

    def test_flag_default_off_and_stale_routes_block_all_operations(self):
        default = IBChanges(self.f.db,self.f.accounts(self.f.db),authority=self.f.source,
                            stream_id=self.f.pstream,clock=self.f.clock)
        self.assertFalse(any(op.startswith("ib.") for op in default.routes()))
        self.f.api._synthetic_ib_enabled = False
        before = self.snapshot()
        for op, body in (("ib.address.reports",self.address()),("ib.note.requests",self.note()),
                         ("ib.delete.requests",self.target()),
                         ("ib.date.requests",self.target(new_date=self.f.today().isoformat())),
                         ("ib.cases",dict(self.binding,case_id=str(uuid4())))):
            self.reject(op,body)
        with self.assertRaises(AccessDenied):
            self.read_list()
        raw = self.result(str(uuid4()),"rejected")
        with self.assertRaises(AccessDenied):
            self.f.apply_event(raw)
        self.assertEqual(self.snapshot(),before)
        self.assertIn("addresses",self.client.send("cards.detail",self.binding))
        self.assertTrue(self.client.send("loans.return",self.body(complete=False))["closed"])

    def test_list_address_auto_path_durable_notification_exact_retry(self):
        self.assertEqual(self.read_list(),{"entries":[self.entry],"requires_refresh":False})
        body = self.address()
        msg = self.client.prepare("ib.address.reports",body)
        reply = self.client.wire(msg)
        self.assertTrue(reply.encrypted)
        self.assertNotIn(body["address_id"],reply.body)
        receipt = self.client.open(reply,msg)
        self.assertTrue(receipt["accepted"])
        case = receipt["case_id"]
        event = self.f.outgoing()[-1]
        self.assertEqual(event["event_type"],"ib.address.report")
        self.assertEqual(event["payload"]["case_id"],case)
        self.assertEqual(event["payload"]["address_revision"],body["address_revision"])
        self.assertEqual(self.case(case),dict(case_id=case,case_revision=1,pending_desktop=True))
        self.assertEqual(self.client.send("ib.address.reports",body,request_id=msg["request_id"],
                                         operation_id=msg["operation_id"]),receipt)
        self.reject("ib.address.reports",self.address())
        self.reject("ib.address.reports",dict(body,ib_date=(self.f.today()-timedelta(days=1)).isoformat()),
                    request_id=msg["request_id"],operation_id=msg["operation_id"])
        self.f.result_admin = False  # O03 requires NO manual review for list address.
        raw = self.result(case,"new_in_desktop",ib_id=event["payload"]["ib_id"])
        self.assertTrue(self.f.apply_event(raw))
        self.assertFalse(self.f.apply_event(raw))
        self.assertEqual(self.case(case)["status"],"new_in_desktop")
        self.assertEqual(self.f.db.execute("SELECT case_revision,status FROM c65_results").fetchall(),
                         [(2,"new_in_desktop")])
        self.assertEqual(self.read_list(),{"entries":[],"requires_refresh":True})
        self.reject("ib.note.requests",self.note())
        self.reject("ib.delete.requests",self.target())
        self.assertEqual(self.client.send("ib.address.reports",body,request_id=msg["request_id"],
                                         operation_id=msg["operation_id"]),receipt)
        for op, payload in (("cards.detail",self.binding),("cards.mine",{}),("cards.available",{}),
                            ("cards.s12",self.binding)):
            self.assertNotIn("ib_entries",str(self.client.send(op,payload)))
            self.assertNotIn(self.entry["ib_id"],str(self.client.send(op,payload)))

    def test_manipulated_binding_foreign_and_dates(self):
        before = self.snapshot()
        for body in (self.address(address_revision=2),self.address(address_id=str(uuid4())),
                     self.address(address_id=self.entry["address_id"]),
                     self.address(ib_date="2026-02-30"),
                     self.address(ib_date=(self.f.today()+timedelta(days=1)).isoformat()),
                     dict(self.address(),generation=2),dict(self.address(),loan_revision=2),
                     dict(self.address(),projection_revision=2),dict(self.address(),auth_revision=2),
                     dict(self.address(),account_id=self.f.a),
                     dict(self.address(),generation=None)):
            self.reject("ib.address.reports",body)
        self.reject("ib.note.requests",self.note(ib_date="bad"))
        self.reject("ib.date.requests",self.target(expected_ib_revision=2,new_date=self.f.today().isoformat()))
        self.assertEqual(self.snapshot(),before)
        self.fixture.a,self.fixture.pub = self.f.a2,self.f.pub2
        other = c16.Client(self.fixture).login()
        before = self.snapshot()
        self.reject("ib.address.reports",self.address(),client=other)
        self.reject("ib.delete.requests",self.target(),client=other)
        with self.assertRaises(AccessDenied):
            self.read_list(self.f.session(other=True))
        self.assertEqual(self.snapshot(),before)

    def test_admin_note_and_delete_approval_rejection_and_no_reopen(self):
        n = self.client.send("ib.note.requests",self.note())["case_id"]
        self.assertEqual(self.case(n)["status"],"pending_admin")
        self.reject("ib.note.requests",self.note())
        self.reject("ib.approve",dict(case_id=n,admin=True))
        self.f.result_admin = False
        raw = self.result(n,"new_in_desktop",ib_id=str(uuid4()))
        before = self.snapshot()
        with self.assertRaises(AccessDenied):
            self.f.apply_event(raw)
        self.assertEqual(self.snapshot(),before)
        self.f.result_admin = True
        self.f.apply_event(raw)
        self.assertEqual(self.case(n)["status"],"new_in_desktop")
        self.assertEqual(self.read_list(),{"entries":[],"requires_refresh":True})
        self.reject("ib.delete.requests",self.target())

    def test_delete_approval_rejection_and_no_reopen(self):
        d = self.client.send("ib.delete.requests",self.target())["case_id"]
        self.assertEqual(self.case(d)["status"],"pending_admin")
        self.reject("ib.delete.requests",self.target())
        self.reject("ib.date.requests",self.target(new_date=self.f.today().isoformat()))
        self.f.apply_event(self.result(d,"rejected"))
        self.assertEqual(self.read_list()["entries"],[self.entry])
        new = self.client.send("ib.delete.requests",self.target())["case_id"]
        raw = self.result(new,"approved",ib_id=self.entry["ib_id"])
        self.f.apply_event(raw)
        self.assertEqual(self.case(new)["status"],"approved")
        self.assertEqual(self.read_list()["entries"],[])
        with self.assertRaises(AccessDenied):
            self.f.apply_event(self.result(new,"pending_admin",revision=3))
        self.reject("ib.delete.requests",self.target())
        self.reject("ib.date.requests",self.target(new_date=self.f.today().isoformat()))

    def test_date_expected_revision_future_and_refresh(self):
        self.reject("ib.date.requests",self.target(new_date=self.entry["ib_date"]))
        self.reject("ib.date.requests",self.target(new_date=(self.f.today()+timedelta(days=1)).isoformat()))
        body = self.target(new_date=self.f.today().isoformat())
        msg = self.client.prepare("ib.date.requests",body)
        receipt = self.client.open(self.client.wire(msg),msg)
        event = self.f.outgoing()[-1]
        self.assertEqual(event["event_type"],"ib.date.request")
        self.assertEqual(event["payload"]["new_date"],self.f.today().isoformat())
        self.assertEqual(event["payload"]["expected_ib_revision"],1)
        self.f.apply_event(self.result(receipt["case_id"],"approved"))
        self.assertEqual(self.read_list(),{"entries":[],"requires_refresh":True})
        self.reject("ib.date.requests",self.target(new_date=self.f.today().isoformat()))
        self.reject("ib.delete.requests",self.target())
        self.reject("ib.address.reports",self.address())
        self.reject("ib.note.requests",self.note())
        self.assertEqual(self.case(receipt["case_id"])["status"],"approved")
        self.assertEqual(self.client.send("ib.date.requests",body,request_id=msg["request_id"],
                                         operation_id=msg["operation_id"]),receipt)
        self.assertTrue(self.client.send("loans.return",self.body(complete=False))["closed"])

    def test_r1_note_converted_to_unknown_address_blocks_all_new_writes(self):
        # The A05 result cannot say whether D converted the approved note
        # to a previously unreported list address or retained free text.
        body = self.note()
        msg = self.client.prepare("ib.note.requests",body)
        receipt = self.client.open(self.client.wire(msg),msg)
        case = receipt["case_id"]
        self.f.apply_event(self.result(case,"new_in_desktop",ib_id=str(uuid4())))
        self.assertEqual(self.read_list(),{"entries":[],"requires_refresh":True})
        before = self.snapshot()
        for op, payload in (("ib.address.reports",self.address()),
                            ("ib.note.requests",self.note(note="TEST-C65-SECOND-NOTE")),
                            ("ib.delete.requests",self.target()),
                            ("ib.date.requests",self.target(new_date=self.f.today().isoformat()))):
            self.reject(op,payload)
        self.assertEqual(self.snapshot(),before)
        self.restart()
        self.assertEqual(self.read_list(),{"entries":[],"requires_refresh":True})
        self.reject("ib.address.reports",self.address())
        self.assertEqual(self.case(case)["status"],"new_in_desktop")
        self.assertEqual(self.client.send("ib.note.requests",body,request_id=msg["request_id"],
                                         operation_id=msg["operation_id"]),receipt)
        self.assertTrue(self.client.send("loans.return",self.body(complete=False))["closed"])

    def test_r1_approved_note_existing_id_is_not_refresh(self):
        case = self.client.send("ib.note.requests",self.note())["case_id"]
        self.f.apply_event(self.result(case,"approved",ib_id=self.entry["ib_id"]))
        # An existing ID is not a proof of current note/address/date/revision.
        self.assertEqual(self.read_list(),{"entries":[],"requires_refresh":True})
        self.reject("ib.address.reports",self.address())
        self.reject("ib.delete.requests",self.target())

    def test_r1_result_identity_retry_correlation_and_later_revision(self):
        case = self.client.send("ib.note.requests",self.note())["case_id"]
        original = self.f.outgoing()[-1]
        echo = {k:original[k] for k in ("request_id","operation_id")}
        raw = self.result(case,"pending_admin",identity=echo)
        self.assertTrue(self.f.apply_event(raw))
        before = self.snapshot()
        self.assertFalse(self.f.apply_event(raw))
        self.assertEqual(self.snapshot(),before)
        # Re-enveloping a result with the same logical IDs is not an exact retry.
        self.reject_result(self.result(case,"pending_admin",identity=echo))
        self.reject_result(self.result(case,"rejected",revision=3,identity=echo))
        self.reject_result(self.result(case,"rejected",revision=3,
                           identity={"request_id":echo["request_id"]}))
        self.reject_result(self.result(case,"rejected",revision=3,
                           identity={"operation_id":echo["operation_id"]}))
        self.restart()
        before = self.snapshot()
        self.assertFalse(self.f.apply_event(raw))
        self.assertEqual(self.snapshot(),before)
        self.reject_result(self.result(case,"rejected",revision=3,identity=echo))
        # A distinct D decision with new stable IDs is a legitimate later revision.
        final = self.result(case,"rejected",revision=3)
        self.assertTrue(self.f.apply_event(final))
        self.assertFalse(self.f.apply_event(final))
        self.assertEqual(self.case(case),dict(case_id=case,case_revision=3,status="rejected"))
        self.assertEqual(self.f.db.execute("SELECT case_revision,status FROM c65_results ORDER BY case_revision").fetchall(),
                         [(2,"pending_admin"),(3,"rejected")])

    def test_r1_result_identity_conflicts_across_cases_and_streams(self):
        a = self.client.send("ib.note.requests",self.note())["case_id"]
        first = self.f.outgoing()[-1]
        b = self.client.send("ib.delete.requests",self.target())["case_id"]
        second = self.f.outgoing()[-1]
        # Even before any result is applied, the wrong P request/operation
        # cannot be correlated to another case by a permissive D fixture.
        for identity in ({k:first[k] for k in ("request_id","operation_id")},
                         {"request_id":first["request_id"]},
                         {"operation_id":first["operation_id"]}):
            self.reject_result(self.result(b,"rejected",identity=identity))
        # A D operation may independently correlate its first result to P's
        # original request ID, provided the exact originating case is proven.
        raw = self.result(a,"pending_admin",identity={"request_id":first["request_id"]})
        result = _load(raw)
        self.assertTrue(self.f.apply_event(raw))
        for identity in ({"request_id":result["request_id"]},
                         {"operation_id":result["operation_id"]},
                         {"request_id":result["request_id"],"operation_id":result["operation_id"]},
                         {"request_id":result["request_id"],"stream_id":str(uuid4())},
                         {"event_id":result["event_id"]},
                         {"request_id":second["request_id"],"operation_id":first["operation_id"]}):
            self.reject_result(self.result(b,"rejected",identity=identity))
        # Same request ID but a changed payload cannot reuse a committed
        # event ID either; neither the case nor high-water may change.
        self.reject_result(self.result(a,"rejected",revision=3,
            identity={k:result[k] for k in ("event_id","request_id","operation_id")}))
        self.assertTrue(self.f.apply_event(self.result(b,"rejected",
            identity={k:second[k] for k in ("request_id","operation_id")})))
        self.assertEqual(self.case(a)["status"],"pending_admin")
        self.assertEqual(self.case(b)["status"],"rejected")

    def test_r1_result_identity_rollback_and_restart(self):
        case = self.client.send("ib.note.requests",self.note())["case_id"]
        raw = self.result(case,"pending_admin")
        ident = _load(raw)
        before = self.snapshot()
        # Failure AFTER writing the result, inbound event and receipt.
        original = self.f.api._record_incoming
        def fail(*args):
            original(*args)
            raise RuntimeError("synthetic rollback")
        with patch.object(self.f.api,"_record_incoming",side_effect=fail):
            with self.assertRaises(RuntimeError):
                self.f.apply_event(raw)
        self.assertEqual(self.snapshot(),before)
        self.restart()
        self.assertTrue(self.f.apply_event(raw))
        before = self.snapshot()
        self.assertFalse(self.f.apply_event(raw))
        self.assertEqual(self.snapshot(),before)
        self.reject_result(self.result(case,"approved",revision=3,
                           identity={"request_id":ident["request_id"]}))
        self.reject_result(self.result(case,"approved",revision=3,
                           identity={"operation_id":ident["operation_id"]}))
        self.assertTrue(self.f.apply_event(self.result(case,"rejected",revision=3)))

    def test_pending_return_restart_and_late_result(self):
        body = self.note()
        msg = self.client.prepare("ib.note.requests",body)
        receipt = self.client.open(self.client.wire(msg),msg)
        case = receipt["case_id"]
        self.fixture.restart()
        self.f.db = self.fixture.db
        self.f.source = c16.SyntheticAuthority(self.f,self.f.db)
        self.f.api = self.f.service(self.f.db,self.f.source)
        self.bind()
        self.client = c16.Client(self.fixture).login()
        self.assertEqual(self.client.send("ib.note.requests",body,request_id=msg["request_id"],
                                         operation_id=msg["operation_id"]),receipt)
        self.assertEqual(self.case(case)["status"],"pending_admin")
        result = self.client.send("loans.return",self.body(complete=False))
        self.assertTrue(result["closed"])
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM c65_projection_ib").fetchone(),(0,))
        self.assertEqual(self.f.db.execute("SELECT status FROM c65_cases").fetchall(),[("pending_admin",)])
        self.reject("ib.cases",dict(self.binding,case_id=case))
        self.reject("ib.note.requests",self.note())
        with self.assertRaises(AccessDenied):
            self.read_list()
        self.f.apply_event(self.result(case,"new_in_desktop",ib_id=str(uuid4())))
        self.assertEqual(self.f.db.execute("SELECT status FROM c65_cases").fetchall(),[("new_in_desktop",)])
        self.assertEqual(self.f.db.execute("SELECT active FROM c64_loans").fetchall(),[(0,)])
        self.assertEqual(self.f.db.execute("SELECT state FROM c64_reservations").fetchall(),[("digital_return_pending",)])
        self.reject("ib.cases",dict(self.binding,case_id=case))

    def test_revoke_reissue_late_delete_and_shared_closing_watermark(self):
        case = self.client.send("ib.delete.requests",self.target())["case_id"]
        old_loan = self.binding["loan_id"]
        self.f.apply_event(self.f.revoke(self.data,old_loan))
        self.assertEqual([e["event_type"] for e in self.f.outgoing()],
                         ["digital.claim","ib.delete.request","digital.return","digital.revoke.result"])
        self.assertEqual([e["stream_sequence"] for e in self.f.outgoing()],[1,2,3,4])
        self.assertEqual(self.f.db.execute("SELECT status FROM c65_cases").fetchall(),[("pending_admin",)])
        self.assertEqual(self.fixture.count("c65_projection_ib"),0)
        self.reject("ib.cases",dict(self.binding,case_id=case))
        self.reject("ib.address.reports",self.address())
        approved = set()
        def verify(raw):
            return ClosingAckEvidence(self.f.i,self.f.peer,self.f.e,raw,self.f.fresh()) if raw in approved else None
        self.f.source.verify_closing_ack = verify
        def ack_for(seq):
            return dict(stream_id=self.f.pstream,security_epoch_id=self.f.e,contiguous_sequence=seq,
                        committed_watermark=seq,commit_id=str(uuid4()))
        short = ack_for(3)
        approved.add(_pack(short))
        # Ordinary C17 service, even without the C65 flag/routes, must
        # still count existing IB events and refuse a partial closing ACK.
        ordinary = c17.Setup.service(self.f,self.f.db,self.f.source)
        with self.f.tx(),self.assertRaises(AccessDenied):
            ordinary.surrender(self.data["card_id"],1,self.data["handover_id"],short)
        closing = ack_for(4)
        approved.add(_pack(closing))
        with self.f.tx():
            surrender = ordinary.surrender(self.data["card_id"],1,self.data["handover_id"],closing)
        self.assertEqual(surrender["stream_sequence"],5)
        ack = ack_for(5)
        approved.add(_pack(ack))
        release = dict(card_id=self.data["card_id"],generation=1,handover_id=self.data["handover_id"],
            target="in_box",proof_kind="surrender",proof_event_id=surrender["event_id"],
            closing_stream_id=ack["stream_id"],closing_watermark=ack["committed_watermark"],
            closing_commit_id=ack["commit_id"])
        self.f.ingest("reservation.release",release)
        newer = dict(self.data,generation=2,projection_revision=2,handover_id=str(uuid4()))
        self.f.ingest("card.projection.upsert",newer)
        self.f.ingest("reservation.grant",{k:newer[k] for k in (
            "card_id","generation","handover_id","card_revision","projection_revision")})
        self.fixture.a,self.fixture.pub = self.f.a2,self.f.pub2
        other = c16.Client(self.fixture).login()
        claim = other.send("cards.claim",self.f.body(newer))
        new_binding = self.f.request(newer,claim["loan_id"])
        self.assertNotEqual(new_binding["loan_id"],old_loan)
        self.assertEqual(self.read_list(self.f.session(other=True),new_binding)["entries"],[self.entry])
        self.reject("ib.cases",dict(new_binding,case_id=case),client=other)
        target = dict(new_binding,idempotency_key=str(uuid4()),ib_id=self.entry["ib_id"],expected_ib_revision=1)
        self.reject("ib.delete.requests",target,client=other)
        # A late D approval affects the exact entry revision in the new
        # projection, not the new borrower's case list or ownership.
        self.f.apply_event(self.result(case,"approved"))
        self.assertEqual(self.read_list(self.f.session(other=True),new_binding)["entries"],[])
        self.reject("ib.cases",dict(new_binding,case_id=case),client=other)
        self.reject("ib.delete.requests",target,client=other)
        self.reject("ib.cases",dict(self.binding,case_id=case))
        self.assertEqual(self.f.db.execute("SELECT generation,state FROM c64_reservations ORDER BY generation").fetchall(),
                         [(1,"in_box"),(2,"digital_issued")])
        self.assertEqual(self.f.db.execute("SELECT generation,active FROM c64_loans ORDER BY generation").fetchall(),[(1,0),(2,1)])
        self.assertEqual(self.f.db.execute("SELECT status FROM c65_cases").fetchall(),[("approved",)])
        self.assertEqual([e["stream_sequence"] for e in self.f.outgoing()],list(range(1,7)))

    def test_invalidation_preserves_pending_and_denies_old_projection(self):
        case = self.client.send("ib.note.requests",self.note())["case_id"]
        self.f.invalidate(self.data,reason="card_changed")
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM c65_projection_ib").fetchone(),(0,))
        self.assertEqual(self.f.db.execute("SELECT status FROM c65_cases").fetchall(),[("pending_admin",)])
        self.reject("ib.cases",dict(self.binding,case_id=case))
        with self.assertRaises(AccessDenied):
            self.read_list()
        self.f.apply_event(self.result(case,"rejected"))
        self.assertEqual(self.f.db.execute("SELECT status FROM c65_cases").fetchall(),[("rejected",)])
        self.assertEqual(self.f.db.execute("SELECT active FROM c64_loans").fetchall(),[(1,)])

    def test_original_deadline_after_callbacks_and_sealing(self):
        original = self.f.source.projection_freshness
        response = self.fixture.transport._response
        for during_seal in (False,True):
            calls, sealed = [], []
            expiry = self.fixture.clock()+timedelta(seconds=5)
            def short(raw):
                proof = original(raw)
                calls.append(raw)
                if len(calls) == 1:
                    return replace(proof,expires_at=expiry)
                if len(calls) == 2 and not during_seal:
                    self.fixture.advance(5)
                return proof
            def slow(*args,**kw):
                reply = response(*args,**kw)
                if during_seal and not sealed:
                    sealed.append(True)
                    self.assertEqual(self.fixture.count("c65_cases"),1)
                    self.fixture.advance(5)
                return reply
            before = self.snapshot()
            with patch.object(self.f.source,"projection_freshness",side_effect=short), \
                 patch.object(self.fixture.transport,"_response",side_effect=slow):
                self.reject("ib.address.reports",self.address())
            self.assertEqual(self.snapshot(),before)
            self.assertGreaterEqual(len(calls),2)
            if during_seal:
                self.assertEqual(sealed,[True])
        self.assertTrue(self.client.send("ib.address.reports",self.address())["accepted"])

    def test_rollback_after_outbox_append(self):
        before = self.snapshot()
        original = self.f.api._append
        def fail(*args,**kw):
            original(*args,**kw)
            raise RuntimeError("synthetic rollback")
        with patch.object(self.f.api,"_append",side_effect=fail):
            msg = self.client.prepare("ib.note.requests",self.note())
            reply = self.client.wire(msg)
            self.assertEqual((reply.status,reply.body),(503,"UNAVAILABLE"))
        self.assertEqual(self.snapshot(),before)
        self.assertTrue(self.client.send("ib.note.requests",self.note())["accepted"])

    def test_concurrent_expected_revision_only_one_request(self):
        barrier = threading.Barrier(2)
        def submit(op, body):
            db = sqlite3.connect(self.fixture.path,isolation_level=None,timeout=5)
            db.execute("PRAGMA foreign_keys=ON")
            try:
                api = self.f.service(db,c16.SyntheticAuthority(self.f,db))
                evidence = replace(self.f.evidence(body),operation=op)
                barrier.wait(timeout=5)
                try:
                    db.execute("BEGIN IMMEDIATE")
                    result = api.submit(AccessPolicy(db,api,clock=self.f.clock),self.f.session(),evidence)
                    self.assertLess(self.f.clock(),result.final_check())
                    db.execute("COMMIT")
                    return True
                except AccessDenied:
                    db.execute("ROLLBACK")
                    return False
            finally:
                db.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(submit,"ib.delete.requests",self.target())
            b = pool.submit(submit,"ib.date.requests",self.target(new_date=self.f.today().isoformat()))
            self.assertEqual(sorted([a.result(timeout=10),b.result(timeout=10)]),[False,True])
        self.assertEqual(self.fixture.count("c65_cases"),1)

    def test_local_deny_does_not_discard_pending_case(self):
        case = self.client.send("ib.note.requests",self.note())["case_id"]
        accounts = self.f.api._accounts
        group = self.f.db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(self.f.pub2,)).fetchone()[0]
        with self.f.tx():
            accounts.apply(AccountCommand("snapshot",self.f.a2,self.f.pub2,1,2,
                                           role="administrator",group_id=group,enabled=True))
            accounts._verify_local = lambda c,i,e: True
            accounts.apply(AccountCommand("local_deny",self.f.a,self.f.pub,1,1,
                                           actor_account_id=self.f.a2,actor_auth_revision=2))
        self.reject("ib.cases",dict(self.binding,case_id=case))
        self.reject("ib.address.reports",self.address())
        with self.assertRaises(AccessDenied):
            self.read_list()
        self.f.apply_event(self.result(case,"rejected"))
        self.assertEqual(self.f.db.execute("SELECT status FROM c65_cases").fetchall(),[("rejected",)])
        self.assertEqual(self.f.db.execute("SELECT active FROM c64_loans").fetchall(),[(1,)])

    def test_emergency_blocks_active_loan_and_pending_result(self):
        case = self.client.send("ib.note.requests",self.note())["case_id"]
        accounts = self.f.api._accounts
        group = self.f.db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(self.f.pub2,)).fetchone()[0]
        with self.f.tx():
            accounts.apply(AccountCommand("snapshot",self.f.a2,self.f.pub2,1,2,
                                           role="administrator",group_id=group,enabled=True))
            accounts._verify_local_stop = lambda c,i,e: True
            accounts.activate_emergency_stop(EmergencyStopCommand(str(uuid4()),self.f.a2,2))
        before = self.snapshot()
        self.reject("ib.cases",dict(self.binding,case_id=case))
        self.reject("ib.address.reports",self.address())
        with self.assertRaises(AccessDenied):
            self.read_list()
        with self.assertRaises(AccessDenied):
            self.f.apply_event(self.result(case,"new_in_desktop",ib_id=str(uuid4())))
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.f.db.execute("SELECT status FROM c65_cases").fetchall(),[("pending_admin",)])
        self.assertEqual(self.f.db.execute("SELECT active FROM c64_loans").fetchall(),[(1,)])

    def test_result_outer_guard_preserves_original_deadline(self):
        case = self.client.send("ib.note.requests",self.note())["case_id"]
        raw = self.result(case,"rejected")
        original = self.f.source.verify_ib_result
        expiry = self.fixture.clock()+timedelta(seconds=5)
        def short(*args):
            proof = original(*args)
            return replace(proof,freshness=replace(proof.freshness,expires_at=expiry))
        before = self.snapshot()
        with patch.object(self.f.source,"verify_ib_result",side_effect=short):
            with self.assertRaises(AccessDenied),self.f.tx():
                checks = []
                self.assertTrue(self.f.api.ingest_desktop(raw,final_checks=checks))
                self.fixture.advance(5)
                for check in checks:
                    check()
        self.assertEqual(self.snapshot(),before)
        self.assertTrue(self.f.apply_event(raw))

    def test_stale_auth_disable_and_emergency(self):
        case = self.client.send("ib.note.requests",self.note())["case_id"]
        self.f.valid_freshness = False
        self.reject("ib.cases",dict(self.binding,case_id=case))
        self.reject("ib.address.reports",self.address())
        self.f.valid_freshness = True
        with self.f.tx():
            self.f.api._accounts.apply(AccountCommand("disable",self.f.a,self.f.pub,1,2))
        self.reject("ib.cases",dict(self.binding,case_id=case))
        self.reject("ib.address.reports",self.address())
        self.f.apply_event(self.result(case,"rejected"))
        self.assertEqual(self.f.db.execute("SELECT status FROM c65_cases").fetchall(),[("rejected",)])
        # Actual C18 emergency-stop authorization, not a browser-supplied role.
        accounts = self.f.api._accounts
        group = self.f.db.execute("SELECT group_id FROM publishers WHERE publisher_id=?",(self.f.pub2,)).fetchone()[0]
        with self.f.tx():
            accounts.apply(AccountCommand("snapshot",self.f.a2,self.f.pub2,1,2,
                                           role="administrator",group_id=group,enabled=True))
            accounts._verify_local_stop = lambda c,i,e: True
            accounts.activate_emergency_stop(EmergencyStopCommand(str(uuid4()),self.f.a2,2))
        with self.assertRaises(AccessDenied):
            self.read_list()
        with self.assertRaises(AccessDenied):
            self.f.apply_event(self.result(case,"pending_admin",revision=3))


class IBMigrationTests(unittest.TestCase):
    def test_016_017_additive_rollback_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = sqlite3.connect(Path(tmp)/"synthetic.sqlite3",isolation_level=None)
            try:
                initialize_fresh(db,generate("small"),target=16)
                before = db.execute("SELECT * FROM cards ORDER BY card_id").fetchall()
                bad = Path(tmp)/"bad017.sql"
                bad.write_bytes(MIGRATIONS[16].read_bytes()+b"CREATE TABLE accounts(id INTEGER);\n")
                with patch("portal.storage.MIGRATIONS",(*MIGRATIONS[:16],bad)):
                    with self.assertRaises(sqlite3.Error):
                        _migrate(db,fresh=False,target=17)
                self.assertEqual(db.execute("PRAGMA user_version").fetchone(),(16,))
                self.assertIsNone(db.execute("SELECT name FROM sqlite_schema WHERE name='c65_cases'").fetchone())
                _migrate(db,fresh=False,target=17)
                _validate(db,_scripts(),17,full=True)
                self.assertEqual(db.execute("SELECT * FROM cards ORDER BY card_id").fetchall(),before)
                self.assertEqual(db.execute("SELECT count(*) FROM c65_cases").fetchone(),(0,))
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
