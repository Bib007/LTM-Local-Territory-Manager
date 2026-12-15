"""C64 synthetic fixtures only. No actual Desktop sync or release proof."""
import hashlib
import json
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
from portal.access_policy import AccessDenied, AccessPolicy
from portal.card_assignments import _load, _pack
from portal.content_transport import Route, VerifiedEnvelope
from portal.fixtures import generate
from portal.contract_version import fixture_contract, service_day
from portal.reservations import Reservations, ClosingAckEvidence
from portal.account_administration import AccountCommand
from portal.storage import initialize_fresh, _migrate, _scripts, _validate


class Setup(c16.Setup):
    def __init__(self, db, clock=None):
        self.pstream = str(uuid4())
        super().__init__(db, clock)

    def service(self, db, source):
        return Reservations(db,self.accounts(db),authority=source,stream_id=self.pstream,clock=self.clock)

    def body(self, data, **kw):
        result = {k:data[k] for k in ("card_id","card_revision","projection_revision")}
        result.update(generation=data.get("generation",1),idempotency_key=str(uuid4()))
        result.update(kw)
        return result

    def evidence(self, body):
        raw = _pack(body)
        now = int(self.clock().timestamp())
        return VerifiedEnvelope(operation="cards.claim",body=raw,
            payload_sha256=hashlib.sha256(raw).hexdigest(),
            request_id=str(uuid4()),operation_id=str(uuid4()),
            client_id=str(uuid4()),signing_kid="test",encryption_kid="test",
            installation_id=self.i,epoch_id=self.e,session_id=str(uuid4()),auth_revision=1,
            origin="https://test.invalid",server_signing_kid="test",server_encryption_kid="test",
            nonce_id=str(uuid4()),issued_at=now,expires_at=now+30,request_hash="test",contract_version=fixture_contract(self.db))

    def claim(self, evidence, *, other=False, db=None, api=None, session=None):
        db,api = db or self.db,api or self.api
        with self.tx(db):
            return api.claim(AccessPolicy(db,api,clock=self.clock),session or self.session(other),evidence)

    def available(self):
        with self.tx():
            return self.api.available(AccessPolicy(self.db,self.api,clock=self.clock),self.session())

    def outgoing(self):
        return [_load(row[0]) for row in self.db.execute("""SELECT o.envelope FROM c64_outbox o
            JOIN events e ON e.event_id=o.event_id ORDER BY e.stream_sequence""")]

    def fence(self, data):
        return self.event("reservation.fence",{k:data[k] for k in ("card_id","generation","handover_id")})

    def revoke(self, data, loan):
        return self.event("digital.revoke",dict(card_id=data["card_id"],generation=data["generation"],
                                               loan_id=loan,reason="admin"))


class ReservationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"portal.sqlite3"
        self.db=self.connect()
        initialize_fresh(self.db,generate("small"),**({"contract_version":"2.0.0",
            "service_timezone":"Europe/Copenhagen"} if self._testMethodName == "test_v2_revoke_return_date_preserves_original_event" else {}))
        self.f=Setup(self.db)

    def connect(self):
        db=sqlite3.connect(self.path,isolation_level=None,timeout=5,check_same_thread=False)
        db.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(db.close)
        return db

    def ready(self):
        data,_,_=self.f.digital(claimed=False)
        return data

    def test_claim_receipt_index_event_and_minimization(self):
        data=self.ready()
        card=self.f.available()["cards"][0]
        self.assertEqual(set(card),set("card_id name number area boundary_simplified visit_count last_completed_date card_revision projection_revision generation".split()))
        evidence=self.f.evidence(self.f.body(data))
        result=self.f.claim(evidence)
        self.assertEqual(self.f.claim(evidence),result)
        self.assertEqual(self.f.available(),{"cards":[]})
        self.assertEqual(self.f.read()["assignments"][0]["loan_id"],result["loan_id"])
        self.assertEqual(self.f.read(self.f.session(other=True)),{"assignments":[]})
        self.assertEqual([x["event_type"] for x in self.f.outgoing()],["digital.claim"])
        with self.assertRaises(AccessDenied):
            self.f.claim(evidence,other=True)
        changed=_pack(dict(_load(evidence.body),generation=2))
        with self.assertRaises(AccessDenied):
            self.f.claim(replace(evidence,body=changed,payload_sha256=hashlib.sha256(changed).hexdigest()))
        # Deleting the read index cannot free or create a loan.
        self.db.execute("DELETE FROM assignments WHERE loan_id=?",(result["loan_id"],))
        with self.assertRaises(AccessDenied):
            self.f.claim(self.f.evidence(self.f.body(data)))
        self.assertEqual(self.db.execute("SELECT active FROM c64_loans").fetchall(),[(1,)])

    def test_no_grant_physical_stale_or_recovery_claim(self):
        data=self.f.projection()
        self.f.ingest("card.projection.upsert",data)
        self.assertEqual(self.f.available(),{"cards":[]})
        with self.assertRaises(AccessDenied):
            self.f.claim(self.f.evidence(self.f.body(data)))
        self.f.ingest("reservation.grant",{k:data[k] for k in ("card_id","generation","handover_id","card_revision","projection_revision")})
        for key in ("generation","card_revision","projection_revision"):
            with self.assertRaises(AccessDenied):
                self.f.claim(self.f.evidence(self.f.body(data,**{key:2})))
        with self.assertRaises(AccessDenied):
            self.f.claim(self.f.evidence(self.f.body(data)),session=self.f.session(kind="recovery_only"))
        physical=self.f.projection(physical=True,index=2)
        self.f.ingest("physical.loan.project",physical)
        with self.assertRaises(AccessDenied):
            self.f.claim(self.f.evidence(self.f.body(physical)))
        self.assertEqual(self.db.execute("SELECT count(*) FROM c64_loans").fetchone()[0],0)

    def test_rollback_after_index_and_original_deadline(self):
        data=self.ready()
        evidence=self.f.evidence(self.f.body(data))
        api=self.f.api
        original=api.index_digital_loan
        def fail(loan):
            original(loan)
            raise RuntimeError("test rollback")
        with patch.object(api,"index_digital_loan",side_effect=fail):
            with self.f.tx():
                with self.assertRaisesRegex(RuntimeError,"test rollback"):
                    api.claim(AccessPolicy(self.db,api,clock=self.f.clock),self.f.session(),evidence)
        self.assertEqual(self.db.execute("SELECT state FROM c64_reservations").fetchall(),[("digital_ready",)])
        for table in ("c64_loans","c64_receipts","c64_outbox","assignments","c64_stream"):
            self.assertEqual(self.db.execute("SELECT count(*) FROM "+table).fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events WHERE event_type='digital.claim'").fetchone()[0],0)
        before=self.f.now
        original_fresh=self.f.source.projection_freshness
        calls=0
        def fresh(raw):
            nonlocal calls
            calls+=1
            proof=original_fresh(raw)
            if calls==1:
                return replace(proof,expires_at=before+timedelta(seconds=1))
            if calls==3:
                self.f.now=before+timedelta(seconds=1)
            return proof
        with patch.object(self.f.source,"projection_freshness",side_effect=fresh):
            with self.assertRaises(AccessDenied):
                self.f.claim(evidence)
        self.assertEqual(self.db.execute("SELECT count(*) FROM c64_loans").fetchone()[0],0)

    def test_two_simultaneous_claims_exactly_one(self):
        data=self.ready()
        barrier=threading.Barrier(2)
        results,errors=[],[]
        def worker(other):
            try:
                db=self.connect()
                api=self.f.service(db,c16.SyntheticAuthority(self.f,db))
                evidence=self.f.evidence(self.f.body(data))
                barrier.wait(timeout=3)
                try:
                    self.f.claim(evidence,other=other,db=db,api=api)
                    results.append("won")
                except AccessDenied:
                    results.append("denied")
            except BaseException as exc:
                errors.append(exc)
        threads=[threading.Thread(target=worker,args=(other,)) for other in (False,True)]
        for t in threads:t.start()
        for t in threads:t.join(8)
        self.assertEqual(errors,[])
        self.assertCountEqual(results,["won","denied"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM c64_loans WHERE active=1").fetchone()[0],1)
        self.assertEqual(len(self.f.outgoing()),1)

    def test_fence_before_grant_and_claim_fence_race(self):
        data=self.f.projection(index=2)
        raw=self.f.fence(data)
        with self.f.tx():
            self.assertTrue(self.f.api.ingest_desktop(raw))
        with self.assertRaises(AccessDenied):
            self.f.ingest("card.projection.upsert",data)
        self.assertEqual(self.f.outgoing()[0]["payload"]["status"],"fenced")
        data=self.ready()
        fence=self.f.fence(data)
        evidence=self.f.evidence(self.f.body(data))
        barrier=threading.Barrier(2)
        results,errors=[],[]
        def worker(claim):
            try:
                db=self.connect()
                api=self.f.service(db,c16.SyntheticAuthority(self.f,db))
                barrier.wait(timeout=3)
                try:
                    if claim:self.f.claim(evidence,db=db,api=api)
                    else:
                        with self.f.tx(db):api.ingest_desktop(fence)
                    results.append("claim" if claim else "fence")
                except AccessDenied:results.append("denied")
            except BaseException as exc:errors.append(exc)
        threads=[threading.Thread(target=worker,args=(claim,)) for claim in (False,True)]
        for t in threads:t.start()
        for t in threads:t.join(8)
        self.assertEqual(errors,[])
        self.assertIn("fence",results)
        outgoing=[x for x in self.f.outgoing() if x["payload"]["card_id"]==data["card_id"]]
        result=next(x["payload"] for x in outgoing if x["event_type"]=="reservation.fence.result")
        self.assertEqual(result["status"],"active_loan" if "claim" in results else "fenced")
        self.assertEqual(self.f.available(),{"cards":[]})

    def test_revoke_pending_restart_never_releases(self):
        data=self.ready()
        evidence=self.f.evidence(self.f.body(data))
        result=self.f.claim(evidence)
        raw=self.f.revoke(data,result["loan_id"])
        with self.f.tx():self.assertTrue(self.f.api.ingest_desktop(raw))
        with self.f.tx():self.assertFalse(self.f.api.ingest_desktop(raw))
        outgoing=self.f.outgoing()
        self.assertEqual([x["event_type"] for x in outgoing],["digital.claim","digital.return","digital.revoke.result"])
        self.assertIs(outgoing[1]["payload"]["complete"],False)
        self.assertEqual(outgoing[2]["payload"]["return_event_id"],outgoing[1]["event_id"])
        db=self.connect()
        api=self.f.service(db,c16.SyntheticAuthority(self.f,db))
        self.assertEqual(self.f.read(api=api,db=db),{"assignments":[]})
        self.assertEqual(db.execute("SELECT state FROM c64_reservations").fetchall(),[("digital_return_pending",)])
        with self.assertRaises(AccessDenied):
            self.f.claim(evidence,db=db,api=api)
        with self.assertRaises(AccessDenied):
            self.f.ingest("card.projection.upsert",dict(data,generation=2,projection_revision=2))
        self.f.now+=timedelta(days=2)
        self.assertEqual(db.execute("SELECT state FROM c64_reservations").fetchall(),[("digital_return_pending",)])

    def test_v2_revoke_return_date_preserves_original_event(self):
        data=self.ready()
        result=self.f.claim(self.f.evidence(self.f.body(data)))
        raw=self.f.revoke(data,result["loan_id"])
        with self.f.tx(): self.assertTrue(self.f.api.ingest_desktop(raw))
        original=self.f.outgoing()
        returned=original[1]
        self.assertEqual(returned["contract_version"],"2.0.0")
        self.assertEqual(returned["payload"]["return_date"],service_day(self.db,self.f.now).isoformat())
        self.assertIs(returned["payload"]["complete"],False)
        self.assertNotIn("completion_id",returned["payload"])
        self.f.now+=timedelta(seconds=5)
        with self.f.tx(): self.assertFalse(self.f.api.ingest_desktop(raw))
        self.assertEqual(self.f.outgoing(),original)
        with self.f.tx(): self.assertTrue(self.f.api.ingest_desktop(self.f.revoke(data,result["loan_id"])))
        after=self.f.outgoing()
        self.assertEqual(after[:len(original)],original)
        self.assertEqual(after[-1]["payload"]["status"],"already_closed")
        self.assertEqual(after[-1]["payload"]["return_event_id"],returned["event_id"])
        self.assertEqual(self.db.execute("SELECT state FROM c64_reservations").fetchall(),
                         [("digital_return_pending",)])

    def test_exact_ack_surrender_release_and_new_generation(self):
        data=self.ready()
        result=self.f.claim(self.f.evidence(self.f.body(data)))
        with self.f.tx():self.f.api.ingest_desktop(self.f.revoke(data,result["loan_id"]))
        def ack_for(sequence):
            return dict(stream_id=self.f.pstream,security_epoch_id=self.f.e,
                        contiguous_sequence=sequence,committed_watermark=sequence,commit_id=str(uuid4()))
        closing=ack_for(3)
        with self.f.tx(),self.assertRaises(AccessDenied):
            self.f.api.surrender(data["card_id"],1,data["handover_id"],closing)
        self.db.execute("CREATE TABLE test_c64_acks(payload BLOB PRIMARY KEY)")
        def verify(raw):
            if self.db.execute("SELECT 1 FROM test_c64_acks WHERE payload=?",(raw,)).fetchone():
                return ClosingAckEvidence(self.f.i,self.f.peer,self.f.e,raw,self.f.fresh())
            return None
        self.f.source.verify_closing_ack=verify
        self.db.execute("INSERT INTO test_c64_acks VALUES (?)",(_pack(closing),))
        with self.f.tx():
            surrender=self.f.api.surrender(data["card_id"],1,data["handover_id"],closing)
        with self.f.tx():
            self.assertEqual(self.f.api.surrender(data["card_id"],1,data["handover_id"],closing),surrender)
        self.assertEqual(self.f.available(),{"cards":[]})
        ack=ack_for(surrender["stream_sequence"])
        release=dict(card_id=data["card_id"],generation=1,handover_id=data["handover_id"],
            target="in_box",proof_kind="surrender",proof_event_id=surrender["event_id"],
            closing_stream_id=ack["stream_id"],closing_watermark=ack["committed_watermark"],
            closing_commit_id=ack["commit_id"])
        raw=self.f.event("reservation.release",release)
        with self.f.tx(),self.assertRaises(AccessDenied):
            self.f.api.ingest_desktop(raw)
        self.assertEqual(self.db.execute("SELECT state FROM c64_reservations").fetchone()[0],"ownership_unresolved")
        self.db.execute("INSERT INTO test_c64_acks VALUES (?)",(_pack(ack),))
        with self.f.tx():self.assertTrue(self.f.api.ingest_desktop(raw))
        self.assertEqual(self.db.execute("SELECT state FROM c64_reservations").fetchone()[0],"in_box")
        self.assertEqual(self.f.available(),{"cards":[]})
        newer=dict(data,generation=2,projection_revision=2,handover_id=str(uuid4()))
        self.f.ingest("card.projection.upsert",newer)
        self.assertEqual(self.f.available(),{"cards":[]})
        self.f.ingest("reservation.grant",{k:newer[k] for k in ("card_id","generation","handover_id","card_revision","projection_revision")})
        self.assertEqual(self.f.available()["cards"][0]["generation"],2)

    def test_account_disable_races_claim(self):
        data=self.ready()
        evidence=self.f.evidence(self.f.body(data))
        barrier=threading.Barrier(2)
        results,errors=[],[]
        def worker(claim):
            try:
                db=self.connect()
                api=self.f.service(db,c16.SyntheticAuthority(self.f,db))
                barrier.wait(timeout=3)
                if claim:
                    try:
                        self.f.claim(evidence,db=db,api=api)
                        results.append("claim")
                    except AccessDenied:
                        results.append("denied")
                else:
                    with self.f.tx(db):
                        api._accounts.apply(AccountCommand("disable",self.f.a,self.f.pub,1,2))
                    results.append("disabled")
            except BaseException as exc:
                errors.append(exc)
        threads=[threading.Thread(target=worker,args=(claim,)) for claim in (False,True)]
        for t in threads:t.start()
        for t in threads:t.join(8)
        self.assertEqual(errors,[])
        self.assertIn("disabled",results)
        self.assertEqual(self.db.execute("SELECT count(*) FROM c64_loans WHERE active=1").fetchone()[0],int("claim" in results))
        with self.assertRaises(AccessDenied):
            self.f.claim(evidence)

    def _ack(self, sequence):
        return dict(stream_id=self.f.pstream,security_epoch_id=self.f.e,
                    contiguous_sequence=sequence,committed_watermark=sequence,commit_id=str(uuid4()))

    def _ack_fixture(self):
        # Test-only registry of pre-authorized exact ACK bytes; never a D
        # commit verifier or a Desktop Store/offline safety test.
        self.db.execute("CREATE TABLE test_c64_r1_acks(payload BLOB PRIMARY KEY)")
        def verify(raw):
            if self.db.execute("SELECT 1 FROM test_c64_r1_acks WHERE payload=?",(raw,)).fetchone():
                return ClosingAckEvidence(self.f.i,self.f.peer,self.f.e,raw,self.f.fresh())
            return None
        self.f.source.verify_closing_ack=verify

    def _register_ack(self, ack):
        self.db.execute("INSERT INTO test_c64_r1_acks VALUES (?)",(_pack(ack),))

    def _release_payload(self, data, proof, ack, kind):
        return dict(card_id=data["card_id"],generation=data["generation"],handover_id=data["handover_id"],
            target="in_box",proof_kind=kind,proof_event_id=proof["event_id"],
            closing_stream_id=ack["stream_id"],closing_watermark=ack["committed_watermark"],
            closing_commit_id=ack["commit_id"])

    def _snapshot(self):
        tables=("c64_reservations","c64_loans","c64_receipts","c64_outbox","c64_stream",
                "c64_closures","c64_commands","assignments","events","cards",
                "c16_projections","c16_receipts","c16_source")
        return {name:self.db.execute("SELECT * FROM "+name+" ORDER BY rowid").fetchall() for name in tables}

    def test_r1_unused_fence_release_physical_finish_and_new_generation(self):
        data=self.ready()
        original_grant={k:data[k] for k in ("card_id","generation","handover_id","card_revision","projection_revision")}
        old_claim=self.f.evidence(self.f.body(data))
        with self.f.tx():self.f.api.ingest_desktop(self.f.fence(data))
        proof=self.f.outgoing()[-1]
        self.assertEqual(proof["payload"]["status"],"fenced")
        self.assertIs(proof["payload"]["tombstone"],True)
        self.assertEqual(self.f.available(),{"cards":[]})
        self._ack_fixture()
        ack=self._ack(proof["stream_sequence"])
        release=self._release_payload(data,proof,ack,"unused_fence")
        raw=self.f.event("reservation.release",release)
        before=self._snapshot()
        with self.f.tx(),self.assertRaises(AccessDenied):
            self.f.api.ingest_desktop(raw)
        self.assertEqual(self._snapshot(),before)
        self._register_ack(ack)
        with self.f.tx():self.assertTrue(self.f.api.ingest_desktop(raw))
        with self.f.tx():self.assertFalse(self.f.api.ingest_desktop(raw))
        self.assertEqual(self.db.execute("SELECT state FROM c64_reservations").fetchall(),[("in_box",)])
        self.assertEqual(self.f.available(),{"cards":[]})
        physical=self.f.projection(physical=True)
        physical["card"]["base"]=data["card"]["base"]
        physical["projection_revision"]=2
        self.f.ingest("physical.loan.project",physical)
        self.assertEqual(self.f.read()["assignments"][0]["loan_id"],physical["loan_id"])
        self.assertEqual(self.f.read()["assignments"][0]["loan_type"],"physical")
        new=dict(data,generation=2,projection_revision=4,handover_id=str(uuid4()))
        with self.assertRaises(AccessDenied):
            self.f.ingest("card.projection.upsert",new)
        self.f.invalidate(physical,reason="physical_return")
        self.assertEqual(self.f.read(),{"assignments":[]})
        self.assertIsNotNone(self.db.execute("SELECT closed_at FROM assignments WHERE loan_id=?",
                                            (physical["loan_id"],)).fetchone()[0])
        with self.assertRaises(AccessDenied):
            self.f.ingest("card.projection.upsert",dict(data,projection_revision=4))
        with self.assertRaises(AccessDenied):
            self.f.ingest("reservation.grant",original_grant)
        with self.assertRaises(AccessDenied):
            self.f.claim(old_claim)
        self.f.ingest("card.projection.upsert",new)
        self.assertEqual(self.f.available(),{"cards":[]})
        self.f.ingest("reservation.grant",{k:new[k] for k in original_grant})
        self.assertEqual(self.f.available()["cards"][0]["generation"],2)
        with self.assertRaises(AccessDenied):
            self.f.claim(old_claim)
        result=self.f.claim(self.f.evidence(self.f.body(new)))
        self.assertEqual(result["generation"],2)
        self.assertEqual(self.db.execute("SELECT generation,state FROM c64_reservations ORDER BY generation").fetchall(),
                         [(1,"in_box"),(2,"digital_issued")])
        self.assertEqual(self.db.execute("SELECT generation,proof_event_id,proof_kind,release_event_id FROM c64_closures").fetchall(),
                         [(1,proof["event_id"],"unused_fence",_load(raw)["event_id"])])
        self.assertEqual(self.db.execute("SELECT generation FROM c64_loans").fetchall(),[(2,)])

    def test_r1_release_proof_mismatches_rollback_every_table(self):
        data=self.ready()
        result=self.f.claim(self.f.evidence(self.f.body(data)))
        with self.f.tx():self.f.api.ingest_desktop(self.f.revoke(data,result["loan_id"]))
        self._ack_fixture()
        closing=self._ack(3)
        self._register_ack(closing)
        with self.f.tx():
            surrender=self.f.api.surrender(data["card_id"],1,data["handover_id"],closing)
        ack=self._ack(surrender["stream_sequence"])
        self._register_ack(ack)
        valid=self._release_payload(data,surrender,ack,"surrender")
        # A lower, genuinely registered ACK must still fail to cover surrender.
        for key,value in (("proof_event_id",self.f.outgoing()[0]["event_id"]),
                          ("proof_kind","unused_fence"),("closing_stream_id",str(uuid4())),
                          ("closing_commit_id",str(uuid4())),("closing_watermark",closing["committed_watermark"]),
                          ("security_epoch_id",str(uuid4()))):
            with self.subTest(key=key):
                payload=dict(valid)
                envelope={}
                if key=="security_epoch_id":
                    envelope[key]=value
                else:
                    payload[key]=value
                    if key=="closing_watermark":
                        payload["closing_commit_id"]=closing["commit_id"]
                raw=self.f.event("reservation.release",payload,**envelope)
                before=self._snapshot()
                # Catch denial INSIDE the outer writer transaction to verify
                # C16 savepoint rollback, not just outer transaction rollback.
                with self.f.tx(),self.assertRaises(AccessDenied):
                    self.f.api.ingest_desktop(raw)
                self.assertEqual(self._snapshot(),before)
                self.assertEqual(self.f.available(),{"cards":[]})
        # A late callback expiration must roll back a tentative release too.
        raw=self.f.event("reservation.release",valid)
        before=self._snapshot()
        original=self.f.source.verify_closing_ack
        def delayed(raw_ack):
            proof=original(raw_ack)
            self.f.now=self.f.until
            return proof
        now=self.f.now
        with patch.object(self.f.source,"verify_closing_ack",side_effect=delayed):
            with self.f.tx(),self.assertRaises(AccessDenied):
                self.f.api.ingest_desktop(raw)
        self.assertEqual(self._snapshot(),before)
        self.f.now=now
        with self.f.tx():self.assertTrue(self.f.api.ingest_desktop(raw))
        self.assertEqual(self.db.execute("SELECT state FROM c64_reservations").fetchall(),[("in_box",)])

    def test_r1_complete_outgoing_a05_portal_batch(self):
        from jsonschema import Draft202012Validator,FormatChecker
        from referencing import Registry,Resource
        data=self.ready()
        request=self.f.evidence(self.f.body(data))
        result=self.f.claim(request)
        revoke=self.f.revoke(data,result["loan_id"])
        with self.f.tx():self.f.api.ingest_desktop(revoke)
        other,_,_=self.f.digital(index=2,claimed=False)
        fence=self.f.fence(other)
        with self.f.tx():self.f.api.ingest_desktop(fence)
        self._ack_fixture()
        ack=self._ack(4)
        self._register_ack(ack)
        with self.f.tx():self.f.api.surrender(data["card_id"],1,data["handover_id"],ack)
        events=self.f.outgoing()
        self.assertEqual([e["event_type"] for e in events],["digital.claim","digital.return",
            "digital.revoke.result","reservation.fence.result","reservation.surrender"])
        directory=c16.ROOT/"shared/contracts/v1"
        schemas=[json.loads((directory/name).read_text()) for name in ("events.schema.json","messages.schema.json")]
        registry=Registry().with_resources((schema["$id"],Resource.from_contents(schema)) for schema in schemas)
        def validator(name):
            return Draft202012Validator({"$ref":schemas[1]["$id"]+"#/$defs/"+name},
                                        registry=registry,format_checker=FormatChecker())
        envelope_validator=validator("event")
        identity=dict(contract_version="1.0.0",installation_id=self.f.i,peer_id=self.f.peer,
                      security_epoch_id=self.f.e,stream_id=self.f.pstream)
        for sequence,event in enumerate(events,1):
            with self.subTest(event=event["event_type"]):
                envelope_validator.validate(event)
                self.assertEqual({k:event[k] for k in identity},identity)
                self.assertEqual(event["stream_sequence"],sequence)
                self.assertEqual(event["payload_sha256"],hashlib.sha256(_pack(event["payload"])).hexdigest())
                columns=("contract_version","installation_id","peer_id","security_epoch_id","operation_id",
                         "request_id","occurred_at","stream_id","stream_sequence","event_type","payload_sha256")
                stored=self.db.execute("SELECT "+",".join(columns)+" FROM events WHERE event_id=?",
                                       (event["event_id"],)).fetchone()
                self.assertEqual(stored,tuple(event[k] for k in columns))
        batch=dict(identity,from_sequence=1,to_sequence=len(events),events=events)
        validator("portalBatch").validate(batch)
        self.assertFalse(validator("desktopBatch").is_valid(batch))
        self.assertEqual(len({e["event_id"] for e in events}),len(events))
        claim,returned,revoked,fenced,surrender=events
        self.assertEqual((claim["request_id"],claim["operation_id"]),(request.request_id,request.operation_id))
        self.assertEqual(claim["payload"]["loan_id"],result["loan_id"])
        self.assertEqual(returned["payload"]["revoke_request_id"],_load(revoke)["request_id"])
        self.assertIs(returned["payload"]["complete"],False)
        for response,command in ((revoked,_load(revoke)),(fenced,_load(fence))):
            self.assertEqual(response["payload"]["source_request_id"],command["request_id"])
            self.assertEqual(response["payload"]["source_payload_sha256"],command["payload_sha256"])
            self.assertEqual((response["request_id"],response["operation_id"]),
                             (command["request_id"],command["operation_id"]))
        self.assertEqual(revoked["payload"]["return_event_id"],returned["event_id"])
        self.assertEqual(revoked["payload"]["return_sequence"],returned["stream_sequence"])
        self.assertIs(fenced["payload"]["tombstone"],True)
        self.assertEqual(surrender["payload"]["closing_commit_id"],ack["commit_id"])
        self.assertEqual(surrender["payload"]["closing_stream_id"],ack["stream_id"])
        self.assertEqual(surrender["payload"]["closing_watermark"],ack["committed_watermark"])
        self.assertIs(surrender["payload"]["tombstone"],True)

    def test_migration_013_014_and_ddl_rollback(self):
        # Existing upgrade path requires DELETE journal mode; use a separate file.
        db=sqlite3.connect(Path(self.temp.name)/"upgrade.sqlite3",isolation_level=None)
        self.addCleanup(db.close)
        initialize_fresh(db,generate("small"),target=13)
        before=db.execute("SELECT * FROM schema_migrations").fetchall()
        scripts=_scripts()
        with patch("portal.storage._scripts",return_value=scripts[:13]+(scripts[13]+b"CREATE TABLE broken(;\n",)+scripts[14:]):
            with self.assertRaises(sqlite3.OperationalError):_migrate(db,fresh=False,target=14)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],13)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_schema WHERE name='c64_loans'").fetchone())
        _migrate(db,fresh=False,target=14)
        self.assertEqual(db.execute("SELECT * FROM schema_migrations WHERE version<=13").fetchall(),before)
        _validate(db,scripts,14,full=True)

    def test_outgoing_events_use_existing_a05_payload_schema(self):
        from jsonschema import Draft202012Validator,FormatChecker
        data=self.ready()
        result=self.f.claim(self.f.evidence(self.f.body(data)))
        with self.f.tx():self.f.api.ingest_desktop(self.f.revoke(data,result["loan_id"]))
        schema=json.loads((c16.ROOT/"shared/contracts/v1/events.schema.json").read_text())
        validator=Draft202012Validator(schema,format_checker=FormatChecker())
        for event in self.f.outgoing():
            validator.validate({k:event[k] for k in ("event_type","payload")})


class EncryptedReservationTests(unittest.TestCase):
    def setUp(self):
        self.fixture=c16.Fixture()
        self.addCleanup(self.fixture.close)
        self.f=Setup(self.fixture.db,clock=self.fixture.clock)
        self.fixture.transport._b11._authority=self.f.api
        self.fixture.transport._routes=self.f.api.routes()

    def test_encrypted_claim_retry_and_foreign_session(self):
        data,_,_=self.f.digital(claimed=False)
        client=c16.Client(self.fixture).login()
        self.assertEqual(len(client.send("cards.available",{})["cards"]),1)
        payload=self.f.body(data)
        message=client.prepare("cards.claim",payload)
        result=client.open(client.wire(message),message)
        retry=client.prepare("cards.claim",payload,operation_id=message["operation_id"],request_id=message["request_id"])
        self.assertEqual(client.open(client.wire(retry),retry),result)
        self.assertEqual(client.send("cards.mine",{})["assignments"][0]["loan_id"],result["loan_id"])
        self.assertEqual(client.send("cards.claim",dict(payload,account_id=self.f.a2))["status"],"rejected")
        self.fixture.a,self.fixture.pub=self.f.a2,self.f.pub2
        other=c16.Client(self.fixture).login()
        self.assertEqual(other.send("cards.claim",self.f.body(data))["status"],"rejected")
        self.assertEqual(other.send("cards.mine",{}),{"assignments":[]})
        self.assertEqual(client.send("session.logout",{}),{"closed":True})
        self.assertEqual(self.f.db.execute("SELECT active FROM c64_loans").fetchall(),[(1,)])

    def test_r1_active_claim_retry_after_database_and_session_restart(self):
        data,_,_=self.f.digital(claimed=False)
        client=c16.Client(self.fixture).login()
        payload=self.f.body(data)
        message=client.prepare("cards.claim",payload)
        result=client.open(client.wire(message),message)
        self.assertIn("loan_id",result)
        tables=("c64_reservations","c64_loans","c64_receipts","c64_outbox","assignments","events","b62_domain_requests")
        def snapshot():
            return {name:self.fixture.db.execute("SELECT * FROM "+name+" ORDER BY rowid").fetchall() for name in tables}
        before=snapshot()
        self.fixture.restart()
        self.f.db=self.fixture.db
        self.f.source=c16.SyntheticAuthority(self.f,self.f.db)
        self.f.api=self.f.service(self.f.db,self.f.source)
        self.fixture.transport._b11._authority=self.f.api
        self.fixture.transport._routes=self.f.api.routes()
        restarted=c16.Client(self.fixture).login()
        self.assertNotEqual(restarted.session,client.session)
        retry=restarted.prepare("cards.claim",payload,operation_id=message["operation_id"],request_id=message["request_id"])
        self.assertEqual(restarted.open(restarted.wire(retry),retry),result)
        self.assertEqual(snapshot(),before)
        self.assertEqual(restarted.send("cards.mine",{})["assignments"][0]["loan_id"],result["loan_id"])

    def test_r1_b11_original_cap_expires_after_successful_claim_handler(self):
        data,_,_=self.f.digital(claimed=False)
        client=c16.Client(self.fixture).login()
        # Establish a short ORIGINAL authorization cap without expiring the
        # signed B62 message, idle deadline or refreshed account evidence.
        self.f.until=self.fixture.clock()+timedelta(seconds=5)
        route=self.fixture.transport._routes["cards.claim"]
        tables=("c64_reservations","c64_loans","c64_receipts","c64_outbox","c64_stream",
                "assignments","events","b62_domain_requests","b62_nonces")
        def snapshot():
            return {name:self.fixture.db.execute("SELECT * FROM "+name+" ORDER BY rowid").fetchall() for name in tables}
        before=snapshot()
        completed=[]
        def delayed(*args):
            result=route.handler(*args)
            # C18 retains original domain proof guards through B62 sealing.
            completed.append(result.result["loan_id"])
            self.assertEqual(self.fixture.count("c64_loans"),1)
            # Later freshness is valid; must NOT extend the original B11 cap.
            self.f.until=self.fixture.clock()+timedelta(hours=1)
            self.fixture.advance(5)
            return result
        message=client.prepare("cards.claim",self.f.body(data))
        with patch.dict(self.fixture.transport._routes,{"cards.claim":Route(route.validate,delayed,route.retry)}):
            result=client.open(client.wire(message),message)
        self.assertEqual(len(completed),1)
        self.assertLess(self.fixture.clock().timestamp(),message["expires_at"])
        self.assertEqual(result["status"],"rejected")
        self.assertEqual(snapshot(),before)
        self.assertEqual(client.send("cards.available",{})["cards"][0]["card_id"],data["card_id"])

    def test_recovery_only_and_preauth_no_claim(self):
        data,_,_=self.f.digital(claimed=False)
        client=c16.Client(self.fixture)
        client.begin()
        self.assertEqual(client.send("cards.claim",self.f.body(data))["status"],"rejected")
        client.send("auth.recover",{"otp":"SYNTHETIC_OTP_CANARY"})
        self.assertEqual(client.send("cards.claim",self.f.body(data))["status"],"rejected")
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM c64_loans").fetchone()[0],0)


if __name__=="__main__":
    unittest.main()
