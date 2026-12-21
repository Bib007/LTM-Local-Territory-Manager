"""B62 synthetic Python integration. No passkeys, real accounts or real IB data."""
import concurrent.futures
import json
import secrets
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
from portal.session_security import PRE_AUTH, IDLE

from portal import content_profile as p
from portal.access_policy import AccessDenied, Freshness
from portal.account_administration import AccountAdministration, AccountCommand
from portal.content_transport import ContentTransport, Route, ServerKeys
from portal.fixtures import fixture_id, generate
from portal.session_security import VerifiedBinding
from portal.storage import initialize_fresh

ORIGIN = "https://portal.example.invalid"


def keys():
    return ServerKeys(p.ECKey.generate_key("P-256"), p.ECKey.generate_key("P-256"))


class Fixture:
    def __init__(self, origin=ORIGIN, *, live=False, b12=True, audit=False):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "portal.sqlite3"
        self.origin, self.live, self.b12 = origin, live, b12
        self.utc = datetime.now(timezone.utc)
        self.mono = 0
        self.fresh = self.utc + timedelta(days=1)
        self.db = self.connect()
        initialize_fresh(self.db, generate("small"))
        self.i, self.e, _ = self.db.execute("SELECT * FROM instance").fetchone()
        self.a, self.pub, self.g = (fixture_id(k, 1) for k in ("account", "publisher", "group"))
        self.db.execute("CREATE TABLE test_receipts (request_id TEXT PRIMARY KEY, result BLOB NOT NULL) STRICT")
        self.db.execute("CREATE TABLE test_proofs (session_id TEXT PRIMARY KEY) STRICT")
        self.change("create", 0, 1)
        self.change("snapshot", 1, 1, role="publisher", group_id=self.g, enabled=True)
        self.server = keys()
        self.fail = False
        self.calls = 0
        self.audit = None
        if audit:
            from portal.technical_audit import AUDIT_SCHEMA, AuditJournal, TechnicalAudit
            from uuid import UUID

            self.audit = AuditJournal(TechnicalAudit(
                key=b"S" * 32, retention_seconds=3600,
                clock=lambda: int(self.clock().timestamp()),
            ), stream_id=UUID(self.i))
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                self.db.execute(AUDIT_SCHEMA)
                self.audit.initialize(self.db)
        self.transport = self.service()

    def close(self):
        self.db.close()
        self.temp.cleanup()

    def connect(self):
        conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def clock(self):
        return datetime.now(timezone.utc) if self.live else self.utc

    def monotonic(self):
        return time.monotonic() if self.live else self.mono

    def advance(self, sec):
        self.utc += timedelta(seconds=sec)
        self.mono += sec

    def authority(self):
        return AccountAdministration(self.db, verify_desktop=lambda c,i,e: True,
            verify_local=lambda c,i,e: True,
            freshness_for=lambda state,i,e: Freshness(i,e,self.clock()-timedelta(seconds=1),self.fresh,True))

    def change(self, action, previous, rev, **kw):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.authority().apply(AccountCommand(action,self.a,self.pub,previous,rev,**kw))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def service(self):
        def proof(ctx,evidence):
            # Synthetic B12 stand-in only; no actual credential verifier.
            p.require(self.db.in_transaction and evidence.session_id==ctx.session_id
                      and evidence.operation=="auth.complete" and evidence.origin==self.origin
                      and evidence.server_signing_kid==p.kid(self.server.public()[0])
                      and evidence.server_encryption_kid==p.kid(self.server.public()[1])
                      and evidence.body==p.canonical({"assertion":"SYNTHETIC_ASSERTION_CANARY"}))
            self.db.execute("INSERT INTO test_proofs VALUES (?)",(ctx.session_id,))
            return VerifiedBinding(self.a,self.pub,self.i,self.e,1,evidence.client_id)

        def recovery(ctx,evidence):
            p.require(self.db.in_transaction and evidence.operation in ("auth.recover","auth.invitation.verify")
                      and evidence.origin==self.origin and evidence.session_id==ctx.session_id
                      and evidence.body==p.canonical({"otp":"SYNTHETIC_OTP_CANARY"}))
            self.db.execute("INSERT INTO test_proofs VALUES (?)",(ctx.session_id,))
            return VerifiedBinding(self.a,self.pub,self.i,self.e,1,None,self.clock()+timedelta(minutes=5))

        def options(ctx,evidence):
            p.require(self.db.in_transaction and evidence.session_id==ctx.session_id
                      and evidence.body==p.canonical({"account":"SYNTHETIC_AUTH_CANARY"}))
            return {"challenge":"SYNTHETIC_OPTIONS_CANARY"}

        def validate(body):
            obj=p.loads(body)
            return type(obj) is dict and set(obj)=={"idempotency_key","value"} and type(obj["value"]) is str

        def handler(policy,session,evidence):
            # Not a real card/IB route: exercise the exact B11 authorization
            # seam, synthetic receipt mutation and canaries only.
            p.require(self.db.in_transaction and policy._actor(session)[0].revision==1)
            self.calls+=1
            result={"status":"committed","committed_at":self.clock().isoformat(),
                    "result":{"card":"SYNTHETIC_CARD_CANARY","ib":"SYNTHETIC_IB_CANARY",
                              "error":"SYNTHETIC_ERROR_CANARY"}}
            self.db.execute("INSERT INTO test_receipts VALUES (?,?)",(evidence.request_id,p.canonical(result)))
            if self.fail:
                raise AccessDenied()
            return result

        def retry(policy,session,evidence):
            p.require(self.db.in_transaction and policy._actor(session)[0].revision==1)
            row=self.db.execute("SELECT result FROM test_receipts WHERE request_id=?",(evidence.request_id,)).fetchone()
            p.require(row is not None)
            return p.loads(row[0])

        return ContentTransport(self.db,self.authority(),origin=self.origin,keys=self.server,
            routes={"cards.claim":Route(validate,handler,retry)},clock=self.clock,monotonic=self.monotonic,
            verify_passkey=proof if self.b12 else None, verify_recovery=recovery if self.b12 else None,
            challenge=options if self.b12 else None,publisher_proposals=self.publisher_proposals(),
            fixture_audit=self.audit)

    def publisher_proposals(self):
        return None

    def restart(self):
        self.db.close()
        self.db=self.connect()
        self.transport=self.service()

    def count(self,table):
        return self.db.execute("SELECT count(*) FROM "+table).fetchone()[0]


