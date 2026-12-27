"""B12 synthetic tests; the grant adapter is a fixture, not an OTP implementation."""
import base64
import concurrent.futures
import json
import os
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from portal import content_profile as p
from portal.account_administration import AccountCommand
from portal.passkey_auth import create_passkey_transport, CHALLENGE_TTL, TOKEN_LIMIT
from portal.session_security import VerifiedBinding
from portal.invitations import Decision, Invitations, PURPOSE, TTL
from test_portal_content_encryption import Client, Fixture

ORIGIN = "https://localhost:8799"
BUNDLE = os.environ.get("B62_BROWSER_BUNDLE")


class PasskeyFixture(Fixture):
    def __init__(self, origin=ORIGIN, *, live=False, grant=True):
        self.grant_enabled = grant
        super().__init__(origin, live=live)

    def service(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS test_b12_grants (
            grant_id TEXT PRIMARY KEY, purpose TEXT NOT NULL, account_id TEXT NOT NULL,
            publisher_id TEXT NOT NULL, installation_id TEXT NOT NULL, epoch_id TEXT NOT NULL,
            revision INTEGER NOT NULL, expires_at INTEGER NOT NULL, used INTEGER NOT NULL
        ) STRICT""")

        self.invites = Invitations(self.db, self.authority(),
                                   verify_admin=lambda d: d == getattr(self, "approved_ui_invitation", None),
                                   clock=self.clock)

        def grant(ctx, evidence):
            p.require(self.db.in_transaction and type(evidence.body) is bytes)
            data = p.loads(evidence.body)
            if set(data)=={"invitation_token"}:
                return self.invites.verify_grant(ctx, evidence)
            p.require(set(data)=={"grant_id"})
            row=self.db.execute("SELECT * FROM test_b12_grants WHERE grant_id=?",
                                (p.uuid(data["grant_id"]),)).fetchone()
            p.require(row is not None and row[1]==evidence.operation
                      and row[4:6]==(ctx.installation_id,ctx.epoch_id)
                      and self.clock().timestamp()<row[7] and row[8]==0)
            p.require(self.db.execute("UPDATE test_b12_grants SET used=1 WHERE grant_id=? AND used=0",
                                     (row[0],)).rowcount==1)
            return VerifiedBinding(row[2],row[3],row[4],row[5],row[6],None,
                                   datetime.fromtimestamp(row[7],timezone.utc))

        from urllib.parse import urlsplit
        return create_passkey_transport(self.db,self.authority(),origin=self.origin,
            rp_id=urlsplit(self.origin).hostname,keys=self.server,
            verify_grant=grant if self.grant_enabled else None,clock=self.clock,monotonic=self.monotonic)

    def grant(self,purpose="auth.invitation.verify",account=None,publisher=None,revision=1):
        key=str(uuid4())
        self.db.execute("INSERT INTO test_b12_grants VALUES(?,?,?,?,?,?,?,?,0)",
            (key,purpose,account or self.a,publisher or self.pub,self.i,self.e,revision,
             int((self.clock()+timedelta(minutes=5)).timestamp())))
        return {"grant_id":key}

    def second_account(self):
        from portal.fixtures import fixture_id
        a,pub=fixture_id("account",2),fixture_id("publisher",2)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.authority().apply(AccountCommand("create",a,pub,0,1))
            self.authority().apply(AccountCommand("snapshot",a,pub,1,1,
                role="publisher",group_id=self.g,enabled=True))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return a,pub


def denied(result):
    return result is None or result.get("status")=="rejected"


class PasskeyPolicy(unittest.TestCase):
    def setUp(self):
        self.f=PasskeyFixture()
        self.addCleanup(self.f.close)

    def test_pre_auth_and_grant_scope(self):
        f=self.f
        c=Client(f);c.begin()
        self.assertTrue(denied(c.send("auth.options",{"account_id":f.a})))
        self.assertTrue(denied(c.send("auth.complete",{"credential":{}})))
        grant=f.grant()
        self.assertEqual(c.send("auth.invitation.verify",grant)["kind"],"recovery_only")
        self.assertTrue(denied(c.send("me",{})))
        self.assertTrue(denied(c.send("auth.options",{"account_id":str(uuid4())})))
        self.assertEqual(c.send("auth.options",{"account_id":f.a})["kind"],"registration")
        d=Client(f);d.begin()
        self.assertTrue(denied(d.send("auth.invitation.verify",grant)))
        self.assertEqual(f.count("b12_credentials"),0)

    def test_no_grant_provider_or_wrong_purpose(self):
        f=self.f
        c=Client(f);c.begin()
        grant=f.grant()
        self.assertTrue(denied(c.send("auth.recover",grant)))
        f.grant_enabled=False;f.restart()
        c=Client(f);c.begin()
        self.assertTrue(denied(c.send("auth.invitation.verify",grant)))
        self.assertEqual(f.db.execute("SELECT used FROM test_b12_grants").fetchone()[0],0)

    def test_durable_rate_budget_and_clock_regression(self):
        f=self.f
        token=p.b64(b"x"*32)
        # Malformed compact requests still charge; denied transactions do not refund.
        for _ in range(TOKEN_LIMIT):
            self.assertEqual(f.transport.exchange(f.origin,token,"bad").status,400)
        self.assertEqual(f.db.execute("SELECT attempts FROM b12_rate_tokens").fetchone()[0],TOKEN_LIMIT)
        f.restart()
        self.assertEqual(f.transport.exchange(f.origin,token,"bad").status,400)
        self.assertEqual(f.db.execute("SELECT attempts FROM b12_rate_tokens").fetchone()[0],TOKEN_LIMIT)
        self.assertEqual(f.db.execute("SELECT minute_count FROM b12_rate_state").fetchone()[0],TOKEN_LIMIT+1)
        f.advance(61)
        f.transport.exchange(f.origin,token,"bad")
        self.assertEqual(f.db.execute("SELECT attempts FROM b12_rate_tokens").fetchone()[0],1)
        f.restart();f.advance(-61)
        self.assertEqual(f.transport.exchange(f.origin,token,"bad").status,400)
        self.assertEqual(f.db.execute("SELECT attempts FROM b12_rate_tokens").fetchone()[0],1)

    def test_options_expire_and_restart(self):
        f=self.f
        c=Client(f);c.begin()
        c.send("auth.invitation.verify",f.grant())
        opts=c.send("auth.options",{"account_id":f.a})
        f.advance(CHALLENGE_TTL)
        self.assertTrue(denied(c.send("auth.complete",{"credential":{}})))
        # New options prune the expired challenge, not renew its old bytes.
        newer=c.send("auth.options",{"account_id":f.a})
        self.assertNotEqual(opts["publicKey"]["challenge"],newer["publicKey"]["challenge"])
        f.restart()
        self.assertEqual(f.count("temp.b12_challenges"),0)
        self.assertTrue(denied(c.send("auth.options",{"account_id":f.a})))


@unittest.skipUnless(BUNDLE,"B12 isolated workflow supplies B62 browser bundle")
class PasskeyChromium(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import sync_playwright
        self.pw=sync_playwright().start()
        self.addCleanup(self.pw.stop)
        self.browser=self.pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"))
        self.addCleanup(self.browser.close)
        self.context=self.browser.new_context()
        self.page=self.context.new_page()
        helper=(Path(__file__).resolve().parents[2]/"portal/frontend/passkey.mjs").read_text()
        bundle=Path(BUNDLE).read_text()
        self.f=PasskeyFixture()
        self.addCleanup(self.f.close)
        # Playwright's synthetic HTTPS origin. Real Chromium WebAuthn and Web
        # Crypto, but no public network and no proxy/TLS claim for this fixture.
        # B62's independent regression covers actual TLS-terminating proxy.
        def route(r):
            url=r.request.url
            if url==ORIGIN+"/":
                return r.fulfill(status=200,content_type="text/html",body="<html><title>Synthetic</title></html>")
            if url==ORIGIN+"/passkey.mjs":
                return r.fulfill(status=200,content_type="text/javascript",body=helper)
            if url==ORIGIN+"/content.js":
                return r.fulfill(status=200,content_type="text/javascript",body=bundle)
            return r.abort()
        self.page.route("**/*",route)
        self.page.goto(ORIGIN)
        self.page.evaluate("async()=>{window.pk=await import('/passkey.mjs')}")
        self.cdp=self.context.new_cdp_session(self.page)
        self.cdp.send("WebAuthn.enable")
        self.authenticator=self.cdp.send("WebAuthn.addVirtualAuthenticator",{"options":{
            "protocol":"ctap2","transport":"internal","hasResidentKey":True,
            "hasUserVerification":True,"isUserVerified":True,"automaticPresenceSimulation":True
        }})["authenticatorId"]

    def collect(self,options):
        self.assertIn(options["kind"],("registration","authentication"))
        return self.page.evaluate("async o=>pk.collectPasskey(o)",options)

    def register(self,account=None,publisher=None,purpose="auth.invitation.verify"):
        f=self.f;a=account or f.a
        c=Client(f);c.begin()
        self.assertEqual(c.send(purpose,f.grant(purpose,a,publisher))["kind"],"recovery_only")
        opts=c.send("auth.options",{"account_id":a})
        raw=self.collect(opts)
        self.assertEqual(c.send("auth.complete",{"credential":raw})["kind"],"authenticated")
        return c,raw

    def assertion(self,account=None):
        c=Client(self.f);c.begin()
        opts=c.send("auth.options",{"account_id":account or self.f.a})
        return c,self.collect(opts)

    def resign(self,raw,*,origin=None,challenge=None,rp=None,uv=True):
        # Only the disposable virtual authenticator's key is available to this
        # test. Re-sign negative fixtures to isolate each semantic check from
        # an accidental bad-signature rejection.
        from cryptography.hazmat.primitives import hashes,serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        import hashlib
        entries=self.cdp.send("WebAuthn.getCredentials",{"authenticatorId":self.authenticator})["credentials"]
        key=next(x for x in entries if base64.b64decode(x["credentialId"])==p.unb64(raw["rawId"]))
        private=serialization.load_der_private_key(base64.b64decode(key["privateKey"]),password=None)
        response=dict(raw["response"])
        client=json.loads(p.unb64(response["clientDataJSON"]))
        if origin is not None:client["origin"]=origin
        if challenge is not None:client["challenge"]=challenge
        data=json.dumps(client,separators=(",",":")).encode()
        auth=bytearray(p.unb64(response["authenticatorData"]))
        if rp is not None:auth[:32]=hashlib.sha256(rp.encode()).digest()
        if not uv:auth[32]&=~4
        signature=private.sign(bytes(auth)+hashlib.sha256(data).digest(),ec.ECDSA(hashes.SHA256()))
        response.update(clientDataJSON=p.b64(data),authenticatorData=p.b64(auth),signature=p.b64(signature))
        return dict(raw,response=response)

    def test_c13_invitation_uv_registration_and_fresh_login(self):
        from dataclasses import replace
        from portal.access_policy import AccessDenied
        from portal.invitations import Invitations, PURPOSE
        from test_portal_invitations import decision

        f = self.f
        f.db.close()
        f.db = f.connect()
        authority = f.authority()
        approved = decision(f)
        invitations = Invitations(f.db, authority, verify_admin=lambda d: d == approved,
                                  clock=f.clock)
        f.transport = create_passkey_transport(f.db, authority, origin=f.origin,
            rp_id="localhost", keys=f.server, verify_grant=invitations.verify_grant,
            clock=f.clock, monotonic=f.monotonic)
        body = {"invitation_token": invitations.issue(approved)}
        c = Client(f)
        c.begin()
        self.assertEqual(c.send(PURPOSE,body)["kind"],"recovery_only")
        self.assertTrue(denied(c.send("me",{})))
        options = c.send("auth.options",{"account_id":f.a})
        self.assertEqual(options["kind"],"registration")
        credential = self.collect(options)
        self.assertEqual(c.send("auth.complete",{"credential":credential})["kind"],"authenticated")
        self.assertEqual(c.send("session.logout",{}),{"closed":True})
        f.advance(601)
        fresh, assertion = self.assertion()
        self.assertTrue(denied(fresh.send("auth.complete",{"credential":self.resign(assertion,uv=False)})))
        self.assertEqual(fresh.send("auth.complete",{"credential":assertion})["kind"],"authenticated")
        # Previous grant is expired. Only the credential should prevent reissue.
        approved = replace(decision(f),sequence=2)
        with self.assertRaises(AccessDenied):
            invitations.issue(approved)

    def test_c14_commit_revocation_rollback_and_new_passkey(self):
        from test_portal_recovery import decision, issue, service
        from test_portal_invitations import decision as invite
        from portal.invitations import PURPOSE

        f = self.f
        f.db.close()
        f.db = f.connect()
        f.allowed = True
        f.transport = service(f)
        f.invite = invite(f)
        old = Client(f)
        old.begin()
        old.send(PURPOSE,{"invitation_token":f.inv.issue(f.invite)})
        registered = self.collect(old.send("auth.options",{"account_id":f.a}))
        self.assertEqual(old.send("auth.complete",{"credential":registered})["kind"],"authenticated")
        pending, old_assertion = self.assertion()
        f.approved = decision(f)
        # Simulate storage failure after all durable and TEMP revocations.
        f.db.execute("""CREATE TEMP TRIGGER fail_reset BEFORE INSERT ON c14_grants
            BEGIN SELECT RAISE(ABORT,'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            issue(f)
        f.db.execute("DROP TRIGGER fail_reset")
        self.assertEqual(f.count("c14_decisions"),0)
        self.assertEqual(f.db.execute("SELECT auth_revision FROM accounts WHERE account_id=?",
                                      (f.a,)).fetchone(),(1,))
        self.assertEqual(f.db.execute("SELECT revoked FROM b12_credentials").fetchone(),(0,))
        self.assertEqual(f.count("temp.b11_sessions"),2)
        self.assertEqual(f.count("temp.b62_bindings"),2)
        self.assertEqual(f.count("temp.b12_challenges"),1)
        body = issue(f)
        # No recovery request yet. Old access must already be gone.
        self.assertEqual(f.db.execute("SELECT revoked FROM b12_credentials").fetchone(),(1,))
        for table in ("b11_sessions","b62_bindings","b12_challenges"):
            self.assertEqual(f.count("temp."+table),0)
        self.assertIsNone(old.send("session.rotate",{}))
        self.assertIsNone(pending.send("auth.complete",{"credential":old_assertion}))
        new = Client(f)
        new.begin()
        self.assertTrue(denied(new.send("auth.options",{"account_id":f.a})))
        self.assertEqual(new.send("auth.recover",body)["kind"],"recovery_only")
        self.assertTrue(denied(new.send("me",{})))
        options = new.send("auth.options",{"account_id":f.a})
        self.assertEqual(options["kind"],"registration")
        credential = self.collect(options)
        self.assertNotEqual(credential["id"],registered["id"])
        self.assertEqual(new.send("auth.complete",{"credential":credential})["kind"],"authenticated")
        self.assertEqual(new.send("session.logout",{}),{"closed":True})
        fresh, raw = self.assertion()
        self.assertEqual(raw["id"],credential["id"])
        self.assertTrue(denied(fresh.send("auth.complete",{"credential":self.resign(raw,uv=False)})))
        self.assertEqual(fresh.send("auth.complete",{"credential":raw})["kind"],"authenticated")
        self.assertEqual(f.db.execute("SELECT revision,revoked FROM b12_credentials ORDER BY revision")
                         .fetchall(),[(1,1),(2,0)])

    def test_c15_mobile_viewports_otp_registration_and_new_login(self):
        # Chromium viewport simulation only. No device, Safari or OS assurance.
        import secrets
        from test_portal_otp import client, invitation, recovery, service, PURPOSE, RECOVER
        f = self.f
        f.db.close()
        f.db = f.connect()
        f.key = secrets.token_bytes(32)
        f.transport = service(f)
        for width, height, op, issue in ((390,844,PURPOSE,invitation),(412,915,RECOVER,recovery)):
            self.cdp.send("Emulation.setDeviceMetricsOverride",
                          dict(width=width,height=height,mobile=True,deviceScaleFactor=2))
            body = issue(f)
            c = client(f)
            self.assertEqual(c.send(op,body)["kind"],"recovery_only")
            self.assertTrue(denied(c.send("me",{})))
            opts = c.send("auth.options",{"account_id":f.a})
            self.assertEqual(opts["kind"],"registration")
            self.assertEqual(opts["publicKey"]["authenticatorSelection"]["userVerification"],"required")
            raw = self.collect(opts)
            self.assertEqual(c.send("auth.complete",{"credential":raw})["kind"],"authenticated")
            self.assertEqual(c.send("session.logout",{}),{"closed":True})
            fresh = client(f)
            assertion = self.collect(fresh.send("auth.options",{"account_id":f.a}))
            self.assertEqual(assertion["id"],raw["id"])
            self.assertTrue(denied(fresh.send("auth.complete",{"credential":self.resign(assertion,uv=False)})))
            self.assertEqual(fresh.send("auth.complete",{"credential":assertion})["kind"],"authenticated")
            self.assertTrue(denied(client(f).send(op,body)))

    def test_registration_login_and_negative_proofs(self):
        f=self.f
        c,registered=self.register()
        self.assertEqual(f.count("b12_credentials"),1)
        self.assertEqual(c.send("session.logout",{}),{"closed":True})
        # Fresh browser client keys and session must work with existing passkey.
        good,raw=self.assertion()
        self.assertEqual(good.send("auth.complete",{"credential":raw})["kind"],"authenticated")
        self.assertTrue(denied(good.send("auth.complete",{"credential":raw})))
        # Each invalid proof has its own live challenge/session.
        for label in ("origin","rp","challenge","signature","uv","userHandle","credential"):
            with self.subTest(label=label):
                c,raw=self.assertion()
                if label=="origin":bad=self.resign(raw,origin="https://wrong.invalid")
                elif label=="rp":bad=self.resign(raw,rp="wrong.invalid")
                elif label=="challenge":bad=self.resign(raw,challenge=p.b64(b"z"*32))
                elif label=="uv":bad=self.resign(raw,uv=False)
                elif label=="signature":bad=dict(raw,response=dict(raw["response"],signature=p.b64(b"wrong")))
                elif label=="userHandle":bad=dict(raw,response=dict(raw["response"],userHandle=p.b64(b"wrong")))
                else:bad=dict(raw,id=p.b64(b"unknown"),rawId=p.b64(b"unknown"))
                self.assertTrue(denied(c.send("auth.complete",{"credential":bad})))
                self.assertEqual(c.send("auth.complete",{"credential":raw})["kind"],"authenticated")
        other,pub=f.second_account()
        self.register(other,pub)
        a,raw=self.assertion()
        b=Client(f);b.begin();b.send("auth.options",{"account_id":other})
        self.assertTrue(denied(b.send("auth.complete",{"credential":raw})))
        # A challenge signed with a different confirmed B62 client/session
        # must not be accepted, even when both target the same account.
        b2=Client(f);b2.begin();b2.send("auth.options",{"account_id":f.a})
        self.assertTrue(denied(b2.send("auth.complete",{"credential":raw})))
        self.assertEqual(a.send("auth.complete",{"credential":raw})["kind"],"authenticated")

    def test_registration_negative_and_atomic_rollback(self):
        from unittest.mock import patch
        f=self.f;c=Client(f);c.begin()
        c.send("auth.invitation.verify",f.grant())
        raw=self.collect(c.send("auth.options",{"account_id":f.a}))
        data=json.loads(p.unb64(raw["response"]["clientDataJSON"]))
        data["origin"]="https://wrong.invalid"
        bad=dict(raw,response=dict(raw["response"],clientDataJSON=p.b64(json.dumps(data).encode())))
        self.assertTrue(denied(c.send("auth.complete",{"credential":bad})))
        self.assertEqual(f.count("b12_credentials"),0)
        with patch.object(f.transport,"_response",side_effect=RuntimeError("synthetic rollback")):
            self.assertIsNone(c.send("auth.complete",{"credential":raw}))
        self.assertEqual(f.count("b12_credentials"),0)
        self.assertEqual(f.count("temp.b12_challenges"),1)
        self.assertEqual(c.send("auth.complete",{"credential":raw})["kind"],"authenticated")
        self.assertEqual(f.count("b12_credentials"),1)

    def test_final_response_deadline_rolls_back_registration(self):
        from unittest.mock import patch
        f=self.f;c=Client(f);c.begin()
        c.send("auth.invitation.verify",f.grant())
        raw=self.collect(c.send("auth.options",{"account_id":f.a}))
        f.advance(CHALLENGE_TTL-2)
        original=f.transport._response
        def late(*args,**kwargs):
            result=original(*args,**kwargs)
            if args[3].get("kind")=="authenticated":
                f.advance(2)
            return result
        with patch.object(f.transport,"_response",side_effect=late):
            self.assertTrue(denied(c.send("auth.complete",{"credential":raw})))
        self.assertEqual(f.count("b12_credentials"),0)
        self.assertEqual(f.count("temp.b12_challenges"),1)

    def test_expiry_concurrent_replay_revocation_restart(self):
        from unittest.mock import patch
        from portal import passkey_auth
        f=self.f
        self.register()
        c,raw=self.assertion()
        f.advance(CHALLENGE_TTL-2)
        original=passkey_auth.verify_authentication_response
        def late(**kw):
            result=original(**kw)
            f.advance(2)
            return result
        with patch.object(passkey_auth,"verify_authentication_response",side_effect=late):
            self.assertTrue(denied(c.send("auth.complete",{"credential":raw})))
        # Real assertion, one committed winner even with concurrent identical delivery.
        c,raw=self.assertion()
        m=c.prepare("auth.complete",{"credential":raw})
        compact=c.seal(m)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            replies=list(pool.map(lambda _:c.wire(m,compact=compact),range(2)))
        results=[c.open(r,m) for r in replies]
        self.assertEqual(sum(r is not None and r.get("kind")=="authenticated" for r in results),1)
        old,raw=self.assertion()
        f.restart()
        self.assertTrue(denied(old.send("auth.complete",{"credential":raw})))
        fresh,raw=self.assertion()
        self.assertEqual(fresh.send("auth.complete",{"credential":raw})["kind"],"authenticated")
        f.transport.revoke_account(f.a)
        self.assertEqual(f.db.execute("SELECT revoked FROM b12_credentials").fetchone()[0],1)
        self.assertTrue(denied(fresh.send("session.rotate",{})))
        f.restart()
        new=Client(f);new.begin()
        self.assertTrue(denied(new.send("auth.options",{"account_id":f.a})))
        recovered,new_raw=self.register(purpose="auth.recover")
        rows=f.db.execute("SELECT credential_id,revoked FROM b12_credentials").fetchall()
        self.assertEqual(len(rows),2)
        self.assertIn((p.unb64(new_raw["rawId"]),0),rows)
        self.assertEqual(sum(row[1] for row in rows),1)
        f.change("disable",1,2)
        self.assertEqual(f.db.execute("SELECT count(*) FROM b12_credentials WHERE revoked=0").fetchone()[0],0)
        self.assertTrue(denied(recovered.send("session.rotate",{})))


@unittest.skipUnless(BUNDLE,"B12 isolated workflow supplies B62 browser bundle")
class PasskeyWireBrowser(unittest.TestCase):
    def test_chromium_webauthn_inside_real_b62_https(self):
        import hashlib
        import socket
        import subprocess
        import tempfile
        import time
        from threading import Thread
        from fastapi import FastAPI
        from fastapi.responses import FileResponse, HTMLResponse
        from playwright.sync_api import sync_playwright
        import uvicorn
        from portal.content_http import install_content_route
        from test_portal_content_browser import cert
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            certfile,keyfile=cert(directory,"passkeys")
            listener=socket.socket()
            listener.bind(("127.0.0.1",0));listener.listen(128)
            origin=f"https://localhost:{listener.getsockname()[1]}"
            f=PasskeyFixture(origin,live=True)
            app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,debug=False)
            install_content_route(app,f.transport)
            helper=Path(__file__).resolve().parents[2]/"portal/frontend/passkey.mjs"

            @app.get("/")
            def index():
                return HTMLResponse('<html lang="en"><title>Synthetic</title>'
                    '<meta name="viewport" content="width=device-width,initial-scale=1">'
                    '<link rel="stylesheet" href="/portal.css">'
                    '<main class="frame"><section id="portal-login" class="panel" hidden></section></main></html>',
                    headers={"Cache-Control":"no-store"})

            @app.get("/portal.css")
            def stylesheet():
                return FileResponse(helper.with_name("portal.css"),media_type="text/css",headers={"Cache-Control":"no-store"})

            @app.get("/portal-login.mjs")
            def login_view():
                return FileResponse(helper.with_name("portal-login.mjs"),media_type="text/javascript",headers={"Cache-Control":"no-store"})

            @app.get("/ib-note.mjs")
            def ib_note_module():
                return FileResponse(helper.with_name("ib-note.mjs"),media_type="text/javascript",headers={"Cache-Control":"no-store"})

            @app.get("/s12-front.mjs")
            def front_module():
                return FileResponse(helper.with_name("s12-front.mjs"),media_type="text/javascript",headers={"Cache-Control":"no-store"})

            @app.get("/protected-ib-list.mjs")
            def ib_module():
                return FileResponse(helper.with_name("protected-ib-list.mjs"),media_type="text/javascript",
                                    headers={"Cache-Control":"no-store"})

            @app.get("/ib-case-summary.mjs")
            def ib_case_summary_module():
                return FileResponse(helper.with_name("ib-case-summary.mjs"),media_type="text/javascript",
                                    headers={"Cache-Control":"no-store"})

            @app.get("/content.js")
            def bundle():
                return FileResponse(BUNDLE,media_type="text/javascript",headers={"Cache-Control":"no-store"})

            @app.get("/passkey.mjs")
            def passkeys():
                return FileResponse(helper,media_type="text/javascript",headers={"Cache-Control":"no-store"})

            server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=listener.getsockname()[1],
                ssl_certfile=str(certfile),ssl_keyfile=str(keyfile),access_log=False,
                log_level="critical",proxy_headers=False,server_header=False,ws="none"))
            thread=Thread(target=server.run,kwargs={"sockets":[listener]},daemon=True)
            thread.start()
            try:
                deadline=time.monotonic()+10
                while not server.started and time.monotonic()<deadline: time.sleep(.02)
                self.assertTrue(server.started)
                descriptor=f.transport.descriptor()
                pem=subprocess.check_output(["openssl","x509","-in",str(certfile),"-pubkey","-noout"])
                der=subprocess.check_output(["openssl","pkey","-pubin","-outform","DER"],input=pem)
                pin=base64.b64encode(hashlib.sha256(der).digest()).decode()
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(args=["--ignore-certificate-errors-spki-list="+pin],
                                               executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"))
                    try:
                        context=browser.new_context()
                        page=context.new_page();page.goto(origin)
                        page.evaluate("async()=>{window.mod=await import('/content.js');window.pk=await import('/passkey.mjs')}")
                        cdp=context.new_cdp_session(page)
                        cdp.send("WebAuthn.enable")
                        cdp.send("WebAuthn.addVirtualAuthenticator",{"options":{
                            "protocol":"ctap2","transport":"internal","hasResidentKey":True,
                            "hasUserVerification":True,"isUserVerified":True,"automaticPresenceSimulation":True}})
                        init="async ([d,p])=>{window.client=await mod.createContentClient(d,p);await client.bootstrap()}"
                        args=[descriptor,p.digest(descriptor)]
                        page.evaluate(init,args)
                        self.assertEqual(page.evaluate("g=>client.send('auth.invitation.verify',g)",f.grant())["kind"],"recovery_only")
                        self.assertEqual(page.evaluate("a=>pk.usePasskey(client,a)",f.a)["kind"],"authenticated")
                        self.assertEqual(page.evaluate("()=>client.send('session.logout',{})"),{"closed":True})
                        page.evaluate(init,args)
                        self.assertEqual(page.evaluate("a=>pk.usePasskey(client,a)",f.a)["kind"],"authenticated")
                        self.assertEqual(f.count("b12_credentials"),1)
                        self.assertEqual(page.evaluate("()=>client.send('session.logout',{})"),{"closed":True})
                        # Drive the actual E26 buttons using the existing C13
                        # invitation authority and independently pinned fixture.
                        second, publisher = f.second_account()
                        now = int(f.clock().timestamp())
                        f.approved_ui_invitation = Decision(second, publisher, f.i, f.e, 1, PURPOSE, 1, now, now+TTL)
                        invitation = f.invites.issue(f.approved_ui_invitation)
                        page.evaluate("""async ([d,p,accountId])=>{
                          const {mountPortalLogin}=await import('/portal-login.mjs');
                          window.unmountLogin=mountPortalLogin(document.querySelector('#portal-login'),{
                            accountId,createReadyClient:async()=>{
                              const client=await mod.createContentClient(d,p);await client.bootstrap();return client;
                            },
                          });
                        }""",[descriptor,p.digest(descriptor),second])
                        self.assertFalse(page.get_by_label("Invitation code").is_visible())
                        page.get_by_role("button",name="I have an invitation").click()
                        page.get_by_label("Invitation code").fill("0"*64)
                        page.get_by_role("button",name="Next").click()
                        page.get_by_text("You don’t have access. Use your personal start link, or contact your group overseer or a territory servant for help.").wait_for()
                        self.assertFalse(page.get_by_role("button",name="Continue").is_visible())
                        page.get_by_role("button",name="I have an invitation").click()
                        page.get_by_label("Invitation code").fill(invitation)
                        page.get_by_role("button",name="Next").click()
                        page.get_by_text("Invitation verified. Now create a passkey.").wait_for()
                        self.assertEqual(page.get_by_label("Invitation code").input_value(),"")
                        self.assertTrue(page.get_by_role("heading",name="2. Create your passkey").is_visible())
                        setup = page.locator("#portal-invitation-setup-help")
                        self.assertTrue(setup.is_visible())
                        self.assertIn("Next time, sign in with your passkey, not the code.", setup.inner_text())
                        self.assertEqual(page.locator("[data-auth-continue]").get_attribute("aria-describedby"),
                                         "portal-invitation-setup-help")
                        page.get_by_role("button",name="Continue").click()
                        page.get_by_text("Sign-in confirmed. This test does not display territory data.").wait_for()
                        self.assertEqual(f.count("b12_credentials"),2)
                        page.get_by_role("button",name="Sign out of the test").click()
                        page.get_by_text("Test sign-in ended.").wait_for()
                        page.get_by_role("button",name="Sign in with a passkey").click()
                        page.get_by_text("Ready to open the passkey prompt on this device.").wait_for()
                        self.assertFalse(setup.is_visible())
                        self.assertIsNone(page.locator("[data-auth-continue]").get_attribute("aria-describedby"))
                        page.get_by_role("button",name="Continue").click()
                        page.get_by_text("Sign-in confirmed. This test does not display territory data.").wait_for()
                        self.assertNotIn(invitation, page.content())
                        self.assertNotIn(invitation, page.url)
                        self.assertIsNone(page.evaluate("localStorage.getItem('invitation')"))
                        page.get_by_role("button",name="Sign out of the test").click()
                        page.get_by_text("Test sign-in ended.").wait_for()
                        page.evaluate("()=>unmountLogin()")
                        self.assertFalse(page.locator("#portal-login").is_visible())
                        self.assertEqual(page.locator(".mine-territories").count(),0)

                        # E27 continues through the same actual passkey + B62
                        # client, now with the real C17/C16 cards.mine route.
                        from test_portal_card_delivery import Setup, ADDRESS, STREET, CANARY
                        delivery=Setup(f.db,clock=f.clock)
                        f.transport._b11._authority=delivery.api
                        f.transport._routes=delivery.api.routes()
                        own=delivery.projection(physical=True,index=2)
                        delivery.ingest("physical.loan.project",own)
                        number=own["card"]["base"]["number"]
                        # E67: a free card is an authorized C17 projection, not
                        # a public preview or the browser's own inferred list.
                        ready=delivery.projection(index=8)
                        ready["card"]["base"]["name"]="E67 Fictional available territory"
                        delivery.ingest("card.projection.upsert",ready)
                        delivery.ingest("reservation.grant",{k:ready[k] for k in
                            ("card_id","generation","handover_id","card_revision","projection_revision")})
                        mount_mine='''async ([d,p,accountId,mode])=>{
                          const {mountPortalLogin}=await import('/portal-login.mjs');
                          const {renderS12Front}=await import('/s12-front.mjs');
                          window.mineOps=[];
                          window.releaseMine=null;
                          window.unmountLogin=mountPortalLogin(document.querySelector('#portal-login'),{
                            accountId,showMine:true,showMap:true,showActions:true,showAvailable:true,mapBrowserBack:true,
                            renderS12:async asset=>{
                              const canvas=await renderS12Front(asset);
                              if(window.holdE67Front){
                                window.holdE67Front=false;
                                window.e67OldCanvas=canvas;
                                await new Promise(resolve=>window.releaseE67Front=resolve);
                              }
                              return canvas;
                            },createReadyClient:async()=>{
                              const client=await mod.createContentClient(d,p);await client.bootstrap();
                              return {discard:()=>client.discard(),send:async(op,body,ids,signal)=>{
                                mineOps.push(op);
                                if(op==='cards.mine'&&mode==='timeout-once'){
                                  mode='normal';
                                  const fetch=window.fetch;
                                  window.fetch=(_path,options)=>new Promise((_,reject)=>{
                                    if(options.signal!==signal) return reject(new Error('missing signal'));
                                    window.observedMineAbort=false;
                                    signal.addEventListener('abort',()=>{
                                      window.observedMineAbort=true;reject(new Error('PRIVATE_RAW_ERROR_CANARY'));
                                    },{once:true});
                                  });
                                  try { return await client.send(op,body,ids,signal); }
                                  finally { window.fetch=fetch; }
                                }
                                const result=await client.send(op,body,ids,signal);
                                if(op==='loans.return'&&window.loseI51ReturnReceipt){
                                  window.loseI51ReturnReceipt=false;
                                  await new Promise(resolve=>window.dropI51Receipt=resolve);
                                  throw new Error('I51 fictional lost response');
                                }
                                if(op==='cards.mine'&&window.holdI51Refresh){
                                  window.holdI51Refresh=false;
                                  await new Promise(resolve=>window.resumeI51Refresh=resolve);
                                }
                                if(op==='cards.mine'&&mode==='hold'){
                                  mode='normal';await new Promise(resolve=>window.releaseMine=resolve);
                                }
                                return result;
                              }};
                            },
                          });
                        }'''

                        def sign_in(account,mode):
                            page.evaluate(mount_mine,[descriptor,p.digest(descriptor),account,mode])
                            self.assertFalse(page.get_by_role("heading",name="My territories").is_visible())
                            self.assertNotIn("cards.mine",page.evaluate("()=>mineOps"))
                            page.get_by_role("button",name="Sign in with a passkey").click()
                            page.get_by_role("button",name="Continue").click()

                        page.set_viewport_size({"width":320,"height":700})
                        sign_in(f.a,"hold")
                        page.get_by_text("Loading your active territories…").wait_for()
                        self.assertNotIn(number,page.content())
                        page.wait_for_function("typeof releaseMine==='function'")
                        page.evaluate("()=>releaseMine()")
                        page.get_by_text("Territory "+number,exact=True).wait_for()
                        page.get_by_text("Active · Paper",exact=True).wait_for()
                        facts=page.locator("[data-mine-list] .mine-card-facts")
                        facts.get_by_text(own["card"]["base"]["name"],exact=True).wait_for()
                        self.assertRegex(facts.inner_text(),r"Assigned: \d{4}-\d{2}-\d{2}")
                        self.assertNotIn(ADDRESS,facts.inner_html())
                        self.assertEqual(page.evaluate("()=>document.documentElement.scrollWidth"),320)
                        self.assertNotIn("cards.available",page.evaluate("()=>mineOps"))
                        page.get_by_role("button",name="Load available territories").click()
                        available=page.locator("[data-available]")
                        available.get_by_text("E67 Fictional available territory",exact=False).wait_for()
                        self.assertNotIn(ready["card_id"],available.inner_html())
                        self.assertNotIn(ADDRESS,available.inner_html())
                        self.assertNotIn(STREET,available.inner_html())
                        self.assertNotIn(number,available.inner_text())
                        self.assertEqual(page.evaluate("()=>mineOps.filter(x=>x==='cards.available').length"),1)
                        self.assertEqual(page.evaluate("()=>document.documentElement.scrollWidth"),320)
                        # E28 reads C17 details only when the owner opens this card.
                        self.assertNotIn("cards.detail",page.evaluate("()=>mineOps"))
                        map_button=page.get_by_role("button",name="View map · Territory "+number)
                        # Simulate a long list on a short screen with normal HAOS navigation.
                        map_button.evaluate("""button=>{
                          document.querySelector('.territory-map').style.marginTop='1000px';
                          button.addEventListener('click',()=>{window.mapListScroll=scrollY},
                            {once:true,capture:true});
                        }""")
                        map_button.click()
                        map_heading=page.get_by_role("heading",name="Territory map · "+number)
                        map_heading.wait_for()
                        self.assertTrue(map_heading.evaluate("e=>document.activeElement===e"))
                        self.assertTrue(map_heading.evaluate("e=>{const r=e.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight}"))
                        viewport=page.get_by_role("img",name="Geographical territory boundary")
                        viewport.wait_for()
                        outline=page.locator("[data-map-outline]")
                        self.assertTrue(outline.get_attribute("d").startswith("M"))
                        transform=page.locator("[data-map-transform]")
                        # Intercept the external handoff before any browser navigation.
                        page.evaluate("""()=>{window.mapCalls=[];window.open=(...args)=>mapCalls.push(args)}""")
                        maps=page.get_by_role("button",name="Open in Google Maps")
                        page.once("dialog",lambda dialog:dialog.dismiss())
                        maps.click()
                        self.assertEqual(page.evaluate("()=>mapCalls"),[])
                        page.once("dialog",lambda dialog:dialog.accept())
                        maps.click()
                        calls=page.evaluate("()=>mapCalls")
                        self.assertEqual(len(calls),1)
                        self.assertEqual(calls[0][1:],["_blank","noopener,noreferrer"])
                        self.assertRegex(calls[0][0],r"^https://www\.google\.com/maps/search/\?api=1&query=-?\d+\.\d{5}%2C-?\d+\.\d{5}$")
                        self.assertNotIn("google.com",page.content())
                        self.assertTrue(page.evaluate("""async asset=>{
                          const {renderS12Front}=await import('/s12-front.mjs');
                          try { await renderS12Front({...asset,content_sha256:'0'.repeat(64)}); }
                          catch { return true; }
                          return false;
                        }""",own["card"]["s12_front"]))
                        self.assertNotIn("cards.s12",page.evaluate("()=>mineOps"))
                        page.get_by_role("button",name="Show S-12 front").click()
                        front=page.locator("[data-front-view] canvas")
                        front.wait_for(timeout=4000)
                        self.assertTrue(front.evaluate("c=>c.getContext('2d').getImageData(20,c.height-24,8,8).data.some(x=>x<100)"))
                        self.assertNotIn(CANARY,page.content())
                        page.get_by_role("button",name="Hide S-12 front").click()
                        self.assertEqual(front.count(),0)

                        # A slow S-12 decoder must not reopen an old canvas
                        # or block a new view after large-map cancellation.
                        page.evaluate("()=>{window.holdE67Front=true}")
                        page.get_by_role("button",name="Show S-12 front").click()
                        page.wait_for_function("typeof window.releaseE67Front==='function'")
                        page.get_by_role("button",name="Large map",exact=True).click()
                        page.get_by_role("dialog").wait_for()
                        page.keyboard.press("Escape")
                        page.get_by_role("dialog").wait_for(state="hidden")
                        page.get_by_role("button",name="Show S-12 front").click(timeout=4000)
                        front.wait_for(timeout=4000)
                        page.evaluate("()=>window.releaseE67Front()")
                        page.wait_for_function("()=>window.e67OldCanvas.width===0")
                        self.assertTrue(front.evaluate("c=>c!==window.e67OldCanvas && c.width>0"))
                        page.get_by_role("button",name="Hide S-12 front").click()
                        self.assertEqual(front.count(),0)
                        initial=transform.get_attribute("transform")
                        page.get_by_role("button",name="Zoom in").click()
                        self.assertIn("scale(1.25)",transform.get_attribute("transform"))
                        self.assertTrue(page.locator("[data-map-zoom]").is_visible())
                        page.get_by_role("button",name="Large map",exact=True).click()
                        self.assertTrue(page.get_by_role("dialog").is_visible())
                        self.assertTrue(page.locator("[data-map-rotate]").is_visible())
                        self.assertIn("scale(1.25)",transform.get_attribute("transform"))
                        page.keyboard.press("Escape")
                        page.get_by_role("dialog").wait_for(state="hidden")
                        self.assertTrue(viewport.is_visible())
                        before_keys=transform.get_attribute("transform")
                        shortcuts=[{"key":"ArrowLeft","altKey":True},
                                   {"key":"ArrowLeft","metaKey":True},
                                   {"key":"r","ctrlKey":True},
                                   {"key":"r","metaKey":True},
                                   {"key":"+","ctrlKey":True}]
                        for shortcut in shortcuts:
                            self.assertTrue(viewport.evaluate(
                                "(target, keys)=>target.dispatchEvent(new KeyboardEvent('keydown',"
                                "{...keys,bubbles:true,cancelable:true}))",shortcut),shortcut)
                        self.assertEqual(before_keys,transform.get_attribute("transform"))
                        viewport.press("ArrowRight")
                        self.assertIn("translate(18 0)",transform.get_attribute("transform"))
                        page.get_by_role("button",name="Rotate 45°").click()
                        self.assertIn("rotate(45)",transform.get_attribute("transform"))
                        page.get_by_role("button",name="Reset view").click()
                        self.assertEqual(initial,transform.get_attribute("transform"))
                        box=viewport.bounding_box()
                        x,y=box["x"]+box["width"]/2,box["y"]+box["height"]/2
                        cdp.send("Emulation.setTouchEmulationEnabled",{"enabled":True,"maxTouchPoints":2})
                        def pinch():
                            for kind,span in [("touchStart",20),("touchMove",40),("touchEnd",0)]:
                                points=[{"x":x+offset,"y":y,"id":i} for i,offset in
                                        enumerate((-span,span))] if span else []
                                cdp.send("Input.dispatchTouchEvent",{"type":kind,"touchPoints":points})
                        pinch()
                        page.wait_for_function("()=>document.querySelector('[data-map-transform]').getAttribute('transform').includes('scale(2)')")
                        page.get_by_role("button",name="Lock map",exact=True).click()
                        frozen=transform.get_attribute("transform")
                        viewport.press("ArrowRight")
                        self.assertTrue(page.get_by_role("button",name="Zoom in").is_disabled())
                        self.assertEqual(viewport.evaluate("e=>getComputedStyle(e).touchAction"),"auto")
                        self.assertEqual(frozen,transform.get_attribute("transform"))
                        page.get_by_role("button",name="Unlock map").click()
                        page.get_by_role("button",name="Reset view").click()
                        self.assertEqual(initial,transform.get_attribute("transform"))
                        cdp.send("Emulation.setTouchEmulationEnabled",{"enabled":False})
                        page.mouse.move(x,y)
                        page.mouse.down()
                        page.mouse.move(x+20,y+12,steps=3)
                        page.mouse.up()
                        self.assertNotEqual(initial,transform.get_attribute("transform"))
                        for size in ({"width":320,"height":700},{"width":700,"height":320}):
                            page.set_viewport_size(size)
                            self.assertTrue(page.evaluate("()=>document.documentElement.scrollWidth===innerWidth"))
                            self.assertGreater(viewport.bounding_box()["height"],185)
                        page.set_viewport_size({"width":320,"height":700})
                        self.assertEqual(page.evaluate("()=>Object.keys(history.state)"),["ltmFictionalMap"])
                        self.assertRegex(page.evaluate("()=>history.state.ltmFictionalMap"), r"^[a-f0-9-]{36}$")
                        current_url=page.url
                        page.evaluate("()=>history.back()")
                        map_heading.wait_for(state="hidden")
                        self.assertEqual(page.url,current_url)
                        self.assertEqual(outline.get_attribute("d"),"")
                        self.assertEqual(page.evaluate("()=>mineOps.filter(x=>x==='cards.detail').length"),1)
                        self.assertTrue(map_button.evaluate("e=>document.activeElement===e"))
                        self.assertAlmostEqual(page.evaluate("()=>scrollY"),page.evaluate("()=>mapListScroll"),delta=1)
                        page.evaluate("""()=>{window.e67Forwarded=false;
                            addEventListener('popstate',()=>{window.e67Forwarded=true},{once:true});
                            history.forward();}""")
                        page.wait_for_function("()=>window.e67Forwarded && history.state===null")
                        self.assertFalse(map_heading.is_visible())
                        self.assertEqual(outline.get_attribute("d"),"")
                        self.assertEqual(page.evaluate("()=>mineOps.filter(x=>x==='cards.detail').length"),1)
                        page.evaluate("()=>document.querySelector('.territory-map').style.removeProperty('margin-top')")
                        for protected in (ADDRESS,STREET,CANARY,own["loan_id"],own["card_id"]):
                            self.assertNotIn(protected,page.content())
                        self.assertTrue(page.evaluate("()=>document.documentElement.scrollWidth===innerWidth"))
                        page.evaluate('''()=>{document.documentElement.lang='da';
                            document.dispatchEvent(new Event('portal-language-change'));}''')
                        page.get_by_role("heading",name="Mine distrikter").wait_for()
                        page.get_by_text("Distrikt "+number,exact=True).wait_for()
                        page.evaluate("()=>dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))")
                        self.assertNotIn(number,page.content())
                        self.assertNotIn("E67 Fictional available territory",page.content())
                        page.evaluate("()=>dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))")
                        page.get_by_text("Distrikt "+number,exact=True).wait_for()
                        page.get_by_role("button",name="Hent ledige kort").click()
                        ready_number=ready["card"]["base"]["number"]
                        take=page.get_by_role("button",name="Tag kort · Distrikt "+ready_number)
                        take.click()
                        page.get_by_role("button",name="Annuller",exact=True).click()
                        self.assertNotIn("cards.claim",page.evaluate("()=>mineOps"))
                        take.click()
                        page.get_by_role("button",name="Bekræft udlevering").click()
                        page.get_by_text("Kortet er gemt i Portal. Desktop synkroniserer særskilt.").wait_for()
                        page.get_by_text("Distrikt "+ready_number,exact=True).wait_for()
                        self.assertFalse(take.is_visible())
                        self.assertEqual(page.evaluate("()=>mineOps.filter(x=>x==='cards.claim').length"),1)
                        page.get_by_role("button",name="Vis kort · Distrikt "+number).click()
                        page.get_by_role("img",name="Distriktets geografiske afgrænsning").wait_for()
                        page.get_by_role("button",name="Vis S-12-forside").click()
                        front.wait_for(timeout=4000)
                        page.get_by_role("button",name="Log ud af testen").click()
                        self.assertEqual(front.count(),0)
                        self.assertEqual(outline.get_attribute("d"),"")
                        page.get_by_text("Testlogin er afsluttet.").wait_for()
                        self.assertNotIn(number,page.content())
                        page.evaluate("()=>{unmountLogin();document.documentElement.lang='en';}")
                        # Close while an encrypted result is in flight.
                        # The latched result must not repaint the signed-out DOM.
                        sign_in(f.a,"hold")
                        page.get_by_text("Loading your active territories…").wait_for()
                        page.wait_for_function("typeof releaseMine==='function'")
                        page.get_by_role("button",name="Sign out of the test").click()
                        self.assertFalse(page.get_by_role("heading",name="My territories").is_visible())
                        page.evaluate("()=>releaseMine()")
                        page.get_by_text("Test sign-in ended.").wait_for()
                        self.assertNotIn(number,page.content())
                        page.evaluate("()=>unmountLogin()")
                        page.evaluate("""() => {
                            // Shorten only the deliberately stalled read. Restore
                            // the normal timer before retrying against real HTTPS.
                            const schedule=window.setTimeout;
                            window.originalMineTimeout=schedule;
                            window.setTimeout=(fn,ms,...a)=>{
                              if(ms!==10000) return schedule.call(window,fn,ms,...a);
                              window.setTimeout=schedule;
                              return schedule.call(window,fn,250,...a);
                            };
                        }""")
                        sign_in(second,"timeout-once")
                        page.get_by_text("Your territories could not be loaded securely.").wait_for()
                        self.assertTrue(page.evaluate("()=>observedMineAbort"))
                        self.assertTrue(page.evaluate("()=>window.setTimeout===window.originalMineTimeout"))
                        page.evaluate("()=>{delete window.originalMineTimeout;}")
                        self.assertNotIn("PRIVATE_RAW_ERROR_CANARY",page.content())
                        self.assertNotIn(number,page.content())
                        page.get_by_role("button",name="Try again").click()
                        page.get_by_text("You have no active territories.").wait_for()
                        self.assertFalse(page.get_by_role("button",name="Return territory",exact=False).is_visible())
                        self.assertNotIn(number,page.content())
                        self.assertFalse(set(page.evaluate("()=>mineOps")) &
                                         {"cards.detail","cards.s12","cards.available"})
                        self.assertEqual(page.evaluate("()=>[localStorage.length,sessionStorage.length]"),[0,0])
                        page.get_by_role("button",name="Sign out of the test").click()
                        page.get_by_text("Test sign-in ended.").wait_for()
                        page.evaluate("()=>unmountLogin()")

                        # E29 uses the actual encrypted digital loan lifecycle.
                        digital,_,_=delivery.digital(index=3,claimed=False)
                        digital_number=digital["card"]["base"]["number"]
                        page.evaluate(init,args)
                        self.assertEqual(page.evaluate("a=>pk.usePasskey(client,a)",f.a)["kind"],"authenticated")
                        claim=page.evaluate("body=>client.send('cards.claim',body)",delivery.body(digital))
                        self.assertIn("loan_id",claim)
                        self.assertEqual(page.evaluate("()=>client.send('session.logout',{})"),{"closed":True})
                        sign_in(f.a,"normal")
                        return_button=page.get_by_role("button",name="Return territory · Territory "+digital_number)
                        retain_button=page.get_by_role("button",name="Report completed and keep territory · Territory "+digital_number)
                        return_button.click()
                        self.assertTrue(page.get_by_role("checkbox",name="Mark as completed").is_checked())
                        page.get_by_role("button",name="Back to My territories",exact=True).click()
                        self.assertNotIn("loans.return",page.evaluate("()=>mineOps"))
                        retain_button.click()
                        self.assertFalse(page.get_by_role("checkbox",name="Mark as completed").is_visible())
                        page.get_by_role("button",name="Confirm completion",exact=True).click()
                        receipt_line=page.locator("[data-loan-result]")
                        receipt_line.wait_for()
                        self.assertEqual(receipt_line.inner_text(),"The completion is saved in Portal, and you keep the territory. Desktop sync happens separately.")
                        return_button.click()
                        self.assertTrue(page.get_by_role("checkbox",name="Mark as completed").is_checked())
                        page.get_by_role("button",name="Confirm return",exact=True).click()
                        page.get_by_text("The return is saved in Portal. Desktop sync happens separately.",exact=True).wait_for()
                        return_button.wait_for(state="hidden")
                        page.get_by_text("Territory "+number,exact=True).wait_for()
                        ops=page.evaluate("()=>mineOps")
                        self.assertEqual((ops.count("loans.retain"),ops.count("loans.return")),(1,1))
                        page.get_by_role("button",name="Sign out of the test").click()
                        page.get_by_text("Test sign-in ended.").wait_for()
                        page.evaluate("()=>unmountLogin()")

                        # I51: Portal commits a second fictional return, but its
                        # receipt never reaches the UI. Refresh reads state only.
                        delayed,_,_=delivery.digital(index=10,claimed=False)
                        delayed_number=delayed["card"]["base"]["number"]
                        page.evaluate(init,args)
                        self.assertEqual(page.evaluate("a=>pk.usePasskey(client,a)",f.a)["kind"],"authenticated")
                        page.evaluate("b=>client.send('cards.claim',b)",delivery.body(delayed))
                        page.evaluate("()=>client.send('session.logout',{})")
                        sign_in(f.a,"normal")
                        delayed_button=page.get_by_role("button",name="Return territory · Territory "+delayed_number)
                        delayed_button.click()
                        page.evaluate("()=>window.loseI51ReturnReceipt=true")
                        confirm=page.get_by_role("button",name="Confirm return",exact=True)
                        confirm.click()
                        page.wait_for_function("typeof window.dropI51Receipt==='function'")
                        self.assertTrue(confirm.is_disabled())
                        self.assertFalse(receipt_line.is_visible())
                        page.evaluate("()=>window.dropI51Receipt()")
                        page.get_by_text("No receipt came back.",exact=False).wait_for()
                        self.assertTrue(delayed_button.is_disabled())
                        refresh=page.get_by_role("button",name="Refresh My territories",exact=True)
                        page.evaluate("()=>window.holdI51Refresh=true")
                        refresh.click()
                        page.wait_for_function("typeof window.resumeI51Refresh==='function'")
                        self.assertTrue(refresh.is_disabled())
                        page.evaluate("()=>window.resumeI51Refresh()")
                        page.get_by_text("Territory "+number,exact=True).wait_for()
                        self.assertFalse(delayed_button.is_visible())
                        self.assertFalse(receipt_line.is_visible())
                        self.assertEqual(page.evaluate("()=>mineOps.filter(x=>x==='loans.return').length"),1)
                        page.get_by_role("button",name="Sign out of the test").click()
                        page.get_by_text("Test sign-in ended.").wait_for()
                        page.evaluate("()=>unmountLogin()")

                        # E68 explicitly composes a protected synthetic IB reader.
                        # It uses the same B62 connection and current digital loan.
                        from portal.card_assignments import _pack
                        from portal.ib import IBChanges
                        from zoneinfo import ZoneInfo
                        ib_api=IBChanges(f.db,delivery.accounts(f.db),authority=delivery.source,
                                         stream_id=delivery.pstream,clock=f.clock,
                                         synthetic_ib_enabled=True,synthetic_ib_display=True,synthetic_ib_edit=True,
                                         synthetic_ib_case_list=True)
                        f.transport._b11._authority=ib_api
                        f.transport._routes=ib_api.routes()
                        ib_card=delivery.projection(index=9)
                        address=ib_card["card"]["addresses"][0]
                        ib_label="E68 approved synthetic address"
                        address["label"]=ib_label
                        other_label="E68 Second fictional address"
                        ib_card["card"]["addresses"].append(dict(address_id=str(uuid4()),address_revision=1,label=other_label))
                        third=dict(address_id=str(uuid4()),address_revision=1,label="E68 date request address")
                        ib_card["card"]["addresses"].append(third)
                        note="E68 PRIVATE FREE TEXT CANARY"
                        date=f.clock().astimezone(ZoneInfo("Europe/Copenhagen")).date().isoformat()
                        ib_card["ib_entries"]=[
                            dict(ib_id=str(uuid4()),ib_revision=1,address_id=address["address_id"],ib_date=date),
                            dict(ib_id=str(uuid4()),ib_revision=1,address_id=third["address_id"],ib_date=date),
                            dict(ib_id=str(uuid4()),ib_revision=1,approved_note=note,ib_date=date)]
                        ib_card["ib_count"]=3
                        raw=delivery.event("card.projection.upsert",ib_card)
                        minimal={k:v for k,v in ib_card.items() if k not in ("card","ib_entries","ib_count")}
                        minimal["card"]={"base":ib_card["card"]["base"]}
                        f.db.execute("INSERT OR IGNORE INTO test_c16_proofs VALUES (?)",(_pack(minimal),))
                        with delivery.tx():
                            guards=[]
                            self.assertTrue(ib_api.ingest_desktop(raw,final_checks=guards))
                            self.assertTrue(guards)
                            for guard in guards:
                                self.assertLess(f.clock(),guard())
                        delivery.api=ib_api
                        delivery.ingest("reservation.grant",{k:ib_card[k] for k in
                            ("card_id","generation","handover_id","card_revision","projection_revision")})
                        page.evaluate(init,args)
                        self.assertEqual(page.evaluate("a=>pk.usePasskey(client,a)",f.a)["kind"],"authenticated")
                        claim=page.evaluate("body=>client.send('cards.claim',body)",delivery.body(ib_card))
                        self.assertIn("loan_id",claim)
                        self.assertEqual(page.evaluate("()=>client.send('session.logout',{})"),{"closed":True})
                        page.evaluate("""async ([d,p,accountId])=>{
                          const {mountPortalLogin}=await import('/portal-login.mjs');
                          const {mountIbNote}=await import('/ib-note.mjs');
                          const {mountProtectedIbList}=await import('/protected-ib-list.mjs');
                          const {mountIbCaseSummary}=await import('/ib-case-summary.mjs');
                          window.unmountLogin=mountPortalLogin(document.querySelector('#portal-login'),{
                            accountId,showMine:true,showMap:true,showAvailable:true,mountIbList:(panel,options)=>mountProtectedIbList(panel,{
                              ...options,editAgeLimitMs:115000,clock:()=>performance.now()+(window.ibTimeOffset||0),
                            }),
                            mountIbCases:mountIbCaseSummary,mountIbNote,editIb:true,
                            createReadyClient:async()=>{
                              const client=await mod.createContentClient(d,p);await client.bootstrap();
                              return {discard:()=>client.discard(),send:async(op,...args)=>{
                                const result=await client.send(op,...args);
                                if(op==='ib.date.requests') await new Promise(resolve=>window.releaseIbDate=resolve);
                                return result;
                              }};
                            },
                          });
                        }""",[descriptor,p.digest(descriptor),f.a])
                        page.get_by_role("button",name="Sign in with a passkey").click()
                        page.get_by_role("button",name="Continue").click()
                        ib_number=ib_card["card"]["base"]["number"]
                        page.get_by_role("button",name="View map · Territory "+ib_number).click()
                        panel=page.locator("[data-map-ib]")
                        self.assertNotIn(ib_label,page.content())
                        panel.get_by_role("button",name="Show approved addresses").click()
                        panel.get_by_text(ib_label,exact=False).wait_for()
                        self.assertNotIn(note,page.content())
                        entry=page.get_by_label("Note to administrator")
                        self.assertTrue(page.locator("[data-map-note] input").input_value())
                        page.locator("[data-map-note] input").fill(date)
                        entry.fill("E68 NEW SYNTHETIC NOTE")
                        entry.evaluate("""input=>{
                            input.form.requestSubmit();
                            input.form.dispatchEvent(new Event('submit',{cancelable:true}));
                        }""")
                        page.get_by_text("Received by Portal.",exact=True).wait_for(timeout=4000)
                        self.assertEqual(entry.input_value(),"")
                        page.get_by_role("button",name="Refresh case status").click()
                        page.get_by_text("Awaiting administrator.",exact=True).wait_for(timeout=4000)
                        self.assertNotIn("E68 NEW SYNTHETIC NOTE",page.content())
                        self.assertEqual(f.db.execute("SELECT COUNT(*) FROM c65_cases WHERE card_id=?",(ib_card["card_id"],)).fetchone()[0],1)
                        page.get_by_role("button",name="Large map",exact=True).click()
                        self.assertNotIn(ib_label,page.content())
                        page.get_by_role("button",name="Close large map").click()
                        self.assertNotIn(ib_label,page.content())
                        page.get_by_role("button",name="Back to My territories",exact=True).click()
                        self.assertNotIn(ib_label,page.content())
                        self.assertNotIn("Awaiting administrator.",page.content())
                        page.get_by_role("button",name="View map · Territory "+ib_number).click()
                        panel.get_by_role("button",name="Show approved addresses").click()
                        panel.get_by_text(ib_label,exact=False).wait_for()
                        picker=page.get_by_label("Search this territory’s addresses")
                        self.assertNotIn(other_label,page.content())
                        picker.fill("unlisted address")
                        report=page.get_by_role("button",name="Report selected address")
                        self.assertTrue(report.is_disabled())
                        picker.fill("Second fic")
                        page.get_by_role("button",name=other_label).click(timeout=4000)
                        page.locator("[data-map-address] input[type=date]").fill(date)
                        report.click()
                        page.get_by_text("Received by Portal.",exact=True).wait_for(timeout=4000)
                        self.assertEqual(picker.input_value(),"")
                        page.get_by_role("button",name="Refresh case status").click()
                        page.get_by_text("Waiting for Desktop.",exact=True).wait_for(timeout=4000)
                        self.assertNotIn(other_label,page.content())
                        self.assertNotIn(ib_card["ib_entries"][0]["ib_id"],page.content())
                        self.assertNotIn("entry_ref",page.content())
                        target=panel.get_by_role("listitem").filter(has_text=third["label"])
                        change=target.get_by_role("button",name="Request date change")
                        date_input=target.get_by_label("New date")
                        remove_from_target=target.get_by_role("button",name="Request deletion")
                        description="e=>document.getElementById(e.getAttribute('aria-describedby'))?.textContent"
                        address=date_input.evaluate(description)
                        self.assertTrue(address and target.inner_text().startswith(address))
                        self.assertEqual(change.evaluate(description),address)
                        self.assertEqual(remove_from_target.evaluate(description),address)
                        self.assertNotEqual(panel.get_by_role("listitem").filter(has_text=ib_label)
                            .get_by_label("New date").evaluate(description),address)
                        self.assertTrue(change.is_disabled())
                        earlier=(datetime.fromisoformat(date)-timedelta(days=1)).date().isoformat()
                        target.get_by_label("New date").fill(earlier)
                        change.click()
                        page.wait_for_function("typeof window.releaseIbDate==='function'")
                        other_remove=panel.get_by_role("listitem").filter(has_text=ib_label).get_by_role(
                            "button",name="Request deletion")
                        self.assertTrue(other_remove.is_disabled())
                        self.assertTrue(panel.get_by_role("button",name="Reload approved addresses").is_disabled())
                        page.evaluate("()=>window.releaseIbDate()")
                        target.get_by_text("Request received. Awaiting decision.",exact=True).wait_for(timeout=4000)
                        self.assertTrue(other_remove.is_enabled())
                        self.assertTrue(panel.get_by_role("button",name="Reload approved addresses").is_enabled())
                        self.assertEqual(target.get_by_label("New date").input_value(),earlier)
                        self.assertEqual(f.db.execute("SELECT COUNT(*) FROM c65_cases WHERE card_id=? AND kind='ib.date.request'",(ib_card["card_id"],)).fetchone()[0],1)
                        self.assertEqual(target.locator("time").get_attribute("datetime"),date)
                        original=panel.get_by_role("listitem").filter(has_text=ib_label)
                        remove=original.get_by_role("button",name="Request deletion")
                        page.once("dialog",lambda dialog:dialog.dismiss())
                        remove.click()
                        self.assertFalse(remove.is_disabled())
                        page.once("dialog",lambda dialog:dialog.accept())
                        remove.click()
                        original.get_by_text("Request received. Awaiting decision.",exact=True).wait_for(timeout=4000)
                        self.assertTrue(remove.is_disabled())
                        self.assertEqual(f.db.execute("SELECT COUNT(*) FROM c65_cases WHERE card_id=? AND kind='ib.delete.request'",(ib_card["card_id"],)).fetchone()[0],1)
                        entry.fill("E68 UNSENT DRAFT")
                        page.get_by_role("button",name="Sign out of the test").click()
                        page.get_by_text("Test sign-in ended.").wait_for()
                        self.assertEqual(entry.input_value(),"")
                        self.assertNotIn(ib_label,page.content())

                        # A new sign-in must read the persistent case counts and
                        # the authoritative date, not restore the submitted draft.
                        page.get_by_role("button",name="Sign in with a passkey").click()
                        page.get_by_role("button",name="Continue").click()
                        page.get_by_role("button",name="View map · Territory "+ib_number).click()
                        cases=page.locator("[data-map-ib-cases]")
                        cases.get_by_role("button",name="Load my case status").click()
                        cases.get_by_text("Awaiting administrator: 3",exact=True).wait_for(timeout=4000)
                        cases.get_by_text("Waiting for Desktop: 1",exact=True).wait_for(timeout=4000)
                        panel.get_by_role("button",name="Show approved addresses").click()
                        self.assertEqual(target.locator("time").get_attribute("datetime"),date)
                        self.assertEqual(target.get_by_label("New date").input_value(),date)
                        before_expiry=f.db.execute("SELECT COUNT(*) FROM c65_cases").fetchone()[0]
                        page.evaluate("()=>window.ibTimeOffset=120000")
                        target.get_by_label("New date").fill(earlier)
                        target.get_by_role("button",name="Request date change").click()
                        panel.get_by_text("This edit option has expired. Reload approved addresses before submitting.",exact=True).wait_for()
                        self.assertTrue(panel.get_by_role("button",name="Reload approved addresses").evaluate("e=>e===document.activeElement"))
                        self.assertTrue(target.get_by_role("button",name="Request deletion").is_disabled())
                        self.assertEqual(f.db.execute("SELECT COUNT(*) FROM c65_cases").fetchone()[0],before_expiry)
                        panel.get_by_role("button",name="Hide IB").click()
                        self.assertNotIn(ib_label,page.content())
                        self.assertEqual(panel.get_by_role("button",name="Show approved addresses").get_attribute("aria-expanded"),"false")
                        panel.get_by_role("button",name="Show approved addresses").click()
                        self.assertTrue(target.get_by_role("button",name="Request deletion").is_enabled())
                        page.get_by_role("button",name="Sign out of the test").click()
                        page.get_by_text("Test sign-in ended.").wait_for()
                        page.evaluate("()=>unmountLogin()")
                    finally:
                        browser.close()
            finally:
                server.should_exit=True;thread.join(timeout=10)
                listener.close();f.close()


if __name__=="__main__":
    unittest.main()
