"""C17 synthetic end-to-end Portal tests, never a real Desktop approval."""
import asyncio
import base64
import hashlib
import io
import logging
import sqlite3
import tempfile
import threading
import unittest
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI

import test_portal_card_assignments as c16
import test_portal_reservations as c64
from portal import content_profile as profile
from portal.access_policy import AccessDenied
from portal.account_administration import AccountCommand
from portal.card_assignments import _load, _pack
from portal.card_delivery import FrontApproval, ProtectedCardDelivery, REQUEST_KEYS
from portal.content_http import install_content_route
from portal.content_transport import Reply
from portal.s12_pdf import MAX_PDF, static_pdf, validate_asset, validate_pdf
from portal.session_security import COOKIE
from portal.storage import initialize_fresh, _migrate, _scripts, _validate
from portal.fixtures import generate

CANARY = "TEST-C17-PRIVATE-FRONT-CANARY"
ADDRESS = "TEST-C17-PRIVATE-ADDRESS-CANARY"
STREET = "TEST-C17-PRIVATE-STREET-CANARY"


def asset(raw=None):
    if raw is None:
        raw = static_pdf(b"0 0 0 RG\n10 10 m\n80 80 l\nS\nBT /F1 12 Tf 20 40 Td (" +
                         CANARY.encode("ascii") + b") Tj ET\n")
    return dict(asset_id=str(uuid4()), asset_revision=1, media_type="application/pdf",
                content_sha256=hashlib.sha256(raw).hexdigest(),
                content_b64=base64.b64encode(raw).decode("ascii"), byte_length=len(raw))


