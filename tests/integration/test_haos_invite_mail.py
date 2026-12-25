"""Beta 3 mail tests never open a network connection or contain real addresses."""
from html.parser import HTMLParser
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from portal.haos_deployment import BETA_ORIGIN
from portal.haos_invite_mail import BetaInviteMail, mail_payload

RECIPIENT = "beta@example.test"
KEY = "fictional-test-key-for-provider"


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.append(dict(attrs)["href"])


class Connection:
    def __init__(self, *, fail=False):
        self.posts = []
        self.fail = fail

    def connect(self):
        pass

    def close(self):
        pass

    def request(self, method, path, body, headers):
        assert method == "POST" and path == "/v3/smtp/email"
        assert headers["api-key"] == KEY
        self.posts.append(json.loads(body))
        if self.fail:
            raise OSError("test timeout after provider accepted the request")

    def getresponse(self):
        reply = BytesIO(b'{"messageId":"<fake@example.test>"}')
        reply.status = 201
        return reply


class InviteMailTests(unittest.TestCase):
    def setUp(self):
        self.account = str(uuid4())
        self.handoff = {"link":f"{BETA_ORIGIN}/#account={self.account}&device-key={'f'*64}",
                        "code":"a"*64, "expires_at":1300}
        self.work = TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.path = Path(self.work.name) / "mail"
        self.conn = Connection()

    def mailer(self):
        return BetaInviteMail(self.path, recipients=(RECIPIENT,), key=KEY,
                              connect=lambda _:self.conn, clock=lambda:1000)

    def test_cta_keeps_code_out_of_url_but_both_mail_formats_include_it(self):
        payload = mail_payload(self.handoff["link"], self.account, RECIPIENT, self.handoff["code"])
        links = Links()
        links.feed(payload["htmlContent"])
        self.assertEqual(links.links,[self.handoff["link"]])
        self.assertIn("Åbn LTM Portal",payload["htmlContent"])
        self.assertIn(self.handoff["link"],payload["textContent"])
        for body in (payload["htmlContent"], payload["textContent"]):
            self.assertIn(self.handoff["code"],body)
        self.assertNotIn(self.handoff["code"],links.links[0])
        with self.assertRaises((ValueError, PermissionError)):
            mail_payload(self.handoff["link"],self.account,RECIPIENT,"invalid")
        for bad in (self.handoff["link"].replace("betaportal.","portal."),
                    self.handoff["link"].replace(self.account,str(uuid4())),
                    self.handoff["link"] + "&code=" + self.handoff["code"]):
            with self.assertRaises((ValueError, PermissionError)):
                mail_payload(bad,self.account,RECIPIENT,self.handoff["code"])

    def test_opt_in_and_explicit_recipient_and_one_submission(self):
        self.assertIsNone(BetaInviteMail.from_options(self.path,{}))
        self.assertIsNone(BetaInviteMail.from_options(self.path,{"beta_invitation_mail":True}))
        self.assertEqual(self.mailer().send(self.handoff,self.account,"other@example.test"),"mail_not_sent")
        self.assertEqual(self.mailer().send(dict(self.handoff,expires_at=1005),self.account,RECIPIENT),"mail_not_sent")
        self.assertFalse(self.conn.posts)
        self.assertEqual(self.mailer().send(self.handoff,self.account,RECIPIENT),"mail_accepted")
        self.assertEqual(self.mailer().send(self.handoff,self.account,RECIPIENT),"mail_not_sent")
        self.assertEqual(len(self.conn.posts),1)
        self.assertIn(self.handoff["code"], self.conn.posts[0]["textContent"])

    def test_uncertain_submission_is_not_replayed_after_restart(self):
        self.conn.fail = True
        self.assertEqual(self.mailer().send(self.handoff,self.account,RECIPIENT),"mail_unknown")
        self.conn.fail = False
        self.assertEqual(self.mailer().send(self.handoff,self.account,RECIPIENT),"mail_not_sent")
        self.assertEqual(len(self.conn.posts),1)
