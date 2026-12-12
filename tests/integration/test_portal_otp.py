"""C15 synthetic only. No delivery, network dependency or device claims."""
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.account_recovery import AccountRecovery
from portal.invitations import Invitations, PURPOSE
from portal.limited_otp import (ACCOUNT_LIMIT, GLOBAL_LIMIT, SOURCE_LIMIT, TTL, WINDOW,
                                RECOVER, LimitedOTP, direct_peer)
from test_portal_invitations import decision as invite
from test_portal_recovery import decision as reset


def peer(n):
    return direct_peer((f"192.0.2.{n}",443),[])


class Ingress(unittest.TestCase):
    def test_direct_peer_only(self):
        for name in (b"Forwarded",b"X-Forwarded-For",b"x_real_ip",b"x-real-ip",b"CF-Connecting-IP",
                     b"true-client-ip",b"via",b"x-client-ip",b"X-Forwarded-Proto"):
            with self.assertRaises(AccessDenied):
                direct_peer(("192.0.2.1",443),[(name,b"192.0.2.3")])
        for client in (None,("example.invalid",1),("192.0.2.1,192.0.2.2",1),("::",1),
                       ("fe80::1%net",1),("192.0.2.1",0),("192.0.2.1",True)):
            with self.assertRaises(AccessDenied):
                direct_peer(client,[])
        self.assertEqual(peer(1),direct_peer(("::ffff:192.0.2.1",8888),[]))
        self.assertEqual(direct_peer(("2001:db8::1",1),[]),direct_peer(("2001:db8::2",2),[]))

    def test_global_and_source_limits_unknown_handles(self):
        from test_portal_invitations import Issuance
        f = Issuance()
        f.setUp()
        self.addCleanup(f.doCleanups)
        service = AccountRecovery(f.db,f.auth,invitations=f.inv)
        otp = LimitedOTP(service,secret=secrets.token_bytes(32))
        def guess(n, source, now=1000):
            with f.db:
                f.db.execute("BEGIN IMMEDIATE")
                evidence = SimpleNamespace(request_hash=str(n),operation=PURPOSE)
                self.assertFalse(otp.charge(peer(source),evidence,{"otp_id":format(n,"064x")},now))
        def size():
            return f.db.execute("SELECT count(*) FROM c15_attempts").fetchone()[0]
        for n in range(SOURCE_LIMIT+1):
            guess(n,1)
        self.assertEqual(size(),SOURCE_LIMIT)
        for n in range(GLOBAL_LIMIT):
            guess(100+n,n+2)
        self.assertEqual(size(),GLOBAL_LIMIT)
        guess(999,1,1000+WINDOW)
        self.assertEqual(size(),1)
        self.assertEqual(f.db.execute("SELECT count(account_id) FROM c15_attempts").fetchone(),(0,))


def service(f):
    from portal.passkey_auth import create_passkey_transport
    auth = f.authority()
    f.inv = Invitations(f.db,auth,verify_admin=lambda d:d==f.invite,clock=f.clock)
    f.reset = AccountRecovery(f.db,auth,verify_admin=lambda d:d==f.approved,
                              clock=f.clock,invitations=f.inv)
    f.otp = LimitedOTP(f.reset,secret=f.key)
    return create_passkey_transport(f.db,auth,origin=f.origin,rp_id="localhost",keys=f.server,
                                    otp=f.otp,clock=f.clock,monotonic=f.monotonic)


def client(f, source=1):
    from test_portal_passkeys import Client
    class Direct(Client):
        def wire(self,m,**kw):
            return f.transport.exchange(f.origin,self.token,self.seal(m),peer=peer(source))
    c = Direct(f)
    c.begin()
    return c


def invitation(f):
    f.invite = invite(f)
    f.original = f.inv.issue(f.invite)
    return f.otp.issue(f.transport,f.invite)


def recovery(f):
    f.approved = reset(f)
    f.reset.authorize(f.transport,f.approved)
    return f.otp.issue(f.transport,f.approved)


def wrong(body):
    return dict(body,otp=f"{(int(body['otp'])+1)%10**8:08d}")


