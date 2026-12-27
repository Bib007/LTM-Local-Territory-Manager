"""Beta 3 mail tests never open a network connection or contain real addresses."""
from html.parser import HTMLParser
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from portal.haos_deployment import BETA_ORIGIN
from portal.haos_invite_mail import BetaInviteMail, InviteContact, InviteMailContext, mail_payload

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
            self.assertIn("Næste",body)
            self.assertIn("Videre",body)
            self.assertIn("Næste gang logger du ind med adgangsnøglen",body)
        self.assertNotIn(self.handoff["code"],links.links[0])
        with self.assertRaises((ValueError, PermissionError)):
            mail_payload(self.handoff["link"],self.account,RECIPIENT,"invalid")
        for bad in (self.handoff["link"].replace("betaportal.","portal."),
                    self.handoff["link"].replace(self.account,str(uuid4())),
                    self.handoff["link"] + "&code=" + self.handoff["code"]):
            with self.assertRaises((ValueError, PermissionError)):
                mail_payload(bad,self.account,RECIPIENT,self.handoff["code"])

    def test_reviewed_transfer_mail_uses_same_recipient_and_one_submission_guard(self):
        mailer = self.mailer()
        self.assertEqual(mailer.send(self.handoff,self.account,"other@example.test",group_transfer=True),
                         "mail_not_sent")
        self.assertEqual(mailer.send(self.handoff,self.account,RECIPIENT,group_transfer=True),
                         "mail_accepted")
        self.assertEqual(mailer.send(self.handoff,self.account,RECIPIENT),"mail_not_sent")
        payload, = self.conn.posts
        self.assertEqual(payload["to"],[{"email":RECIPIENT}])
        self.assertIn("Ny adgangsnøgle",payload["subject"])
        links = Links()
        links.feed(payload["htmlContent"])
        self.assertEqual(links.links,[self.handoff["link"]])
        self.assertNotIn(self.handoff["code"],links.links[0])
        for version in ("htmlContent","textContent"):
            self.assertIn("Engangskode til gruppeflytning",payload[version])
            self.assertIn("Brug koden med det samme. Den udløber hurtigt.",payload[version])
            self.assertIn("Vent på administratorens bekræftelse",payload[version])
            self.assertIn(self.handoff["code"],payload[version])
            self.assertNotIn("Jeg har en invitation",payload[version])

    def test_congregation_and_contacts_in_both_formats_without_mail_header_injection(self):
        context = InviteMailContext("Fiktiv <Nord>\nBcc: usynlig",
            InviteContact("Fiktiv Anna","+4512345678"),
            (InviteContact("Fiktiv Bo",""),InviteContact("Fiktiv Ida","not a phone")))
        payload = mail_payload(self.handoff["link"],self.account,RECIPIENT,self.handoff["code"],context=context)
        self.assertIn("Fiktiv <Nord>",payload["subject"])
        self.assertNotIn("\n",payload["subject"])
        self.assertIn("Fiktiv &lt;Nord&gt;",payload["htmlContent"])
        self.assertNotIn("Fiktiv <Nord>",payload["htmlContent"])
        self.assertEqual(payload["to"],[{"email":RECIPIENT}])
        for version in ("htmlContent","textContent"):
            for name in ("Fiktiv Anna","Fiktiv Bo","Fiktiv Ida","+4512345678","Gruppetilsynsmand","Distriktstjener"):
                self.assertIn(name,payload[version])
            self.assertNotIn("not a phone",payload[version])

    def test_contact_selection_is_scoped_to_approved_fictional_workspace(self):
        from types import SimpleNamespace
        from haos_publisher_selection import _invite_mail_context

        rows = [
            {"name":"Fiktiv Alta","group":"Nord","group_role":"overseer","contact_phone":"+4512345678"},
            {"name":"Anden gruppes kontakt","group":"Syd","group_role":"overseer","contact_phone":"+4587654321"},
            {"name":"Fiktiv Keld","group":"Syd","group_role":"territory_servant"},
            {"name":"Ikke kontakt","group":"Nord","group_role":"assistant","contact_phone":"+4512340000"},
        ]
        store = SimpleNamespace(all=lambda module: rows,
                                require=lambda module,key: {"congregation":"Fiktiv menighed"})
        context = _invite_mail_context(store,SimpleNamespace(fictional_workspace=True,group="Nord"))
        self.assertEqual(context.congregation,"Fiktiv menighed")
        self.assertEqual(context.overseer,InviteContact("Fiktiv Alta","+4512345678"))
        self.assertEqual(context.territory_servants,(InviteContact("Fiktiv Keld"),))
        self.assertEqual(_invite_mail_context(store,SimpleNamespace(fictional_workspace=False,group="Nord")),
                         InviteMailContext())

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

    def test_typed_recipient_requires_same_reviewed_address_admin_and_one_send(self):
        from haos_publisher_selection import PublisherSelection, SelectionConfirmation

        other = "chosen@example.test"
        wrong = "other@example.test"
        selected = PublisherSelection("beta","admin",1,"fake-person","Fiktiv Anna","TEST-Nord",
                                      fictional_workspace=True)
        mailer = BetaInviteMail(self.path, recipients=(), key=KEY, reviewed_address=True,
                                connect=lambda _:self.conn, clock=lambda:1000)
        send = lambda token, selection, address: mailer.send(self.handoff,self.account,address)
        confirmations = SelectionConfirmation(approve=lambda *_:self.fail("Unexpected direct approval"),
                                              mail=(mailer,send))

        def prepare():
            preview = confirmations.prepare("session",selected)
            self.assertTrue(preview["review_mail_address"])
            self.assertNotIn("mail_recipients",preview)
            return preview["confirmation"]

        legacy = PublisherSelection("beta","admin",1,"fake-person","TEST-ANNA","TEST-Nord")
        legacy_preview = confirmations.prepare("session",legacy)
        self.assertNotIn("review_mail_address",legacy_preview)
        with self.assertRaises(PermissionError):
            confirmations.commit("session",{"confirmation":legacy_preview["confirmation"],"review_recipient":other})
        with self.assertRaises(PermissionError):
            confirmations.commit("session",{"confirmation":prepare(),"recipient":other})
        for invalid in ("two@example.test,other@example.test","chosen@example.test\nBcc: other@example.test"):
            with self.assertRaises(PermissionError):
                confirmations.commit("session",{"confirmation":prepare(),"review_recipient":invalid})
        permit = prepare()
        review=confirmations.commit("session",{"confirmation":permit,"review_recipient":other})
        self.assertEqual(review["recipient"],other)
        self.assertEqual(self.conn.posts,[])
        with self.assertRaises(PermissionError):
            confirmations.commit("another-session",{"confirmation":review["confirmation"],"recipient":other})
        with self.assertRaises(PermissionError):
            confirmations.commit("session",{"confirmation":review["confirmation"],"recipient":wrong})
        self.assertEqual(self.conn.posts,[])
        review=confirmations.commit("session",{"confirmation":prepare(),"review_recipient":other})
        self.assertEqual(confirmations.commit("session",{"confirmation":review["confirmation"],"recipient":other}),
                         "mail_accepted")
        self.assertEqual([body["to"] for body in self.conn.posts],[[{"email":other}]])
        with self.assertRaises(PermissionError):
            confirmations.commit("session",{"confirmation":review["confirmation"],"recipient":other})

    def test_current_ha_options_do_not_unlock_typed_recipient(self):
        enabled = BetaInviteMail.from_options(self.path, {"beta_invitation_mail":True,
                                             "beta_invitation_mailboxes":RECIPIENT,"beta_invitation_brevo_key":KEY})
        self.assertFalse(enabled.reviewed_address)
        with self.assertRaises(PermissionError):
            enabled.authorize("unlisted@example.test")