class Setup(c64.Setup):
    def __init__(self, db, clock=None):
        db.execute("CREATE TABLE test_c17_approvals(payload BLOB PRIMARY KEY)")
        self.after_front = None
        super().__init__(db, clock)

    def service(self, db, source):
        def front(raw):
            assert db.in_transaction
            if not db.execute("SELECT 1 FROM test_c17_approvals WHERE payload=?", (raw,)).fetchone():
                return None
            result = FrontApproval(hashlib.sha256(raw).hexdigest(),
                _load(raw)["card"]["s12_front"]["content_sha256"], True, self.fresh())
            if self.after_front:
                self.after_front()
            return result
        source.verify_front = front
        return ProtectedCardDelivery(db, self.accounts(db), authority=source,
                                     stream_id=self.pstream, clock=self.clock)

    def projection(self, physical=False, index=1):
        data = super().projection(physical=physical, index=index)
        data["card"]["addresses"][0].update(label=ADDRESS, position=[9.7,55.7])
        data["card"]["street_lines"] = [STREET]
        data["card"]["s12_front"] = asset()
        return data

    def event(self, kind, payload, *, register=True, approve=True, **kwargs):
        raw = super().event(kind, payload, register=register, **kwargs)
        if register and approve and "card" in payload:
            self.db.execute("INSERT OR IGNORE INTO test_c17_approvals VALUES (?)", (_pack(payload),))
        return raw

    def request(self, data, loan):
        return dict(card_id=data["card_id"], loan_id=loan, card_revision=data["card_revision"],
            projection_revision=data["projection_revision"], loan_revision=1, cycle_revision=1,
            auth_revision=1, generation=data.get("generation"))


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = c16.Fixture()
        self.addCleanup(self.fixture.close)
        self.f = Setup(self.fixture.db, clock=self.fixture.clock)
        self.fixture.transport._b11._authority = self.f.api
        self.fixture.transport._routes = self.f.api.routes()

    def digital(self, client=None, index=1):
        data, _, _ = self.f.digital(index=index, claimed=False)
        client = client or c16.Client(self.fixture).login()
        claim = client.send("cards.claim", self.f.body(data))
        self.assertIn("loan_id", claim)
        return client, data, self.f.request(data, claim["loan_id"])

    def physical(self, index=2):
        data = self.f.projection(physical=True, index=index)
        self.f.ingest("physical.loan.project", data)
        return data, self.f.request(data, data["loan_id"])

    def rejected(self, client, op, payload, **kw):
        msg = client.prepare(op, payload, **kw)
        reply = client.wire(msg)
        self.assertNotIn(ADDRESS, reply.body)
        self.assertNotIn(CANARY, reply.body)
        if reply.encrypted:
            result = client.open(reply, msg)
            self.assertEqual(result["status"], "rejected")
            self.assertEqual(result["error"]["message"], "Denied")
            self.assertNotIn(payload["card_id"], str(result))
        else:
            self.assertEqual((reply.status, reply.body), (400, "DENIED"))

    def test_own_digital_physical_exact_fields_and_content(self):
        client, data, request = self.digital()
        physical, physical_request = self.physical()
        for details, body, scope in ((data, request, "digital"), (physical, physical_request, "physical")):
            result = client.send("cards.detail", body)
            self.assertEqual({k:result[k] for k in body}, body)
            self.assertEqual(result["loan_type"], scope)
            self.assertEqual(result["addresses"], details["card"]["addresses"])
            self.assertEqual(result["street_lines"], [STREET])
            self.assertEqual(result["boundary_simplified"], details["card"]["base"]["boundary_simplified"])
            self.assertNotIn("s12_front", result)
            self.assertNotIn("ib_count", result)
            pdf = client.send("cards.s12", body)
            self.assertEqual(set(pdf), set(body) | {"s12_front"})
            self.assertEqual(pdf["s12_front"], details["card"]["s12_front"])
            validate_pdf(base64.b64decode(pdf["s12_front"]["content_b64"]))
        minimal = str(self.f.db.execute("SELECT payload FROM c16_projections").fetchall())
        self.assertNotIn(ADDRESS, minimal)
        self.assertNotIn("s12_front", minimal)
        self.assertNotIn(ADDRESS, str(client.send("cards.mine", {})))
        self.assertEqual(self.fixture.count("c17_material"), 2)

    def test_foreign_manipulated_ids_revisions_and_recovery(self):
        client, data, body = self.digital()
        _, physical = self.physical()
        self.fixture.a, self.fixture.pub = self.f.a2, self.f.pub2
        other = c16.Client(self.fixture).login()
        for op in ("cards.detail", "cards.s12"):
            for request in (body, physical):
                with patch.object(self.f.api,"_snapshot",wraps=self.f.api._snapshot) as snapshot:
                    self.rejected(other, op, request)
                    snapshot.assert_not_called()
            for key, value in (("card_id", physical["card_id"]), ("loan_id", physical["loan_id"]),
                               ("card_revision", 2), ("loan_revision", 2), ("cycle_revision", 2),
                               ("projection_revision", 2), ("auth_revision", 2), ("generation", 2),
                               ("generation", None), ("asset_id", str(uuid4())),
                               ("path", "/files/private.pdf")):
                with self.subTest(op=op, key=key, value=value):
                    self.rejected(client, op, dict(body, **{key:value}))
        self.fixture.a, self.fixture.pub = self.f.a, self.f.pub
        pre = c16.Client(self.fixture)
        pre.begin()
        self.rejected(pre, "cards.detail", body)
        self.rejected(pre, "cards.s12", body)
        pre.send("auth.recover", {"otp":"SYNTHETIC_OTP_CANARY"})
        self.rejected(pre, "cards.detail", body)
        self.rejected(pre, "cards.s12", body)
        with self.f.tx():
            self.f.api._accounts.apply(AccountCommand("disable", self.f.a, self.f.pub, 1, 2))
        self.rejected(client, "cards.detail", body)
        self.rejected(client, "cards.s12", body)

    def test_grant_without_personal_loan_fence_and_no_resurrection(self):
        data, _, _ = self.f.digital(claimed=False)
        client = c16.Client(self.fixture).login()
        body = self.f.request(data, str(uuid4()))
        for op in ("cards.detail", "cards.s12"):
            self.rejected(client, op, body)
        with self.f.tx():
            self.f.api.ingest_desktop(self.f.fence(data))
        self.assertEqual(self.fixture.count("c17_material"), 0)
        self.assertEqual(client.send("cards.available", {}), {"cards":[]})
        for op in ("cards.detail", "cards.s12"):
            self.rejected(client, op, body)
        with self.assertRaises(AccessDenied):
            self.f.ingest("card.projection.upsert", dict(data,projection_revision=2))

    def test_closed_loan_revocation_physical_invalidation_and_expiry(self):
        client, data, body = self.digital()
        physical, physical_body = self.physical()
        original = client.prepare("cards.detail", body)
        result = client.open(client.wire(original), original)
        self.assertEqual(result["addresses"][0]["label"], ADDRESS)
        with self.f.tx():
            self.f.api.ingest_desktop(self.f.revoke(data,body["loan_id"]))
        self.assertEqual(self.fixture.count("c17_material"), 1)
        self.rejected(client, "cards.detail", body, request_id=original["request_id"],
                      operation_id=original["operation_id"])
        self.rejected(client, "cards.s12", body)
        self.f.invalidate(physical, reason="physical_return")
        self.assertEqual(self.fixture.count("c17_material"), 0)
        for op in ("cards.detail", "cards.s12"):
            self.rejected(client, op, physical_body)
        physical, physical_body = self.physical(index=3)
        self.fixture.advance(3600)
        # Session idle expiry is also valid denial. Reauthenticate to isolate
        # physical wire expiry from the idle/session cap.
        client = c16.Client(self.fixture).login()
        for op in ("cards.detail", "cards.s12"):
            self.rejected(client, op, physical_body)

    def test_authoritative_ledger_not_read_index_and_current_projection(self):
        client, data, body = self.digital()
        self.f.db.execute("UPDATE c64_loans SET loan_revision=2 WHERE loan_id=?", (body["loan_id"],))
        self.rejected(client, "cards.detail", body)
        self.rejected(client, "cards.s12", body)
        self.f.db.execute("UPDATE c64_loans SET loan_revision=1 WHERE loan_id=?", (body["loan_id"],))
        self.f.invalidate(data,reason="card_changed")
        self.rejected(client, "cards.detail", body)
        self.rejected(client, "cards.s12", body)

    def test_freshness_after_last_authority_callback(self):
        client, data, body = self.digital()
        initial = self.f.source.projection_freshness
        expiry = self.fixture.clock() + timedelta(seconds=5)
        calls = 0
        def delayed(raw):
            nonlocal calls
            calls += 1
            proof = initial(raw)
            if calls == 1:
                return replace(proof,expires_at=expiry)
            if calls == 4:
                self.fixture.advance(5)
            return proof
        counts = tuple(self.fixture.count(t) for t in ("b62_nonces","b62_domain_requests"))
        with patch.object(self.f.source,"projection_freshness",side_effect=delayed):
            self.rejected(client,"cards.s12",body)
        self.assertGreaterEqual(calls,4)
        self.assertEqual(tuple(self.fixture.count(t) for t in ("b62_nonces","b62_domain_requests")),counts)
        self.assertEqual(client.send("cards.detail",body)["addresses"][0]["label"],ADDRESS)

    def test_original_proof_survives_response_encryption_callback(self):
        client, data, body = self.digital()
        original = self.f.source.projection_freshness
        response = self.fixture.transport._response
        expiry = self.fixture.clock()+timedelta(seconds=5)
        calls = 0
        encrypted = []
        def short(raw):
            nonlocal calls
            calls += 1
            result = original(raw)
            return replace(result,expires_at=expiry) if calls == 1 else result
        def slow(*args,**kw):
            reply = response(*args,**kw)
            # Delay only the initial successful response, not the denial.
            if not encrypted:
                encrypted.append(reply)
                self.fixture.advance(5)
            return reply
        counts = tuple(self.fixture.count(t) for t in ("b62_nonces","b62_domain_requests"))
        with patch.object(self.f.source,"projection_freshness",side_effect=short), \
             patch.object(self.fixture.transport,"_response",side_effect=slow):
            self.rejected(client,"cards.detail",body)
        self.assertEqual(len(encrypted),1)
        self.assertTrue(encrypted[0].encrypted)
        self.assertEqual(tuple(self.fixture.count(t) for t in ("b62_nonces","b62_domain_requests")),counts)

    def test_concurrent_revoke_serializes_with_delivery(self):
        client, data, body = self.digital()
        raw = self.f.revoke(data,body["loan_id"])
        entered, proceed, revoked = threading.Event(),threading.Event(),threading.Event()
        results, errors = [], []
        def hold():
            entered.set()
            if not proceed.wait(5):
                raise RuntimeError("test wait")
        self.f.after_front = hold
        def deliver():
            try:
                results.append(client.send("cards.s12",body))
            except BaseException as exc:
                errors.append(exc)
        def revoke():
            db = self.fixture.connect()
            try:
                api = self.f.service(db,c16.SyntheticAuthority(self.f,db))
                with self.f.tx(db):
                    self.assertTrue(api.ingest_desktop(raw))
                revoked.set()
            except BaseException as exc:
                errors.append(exc)
            finally:
                db.close()
        reader = threading.Thread(target=deliver)
        writer = threading.Thread(target=revoke)
        reader.start()
        try:
            self.assertTrue(entered.wait(5))
            writer.start()
            self.assertFalse(revoked.wait(.05))
        finally:
            proceed.set()
            reader.join(7)
            if writer.ident is not None:
                writer.join(7)
        self.f.after_front = None
        self.assertFalse(reader.is_alive() or writer.is_alive())
        self.assertEqual(errors,[])
        self.assertTrue(revoked.is_set())
        self.assertEqual(results[0]["s12_front"],data["card"]["s12_front"])
        self.rejected(client,"cards.s12",body)
        self.rejected(client,"cards.detail",body)
        self.assertEqual(self.fixture.count("c17_material"),0)

    def test_invalid_material_rolls_back_before_storage(self):
        data = self.f.projection()
        original = data["card"]["s12_front"]
        raw = base64.b64decode(original["content_b64"])
        invalid = (
            dict(original,content_sha256="0"*64),
            dict(original,media_type="image/png"),
            dict(original,byte_length=original["byte_length"]+1),
            dict(original,content_b64=original["content_b64"]+"\n"),
            asset(b"not a PDF"),
            asset(raw+b"\n% appended"),
            asset(raw.replace(b"\nS\n",b"\nn\n")),  # same byte offsets; disallowed operator
            asset(raw.replace(b"/Type /Catalog",b"/Type /Catalog /OpenAction 5 0 R")),
            asset(b"A"*(MAX_PDF+1)),
        )
        tables = ("c17_material","c16_projections","c16_receipts","events","assignments","c64_reservations")
        def snapshot():
            return [self.f.db.execute("SELECT * FROM "+t+" ORDER BY rowid").fetchall() for t in tables]
        before = snapshot()
        for i, bad in enumerate(invalid):
            with self.subTest(i=i):
                changed = dict(data,card=dict(data["card"],s12_front=bad))
                with self.assertRaises(AccessDenied):
                    self.f.ingest("card.projection.upsert",changed)
                self.assertEqual(snapshot(),before)
        for changed in (dict(data,ib_count=1),dict(data,card=dict(data["card"],s12_ib_back=original)),
                        dict(data,card=dict(data["card"],addresses=[dict(data["card"]["addresses"][0],ib_id=str(uuid4()))]))):
            with self.assertRaises(AccessDenied):
                self.f.ingest("card.projection.upsert",changed)
            self.assertEqual(snapshot(),before)
        with self.assertRaises(AccessDenied):
            self.f.ingest("card.projection.upsert",data,approve=False)
        self.assertEqual(snapshot(),before)
        self.f.ingest("card.projection.upsert",data)
        self.assertEqual(self.fixture.count("c17_material"),1)

    def test_approval_and_material_tamper_no_fallback(self):
        client, data, body = self.digital()
        original = self.f.source.verify_front
        def wrong(raw):
            return replace(original(raw),front_only=False)
        with patch.object(self.f.source,"verify_front",side_effect=wrong):
            self.rejected(client,"cards.s12",body)
        self.f.db.execute("DELETE FROM test_c17_approvals")
        self.rejected(client,"cards.s12",body)
        row = self.f.db.execute("SELECT detail FROM c17_material").fetchone()[0]
        changed = _load(row)
        changed["addresses"][0]["label"] = "TAMPERED"
        self.f.db.execute("UPDATE c17_material SET detail=?",(_pack(changed),))
        self.rejected(client,"cards.detail",body)
        self.rejected(client,"cards.s12",body)

    def _stage(self, data):
        self.f.ingest("card.projection.upsert",data)
        self.f.ingest("reservation.grant",{k:data[k] for k in
            ("card_id","generation","handover_id","card_revision","projection_revision")})
        return data

    def _reservation_snapshot(self):
        tables = ("c64_reservations","c64_loans","c64_receipts","c64_outbox","c64_stream",
                  "c64_closures","c64_commands","assignments","events","c16_projections",
                  "c16_receipts","c16_source","c17_material")
        return {t:self.f.db.execute("SELECT * FROM "+t+" ORDER BY rowid").fetchall() for t in tables}

    def test_b62_size_cap_fail_closed_before_reservation(self):
        data = self.f.projection()
        # A valid static PDF within A05's 2 MiB limit, too large for B62.
        line = b"BT /F1 12 Tf 20 40 Td ("+b"A"*200+b") Tj ET\n"
        data["card"]["s12_front"] = asset(static_pdf(line*200))
        self._stage(data)
        valid = self._stage(self.f.projection(index=2))
        client = c16.Client(self.fixture).login()
        before = self._reservation_snapshot()
        # Direct claim without any preceding available query.
        self.rejected(client,"cards.claim",self.f.body(data))
        self.assertEqual(self._reservation_snapshot(),before)
        self.assertEqual([x["card_id"] for x in client.send("cards.available",{})["cards"]],[valid["card_id"]])
        self.assertEqual(self._reservation_snapshot(),before)
        loan = client.send("cards.claim",self.f.body(valid))["loan_id"]
        self.assertEqual(client.send("cards.s12",self.f.request(valid,loan))["s12_front"],
                         valid["card"]["s12_front"])
        self.assertEqual(self.f.db.execute("SELECT state FROM c64_reservations WHERE card_id=?",
                                           (data["card_id"],)).fetchone(),("digital_ready",))

    def test_r1_mine_logout_restart_login_without_saved_claim(self):
        client, _, _ = self.digital()
        self.physical()
        original = client.session
        before = self._reservation_snapshot()
        self.assertEqual(client.send("session.logout",{}),{"closed":True})
        self.fixture.restart()
        self.f.db = self.fixture.db
        self.f.source = c16.SyntheticAuthority(self.f,self.f.db)
        self.f.api = self.f.service(self.f.db,self.f.source)
        self.fixture.transport._b11._authority = self.f.api
        self.fixture.transport._routes = self.f.api.routes()
        restarted = c16.Client(self.fixture).login()
        self.assertNotEqual(restarted.session,original)
        # Reconstruct each request ONLY from the current encrypted cards.mine
        # response; no original claim ID, client cache or fixture generation.
        summaries = restarted.send("cards.mine",{})["assignments"]
        self.assertEqual({s["loan_type"] for s in summaries},{"digital","physical"})
        expected = REQUEST_KEYS | {"number","name","area","visit_count","last_completed_date",
                                   "issued_date","cycle_start","status","loan_type"}
        for summary in summaries:
            self.assertEqual(set(summary),expected)
            self.assertEqual(summary["auth_revision"],restarted.rev)
            self.assertEqual(summary["generation"],1 if summary["loan_type"]=="digital" else None)
            request = {key:summary[key] for key in REQUEST_KEYS}
            detail = restarted.send("cards.detail",request)
            self.assertEqual(detail["addresses"][0]["label"],ADDRESS)
            self.assertEqual(detail["loan_type"],summary["loan_type"])
            pdf = restarted.send("cards.s12",request)
            self.assertIn(CANARY.encode(),base64.b64decode(pdf["s12_front"]["content_b64"]))
        self.assertEqual(self._reservation_snapshot(),before)
        self.fixture.a,self.fixture.pub=self.f.a2,self.f.pub2
        other=c16.Client(self.fixture).login()
        self.assertEqual(other.send("cards.mine",{}),{"assignments":[]})

    def test_r1_mixed_unavailable_material_direct_claim_and_valid_card(self):
        missing = self._stage(self.f.projection(index=1))
        tampered = self._stage(self.f.projection(index=2))
        stale = self._stage(self.f.projection(index=3))
        geo = self.f.projection(index=4)
        geo["card"]["street_lines"] = ["X"*300 for _ in range(150)]
        self._stage(geo)
        valid = self._stage(self.f.projection(index=5))
        self.f.db.execute("DELETE FROM c17_material WHERE card_id=?",(missing["card_id"],))
        self.f.db.execute("UPDATE c17_material SET detail=? WHERE card_id=?",
                         (b"not valid JSON",tampered["card_id"]))
        self.f.db.execute("DELETE FROM test_c17_approvals WHERE payload=?",(_pack(stale),))
        client=c16.Client(self.fixture).login()
        before=self._reservation_snapshot()
        for data in (missing,tampered,stale,geo):
            with self.subTest(card=data["card_id"]):
                self.rejected(client,"cards.claim",self.f.body(data))
                self.assertEqual(self._reservation_snapshot(),before)
        available=client.send("cards.available",{})["cards"]
        self.assertEqual([c["card_id"] for c in available],[valid["card_id"]])
        self.assertEqual(self._reservation_snapshot(),before)
        result=client.send("cards.claim",self.f.body(valid))
        self.assertIn("loan_id",result)
        self.assertEqual(self.fixture.count("c64_loans"),1)

    def test_r1_existing_claim_retry_and_mine_when_material_lost(self):
        data=self._stage(self.f.projection())
        client=c16.Client(self.fixture).login()
        payload=self.f.body(data)
        message=client.prepare("cards.claim",payload)
        result=client.open(client.wire(message),message)
        self.f.db.execute("DELETE FROM c17_material WHERE card_id=?",(data["card_id"],))
        before=self._reservation_snapshot()
        retry=client.prepare("cards.claim",payload,request_id=message["request_id"],
                             operation_id=message["operation_id"])
        self.assertEqual(client.open(client.wire(retry),retry),result)
        self.assertEqual(self._reservation_snapshot(),before)
        summary=client.send("cards.mine",{})["assignments"][0]
        self.assertEqual(summary["loan_id"],result["loan_id"])
        self.assertEqual(summary["generation"],data["generation"])
        body={k:summary[k] for k in REQUEST_KEYS}
        self.rejected(client,"cards.s12",body)
        self.rejected(client,"cards.detail",body)
        self.rejected(client,"cards.claim",self.f.body(data))
        self.assertEqual(self._reservation_snapshot(),before)

    def test_r1_readiness_original_approval_expiry_after_index_and_seal(self):
        data=self._stage(self.f.projection())
        client=c16.Client(self.fixture).login()
        original=self.f.source.verify_front
        def short(raw):
            return replace(original(raw),freshness=replace(self.f.fresh(),
                           expires_at=self.fixture.clock()+timedelta(seconds=5)))
        before=self._reservation_snapshot()
        counts=tuple(self.fixture.count(t) for t in ("b62_nonces","b62_domain_requests"))
        index=self.f.api.index_digital_loan
        def delayed(loan):
            index(loan)
            self.fixture.advance(5)
        with patch.object(self.f.source,"verify_front",side_effect=short), \
             patch.object(self.f.api,"index_digital_loan",side_effect=delayed):
            self.rejected(client,"cards.claim",self.f.body(data))
        self.assertEqual(self._reservation_snapshot(),before)
        self.assertEqual(tuple(self.fixture.count(t) for t in ("b62_nonces","b62_domain_requests")),counts)
        response=self.fixture.transport._response
        delayed_once=[]
        def slow(*args,**kw):
            reply=response(*args,**kw)
            if not delayed_once:
                delayed_once.append(True)
                self.fixture.advance(5)
            return reply
        with patch.object(self.f.source,"verify_front",side_effect=short), \
             patch.object(self.fixture.transport,"_response",side_effect=slow):
            self.rejected(client,"cards.claim",self.f.body(data))
        self.assertEqual(delayed_once,[True])
        self.assertEqual(self._reservation_snapshot(),before)
        self.assertEqual(tuple(self.fixture.count(t) for t in ("b62_nonces","b62_domain_requests")),counts)
        self.assertEqual(client.send("cards.available",{})["cards"][0]["card_id"],data["card_id"])

    def test_r1_nested_jose_bound_and_real_seal(self):
        # Exercise the transport size proof at its boundary, including the
        # case where the JSON itself fits but the conservative envelope does not.
        data=self._stage(self.f.projection())
        client=c16.Client(self.fixture).login()
        request=self.f.request(data,str(uuid4()))
        skeleton=dict(request,s12_front=data["card"]["s12_front"])
        # Padding is a synthetic size probe, not an accepted C17 wire field.
        low,high=0,profile.PAYLOAD_LIMIT
        while low < high:
            mid=(low+high+1)//2
            if profile.response_fits("cards.s12",dict(skeleton,pad="X"*mid)):
                low=mid
            else:
                high=mid-1
        self.assertGreater(low,0)
        fits=dict(skeleton,pad="X"*low)
        too_big=dict(skeleton,pad="X"*(low+1))
        self.assertTrue(profile.response_fits("cards.s12",fits))
        self.assertFalse(profile.response_fits("cards.s12",too_big))
        self.assertLessEqual(len(profile.canonical(too_big)),profile.PAYLOAD_LIMIT)
        msg=client.prepare("cards.s12",request)
        reply=self.fixture.transport._response(msg,self.fixture.server,client.enc,fits)
        self.assertLessEqual(len(reply.body),profile.LIMIT)
        self.assertEqual(client.open(reply,msg),fits)


    def test_http_neutral_endpoint_no_store_no_file_and_replay(self):
        client, data, body = self.digital()
        app = FastAPI(docs_url=None,redoc_url=None,openapi_url=None,debug=False)
        install_content_route(app,self.fixture.transport)
        async def call(method,path,raw=b"",query=b"",ctype=b"application/jose"):
            sent = []
            async def receive():
                return {"type":"http.request","body":raw,"more_body":False}
            async def send(message):
                sent.append(message)
            await app({"type":"http","asgi":{"version":"3.0","spec_version":"2.4"},
                       "http_version":"1.1","method":method,"scheme":"https","path":path,
                       "raw_path":path.encode(),"query_string":query,"root_path":"",
                       "headers":[(b"origin",self.fixture.origin.encode()),
                                  (b"cookie",(COOKIE+"="+client.token).encode()),
                                  (b"content-type",ctype)],
                       "client":("127.0.0.1",12345),"server":("portal.example.invalid",443)},
                      receive,send)
            start = next(m for m in sent if m["type"]=="http.response.start")
            return start["status"],dict(start["headers"]),b"".join(m.get("body",b"") for m in sent
                                                               if m["type"]=="http.response.body")
        output = io.StringIO()
        handler = logging.StreamHandler(output)
        root = logging.getLogger()
        root.addHandler(handler)
        try:
            with redirect_stdout(output),redirect_stderr(output):
                msg = client.prepare("cards.s12",body)
                compact = client.seal(msg).encode("ascii")
                status,headers,raw = asyncio.run(call("POST","/v1/content",compact))
                self.assertEqual(status,200)
                self.assertEqual(headers[b"cache-control"],b"no-store")
                self.assertEqual(headers[b"content-type"],b"application/jose")
                self.assertEqual(headers[b"x-content-type-options"],b"nosniff")
                self.assertNotIn(b"location",headers)
                self.assertEqual(client.open(Reply(status,raw.decode(),encrypted=True),msg)["s12_front"],
                                 data["card"]["s12_front"])
                status2,_,raw2 = asyncio.run(call("POST","/v1/content",compact))
                self.assertEqual(client.open(Reply(status2,raw2.decode(),encrypted=True),msg)["status"],"rejected")
                for path in ("/v1/cards/"+body["card_id"]+"/s12","/files/"+data["card"]["s12_front"]["asset_id"]+".pdf",
                             "/static/card.pdf","/v1/cards/"+body["card_id"]):
                    code,_,denial=asyncio.run(call("GET",path))
                    self.assertEqual(code,404)
                    self.assertNotIn(body["card_id"].encode(),denial)
                code,_,denial=asyncio.run(call("POST","/v1/content",compact,query=b"file=private"))
                self.assertEqual((code,denial),(400,b"DENIED"))
                code,_,denial=asyncio.run(call("POST","/v1/content",_pack(body),ctype=b"application/json"))
                self.assertEqual((code,denial),(400,b"DENIED"))
                for canary in (CANARY,ADDRESS,STREET,body["card_id"],body["loan_id"],
                               data["card"]["s12_front"]["content_b64"]):
                    self.assertNotIn(canary.encode(),compact)
                    self.assertNotIn(canary.encode(),raw)
                    self.assertNotIn(canary.encode(),raw2)
                    self.assertNotIn(canary,output.getvalue())
                    for table in ("b62_nonces","b62_domain_requests"):
                        self.assertNotIn(canary,str(self.f.db.execute("SELECT * FROM "+table).fetchall()))
        finally:
            root.removeHandler(handler)
        retry = client.prepare("cards.s12",body,request_id=msg["request_id"],operation_id=msg["operation_id"])
        self.assertEqual(client.open(client.wire(retry),retry)["s12_front"],data["card"]["s12_front"])
        self.rejected(client,"cards.s12",dict(body,projection_revision=2),
                      request_id=msg["request_id"],operation_id=msg["operation_id"])