class Bootstrap(unittest.TestCase):
    def setUp(self):
        from test_portal_passkeys import PasskeyFixture
        class Fixture(PasskeyFixture):
            key = secrets.token_bytes(32)

            def service(self):
                return service(self)

        self.f = f = Fixture()
        self.addCleanup(f.close)
        self.body = invitation(f)

    def reject(self, body, source=1, op=PURPOSE):
        r = client(self.f,source).send(op,body)
        self.assertEqual((r["status"],r["error"]["code"]),("rejected","DENIED"))

    def test_no_bearer_bypass_or_account_hint(self):
        f = self.f
        self.reject({"invitation_token":f.original})
        self.reject(dict(self.body,account_id=str(uuid4())))
        self.reject(self.body,op=RECOVER)
        for change in (dict(account_id=str(uuid4())),dict(publisher_id=str(uuid4())),
                       dict(epoch_id=str(uuid4())),dict(revision=2)):
            with self.assertRaises(AccessDenied):
                f.otp.issue(f.transport,replace(f.invite,**change))
        from test_portal_passkeys import Client
        raw = Client(f)
        raw.begin()
        self.assertEqual(raw.send(PURPOSE,self.body)["status"],"rejected")
        self.assertEqual(client(f).send(PURPOSE,self.body)["kind"],"recovery_only")

    def test_distributed_guesses_reissue_restart(self):
        f = self.f
        for n in range(ACCOUNT_LIMIT-1):
            self.reject(wrong(self.body),n+1)
        f.restart()
        fresh = f.otp.issue(f.transport,f.invite)
        self.assertTrue(fresh["otp_id"] != self.body["otp_id"] and fresh["otp"] != self.body["otp"])
        self.reject(self.body,12)
        self.reject(dict(fresh,otp=self.body["otp"]),13)
        self.reject(fresh,14)
        self.assertEqual(f.count("c13_attempts"),ACCOUNT_LIMIT)
        self.assertEqual(f.db.execute("SELECT count(account_id) FROM c15_attempts").fetchone(),
                         (ACCOUNT_LIMIT,))
        body = recovery(f)
        self.reject(body,15,RECOVER)

    def test_source_persists_across_restart(self):
        f = self.f
        for n in range(SOURCE_LIMIT):
            self.reject(dict(self.body,otp_id=format(n,"064x")))
        f.restart()
        self.reject(self.body)
        self.assertEqual(f.count("c13_attempts"),0)
        self.assertEqual(client(f,2).send(PURPOSE,self.body)["kind"],"recovery_only")

    def test_secret_and_restart_and_replay(self):
        f = self.f
        key = f.key
        self.assertFalse(any(value.encode() in f.path.read_bytes() for value in self.body.values()))
        f.key = secrets.token_bytes(32)
        f.restart()
        self.reject(self.body)
        f.key = key
        f.restart()
        self.assertEqual(client(f).send(PURPOSE,self.body)["kind"],"recovery_only")
        f.restart()
        self.reject(self.body)
        with self.assertRaises(AccessDenied):
            f.otp.issue(f.transport,f.invite)

    def test_expiry_and_revision(self):
        f = self.f
        f.advance(TTL)
        self.reject(self.body)
        fresh = f.otp.issue(f.transport,f.invite)
        f.change("snapshot",1,2,role="publisher",group_id=f.g,enabled=True)
        self.reject(fresh)

    def test_authorization_supersedes_and_race(self):
        f = self.f
        body = recovery(f)
        self.reject(self.body)
        clients = [client(f,2),client(f,3)]
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda c:c.send(RECOVER,body),clients))
        self.assertEqual(sum(r.get("kind")=="recovery_only" for r in outcomes),1)
        self.assertEqual(sum(r.get("status")=="rejected" for r in outcomes),1)
        self.assertEqual(f.count("c15_codes"),0)
        f.restart()
        self.reject(body,4,RECOVER)

    def test_rollback_preserves_charge_and_deadlines(self):
        f = self.f
        c = client(f)
        with patch.object(f.transport,"_response",side_effect=RuntimeError("test")):
            self.assertIsNone(c.send(PURPOSE,self.body))
        self.assertEqual(f.count("c15_attempts"),1)
        self.assertEqual(f.count("c15_codes"),1)
        f.advance(TTL-1)
        def slow(d):
            f.advance(2)
            return True
        with patch.object(f.inv,"verify_admin",side_effect=slow) as verify:
            self.reject(self.body)
            verify.assert_called_once()
        self.assertEqual(f.count("c15_codes"),1)
        self.assertEqual(f.count("c13_attempts"),2)

    def test_http_forwarding_rejected_before_exchange(self):
        import asyncio
        from starlette.requests import Request
        from portal.content_http import install_content_route
        from portal.content_transport import Reply

        f = self.f
        routes = []
        app = SimpleNamespace(post=lambda path:routes.append)
        install_content_route(app,f.transport)
        install_content_route(app,f.transport,direct_socket=True)
        async def send(index,extra):
            async def receive():
                return {"type":"http.request","body":b"test","more_body":False}
            request = Request(dict(type="http",path="/v1/content",scheme="https",
                query_string=b"",client=("192.0.2.1",443),headers=[
                    (b"content-type",b"application/jose"),(b"origin",f.origin.encode()),*extra]),
                receive)
            return await routes[index](request)
        with patch.object(f.transport,"exchange",return_value=Reply(400,"DENIED")) as exchange:
            asyncio.run(send(0,[]))
            asyncio.run(send(1,[(b"forwarded",b"for=192.0.2.4")]))
            asyncio.run(send(1,[(b"x-forwarded-for",b"192.0.2.3"),(b"x-forwarded-for",b"192.0.2.4")]))
            exchange.assert_not_called()
            asyncio.run(send(1,[]))
            exchange.assert_called_once_with(f.origin,None,"test",peer=peer(1))
