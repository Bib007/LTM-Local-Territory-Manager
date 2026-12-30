"""Test-only assertions for Supervisor's fictional, non-network F32 sender."""
import json
from pathlib import Path
import ssl
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from f32_supervisor_mail import Connection, KEY, LEGACY_OPTIONS, REPLACEMENT, install_test_connector
from portal.haos_deployment import BETA_ORIGIN
from portal.haos_invite_mail import BetaInviteMail
from portal.haos_invite_mail_settings import InviteMailSettings
from portal.secure_mail import BrevoMail


class F32SupervisorMailTests(unittest.TestCase):
    def test_normal_payload_and_mail_budget_use_only_the_fixture_connector(self):
        account = str(uuid4())
        handoff = {"link":f"{BETA_ORIGIN}/#account={account}&device-key={'a'*64}",
                   "code":"b"*64, "expires_at":int(time.time())+120}
        with tempfile.TemporaryDirectory() as path, patch.object(
                BetaInviteMail.__init__,"__kwdefaults__",dict(BetaInviteMail.__init__.__kwdefaults__)):
            self.assertIs(BetaInviteMail.__init__.__kwdefaults__["connect"],BrevoMail._connection)
            install_test_connector()
            with self.assertRaises(ValueError):
                install_test_connector()
            mailer = BetaInviteMail(Path(path),recipients=(),key=KEY,reviewed_address=True)
            self.assertIs(mailer.connect,Connection)
            with patch("socket.create_connection",side_effect=AssertionError("Unexpected network connection")):
                self.assertEqual(mailer.send(handoff,account,"f32-replacement@example.test"),"mail_accepted")
                self.assertEqual(mailer.send(handoff,account,"f32-replacement@example.test"),"mail_not_sent")

    def test_adopt_legacy_without_send_then_reopen_without_options(self):
        account = str(uuid4())
        handoff = {"link":f"{BETA_ORIGIN}/#account={account}&device-key={'a'*64}",
                   "code":"b"*64, "expires_at":int(time.time())+120}
        with tempfile.TemporaryDirectory() as directory, patch.object(
                BetaInviteMail.__init__,"__kwdefaults__",dict(BetaInviteMail.__init__.__kwdefaults__)), \
                patch("socket.create_connection",side_effect=AssertionError("Unexpected network connection")):
            install_test_connector()
            path = Path(directory)/"invite-mail"
            legacy = InviteMailSettings(path,legacy_mailer=BetaInviteMail.from_options(path,LEGACY_OPTIONS))
            self.assertEqual(legacy.state(),{"mode":"legacy"})
            with self.assertRaises(PermissionError):
                legacy.mailer().authorize(REPLACEMENT)
            with patch.object(Connection,"request",side_effect=AssertionError("Adoption must not send")):
                self.assertEqual(legacy.adopt_legacy(),{"mode":"reviewed"})
            self.assertFalse((path/"send-budget").exists())
            restarted = InviteMailSettings(path,legacy_mailer=BetaInviteMail.from_options(
                path,{"beta_invitation_mail":False}))
            self.assertEqual(restarted.state(),{"mode":"reviewed"})
            with self.assertRaises(PermissionError):
                restarted.adopt_legacy()
            self.assertEqual(restarted.mailer().send(handoff,account,REPLACEMENT),"mail_accepted")
            self.assertEqual(len((path/"send-budget").read_bytes().splitlines()),1)

    def test_rejects_unapproved_recipient_endpoint_and_weakened_tls(self):
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        headers = {"api-key":KEY,"Content-Type":"application/json","Accept":"application/json"}
        base = {"to":[{"email":"f32-original@example.test"}]}
        for method,path,payload,key in (
            ("GET","/v3/smtp/email",base,KEY),
            ("POST","/other",base,KEY),
            ("POST","/v3/smtp/email",{"to":[{"email":"unapproved@example.test"}]},KEY),
            ("POST","/v3/smtp/email",{**base,"bcc":[{"email":"unapproved@example.test"}]},KEY),
            ("POST","/v3/smtp/email",base,"wrong-fictional-key"),
        ):
            with self.subTest(method=method,path=path):
                conn = Connection(context)
                conn.connect()
                with self.assertRaises(ValueError):
                    conn.request(method,path,json.dumps(payload).encode(),dict(headers,**{"api-key":key}))
                with self.assertRaises(ValueError):
                    conn.getresponse()
        context.check_hostname = False
        with self.assertRaises(ValueError):
            Connection(context)

    def test_group_only_capture_is_single_post_and_not_external_mail(self):
        from f32_supervisor_mail import GROUP

        account = str(uuid4())
        handoff = {"link":f"{BETA_ORIGIN}/#account={account}&device-key={'a'*64}",
                   "code":"b"*64,"expires_at":int(time.time())+60}
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            capture=root/"capture"
            with patch.dict("os.environ",{"LTM_CI_F71_MAIL_CAPTURE":"1"}), \
                    patch("f32_supervisor_mail._CAPTURE",capture), \
                    patch("socket.create_connection",side_effect=AssertionError("Unexpected network connection")):
                mailer=BetaInviteMail(root/"budget",recipients=(GROUP,),key=KEY,connect=Connection)
                self.assertEqual(mailer.send(handoff,account,GROUP,group_transfer=True),"mail_accepted")
                self.assertEqual(mailer.send(handoff,account,GROUP,group_transfer=True),"mail_not_sent")
                self.assertEqual(json.loads(capture.read_bytes()),
                    {"account":account,"code":handoff["code"],"recipient":GROUP,"link":handoff["link"]})
                self.assertEqual(capture.stat().st_mode&0o777,0o600)
                self.assertEqual(len((root/"budget"/"send-budget").read_bytes().splitlines()),1)

    def test_not_in_either_release_role_map(self):
        root = Path(__file__).resolve().parents[2]
        for name in ("desktop","portal"):
            self.assertNotIn("f32_supervisor_mail", (root/"packaging"/"haos-beta1"/f"{name}.json").read_text())


if __name__ == "__main__":
    unittest.main()