class Client:
    def __init__(self, fixture, descriptor=None):
        self.f=fixture
        self.d=p.validate_descriptor(descriptor or fixture.transport.descriptor())
        self.keys=keys()
        self.sign,self.enc=self.keys.public()
        self.id=str(uuid4())
        self.session=self.rev=self.csrf=self.token=None

    def prepare(self, operation, payload, **overrides):
        now=int(self.f.clock().timestamp())
        m=dict(profile=p.PROFILE,contract_version=p.VERSION,origin=self.d["origin"],
               installation_id=self.d["installation_id"],security_epoch_id=self.d["security_epoch_id"],
               direction=p.B2P,client_id=self.id,client_signing_kid=p.kid(self.sign),client_encryption_kid=p.kid(self.enc),
               server_signing_kid=self.d["signing_kid"],server_encryption_kid=self.d["encryption_kid"],
               sender_id=self.id,recipient_id=self.d["installation_id"],key_id=p.kid(self.sign),
               session_id=self.session,auth_revision=self.rev,endpoint=p.ENDPOINT,operation=operation,
               operation_id=str(uuid4()),request_id=str(uuid4()),nonce_id=str(uuid4()),reply_to=None,
               issued_at=now,expires_at=now+p.TTL,csrf=self.csrf,payload_sha256=p.digest(payload),payload=payload)
        m.update(overrides)
        return m

    def seal(self,m):
        return p.seal(m,self.keys.signing,self.d["encryption_jwk"],int(self.f.clock().timestamp()))

    def wire(self,m,**kwargs):
        compact=kwargs["compact"] if "compact" in kwargs else self.seal(m)
        return self.f.transport.exchange(kwargs.get("origin",self.d["origin"]),kwargs.get("token",self.token),compact)

    def open(self,reply,m):
        if not reply.encrypted:
            return None
        now=int(self.f.clock().timestamp())
        out=p.decrypt(reply.body,self.keys.encryption).verify(self.d["signing_jwk"],now)
        p.require(out["reply_to"]==p.digest(m) and out["direction"]==p.P2B
                  and all(out[k]==m[k] for k in ("session_id","auth_revision","request_id","operation_id",
                  "operation","client_id","installation_id","security_epoch_id","origin",
                  "client_signing_kid","client_encryption_kid","server_signing_kid","server_encryption_kid")))
        return out["payload"]

    def send(self,op,payload,**overrides):
        m=self.prepare(op,payload,**overrides)
        reply=self.wire(m)
        out=self.open(reply,m)
        if reply.cookie and out is not None:
            self.token=reply.cookie.split(";",1)[0].split("=",1)[1]
            if "session_id" in out:
                self.session,self.rev,self.csrf=out["session_id"],out["auth_revision"],out["csrf"]
        return out

    def begin(self,confirm=True):
        challenge=secrets.token_urlsafe(32)
        out=self.send("bootstrap.begin",{"signing_jwk":self.sign,"encryption_jwk":self.enc,"client_challenge":challenge})
        p.require(out and out["client_challenge"]==challenge)
        if confirm:
            p.require(self.send("bootstrap.confirm",{"server_challenge":out["server_challenge"]})=={"confirmed":True})
        return out

    def login(self):
        self.begin()
        out=self.send("auth.complete",{"assertion":"SYNTHETIC_ASSERTION_CANARY"})
        p.require(out and out["kind"]=="authenticated")
        return self