class MigrationTests(unittest.TestCase):
    def test_014_to_015_atomic_and_no_legacy_adoption(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=sqlite3.connect(Path(tmp)/"upgrade.sqlite3",isolation_level=None)
            try:
                initialize_fresh(db,generate("small"),target=14)
                f=c64.Setup(db)
                data,_,_=f.digital(claimed=False)
                f.claim(f.evidence(f.body(data)))
                ready,_,_=f.digital(index=2,claimed=False)
                saved_proofs=db.execute("SELECT payload FROM test_c16_proofs").fetchall()
                # Fixture-only evidence tables are NOT part of the production
                # schema. Keep the actual C16/C64 records and remove helpers.
                for table in ("test_c16_events","test_c16_proofs","test_c16_loans"):
                    db.execute("DROP TABLE "+table)
                before=db.execute("SELECT * FROM schema_migrations").fetchall()
                loans=db.execute("SELECT * FROM c64_loans").fetchall()
                scripts=_scripts()
                # Explicitly corrupt migration 015, not the new final 016.
                broken = scripts[:14]+(scripts[14]+b"CREATE TABLE broken(;\n",)+scripts[15:]
                with patch("portal.storage._scripts",return_value=broken):
                    with self.assertRaises(sqlite3.OperationalError):
                        _migrate(db,fresh=False,target=15)
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],14)
                self.assertIsNone(db.execute("SELECT name FROM sqlite_schema WHERE name='c17_material'").fetchone())
                _migrate(db,fresh=False,target=15)
                _validate(db,scripts,15,full=True)
                self.assertEqual(db.execute("SELECT * FROM schema_migrations WHERE version<=14").fetchall(),before)
                self.assertEqual(db.execute("SELECT * FROM c64_loans").fetchall(),loans)
                self.assertEqual(db.execute("SELECT count(*) FROM c17_material").fetchone()[0],0)
                # Re-establish only the synthetic C16 projection proof after
                # migration. No actual C17 material/approval may be invented.
                db.execute("CREATE TABLE test_c16_proofs(payload BLOB PRIMARY KEY)")
                db.executemany("INSERT INTO test_c16_proofs VALUES (?)",saved_proofs)
                f.api=ProtectedCardDelivery(db,f.accounts(db),authority=f.source,
                                            stream_id=f.pstream,clock=f.clock)
                states=db.execute("SELECT * FROM c64_reservations ORDER BY card_id").fetchall()
                events=db.execute("SELECT * FROM events ORDER BY event_id").fetchall()
                self.assertEqual(f.available(),{"cards":[]})
                with self.assertRaises(AccessDenied):
                    f.claim(f.evidence(f.body(ready)))
                self.assertEqual(db.execute("SELECT * FROM c64_reservations ORDER BY card_id").fetchall(),states)
                self.assertEqual(db.execute("SELECT * FROM c64_loans").fetchall(),loans)
                self.assertEqual(db.execute("SELECT * FROM events ORDER BY event_id").fetchall(),events)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
