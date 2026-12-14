"""C18 synthetic regression: no real user, Desktop listener or production proof."""
import sqlite3
import tempfile
import threading
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import test_portal_card_assignments as c16
import test_portal_card_delivery as c17
from portal import content_profile as profile
from portal.access_policy import AccessDenied, AccessPolicy, emergency_stopped
from portal.account_administration import AccountCommand, EmergencyStopCommand
from portal.card_assignments import _load
from portal.content_transport import Route
from portal.session_security import IDLE
from portal.fixtures import fixture_id, generate
from portal.storage import initialize_fresh, _migrate, _validate, _scripts, MIGRATIONS

TABLES = ("c64_reservations", "c64_loans", "c64_receipts", "c64_outbox",
          "c64_stream", "c64_closures", "c64_commands", "assignments",
          "events", "c16_projections", "c16_receipts", "c16_source",
          "c17_material", "c18_return_receipts", "c18_emergency_stop")


class RevocationExpiryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = c16.Fixture()
        self.addCleanup(self.fixture.close)
        self.f = c17.Setup(self.fixture.db, clock=self.fixture.clock)
        self.bind()

    def bind(self):
        self.fixture.transport._b11._authority = self.f.api
        self.fixture.transport._routes = self.f.api.routes()

    def restart(self):
        self.fixture.restart()
        self.f.db = self.fixture.db
        self.f.source = c16.SyntheticAuthority(self.f, self.f.db)
        self.f.api = self.f.service(self.f.db, self.f.source)
        self.bind()

    def stage(self, index=1):
        data = self.f.projection(index=index)
        data["card"]["base"]["last_completed_date"] = None
        self.f.ingest("card.projection.upsert", data)
        self.f.ingest("reservation.grant", {k:data[k] for k in (
            "card_id","generation","handover_id","card_revision","projection_revision")})
        return data

    def digital(self, index=1, client=None):
        data = self.stage(index)
        client = client or c16.Client(self.fixture).login()
        claim = client.send("cards.claim", self.f.body(data))
        self.assertIn("loan_id", claim)
        return client, data, self.f.request(data, claim["loan_id"])

    def snapshot(self, *, journal=False):
        tables = TABLES + (("b62_nonces","b62_domain_requests") if journal else ())
        return {t:self.f.db.execute("SELECT * FROM "+t+" ORDER BY rowid").fetchall() for t in tables}

    def reject(self, client, op, payload, **kw):
        msg = client.prepare(op,payload,**kw)
        reply = client.wire(msg)
        self.assertNotIn(c17.ADDRESS, reply.body)
        self.assertNotIn(c17.CANARY, reply.body)
        if reply.encrypted:
            result = client.open(reply,msg)
            self.assertEqual(result["status"],"rejected")
            self.assertEqual(result["error"]["message"],"Denied")
        else:
            self.assertEqual((reply.status,reply.body),(400,"DENIED"))

    @staticmethod
    def returning(binding, **kw):
        return dict(binding,idempotency_key=str(uuid4()),**kw)

    def test_offline_active_loan_and_exact_eight_hour_cap(self):
        client, data, binding = self.digital()
        ready = self.stage(2)
        original = self.f.source.projection_freshness
        issued = self.fixture.clock()-timedelta(hours=8)+timedelta(seconds=1)
        later = self.fixture.clock()+timedelta(hours=24)
        def cached(raw):
            return replace(original(raw),issued_at=issued,expires_at=later)
        before = self.snapshot()
        with patch.object(self.f.source,"verify_desktop",side_effect=AssertionError("Desktop offline")), \
             patch.object(self.f.source,"projection_freshness",side_effect=cached):
            self.assertEqual(client.send("cards.mine",{})["assignments"][0]["loan_id"],binding["loan_id"])
            self.assertEqual(client.send("cards.detail",binding)["addresses"][0]["label"],c17.ADDRESS)
            self.assertEqual(client.send("cards.s12",binding)["s12_front"],data["card"]["s12_front"])
            self.assertEqual(client.send("cards.available",{})["cards"][0]["card_id"],ready["card_id"])
            self.fixture.advance(1)
            for op, body in (("cards.mine",{}),("cards.detail",binding),("cards.s12",binding),
                             ("cards.claim",self.f.body(ready)),("loans.return",self.returning(binding,complete=False))):
                self.reject(client,op,body)
            self.assertEqual(client.send("cards.available",{}),{"cards":[]})
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.f.db.execute("SELECT state FROM c64_reservations ORDER BY state").fetchall(),
                         [("digital_issued",),("digital_ready",)])
        self.assertEqual(self.f.db.execute("SELECT active FROM c64_loans").fetchall(),[(1,)])

    def test_attested_clock_skew_bound_and_missing_proof(self):
        client, _, binding = self.digital()
        original = self.f.source.projection_freshness
        for skew in (-60,60,-61,61,None,float("nan")):
            with self.subTest(skew=skew), patch.object(self.f.source,"projection_freshness",
                    side_effect=lambda raw:replace(original(raw),clock_skew_seconds=skew)):
                if skew in (-60,60):
                    self.assertIn("addresses",client.send("cards.detail",binding))
                else:
                    self.reject(client,"cards.detail",binding)
        with patch.object(self.f.source,"projection_freshness",
                          side_effect=lambda raw:replace(original(raw),verified=False)):
            self.reject(client,"cards.s12",binding)

    def test_return_default_completion_and_exact_retry_never_release(self):
        client, data, binding = self.digital()
        body = self.returning(binding)
        message = client.prepare("loans.return",body)
        result = client.open(client.wire(message),message)
        self.assertEqual(result,dict(loan_id=binding["loan_id"],card_id=data["card_id"],
                                    generation=1,loan_revision=2,cycle_revision=1,closed=True))
        event = self.f.outgoing()[-1]
        self.assertEqual(event["event_type"],"digital.return")
        self.assertTrue(event["payload"]["complete"])
        self.assertEqual(event["payload"]["completion_date"],self.fixture.clock().date().isoformat())
        self.assertIn("completion_id",event["payload"])
        before = self.snapshot()
        self.assertEqual(client.send("loans.return",body,request_id=message["request_id"],
                                     operation_id=message["operation_id"]),result)
        self.reject(client,"loans.return",dict(body,complete=False),request_id=message["request_id"],
                    operation_id=message["operation_id"])
        self.reject(client,"loans.return",self.returning(binding,complete=False))
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(client.send("cards.mine",{}),{"assignments":[]})
        self.assertEqual(client.send("cards.available",{}),{"cards":[]})
        for op, payload in (("cards.detail",binding),("cards.s12",binding),("cards.claim",self.f.body(data))):
            self.reject(client,op,payload)
        self.assertEqual(self.f.db.execute("SELECT state FROM c64_reservations").fetchall(),
                         [("digital_return_pending",)])
        self.assertEqual(self.fixture.count("c17_material"),0)
        # Later D revoke acknowledges the same already closed loan, no second return.
        raw = self.f.revoke(data,binding["loan_id"])
        with self.f.tx():
            self.assertTrue(self.f.api.ingest_desktop(raw))
            self.assertFalse(self.f.api.ingest_desktop(raw))
        self.assertEqual(self.f.outgoing()[-1]["payload"]["status"],"already_closed")
        self.assertEqual(sum(e["event_type"]=="digital.return" for e in self.f.outgoing()),1)

    def test_return_without_completion_and_physical_denied_without_mutation(self):
        client, data, binding = self.digital()
        physical = self.f.projection(physical=True,index=2)
        self.f.ingest("physical.loan.project",physical)
        physical_binding = self.f.request(physical,physical["loan_id"])
        before = self.snapshot(journal=True)
        for complete in (False,True):
            self.reject(client,"loans.return",self.returning(physical_binding,complete=complete))
        self.reject(client,"loans.return",self.returning(binding,complete=True,
                    completion_date=(self.fixture.clock().date()+timedelta(days=1)).isoformat()))
        self.assertEqual(self.snapshot(journal=True),before)
        result = client.send("loans.return",self.returning(binding,complete=False))
        self.assertTrue(result["closed"])
        payload = self.f.outgoing()[-1]["payload"]
        self.assertFalse(payload["complete"])
        self.assertNotIn("completion_id",payload)
        self.assertNotIn("completion_date",payload)
        self.assertIn("addresses",client.send("cards.detail",physical_binding))

    def test_original_return_proof_expires_during_callback_and_seal(self):
        client, _, binding = self.digital()
        original = self.f.source.projection_freshness
        body = self.returning(binding,complete=False)
        for during_seal in (False,True):
            calls, sealed = [], []
            expiry = self.fixture.clock()+timedelta(seconds=5)
            response = self.fixture.transport._response
            def short(raw):
                calls.append(raw)
                proof = original(raw)
                if len(calls)==1:
                    return replace(proof,expires_at=expiry)
                if len(calls)==2 and not during_seal:
                    self.fixture.advance(5)
                return proof
            def slow(*args,**kw):
                reply = response(*args,**kw)
                if during_seal and not sealed:
                    sealed.append(True)
                    self.assertEqual(self.f.db.execute("SELECT active FROM c64_loans").fetchall(),[(0,)])
                    self.fixture.advance(5)
                return reply
            before = self.snapshot(journal=True)
            with self.subTest(during_seal=during_seal), \
                 patch.object(self.f.source,"projection_freshness",side_effect=short), \
                 patch.object(self.fixture.transport,"_response",side_effect=slow):
                self.reject(client,"loans.return",body)
            self.assertGreaterEqual(len(calls),2)
            if during_seal:
                self.assertEqual(sealed,[True])
            self.assertEqual(self.snapshot(journal=True),before)
        self.assertIn("addresses",client.send("cards.detail",binding))

    def test_claim_retry_original_deadline_after_seal(self):
        data = self.stage()
        client = c16.Client(self.fixture).login()
        body = self.f.body(data)
        message = client.prepare("cards.claim",body)
        claimed = client.open(client.wire(message),message)
        self.assertIn("loan_id",claimed)
        original = self.f.source.projection_freshness
        response = self.fixture.transport._response
        expiry = self.fixture.clock()+timedelta(seconds=5)
        sealed = []
        def short(raw):
            return replace(original(raw),expires_at=expiry)
        def slow(*args,**kw):
            reply = response(*args,**kw)
            if not sealed:
                sealed.append(True)
                self.fixture.advance(5)
            return reply
        before = self.snapshot(journal=True)
        with patch.object(self.f.source,"projection_freshness",side_effect=short), \
             patch.object(self.fixture.transport,"_response",side_effect=slow):
            self.reject(client,"cards.claim",body,request_id=message["request_id"],
                        operation_id=message["operation_id"])
        self.assertEqual(sealed,[True])
        self.assertEqual(self.snapshot(journal=True),before)
        self.assertEqual(client.send("cards.claim",body,request_id=message["request_id"],
                                     operation_id=message["operation_id"]),claimed)

    def test_revoke_fence_duplicate_delayed_and_restart_repair(self):
        client, data, binding = self.digital()
        with self.f.tx():
            self.f.api.ingest_desktop(self.f.fence(data))
        self.assertEqual(self.f.outgoing()[-1]["payload"]["status"],"active_loan")
        self.assertIn("addresses",client.send("cards.detail",binding))
        stale = self.f.event("projection.invalidate",dict(
            projection_version="1.0.0",card_id=data["card_id"],scope=data["scope"],
            generation=data["generation"],handover_id=data["handover_id"],
            previous_projection_revision=1,projection_revision=2,reason="card_changed"))
        raw = self.f.revoke(data,binding["loan_id"])
        with self.f.tx():
            self.assertTrue(self.f.api.ingest_desktop(raw))
            before = self.snapshot()
            self.assertFalse(self.f.api.ingest_desktop(raw))
            with self.assertRaises(AccessDenied):
                self.f.api.ingest_desktop(stale)
            self.assertEqual(self.snapshot(),before)
        for op in ("cards.detail","cards.s12"):
            self.reject(client,op,binding)
        self.restart()
        restarted = c16.Client(self.fixture).login()
        self.assertEqual(restarted.send("cards.mine",{}),{"assignments":[]})
        self.reject(restarted,"cards.detail",binding)
        self.reject(restarted,"cards.s12",binding)
        self.reject(restarted,"cards.claim",self.f.body(data))
        # Simulated epoch change, NOT a production re-pair/restore implementation.
        self.f.e = str(uuid4())
        self.f.db.execute("UPDATE instance SET epoch_id=?",(self.f.e,))
        with self.assertRaises(AccessDenied):
            self.f.ingest("card.projection.upsert",data)
        # D21-R1: prior-epoch journal is now quarantined, including reads.
        with self.assertRaises(AccessDenied):
            self.f.read()
        self.assertEqual(self.f.db.execute("SELECT state FROM c64_reservations").fetchall(),
                         [("digital_return_pending",)])

    def test_concurrent_revoke_return_and_claim_one_closure(self):
        _, data, binding = self.digital()
        raw = self.f.revoke(data,binding["loan_id"])
        returned = replace(self.f.evidence(self.returning(binding,complete=False)),operation="loans.return")
        claim = self.f.evidence(self.f.body(data))
        barrier = threading.Barrier(3)
        results, errors = {}, []
        def worker(kind):
            db = self.fixture.connect()
            try:
                api = self.f.service(db,c16.SyntheticAuthority(self.f,db))
                policy = AccessPolicy(db,api,clock=self.f.clock)
                barrier.wait(5)
                with self.f.tx(db):
                    if kind=="revoke":
                        results[kind] = api.ingest_desktop(raw)
                    elif kind=="return":
                        results[kind] = api.return_loan(policy,self.f.session(),returned)
                    else:
                        results[kind] = api.claim(policy,self.f.session(other=True),claim)
            except AccessDenied:
                results[kind] = "denied"
            except BaseException as exc:
                errors.append(exc)
            finally:
                db.close()
        threads = [threading.Thread(target=worker,args=(kind,)) for kind in ("revoke","return","claim")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(12)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(errors,[])
        self.assertTrue(results["revoke"])
        self.assertEqual(results["claim"],"denied")
        self.assertTrue(results["return"]=="denied" or results["return"]["closed"])
        self.assertEqual(sum(e["event_type"]=="digital.return" for e in self.f.outgoing()),1)
        self.assertEqual(self.f.db.execute("SELECT active,loan_revision FROM c64_loans").fetchall(),[(0,2)])
        self.assertEqual(self.f.db.execute("SELECT state FROM c64_reservations").fetchall(),
                         [("digital_return_pending",)])

    def test_rollback_between_closure_and_receipt(self):
        client, _, binding = self.digital()
        before = self.snapshot(journal=True)
        self.f.db.execute("""CREATE TEMP TRIGGER c18_test_fail BEFORE INSERT ON c18_return_receipts
            BEGIN SELECT RAISE(ABORT,'synthetic rollback'); END""")
        try:
            self.reject(client,"loans.return",self.returning(binding,complete=False))
        finally:
            self.f.db.execute("DROP TRIGGER c18_test_fail")
        self.assertEqual(self.snapshot(journal=True),before)
        self.assertIn("addresses",client.send("cards.detail",binding))

    def admin(self):
        a,p = (fixture_id(k,3) for k in ("account","publisher"))
        with self.f.tx():
            self.f.api._accounts.apply(AccountCommand("create",a,p,0,1))
            self.f.api._accounts.apply(AccountCommand("snapshot",a,p,1,1,role="administrator",
                                                       group_id=self.f.g,enabled=True))
        return a

    def test_account_disable_new_revision_and_local_admin_deny(self):
        client, _, binding = self.digital()
        accounts = self.f.api._accounts
        with self.f.tx():
            accounts.apply(AccountCommand("disable",self.f.a,self.f.pub,1,2))
        for op, payload in (("cards.mine",{}),("cards.available",{}),("cards.detail",binding),("cards.s12",binding)):
            self.reject(client,op,payload)
        with self.f.tx():
            accounts.apply(AccountCommand("reactivate",self.f.a,self.f.pub,2,3,role="publisher",
                                            group_id=self.f.g,enabled=True))
        with self.assertRaises(AccessDenied):
            self.f.read(session=self.f.session(auth_revision=3))
        admin = self.admin()
        valid = AccountCommand("local_deny",self.f.a,self.f.pub,3,3,
                               actor_account_id=admin,actor_auth_revision=1)
        self.f.valid_freshness = False
        with self.f.tx():
            with self.assertRaises(AccessDenied):
                accounts.apply(valid)
            accounts._verify_local = lambda c,i,e: True
            with self.assertRaises(AccessDenied):
                accounts.apply(replace(valid,actor_account_id=self.f.a,actor_auth_revision=3))
            with self.assertRaises(AccessDenied):
                accounts.apply(replace(valid,actor_auth_revision=2))
            self.assertTrue(accounts.apply(valid).local_deny)
            state = accounts.apply(AccountCommand("snapshot",self.f.a,self.f.pub,3,4,role="publisher",
                                                   group_id=self.f.g,enabled=True))
            self.assertTrue(state.local_deny)
            self.assertFalse(state.enabled)
        self.f.valid_freshness = True
        self.assertEqual(self.f.db.execute("SELECT active FROM c64_loans").fetchall(),[(1,)])
        self.assertEqual(self.f.db.execute("SELECT state FROM c64_reservations").fetchall(),[("digital_issued",)])

    def test_r1_original_idle_crossed_during_seal_rolls_back(self):
        data = self.stage()
        client = c16.Client(self.fixture).login()
        db = self.f.db
        before_idle, before_absolute = db.execute(
            "SELECT idle_until,absolute_until FROM temp.b11_sessions WHERE session_id=?",
            (client.session,)).fetchone()
        self.fixture.advance(IDLE-1)
        before = self.snapshot(journal=True)
        sealed = []
        response = self.fixture.transport._response
        def slow(*args,**kw):
            reply = response(*args,**kw)
            if not sealed:
                # The handler completed, including tentative mutation and
                # session renewal, while the original idle cap was still live.
                self.assertEqual(db.execute("SELECT active FROM c64_loans").fetchall(),[(1,)])
                tentative, absolute = db.execute(
                    "SELECT idle_until,absolute_until FROM temp.b11_sessions WHERE session_id=?",
                    (client.session,)).fetchone()
                self.assertGreater(tentative,before_idle)
                self.assertEqual(absolute,before_absolute)
                self.assertLess(self.fixture.mono,before_idle)
                sealed.append(True)
                self.fixture.advance(1)
            return reply
        with patch.object(self.fixture.transport,"_response",side_effect=slow):
            self.reject(client,"cards.claim",self.f.body(data))
        self.assertEqual(sealed,[True])
        self.assertEqual(self.fixture.mono,before_idle)
        # Separate denial cleanup is allowed to prune an expired TEMP session;
        # it must not retain the tentative new idle deadline.
        row = db.execute("SELECT idle_until,absolute_until FROM temp.b11_sessions WHERE session_id=?",
                         (client.session,)).fetchone()
        self.assertIn(row,(None,(before_idle,before_absolute)))
        self.assertEqual(self.snapshot(journal=True),before)
        self.reject(client,"cards.claim",self.f.body(data))
        fresh = c16.Client(self.fixture).login()
        self.assertIn("loan_id",fresh.send("cards.claim",self.f.body(data)))

    def test_r1_successful_seal_renews_idle_for_next_operation(self):
        data = self.stage()
        client = c16.Client(self.fixture).login()
        before_idle, before_absolute = self.f.db.execute(
            "SELECT idle_until,absolute_until FROM temp.b11_sessions WHERE session_id=?",
            (client.session,)).fetchone()
        self.fixture.advance(IDLE-2)
        response = self.fixture.transport._response
        def slow(*args,**kw):
            reply = response(*args,**kw)
            self.fixture.advance(1)
            return reply
        with patch.object(self.fixture.transport,"_response",side_effect=slow):
            result = client.send("cards.claim",self.f.body(data))
        self.assertIn("loan_id",result)
        new_idle, absolute = self.f.db.execute(
            "SELECT idle_until,absolute_until FROM temp.b11_sessions WHERE session_id=?",
            (client.session,)).fetchone()
        self.assertEqual(absolute,before_absolute)
        self.assertGreater(new_idle,before_idle)
        self.fixture.advance(2)
        self.assertGreater(self.fixture.mono,before_idle)
        self.assertEqual(client.send("cards.mine",{})["assignments"][0]["loan_id"],result["loan_id"])

    def test_r1_ingest_original_proofs_survive_receipt_and_high_water(self):
        # Keep the event proof long-lived. Expire exactly one independent
        # original proof at the final SQL write, not during verification.
        for index, short_kind in enumerate(("account","front","wire","grant_first","grant_second"),1):
            with self.subTest(short_kind=short_kind):
                expiry = self.fixture.clock()+timedelta(seconds=5)
                original_auth = self.f.api._accounts.authorization
                original_front = self.f.source.verify_front
                original_projection = self.f.source.projection_freshness
                auth_calls, projection_calls, writes = [], [], []
                def auth(account):
                    result = original_auth(account)
                    auth_calls.append(account)
                    if short_kind=="account" and len(auth_calls)==1:
                        return replace(result,freshness=replace(result.freshness,expires_at=expiry))
                    return result
                def front(raw):
                    result = original_front(raw)
                    return replace(result,freshness=replace(result.freshness,expires_at=expiry)) if short_kind=="front" else result
                def projection(raw):
                    result = original_projection(raw)
                    projection_calls.append(raw)
                    short = (short_kind=="grant_first" and len(projection_calls)==1
                             or short_kind=="grant_second" and len(projection_calls)==2)
                    return replace(result,expires_at=expiry) if short else result
                if short_kind.startswith("grant"):
                    data = self.f.projection(index=index)
                    self.f.ingest("card.projection.upsert",data)
                    raw = self.f.event("reservation.grant",{k:data[k] for k in (
                        "card_id","generation","handover_id","card_revision","projection_revision")})
                else:
                    data = self.f.projection(physical=True,index=index)
                    if short_kind=="wire":
                        data["expires_at"] = expiry.isoformat().replace("+00:00","Z")
                    raw = self.f.event("physical.loan.project",data)
                before = self.snapshot()
                def trace(sql):
                    if sql.lstrip().startswith("INSERT INTO c16_source") and not writes:
                        writes.append(sql)
                        self.fixture.advance(5)
                with patch.object(self.f.api._accounts,"authorization",side_effect=auth), \
                     patch.object(self.f.source,"verify_front",side_effect=front), \
                     patch.object(self.f.source,"projection_freshness",side_effect=projection), self.f.tx():
                    self.f.db.set_trace_callback(trace)
                    try:
                        with self.assertRaises(AccessDenied):
                            self.f.api.ingest_desktop(raw)
                    finally:
                        self.f.db.set_trace_callback(None)
                    self.assertEqual(len(writes),1)
                    self.assertEqual(self.snapshot(),before)
                self.assertEqual(self.snapshot(),before)

    def test_r1_ingest_batch_guard_preserves_original_approval(self):
        raw = self.f.event("card.projection.upsert",self.f.projection())
        expiry = self.fixture.clock()+timedelta(seconds=5)
        original = self.f.source.verify_front
        def short(raw):
            result = original(raw)
            return replace(result,freshness=replace(result.freshness,expires_at=expiry))
        before = self.snapshot()
        checks = []
        with patch.object(self.f.source,"verify_front",side_effect=short):
            with self.assertRaises(AccessDenied), self.f.tx():
                self.assertTrue(self.f.api.ingest_desktop(raw,final_checks=checks))
                self.assertEqual(len(checks),1)
                self.assertEqual(self.fixture.count("c17_material"),1)
                self.fixture.advance(5)
                checks[0]()
        self.assertEqual(self.snapshot(),before)

    def test_r1_available_earlier_card_expires_during_later_final_guard(self):
        cards = sorted((self.stage()["card_id"],self.stage(2)["card_id"]))
        client = c16.Client(self.fixture).login()
        expiry = self.fixture.clock()+timedelta(seconds=5)
        original = self.f.source.projection_freshness
        readiness = self.f.api._claim_readiness
        calls = {card:0 for card in cards}
        def projection(raw):
            proof = original(raw)
            return replace(proof,expires_at=expiry) if _load(raw)["card_id"]==cards[0] else proof
        def ready(policy,session,actor,proof,data,loan,date):
            guard = readiness(policy,session,actor,proof,data,loan,date)
            card = data["card_id"]
            def later(claimed):
                calls[card] += 1
                # Selection, immediate final check, then post-seal check.
                # The first card has already passed its post-seal guard.
                if card==cards[1] and calls[card]==3:
                    self.assertEqual(calls[cards[0]],3)
                    self.fixture.advance(5)
                return guard(claimed)
            return later
        before = self.snapshot(journal=True)
        with patch.object(self.f.source,"projection_freshness",side_effect=projection), \
             patch.object(self.f.api,"_claim_readiness",side_effect=ready):
            self.reject(client,"cards.available",{})
        self.assertEqual(calls,{card:3 for card in cards})
        self.assertEqual(self.snapshot(journal=True),before)
        self.assertEqual(len(client.send("cards.available",{})["cards"]),2)

    def test_r1_claim_index_proof_expires_during_sealing(self):
        data = self.stage()
        client = c16.Client(self.fixture).login()
        expiry = self.fixture.clock()+timedelta(seconds=5)
        original = self.f.source.projection_freshness
        response = self.fixture.transport._response
        calls, sealed = [], []
        def projection(raw):
            calls.append(raw)
            proof = original(raw)
            # Original index proof, not the initial ready-candidate proof.
            return replace(proof,expires_at=expiry) if len(calls)==2 else proof
        def slow(*args,**kw):
            reply = response(*args,**kw)
            if not sealed:
                self.assertEqual(self.f.db.execute("SELECT active FROM c64_loans").fetchall(),[(1,)])
                sealed.append(True)
                self.fixture.advance(5)
            return reply
        before = self.snapshot(journal=True)
        with patch.object(self.f.source,"projection_freshness",side_effect=projection), \
             patch.object(self.fixture.transport,"_response",side_effect=slow):
            self.reject(client,"cards.claim",self.f.body(data))
        self.assertGreaterEqual(len(calls),3)
        self.assertEqual(sealed,[True])
        self.assertEqual(self.snapshot(journal=True),before)
        self.assertIn("loan_id",client.send("cards.claim",self.f.body(data)))

    def test_r1_combined_commit_gate_after_domain_guard(self):
        # Exercise the last B62 clock sample even when the domain guard
        # itself returned successfully and the B11 cap remains valid.
        client, _, binding = self.digital()
        original = self.f.source.projection_freshness
        route = self.fixture.transport._routes["cards.detail"]
        expiry = self.fixture.clock()+timedelta(seconds=5)
        calls, passed = [], []
        def projection(raw):
            calls.append(raw)
            proof = original(raw)
            return replace(proof,expires_at=expiry) if len(calls)==1 else proof
        def handler(*args):
            result = route.handler(*args)
            def final():
                deadline = result.final_check()
                self.assertEqual(deadline,expiry)
                passed.append(True)
                self.fixture.advance(5)
                return deadline
            return replace(result,final_check=final)
        before = self.snapshot(journal=True)
        with patch.object(self.f.source,"projection_freshness",side_effect=projection), \
             patch.dict(self.fixture.transport._routes,{"cards.detail":Route(route.validate,handler,route.retry)}):
            self.reject(client,"cards.detail",binding)
        self.assertEqual(passed,[True])
        self.assertEqual(self.snapshot(journal=True),before)
        self.assertIn("addresses",client.send("cards.detail",binding))

    def test_r1_final_utc_sample_retains_b62_clock_rollback_latch(self):
        client, _, binding = self.digital()
        transport = self.fixture.transport
        route = transport._routes["cards.detail"]
        original_deadline = transport._check_message_deadline
        passed, rollback = [], []
        def handler(*args):
            result = route.handler(*args)
            def final():
                deadline = result.final_check()
                passed.append(True)
                return deadline
            return replace(result,final_check=final)
        def last_message(message):
            keys = original_deadline(message)
            if passed and not rollback:
                # The last ordinary message check has already succeeded.
                rollback.append(True)
                self.fixture.utc -= timedelta(seconds=1)
            return keys
        before = self.snapshot(journal=True)
        with patch.dict(transport._routes,{"cards.detail":Route(route.validate,handler,route.retry)}), \
             patch.object(transport,"_check_message_deadline",side_effect=last_message):
            self.reject(client,"cards.detail",binding)
        self.assertEqual(passed,[True])
        self.assertEqual(rollback,[True])
        self.assertTrue(transport._clock_failed)
        self.assertEqual(self.snapshot(journal=True),before)

    def test_r1_return_retry_original_actor_proof_and_neutral_physical(self):
        client, _, binding = self.digital()
        physical = self.f.projection(physical=True,index=2)
        self.f.ingest("physical.loan.project",physical)
        physical_binding = self.f.request(physical,physical["loan_id"])
        before = self.snapshot(journal=True)
        errors = []
        for candidate in (physical_binding,dict(physical_binding,card_id=str(uuid4()),loan_id=str(uuid4())),
                          dict(physical_binding,generation=1)):
            msg = client.prepare("loans.return",self.returning(candidate,complete=True))
            reply = client.wire(msg)
            self.assertTrue(reply.encrypted)
            result = client.open(reply,msg)
            self.assertEqual(result["status"],"rejected")
            error = dict(result["error"])
            self.assertEqual(error.pop("correlation_id"),msg["request_id"])
            errors.append(error)
        self.assertEqual(errors,[{"code":"DENIED","message":"Denied","retryable":False}]*3)
        self.assertEqual(self.snapshot(journal=True),before)
        body = self.returning(binding,complete=False)
        msg = client.prepare("loans.return",body)
        self.assertTrue(client.open(client.wire(msg),msg)["closed"])
        original = self.f.api._accounts.authorization
        response = self.fixture.transport._response
        expiry = self.fixture.clock()+timedelta(seconds=5)
        calls, sealed = [], []
        def auth(account):
            result = original(account)
            calls.append(account)
            # B11 checks twice; the return retry then obtains its own proof.
            return replace(result,freshness=replace(result.freshness,expires_at=expiry)) if len(calls)==3 else result
        def slow(*args,**kw):
            reply = response(*args,**kw)
            if not sealed:
                sealed.append(True)
                self.fixture.advance(5)
            return reply
        before = self.snapshot(journal=True)
        with patch.object(self.f.api._accounts,"authorization",side_effect=auth), \
             patch.object(self.fixture.transport,"_response",side_effect=slow):
            self.reject(client,"loans.return",body,request_id=msg["request_id"],operation_id=msg["operation_id"])
        self.assertGreaterEqual(len(calls),3)
        self.assertEqual(sealed,[True])
        self.assertEqual(self.snapshot(journal=True),before)
        self.assertTrue(client.send("loans.return",body,request_id=msg["request_id"],
                                    operation_id=msg["operation_id"])["closed"])

    def test_installation_emergency_stop_offline_and_durable(self):
        client, data, binding = self.digital()
        self.stage(2)
        admin = self.admin()
        accounts = self.f.api._accounts
        command = EmergencyStopCommand(str(uuid4()),admin,1)
        self.f.valid_freshness = False
        before = self.snapshot()
        with self.f.tx():
            with self.assertRaises(AccessDenied):
                accounts.activate_emergency_stop(command)
            accounts._verify_local_stop = lambda c,i,e: True
            with self.assertRaises(AccessDenied):
                accounts.activate_emergency_stop(replace(command,actor_account_id=self.f.a))
            with self.assertRaises(AccessDenied):
                accounts.activate_emergency_stop(replace(command,actor_auth_revision=2))
            self.assertEqual(self.snapshot(),before)
            accounts.activate_emergency_stop(command)
            accounts.activate_emergency_stop(command)
            self.assertTrue(emergency_stopped(self.f.db))
        self.f.valid_freshness = True
        for op,payload in (("cards.mine",{}),("cards.available",{}),("cards.detail",binding),
                           ("cards.s12",binding),("cards.claim",self.f.body(data))):
            self.reject(client,op,payload)
        self.restart()
        restarted = c16.Client(self.fixture)
        restarted.begin()
        before_sessions = self.f.db.execute("SELECT * FROM temp.b11_sessions").fetchall()
        before_bindings = self.f.db.execute("SELECT * FROM temp.b62_bindings").fetchall()
        before_proofs = self.f.db.execute("SELECT * FROM test_proofs").fetchall()
        message = restarted.prepare("auth.complete",{"assertion":"SYNTHETIC_ASSERTION_CANARY"})
        reply = restarted.wire(message)
        self.assertIsNone(reply.cookie)
        self.assertEqual(restarted.open(reply,message),{
            "status":"rejected","error":{"code":"DENIED","message":"Denied","retryable":False,
                                         "correlation_id":message["request_id"]}})
        self.assertEqual(self.f.db.execute("SELECT * FROM temp.b11_sessions").fetchall(),before_sessions)
        self.assertEqual(self.f.db.execute("SELECT * FROM temp.b62_bindings").fetchall(),before_bindings)
        self.assertEqual(self.f.db.execute("SELECT * FROM test_proofs").fetchall(),before_proofs)
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM temp.b11_sessions WHERE kind='authenticated'").fetchone(),(0,))
        with self.f.tx():
            self.f.api._accounts.apply(AccountCommand("snapshot",self.f.a,self.f.pub,1,2,
                                                        role="publisher",group_id=self.f.g,enabled=True))
            self.assertTrue(emergency_stopped(self.f.db))
            self.assertIsNone(self.f.api.authorization(self.f.a))
        self.f.e = str(uuid4())
        self.f.db.execute("UPDATE instance SET epoch_id=?",(self.f.e,))
        with self.f.tx():
            self.assertTrue(emergency_stopped(self.f.db))
            self.assertIsNone(self.f.api.authorization(self.f.a))
        after = self.snapshot()
        for table in TABLES:
            if table!="c18_emergency_stop":
                self.assertEqual(after[table],before[table],table)
        self.assertEqual(len(after["c18_emergency_stop"]),1)


class C18MigrationTests(unittest.TestCase):
    def test_015_016_additive_rollback_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = sqlite3.connect(Path(tmp)/"synthetic.sqlite3",isolation_level=None)
            try:
                initialize_fresh(db,generate("small"),target=15)
                before = db.execute("SELECT * FROM cards ORDER BY card_id").fetchall()
                bad = Path(tmp)/"bad016.sql"
                bad.write_bytes(MIGRATIONS[15].read_bytes()+b"CREATE TABLE accounts(id INTEGER);\n")
                with patch("portal.storage.MIGRATIONS",(*MIGRATIONS[:15],bad)):
                    with self.assertRaises(sqlite3.Error):
                        _migrate(db,fresh=False,target=16)
                self.assertEqual(db.execute("PRAGMA user_version").fetchone(),(15,))
                self.assertIsNone(db.execute("SELECT name FROM sqlite_schema WHERE name='c18_return_receipts'").fetchone())
                _migrate(db,fresh=False,target=16)
                _validate(db,_scripts(),16,full=True)
                self.assertEqual(db.execute("SELECT * FROM cards ORDER BY card_id").fetchall(),before)
                self.assertEqual(db.execute("SELECT count(*) FROM c18_return_receipts").fetchone(),(0,))
                self.assertFalse(emergency_stopped(db))
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