def payload(value="synthetic"):
    return {"idempotency_key":str(uuid4()),"value":value}


class ContentTests(unittest.TestCase):
    def setUp(self):
        self.f=Fixture()
        self.addCleanup(self.f.close)

    def rejected(self,client,m,reply):
        if reply.encrypted:
            self.assertEqual(client.open(reply,m)["status"],"rejected")
        else:
            self.assertEqual((reply.status,reply.body),(400,"DENIED"))

    def test_key_provisioning_preserves_a_marked_fixture(self):
        before = self.f.db.execute("SELECT * FROM b62_server_keys").fetchall()
        sidecar = self.f.path.with_name(".d21-guard.json")
        sidecar.write_text("fictional guard marker", encoding="utf-8")
        with self.assertRaises(p.Denied):
            self.f.transport._provision_keys(self.f.server)
        self.assertFalse(self.f.db.in_transaction)
        self.assertEqual(self.f.db.execute("SELECT * FROM b62_server_keys").fetchall(), before)

    def test_bootstrap_confirmation_and_pre_auth_only(self):
        c=Client(self.f)
        out=c.begin(confirm=False)
        m=c.prepare("auth.options",{"account":"SYNTHETIC_AUTH_CANARY"})
        self.rejected(c,m,c.wire(m))
        bad=c.prepare("bootstrap.confirm",{"server_challenge":secrets.token_urlsafe(32)})
        self.rejected(c,bad,c.wire(bad))
        self.assertEqual(c.send("bootstrap.confirm",{"server_challenge":out["server_challenge"]}),{"confirmed":True})
        self.assertEqual(c.send("auth.options",{"account":"SYNTHETIC_AUTH_CANARY"})["challenge"],"SYNTHETIC_OPTIONS_CANARY")
        m=c.prepare("cards.claim",payload())
        self.rejected(c,m,c.wire(m))
        self.assertEqual(self.f.count("test_receipts"),0)

    def test_recovery_is_not_authentication(self):
        c=Client(self.f);c.begin()
        self.assertEqual(c.send("auth.recover",{"otp":"SYNTHETIC_OTP_CANARY"})["kind"],"recovery_only")
        m=c.prepare("cards.claim",payload())
        self.rejected(c,m,c.wire(m))
        self.assertEqual(c.send("auth.complete",{"assertion":"SYNTHETIC_ASSERTION_CANARY"})["kind"],"authenticated")
        self.assertEqual(c.send("cards.claim",payload())["status"],"committed")

    def test_g39_fixture_audits_committed_login_and_only_authenticated_logout(self):
        f = Fixture(audit=True)
        self.addCleanup(f.close)
        pre_auth = Client(f)
        pre_auth.begin()
        self.assertEqual(pre_auth.send("session.logout", {}), {"closed": True})
        f.db.execute("BEGIN")
        try:
            self.assertEqual(f.audit.current(f.db), ())
        finally:
            f.db.execute("ROLLBACK")
        active = Client(f).login()
        signed_in_at = int(f.clock().timestamp())
        f.advance(1)
        session_id = active.session
        token = active.token
        invalid = active.prepare("session.logout", {"unexpected": True})
        self.rejected(active, invalid, active.wire(invalid))
        valid = active.prepare("session.logout", {})
        with patch.object(f.transport, "_response", side_effect=sqlite3.OperationalError):
            failed = active.wire(valid)
        self.assertEqual((failed.status, failed.body), (503, "UNAVAILABLE"))
        self.assertEqual(f.db.execute("SELECT kind FROM temp.b11_sessions WHERE session_id=?",
                                      (session_id,)).fetchone(), ("authenticated",))
        f.db.execute("BEGIN")
        try:
            login, = f.audit.current(f.db)
            self.assertEqual((login.event, login.outcome, login.actor_ref, login.utc_seconds),
                             ("passkey.verify", "accepted", None, signed_in_at))
        finally:
            f.db.execute("ROLLBACK")
        self.assertEqual(active.send("session.logout", {}), {"closed": True})
        f.db.execute("BEGIN")
        try:
            first, event = f.audit.current(f.db)
            self.assertEqual(first, login)
            self.assertEqual((event.event, event.outcome, event.actor_ref),
                             ("session.end", "signed_out", None))
            self.assertEqual(event.utc_seconds, int(f.clock().timestamp()))
            blob, = f.db.execute("SELECT signed_state FROM technical_audit_state").fetchone()
            for value in (session_id, token, active.id, f.a, f.pub,
                          "SYNTHETIC_ASSERTION_CANARY", "SYNTHETIC_AUTH_CANARY"):
                self.assertNotIn(value.encode(), blob)
        finally:
            f.db.execute("ROLLBACK")

    def test_g38_pre_auth_expiry_cleans_binding_without_removing_active_data(self):
        expired = Client(self.f)
        expired.begin(confirm=False)
        self.f.advance(PRE_AUTH - 1)
        active = Client(self.f).login()
        claim = payload()
        self.assertEqual(active.send("cards.claim", claim)["status"], "committed")
        db = self.f.db
        temp_tables = ("temp.b11_sessions", "temp.b62_bindings")
        durable_tables = ("accounts", "b62_domain_requests", "test_receipts")
        durable_before = [db.execute("SELECT * FROM " + table).fetchall() for table in durable_tables]
        for table in temp_tables:
            self.assertEqual({sid for sid, in db.execute("SELECT session_id FROM " + table)},
                             {expired.session, active.session})

        # A trusted maintenance transaction performs the existing expiry at the
        # exact deadline, not a browser exchange (which sweeps bindings too).
        self.f.advance(1)
        self.f.transport.descriptor()
        for table in temp_tables:
            self.assertEqual(db.execute("SELECT session_id FROM " + table).fetchall(), [(active.session,)])
        self.assertEqual([db.execute("SELECT * FROM " + table).fetchall() for table in durable_tables],
                         durable_before)
        stale = expired.prepare("auth.options", {"account": "SYNTHETIC_AUTH_CANARY"})
        self.rejected(expired, stale, expired.wire(stale))
        self.assertEqual(active.send("cards.claim", payload("still active"))["status"], "committed")
        self.assertEqual(self.f.calls, 2)

    def test_wrong_key_tamper_context_expiry(self):
        c=Client(self.f).login()
        m=c.prepare("cards.claim",payload())
        token=c.seal(m)
        for i in (0,3,4):
            parts=token.split(".")
            parts[i]=("A" if parts[i][0]!="A" else "B")+parts[i][1:]
            self.rejected(c,m,c.wire(m,compact=".".join(parts)))
        other=Client(self.f)
        wrong=other.prepare("cards.claim",payload(),session_id=c.session,auth_revision=c.rev,csrf=c.csrf)
        self.rejected(other,wrong,other.wire(wrong,token=c.token))
        for changed in (dict(m,session_id=str(uuid4())),dict(m,security_epoch_id=str(uuid4())),
                        dict(m,auth_revision=2),dict(m,installation_id=str(uuid4()),recipient_id=str(uuid4()))):
            # Installation mismatch must remain structurally valid to test binding.
            changed["recipient_id"]=changed["installation_id"]
            self.rejected(c,changed,c.wire(changed))
        self.rejected(c,m,c.wire(m,origin="https://wrong.invalid"))
        self.f.advance(30)
        self.rejected(c,m,c.wire(m,compact=token))
        self.assertEqual(self.f.count("test_receipts"),0)

    def test_atomic_replay_retry_conflict_and_rollback(self):
        c=Client(self.f).login()
        obj=payload()
        m=c.prepare("cards.claim",obj);compact=c.seal(m)
        before=self.f.count("b62_nonces")
        self.f.fail=True
        self.rejected(c,m,c.wire(m,compact=compact))
        self.assertEqual(self.f.count("test_receipts"),0)
        self.assertEqual(self.f.count("b62_nonces"),before)
        self.assertEqual(self.f.count("b62_domain_requests"),0)
        self.f.fail=False
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            replies=list(pool.map(lambda _:c.wire(m,compact=compact),range(8)))
        results=[c.open(r,m) for r in replies]
        self.assertEqual(sum(r is not None and r["status"]=="committed" for r in results),1)
        result=next(r for r in results if r and r["status"]=="committed")
        self.assertEqual(self.f.count("test_receipts"),1)
        self.assertEqual(self.f.count("b62_domain_requests"),1)
        calls=self.f.calls
        retry=c.prepare("cards.claim",obj,request_id=m["request_id"],operation_id=m["operation_id"])
        self.assertEqual(c.open(c.wire(retry),retry),result)
        self.assertEqual(self.f.calls,calls)
        changed=dict(obj,value="changed")
        conflict=c.prepare("cards.claim",changed,request_id=m["request_id"],operation_id=m["operation_id"])
        self.rejected(c,conflict,c.wire(conflict))
        self.assertEqual(self.f.calls,calls)

    def test_rotation_revocation_and_restart(self):
        c=Client(self.f).login()
        obj=payload()
        m=c.prepare("cards.claim",obj);result=c.open(c.wire(m),m)
        old_token=c.token
        self.assertEqual(c.send("session.rotate",{})["kind"],"authenticated")
        self.rejected(c,m,c.wire(m,token=old_token))
        # Already-bound clients survive bounded overlap, new bootstrap on old key denied.
        old=self.f.transport.descriptor()
        new=keys()
        self.f.transport.rotate_keys(new,overlap_seconds=120)
        self.assertEqual(c.send("cards.claim",payload())["status"],"committed")
        stale=Client(self.f,old)
        with self.assertRaises(p.Denied):
            stale.begin()
        self.f.transport.revoke_key(old["encryption_kid"])
        denied=c.prepare("cards.claim",payload())
        self.rejected(c,denied,c.wire(denied))
        self.f.server=new
        n=Client(self.f).login()
        old_wire=n.prepare("cards.claim",payload());compact=n.seal(old_wire)
        count=self.f.count("b62_nonces")
        self.f.restart()
        self.assertEqual(self.f.db.execute("SELECT state FROM b62_server_keys WHERE encryption_kid=?",
                                           (old["encryption_kid"],)).fetchone(),("revoked",))
        self.rejected(n,old_wire,n.wire(old_wire,compact=compact))
        self.assertEqual(self.f.count("b62_nonces"),count)
        new_client=Client(self.f).login()
        retry=new_client.prepare("cards.claim",obj,request_id=m["request_id"],operation_id=m["operation_id"])
        self.assertEqual(new_client.open(new_client.wire(retry),retry),result)
        self.assertEqual(self.f.count("test_receipts"),2)
        self.f.change("disable",1,2)
        denied=new_client.prepare("cards.claim",payload())
        self.rejected(new_client,denied,new_client.wire(denied))

    def test_invitation_and_live_epoch_change(self):
        c=Client(self.f);c.begin()
        self.assertEqual(c.send("auth.invitation.verify",{"otp":"SYNTHETIC_OTP_CANARY"})["kind"],"recovery_only")
        self.assertEqual(c.send("auth.complete",{"assertion":"SYNTHETIC_ASSERTION_CANARY"})["kind"],"authenticated")
        old=c.prepare("cards.claim",payload());compact=c.seal(old)
        new_epoch=str(uuid4())
        self.f.db.execute("UPDATE instance SET epoch_id=?",(new_epoch,))
        self.rejected(c,old,c.wire(old,compact=compact))
        with self.assertRaises(p.Denied):
            self.f.transport.descriptor()
        new=keys()
        self.f.transport.rotate_keys(new)
        self.assertEqual(self.f.transport.descriptor()["security_epoch_id"],new_epoch)
        self.assertEqual(self.f.count("test_receipts"),0)


    def test_clock_advance_during_decrypt_and_verify_pre_auth(self):
        for op, body, confirm, stage in (
                ("bootstrap.confirm", None, False, "verify"),
                ("session.logout", {}, True, "verify"),
                ("auth.options", {"account":"SYNTHETIC_AUTH_CANARY"}, True, "decrypt"),
                ("auth.complete", {"assertion":"SYNTHETIC_ASSERTION_CANARY"}, True, "verify"),
                ("auth.recover", {"otp":"SYNTHETIC_OTP_CANARY"}, True, "verify")):
            with self.subTest(op=op,stage=stage):
                f=Fixture()
                try:
                    c=Client(f);begin=c.begin(confirm=confirm)
                    if body is None:
                        body={"server_challenge":begin["server_challenge"]}
                    f.advance(PRE_AUTH-1)
                    m=c.prepare(op,body);compact=c.seal(m)
                    before=f.count("b62_nonces")
                    target, name=(p,"decrypt") if stage=="decrypt" else (p.Parsed,"verify")
                    original=getattr(target,name)
                    def slow(*args,**kwargs):
                        result=original(*args,**kwargs)
                        f.advance(1)
                        return result
                    b11=f.transport._b11
                    with patch.object(target,name,slow), \
                         patch.object(b11,"_challenge",wraps=b11._challenge) as challenge, \
                         patch.object(b11,"_verify_passkey",wraps=b11._verify_passkey) as proof, \
                         patch.object(b11,"_verify_recovery",wraps=b11._verify_recovery) as recovery:
                        self.rejected(c,m,c.wire(m,compact=compact))
                        challenge.assert_not_called();proof.assert_not_called();recovery.assert_not_called()
                    self.assertEqual(f.count("b62_nonces"),before)
                    self.assertEqual(f.count("test_proofs"),0)
                    # After signature verification, the committed denial path
                    # performs normal expiry; before verification the writer
                    # rolls back without committing session maintenance.
                    stable = [(int(confirm),)] if stage == "decrypt" else []
                    self.assertEqual(f.db.execute("SELECT confirmed FROM temp.b62_bindings WHERE session_id=?",
                                                  (c.session,)).fetchall(), stable)
                    self.assertEqual(f.db.execute("SELECT session_id FROM temp.b11_sessions WHERE session_id=?",
                                                  (c.session,)).fetchall(),
                                     [(c.session,)] if stage == "decrypt" else [])
                finally:
                    f.close()

    def test_freshness_callback_cannot_outlive_overlap_before_dispatch(self):
        c=Client(self.f).login()
        old=c.d["encryption_kid"]
        self.f.transport.rotate_keys(keys(),overlap_seconds=3)
        m=c.prepare("cards.claim",payload());compact=c.seal(m)
        authority=self.f.transport._b11._authority
        original=authority._freshness_for
        calls=[0]
        def slow(*args):
            calls[0]+=1
            if calls[0]==2:
                self.f.advance(3)
            return original(*args)
        with patch.object(authority,"_freshness_for",slow):
            reply=c.wire(m,compact=compact)
        self.assertEqual((reply.status,reply.body,reply.encrypted),(400,"DENIED",False))
        self.assertEqual(calls[0],2)
        self.assertEqual(self.f.calls,0)
        self.assertEqual(self.f.count("b62_domain_requests"),0)
        self.assertEqual(self.f.db.execute("SELECT state FROM b62_server_keys WHERE encryption_kid=?",
                                           (old,)).fetchone(),("revoked",))

    def test_b12_callback_crosses_key_or_profile_deadline(self):
        for overlap in (True,False):
            with self.subTest(overlap=overlap):
                f=Fixture()
                try:
                    c=Client(f);c.begin()
                    old=c.d["encryption_kid"]
                    if overlap:
                        f.transport.rotate_keys(keys(),overlap_seconds=2)
                    m=c.prepare("auth.complete",{"assertion":"SYNTHETIC_ASSERTION_CANARY"})
                    compact=c.seal(m)
                    before=f.count("b62_nonces")
                    b11=f.transport._b11
                    original=b11._verify_passkey
                    def slow(*args):
                        result=original(*args)
                        f.advance(2 if overlap else p.TTL)
                        return result
                    with patch.object(b11,"_verify_passkey",slow):
                        reply=c.wire(m,compact=compact)
                    self.assertEqual((reply.status,reply.body,reply.encrypted),(400,"DENIED",False))
                    self.assertEqual(f.count("test_proofs"),0)
                    self.assertEqual(f.count("b62_nonces"),before)
                    self.assertEqual(f.db.execute("SELECT kind FROM temp.b11_sessions WHERE session_id=?",
                                                  (c.session,)).fetchone(),("pre_auth",))
                    if overlap:
                        self.assertEqual(f.db.execute("SELECT state FROM b62_server_keys WHERE encryption_kid=?",
                                                      (old,)).fetchone(),("revoked",))
                finally:
                    f.close()

    def test_domain_and_response_deadline_rollback_and_restart(self):
        for stage in ("handler","response","verify","profile"):
            with self.subTest(stage=stage):
                f=Fixture()
                try:
                    c=Client(f).login()
                    old=c.d["encryption_kid"]
                    new=keys()
                    if stage!="profile":
                        f.transport.rotate_keys(new,overlap_seconds=2)
                    m=c.prepare("cards.claim",payload());compact=c.seal(m)
                    before=f.count("b62_nonces")
                    route=f.transport._routes["cards.claim"]
                    if stage in ("handler","profile"):
                        def slow(*args):
                            result=route.handler(*args)
                            f.advance(p.TTL if stage=="profile" else 2)
                            return result
                        target=patch.dict(f.transport._routes,{"cards.claim":Route(route.validate,slow,route.retry)})
                    elif stage=="response":
                        original=f.transport._response
                        def slow(*args,**kwargs):
                            result=original(*args,**kwargs)
                            f.advance(2)
                            return result
                        target=patch.object(f.transport,"_response",slow)
                    else:
                        original=p.Parsed.verify
                        def slow(*args,**kwargs):
                            result=original(*args,**kwargs)
                            f.advance(2)
                            return result
                        target=patch.object(p.Parsed,"verify",slow)
                    with target:
                        reply=c.wire(m,compact=compact)
                    self.assertEqual((reply.status,reply.body,reply.encrypted),(400,"DENIED",False))
                    self.assertEqual(f.calls,0 if stage=="verify" else 1)
                    self.assertEqual(f.count("test_receipts"),0)
                    self.assertEqual(f.count("b62_domain_requests"),0)
                    self.assertEqual(f.count("b62_nonces"),before)
                    if stage!="profile":
                        self.assertEqual(f.db.execute("SELECT state FROM b62_server_keys WHERE encryption_kid=?",
                                                      (old,)).fetchone(),("revoked",))
                        self.assertNotIn(old,f.transport._retiring)
                        self.assertIn(old,f.transport._revoked)
                        f.server=new
                    f.restart()
                    self.assertEqual(f.count("b62_nonces"),before)
                    self.assertEqual(f.count("test_receipts"),0)
                    self.assertFalse(c.wire(m,compact=compact).encrypted)
                finally:
                    f.close()

    def test_idle_deadline_crossed_in_verify_and_original_start_cap(self):
        c=Client(self.f).login()
        self.f.advance(IDLE-1)
        m=c.prepare("cards.claim",payload());compact=c.seal(m)
        original=p.Parsed.verify
        def slow(*args,**kwargs):
            result=original(*args,**kwargs)
            self.f.advance(1)
            return result
        with patch.object(p.Parsed,"verify",slow):
            self.rejected(c,m,c.wire(m,compact=compact))
        self.assertEqual(self.f.calls,0)
        # A successful but slow bootstrap must retain the transaction-start cap.
        new=Client(self.f)
        start=self.f.mono
        with patch.object(p.Parsed,"verify",slow):
            new.begin(confirm=False)
        self.assertEqual(self.f.db.execute("SELECT absolute_until FROM temp.b11_sessions WHERE session_id=?",
                                           (new.session,)).fetchone(),(start+PRE_AUTH,))

    def test_expiry_maintenance_commit_failure_and_restart(self):
        c=Client(self.f).login()
        old=c.d["encryption_kid"]
        new=keys();self.f.transport.rotate_keys(new,overlap_seconds=2)
        self.f.advance(2)
        db=self.f.db
        db.execute("""CREATE TRIGGER test_fail_expiry BEFORE UPDATE ON b62_server_keys
                      WHEN NEW.state='revoked' BEGIN SELECT RAISE(ABORT,'synthetic'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.f.transport._maintain_keys()
        self.assertFalse(db.in_transaction)
        self.assertIn(old,self.f.transport._retiring)
        self.assertNotIn(old,self.f.transport._revoked)
        self.assertEqual(db.execute("SELECT state FROM b62_server_keys WHERE encryption_kid=?",
                                    (old,)).fetchone(),("retiring",))
        # Expired keys cannot be selected even if cleanup failed.
        with self.f.transport._b11._transaction(None,self.f.origin):
            with self.assertRaises(p.Denied):
                self.f.transport._select(old)
        m=c.prepare("cards.claim",payload());compact=c.seal(m)
        reply=c.wire(m,compact=compact)
        self.assertFalse(reply.encrypted)
        self.assertEqual(self.f.calls,0)
        db.execute("DROP TRIGGER test_fail_expiry")
        self.f.server=new
        self.f.restart()
        self.assertEqual(self.f.db.execute("SELECT state FROM b62_server_keys WHERE encryption_kid=?",
                                           (old,)).fetchone(),("revoked",))
        self.assertFalse(c.wire(m,compact=compact).encrypted)

    def test_denial_never_sealed_after_explicit_revocation(self):
        c=Client(self.f).login()
        self.f.fail=True
        m=c.prepare("cards.claim",payload());compact=c.seal(m)
        original=self.f.transport._maintain_keys
        calls=[0]
        def revoke_between_transactions():
            calls[0]+=1
            if calls[0]==2:
                self.f.transport.revoke_key(c.d["encryption_kid"])
            original()
        with patch.object(self.f.transport,"_maintain_keys",revoke_between_transactions):
            reply=c.wire(m,compact=compact)
        self.assertEqual((reply.status,reply.body,reply.encrypted),(400,"DENIED",False))
        self.assertEqual(self.f.count("test_receipts"),0)
        self.assertEqual(self.f.count("b62_domain_requests"),0)

    def test_missing_b12_denies(self):
        f=Fixture(b12=False);self.addCleanup(f.close)
        c=Client(f);c.begin()
        m=c.prepare("auth.complete",{"assertion":"SYNTHETIC_ASSERTION_CANARY"})
        self.rejected(c,m,c.wire(m))
        self.assertEqual(f.count("test_proofs"),0)


if __name__=="__main__":
    unittest.main()
