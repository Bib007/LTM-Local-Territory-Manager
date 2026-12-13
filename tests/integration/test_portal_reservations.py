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
from portal.content_transport import VerifiedEnvelope
from portal.fixtures import generate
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
            nonce_id=str(uuid4()),issued_at=now,expires_at=now+30,request_hash="test")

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
        initialize_fresh(self.db,generate("small"))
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
                return ClosingAckEvidence(self.f.peer,self.f.i,self.f.e,raw,self.f.fresh())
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

    def test_migration_013_014_and_ddl_rollback(self):
        # Existing upgrade path requires DELETE journal mode; use a separate file.
        db=sqlite3.connect(Path(self.temp.name)/"upgrade.sqlite3",isolation_level=None)
        self.addCleanup(db.close)
        initialize_fresh(db,generate("small"),target=13)
        before=db.execute("SELECT * FROM schema_migrations").fetchall()
        scripts=_scripts()
        with patch("portal.storage._scripts",return_value=scripts[:-1]+(scripts[-1]+b"CREATE TABLE broken(;\n",)):
            with self.assertRaises(sqlite3.OperationalError):_migrate(db,fresh=False)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],13)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_schema WHERE name='c64_loans'").fetchone())
        _migrate(db,fresh=False)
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
