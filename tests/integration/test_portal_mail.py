"""C63 isolated recipient. No real address, credentials, DNS or socket."""
import json
import os
import re
import secrets
import ssl
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.account_recovery import AccountRecovery
from portal.limited_otp import LimitedOTP, PURPOSE, RECOVER, TTL
from portal.secure_mail import BrevoMail, MailDelivery, local_token
from test_portal_otp import client, invite, reset, service, wrong

TO = "receiver@example.invalid"
FROM = "noreply@example.invalid"
ACCOUNT = "synthetic"
MID = "<synthetic.123@relay.example.invalid>"


class Isolated(unittest.TestCase):
    def fixture(self):
        from test_portal_invitations import Issuance
        f = Issuance()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.invite = f.d
        self.now = f.clock()
        f.clock = lambda:self.now
        f.inv.clock = f.clock
        resetter = AccountRecovery(f.db,f.auth,invitations=f.inv,clock=f.clock)
        f.otp = LimitedOTP(resetter,secret=secrets.token_bytes(32))
        @contextmanager
        def tx(*args):
            with f.db:
                f.db.execute("BEGIN IMMEDIATE")
                yield
        f.transport = SimpleNamespace(_otp=f.otp,_b11=SimpleNamespace(_transaction=tx),
            _origin=None,_time=lambda:int(f.clock().timestamp()))
        f.advance = lambda sec:setattr(self,"now",self.now+timedelta(seconds=sec))
        return f

    def setUp(self):
        self.f = f = self.fixture()
        f.inv.issue(f.invite)
        self.token = secrets.token_urlsafe(32)
        self.request = str(uuid4())
        self.inbox = []
        self.handles = []
        self.enterContext(patch("portal.secure_mail.SENDER",FROM))
        self.sleep = self.enterContext(patch("portal.secure_mail.time.sleep"))
        self.polls = []
        self.provider = BrevoMail(account=ACCOUNT,sender=FROM,destination=TO,
                                       approved=True,local_secret=lambda:self.token)
        def approve(d,rid,account,sender,to):
            return (d,rid,account,sender,to)==(self.decision,self.request,ACCOUNT,FROM,TO)
        self.decision = f.invite
        self.mail = MailDelivery(f.transport,provider=self.provider,authorize=approve,
            handoff=lambda d,r,h:self.handles.append(h) is None)
        self.http = self.enterContext(patch("portal.secure_mail.http.client.HTTPSConnection"))
        self.conn = self.http.return_value
        self.conn.request.side_effect = self.receive
        self.response = self.conn.getresponse.return_value
        self.response.status = 201
        self.response.read.return_value = json.dumps({"messageId":MID}).encode()
        self.report = Mock(status=200)
        self.report.read.side_effect = lambda _:self.events("delivered")

    def events(self,*kinds,**changes):
        rows = [dict({"messageId":MID,"email":TO,"from":FROM,"event":kind,
                      "date":self.f.clock().isoformat()},**changes) for kind in kinds]
        return json.dumps({"events":rows}).encode()

    def receive(self, method, path, body, headers):
        if method == "GET":
            self.polls.append((path,headers.get("api-key")==self.token,self.f.db.in_transaction))
            self.conn.getresponse.return_value = self.report
            return
        self.conn.getresponse.return_value = self.response
        self.inbox.append((method,path,json.loads(body),headers["api-key"]==self.token,
                           self.f.db.in_transaction))

    def send(self):
        return self.mail.deliver(self.decision,self.request)

    def resend(self):
        self.f.advance(31)
        self.request = str(uuid4())
        return self.send()

    def pair(self):
        return {"otp_id":self.handles[-1],"otp":re.search("[0-9]{8}",self.inbox[-1][2]["textContent"])[0]}

    def test_delivery_separation_dedup(self):
        self.assertEqual(self.send(),"accepted")
        self.assertEqual(self.send(),"duplicate")
        self.assertEqual(len(self.inbox),1)
        method,path,data,authenticated,in_tx = self.inbox[0]
        self.assertTrue(authenticated and not in_tx)
        self.assertEqual((method,path),("POST","/v3/smtp/email"))
        self.assertEqual(set(data),{"sender","to","subject","textContent"})
        self.assertEqual((data["sender"]["email"],data["to"][0]["email"]),(FROM,TO))
        pair = self.pair()
        self.assertFalse(any(v in str(data) for v in
                             (self.f.a,self.f.pub,self.token,pair["otp_id"],"http")))
        self.assertFalse(any(v.encode() in self.f.db.serialize() for v in
                             (self.token,TO,pair["otp_id"],pair["otp"])))
        self.assertEqual(self.http.call_args.args,("api.brevo.com",))
        self.assertEqual(len(self.polls),1)
        path,authenticated,in_tx = self.polls[0]
        self.assertTrue(authenticated and not in_tx)
        self.assertEqual(urlsplit(path).path,"/v3/smtp/statistics/events")
        self.assertEqual(parse_qs(urlsplit(path).query),{"messageId":[MID],"limit":["50"],
                                                          "sort":["desc"],"days":["2"]})
        ctx = self.http.call_args.kwargs["context"]
        self.assertTrue(ctx.check_hostname and ctx.verify_mode==ssl.CERT_REQUIRED)
        self.assertGreaterEqual(ctx.minimum_version,ssl.TLSVersion.TLSv1_2)

    def test_missing_approval_and_injection(self):
        self.assertEqual(MailDelivery(self.f.transport).deliver(self.decision,self.request),"denied")
        self.assertEqual(self.mail.deliver(self.decision,str(uuid4())),"denied")
        for field,value in (("_sender","admin@example.invalid"),("_approved",False),
                            ("_destination",TO+"\r\nBcc: other@example.invalid"),
                            ("_destination","other@example.invalid"),("_secret",None)):
            with patch.object(self.provider,field,value):
                self.assertEqual(self.send(),"denied")
        self.http.assert_not_called()
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM c15_codes").fetchone(),(0,))

    def test_retry_before_submission_only(self):
        self.conn.connect.side_effect = [ConnectionRefusedError(),None,None]
        self.assertEqual(self.send(),"accepted")
        self.assertEqual(self.conn.connect.call_count,3)
        self.assertEqual(len(self.inbox),1)

    def test_timeout_and_explicit_resend(self):
        self.conn.getresponse.side_effect = TimeoutError("synthetic")
        self.assertEqual(self.send(),"uncertain")
        self.assertEqual(self.send(),"duplicate")
        self.assertEqual(len(self.inbox),1)
        self.assertFalse(self.handles)
        self.conn.getresponse.side_effect = None
        self.assertEqual(self.resend(),"accepted")
        self.assertEqual(len(self.handles),1)

    def test_rejection_queue_expiry_and_limit(self):
        self.provider._limit = 300
        self.response.status = 403
        self.assertEqual(self.send(),"failed")
        self.response.status = 201
        self.report.read.side_effect = lambda _:self.events("deferred")
        self.assertEqual(self.resend(),"uncertain")
        self.assertEqual(len(self.polls),4)
        self.report.read.side_effect = lambda _:(self.f.advance(TTL),self.events("delivered"))[1]
        self.assertEqual(self.resend(),"expired")
        self.assertEqual(self.resend(),"denied")
        self.assertFalse(self.handles)

    def test_minute_window_one_submission(self):
        ticks = [0]
        self.sleep.side_effect = lambda delay: ticks.append(ticks[-1]+delay)
        self.report.read.side_effect = lambda _: self.events("delivered") if ticks[-1]>=59 else self.events()
        with patch("portal.secure_mail.time.monotonic",side_effect=lambda:ticks[-1]):
            self.assertEqual(self.send(),"accepted")
        self.assertEqual(ticks,[0,15,35,59])
        self.assertEqual((len(self.inbox),len(self.handles)),(1,1))

    def test_response_at_sixty_seconds_never_unlocks(self):
        ticks = [0]
        def late(_):
            ticks[0] = 60
            return self.events("delivered")
        self.report.read.side_effect = late
        with patch("portal.secure_mail.time.monotonic",side_effect=lambda:ticks[0]):
            self.assertEqual(self.send(),"uncertain")
        self.assertEqual((len(self.inbox),len(self.polls),len(self.handles)),(1,1,0))
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM c15_codes").fetchone(),(0,))

    def test_free_events_limit_includes_preflight(self):
        reads = [0]  # Owner preflight on the same endpoint.
        ticks = [0]
        self.sleep.side_effect = lambda delay: ticks.append(ticks[-1]+delay)
        def report(_):
            reads.append(ticks[-1])
            if len(reads)>5:
                raise RuntimeError("event quota exceeded")
            return self.events("delivered") if ticks[-1]>=40 else self.events()
        self.report.read.side_effect = report
        with patch("portal.secure_mail.time.monotonic",side_effect=lambda:ticks[-1]):
            self.assertEqual(self.send(),"accepted")
        self.assertEqual(reads,[0,0,15,35,59])
        self.assertEqual(len(self.inbox),1)

    def test_event_rate_limit_stops_without_retry(self):
        self.report.status = 429
        self.assertEqual(self.send(),"uncertain")
        self.assertEqual((len(self.inbox),len(self.polls),len(self.handles)),(1,1,0))
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM c15_codes").fetchone(),(0,))

    def test_exact_delivery_after_delay(self):
        self.report.read.side_effect = [self.events("deferred"),
            self.events("delivered",email="other@example.invalid"),
            self.events("delivered",messageId="<other@relay.example.invalid>"),
            self.events("delivered","deferred")]
        self.assertEqual(self.send(),"accepted")
        self.assertEqual((len(self.inbox),len(self.polls),len(self.handles)),(1,4,1))
        self.assertTrue(all(auth and not tx for _,auth,tx in self.polls))

    def test_201_without_matching_event_never_unlocks(self):
        self.report.read.side_effect = lambda _:self.events("delivered",email="other@example.invalid")
        self.assertEqual(self.send(),"uncertain")
        self.assertEqual((len(self.inbox),len(self.polls)),(1,4))
        self.report.read.side_effect = lambda _:self.events("delivered",messageId="<other@relay.example.invalid>")
        self.assertEqual(self.resend(),"uncertain")
        self.assertFalse(self.handles)
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM c15_codes").fetchone(),(0,))

    def test_conflict_and_stale_delivery(self):
        self.report.read.side_effect = lambda _:self.events("delivered","hardBounce")
        self.assertEqual(self.send(),"failed")
        self.report.read.side_effect = lambda _:self.events("delivered",date="2001-01-01T00:00:00Z")
        self.assertEqual(self.resend(),"uncertain")
        self.assertFalse(self.handles)

    def test_quota_and_poll_timeout_no_repost(self):
        self.response.status = 429
        self.assertEqual(self.send(),"failed")
        self.assertFalse(self.polls)
        self.response.status = 201
        self.report.read.side_effect = TimeoutError("synthetic")
        self.assertEqual(self.resend(),"uncertain")
        self.assertEqual(self.resend(),"denied")
        self.assertEqual((len(self.inbox),len(self.polls),len(self.handles)),(2,1,0))

    def test_free_plan_rolling_cap(self):
        self.provider._limit = 300
        db = self.f.db
        db.executemany("INSERT INTO c63_brevo_budget VALUES(?)",
                       [(int(self.f.clock().timestamp()),)]*299)
        self.assertEqual(self.send(),"accepted")
        self.assertEqual(self.resend(),"denied")
        self.assertEqual(len(self.inbox),1)
        self.provider._limit = 301
        with self.assertRaises(AccessDenied):
            self.provider._key()

    def test_malformed_submission_and_failed_poll(self):
        self.response.read.return_value = b'{"messageId":"bad&email=other"}'
        self.assertEqual(self.send(),"uncertain")
        self.assertFalse(self.polls)
        self.response.read.return_value = json.dumps({"messageId":MID}).encode()
        self.report.status = 429
        self.assertEqual(self.resend(),"uncertain")
        self.assertFalse(self.handles)

    def test_rollback_before_send(self):
        self.f.db.execute("""CREATE TEMP TRIGGER fail_mail BEFORE INSERT ON c15_codes
            BEGIN SELECT RAISE(ABORT,'test'); END""")
        self.assertEqual(self.send(),"denied")
        self.http.assert_not_called()
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM c63_delivery").fetchone(),(0,))
        self.f.db.execute("DROP TRIGGER fail_mail")
        self.assertEqual(self.send(),"accepted")

    def test_commit_failure_remains_reserved(self):
        inject_commit_failure(self.f.db)
        self.assertEqual(self.send(),"uncertain")
        self.assertEqual(len(self.handles),1)
        self.assertEqual(self.f.db.execute("SELECT status FROM c63_delivery").fetchone(),("reserved",))
        self.assertEqual(self.send(),"duplicate")
        self.assertEqual(len(self.inbox),1)

    def test_deadline_crossed_during_ack(self):
        def late(d,r,h):
            self.f.advance(TTL)
            return True
        self.mail.handoff = late
        self.assertEqual(self.send(),"expired")
        self.assertEqual(self.f.db.execute("SELECT status FROM c63_delivery").fetchone(),("expired",))
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM c15_codes").fetchone(),(0,))

    def test_handoff_failure_invalidates(self):
        self.mail.handoff = lambda *args:False
        self.assertEqual(self.send(),"uncertain")
        self.assertEqual(self.f.db.execute("SELECT count(*) FROM c15_codes").fetchone(),(0,))

    @unittest.skipUnless(os.name=="posix","POSIX secret source")
    def test_secret_permissions(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/"synthetic"
            path.write_text(self.token)
            path.chmod(0o644)
            with self.assertRaises(AccessDenied):
                local_token(path)()
            path.chmod(0o600)
            self.assertTrue(local_token(path)()==self.token)


class Encrypted(unittest.TestCase):
    setUp = Isolated.setUp
    send = Isolated.send
    resend = Isolated.resend
    receive = Isolated.receive
    events = Isolated.events
    pair = Isolated.pair

    def fixture(self):
        from test_portal_passkeys import PasskeyFixture
        class Fixture(PasskeyFixture):
            key = secrets.token_bytes(32)
            def service(self):
                return service(self)
        f = Fixture()
        self.addCleanup(f.close)
        f.invite = invite(f)
        return f

    def test_invite_resend_replay_and_budget(self):
        f = self.f
        self.assertEqual(self.send(),"accepted")
        old = self.pair()
        self.assertEqual(client(f).send(PURPOSE,wrong(old))["status"],"rejected")
        self.assertEqual(self.resend(),"accepted")
        self.assertEqual(f.count("c15_attempts"),1)
        fresh = self.pair()
        self.assertTrue(old["otp_id"] != fresh["otp_id"] and old["otp"] != fresh["otp"])
        self.assertEqual(client(f).send(PURPOSE,old)["status"],"rejected")
        self.assertEqual(client(f).send(PURPOSE,fresh)["kind"],"recovery_only")
        self.assertEqual(client(f).send(PURPOSE,fresh)["status"],"rejected")

    def test_recovery_expiry_and_restart(self):
        f = self.f
        self.decision = f.approved = reset(f)
        f.reset.authorize(f.transport,f.approved)
        self.assertEqual(self.send(),"accepted")
        pair = self.pair()
        f.restart()
        self.mail.transport = f.transport
        self.assertEqual(self.send(),"duplicate")
        f.advance(TTL)
        self.assertEqual(client(f).send(RECOVER,pair)["status"],"rejected")
        self.assertEqual(self.resend(),"accepted")
        self.assertEqual(client(f).send(RECOVER,self.pair())["kind"],"recovery_only")

    def test_concurrent_dedup(self):
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda _:self.send(),range(2)))
        self.assertCountEqual(outcomes,["accepted","duplicate"])
        self.assertEqual(len(self.inbox),1)

    def restart(self):
        self.f.restart()
        self.mail.transport = self.f.transport

    def state(self):
        return self.f.db.execute("SELECT status FROM c63_delivery ORDER BY created").fetchall()

    def test_queued_factors_denied_and_restart_keeps_pilot_cap(self):
        f = self.f
        pairs = []
        issue = f.otp._issue_locked
        def capture(*args,**kw):
            pairs.append(issue(*args,**kw))
            return pairs[-1]
        attempts = []
        def delayed(_):
            if not attempts:
                attempts.append(client(f).send(PURPOSE,pairs[-1])["status"])
            return self.events("deferred")
        self.report.read.side_effect = delayed
        with patch.object(f.otp,"_issue_locked",side_effect=capture):
            self.assertEqual(self.send(),"uncertain")
        self.assertEqual(attempts,["rejected"])
        self.assertFalse(self.handles)
        self.assertEqual(f.count("c15_attempts"),1)
        self.restart()
        self.assertEqual(client(f).send(PURPOSE,pairs[0])["status"],"rejected")
        self.report.read.side_effect = lambda _:self.events("delivered")
        self.assertEqual(self.resend(),"accepted")
        self.restart()
        self.assertEqual(self.resend(),"denied")
        self.assertEqual(len(self.inbox),2)
        self.assertEqual(f.count("c63_brevo_budget"),2)

    def test_revocation_while_polling(self):
        def revoked(_):
            self.f.change("disable",1,2)
            return self.events("delivered")
        self.report.read.side_effect = revoked
        self.assertEqual(self.send(),"expired")
        self.assertFalse(self.handles)
        self.assertEqual(self.state(),[("expired",)])

    def test_pending_during_handoff_then_accepted(self):
        from threading import Event
        entered, release = Event(), Event()
        f = self.f
        def wait_for_ack(d,r,h):
            self.handles.append(h)
            entered.set()
            return release.wait(10)
        self.mail.handoff = wait_for_ack
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(self.send)
            try:
                self.assertTrue(entered.wait(5))
                self.assertFalse(f.db.in_transaction)
                self.assertEqual(self.state(),[("reserved",)])
                pair = self.pair()
                self.assertEqual(client(f).send(PURPOSE,pair)["status"],"rejected")
                self.assertEqual(f.count("c15_attempts"),1)
                self.assertEqual(self.send(),"duplicate")
            finally:
                release.set()
            self.assertEqual(result.result(),"accepted")
        self.restart()
        self.assertEqual(self.state(),[("accepted",)])
        self.assertEqual(client(f).send(PURPOSE,pair)["kind"],"recovery_only")
        self.assertEqual(len(self.inbox),1)

    def test_crash_after_post_before_provider_reply(self):
        class Crash(BaseException):
            pass
        captured = []
        issue = self.f.otp._issue_locked
        def capture(*args,**kwargs):
            pair = issue(*args,**kwargs)
            captured.append(pair)
            return pair
        self.conn.getresponse.side_effect = Crash()
        with patch.object(self.f.otp,"_issue_locked",side_effect=capture):
            with self.assertRaises(Crash):
                self.send()
        self.restart()
        self.assertEqual(self.state(),[("reserved",)])
        self.assertFalse(self.handles)
        self.assertEqual(self.send(),"duplicate")
        self.assertEqual(client(self.f).send(PURPOSE,captured[0])["status"],"rejected")
        self.assertEqual(len(self.inbox),1)

    def test_crash_with_handle_in_client(self):
        class Crash(BaseException):
            pass
        def interrupted(d,r,h):
            self.handles.append(h)
            raise Crash()
        self.mail.handoff = interrupted
        with self.assertRaises(Crash):
            self.send()
        self.restart()
        self.assertEqual(self.state(),[("reserved",)])
        self.assertEqual(client(self.f).send(PURPOSE,self.pair())["status"],"rejected")
        self.assertEqual(self.send(),"duplicate")

    def test_failed_final_commit_after_ack(self):
        f = self.f
        self.decision = f.approved = reset(f)
        f.reset.authorize(f.transport,f.approved)
        def ack(d,r,h):
            self.handles.append(h)
            inject_commit_failure(f.db)
            return True
        self.mail.handoff = ack
        self.assertEqual(self.send(),"uncertain")
        self.assertFalse(f.db.in_transaction)
        self.restart()
        self.assertEqual(self.state(),[("reserved",)])
        self.assertEqual(self.send(),"duplicate")
        self.assertEqual(client(f).send(RECOVER,self.pair())["status"],"rejected")
        self.mail.handoff = lambda d,r,h:self.handles.append(h) is None
        self.assertEqual(self.resend(),"accepted")
        self.assertEqual(client(f).send(RECOVER,self.pair())["kind"],"recovery_only")

    def test_revocation_during_handoff(self):
        def revoke(d,r,h):
            self.handles.append(h)
            self.f.change("disable",1,2)
            return True
        self.mail.handoff = revoke
        self.assertEqual(self.send(),"expired")
        self.assertEqual(self.state(),[("expired",)])
        self.assertEqual(client(self.f).send(PURPOSE,self.pair())["status"],"rejected")

    def test_resend_overtakes_old_ack(self):
        from threading import Event
        entered, release = Event(), Event()
        first = self.request
        self.mail.authorize = lambda d,r,*args:r in (first,self.request) and d==self.decision
        def handoff(d,r,h):
            self.handles.append(h)
            if r == first:
                entered.set()
                return release.wait(10)
            return True
        self.mail.handoff = handoff
        with ThreadPoolExecutor(1) as pool:
            old = pool.submit(self.send)
            try:
                self.assertTrue(entered.wait(5))
                stale = self.pair()
                self.assertEqual(self.resend(),"accepted")
            finally:
                release.set()
            self.assertEqual(old.result(),"expired")
        self.assertEqual(self.state(),[("expired",),("accepted",)])
        self.assertEqual(client(self.f).send(PURPOSE,stale)["status"],"rejected")
        self.assertEqual(client(self.f).send(PURPOSE,self.pair())["kind"],"recovery_only")

    def test_mismatched_receipt_and_downgrade(self):
        self.assertEqual(self.send(),"accepted")
        f = self.f
        f.db.execute("UPDATE c63_delivery SET handle_hash=zeroblob(32)")
        self.assertEqual(client(f).send(PURPOSE,self.pair())["status"],"rejected")
        f.db.execute("UPDATE c15_codes SET delivery_hash=x''")
        self.assertEqual(client(f).send(PURPOSE,self.pair())["status"],"rejected")


def inject_commit_failure(db):
    # A deferred constraint fails at COMMIT, after the accepted UPDATE succeeds.
    db.execute("CREATE TEMP TABLE parent(id INTEGER PRIMARY KEY)")
    db.execute("""CREATE TEMP TABLE child(id INTEGER REFERENCES parent(id)
        DEFERRABLE INITIALLY DEFERRED)""")
    db.execute("""CREATE TEMP TRIGGER fail_commit AFTER UPDATE ON main.c63_delivery
        WHEN NEW.status='accepted' BEGIN INSERT INTO child VALUES(1); END""")
