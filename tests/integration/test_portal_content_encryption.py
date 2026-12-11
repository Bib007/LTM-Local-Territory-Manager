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
    def __init__(self, origin=ORIGIN, *, live=False, b12=True):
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
            challenge=options if self.b12 else None)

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

    def test_missing_b12_denies(self):
        f=Fixture(b12=False);self.addCleanup(f.close)
        c=Client(f);c.begin()
        m=c.prepare("auth.complete",{"assertion":"SYNTHETIC_ASSERTION_CANARY"})
        self.rejected(c,m,c.wire(m))
        self.assertEqual(f.count("test_proofs"),0)


if __name__=="__main__":
    unittest.main()
