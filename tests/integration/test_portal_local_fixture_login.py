"""Exercise the actual C13 and B12 contracts with encrypted fixture requests."""
from datetime import datetime, timezone
import os
from pathlib import Path
import unittest

from portal.config import PortalConfig
from portal.fixture_login import local_fixture_login
from test_portal_content_encryption import Client


class LocalFixtureLogin(unittest.TestCase):
    def config(self, **overrides):
        return PortalConfig(**({"mode": "test", "port": 18790} | overrides))

    def test_ephemeral_authenticated_composition_uses_single_use_invitation(self):
        class Clock:
            @staticmethod
            def clock():
                return datetime.now(timezone.utc)

        f = Clock()
        with local_fixture_login(self.config(profile="load")) as auth:
            f.transport = auth.transport
            path = auth.path
            self.assertTrue(path.is_file())
            self.assertNotIn(auth.invitation.encode(), path.read_bytes())
            self.assertNotIn(auth.invitation, repr(auth))
            self.assertEqual(auth.transport.descriptor()["origin"], "https://localhost:18790")
            a = Client(f)
            a.begin()
            result = a.send("auth.invitation.verify", {"invitation_token": auth.invitation})
            self.assertEqual(result["kind"], "recovery_only")
            opts = a.send("auth.options", {"account_id": auth.account_id})
            self.assertEqual(opts["kind"], "registration")
            self.assertEqual(opts["publicKey"]["rp"]["id"], "localhost")
            self.assertNotEqual(a.send("auth.complete", {"assertion": "not-a-passkey"}),
                                {"kind": "authenticated"})
            b = Client(f)
            b.begin()
            self.assertNotEqual(
                (b.send("auth.invitation.verify", {"invitation_token": auth.invitation}) or {}).get("kind"),
                "recovery_only",
            )
        self.assertFalse(path.exists())

    def test_rejects_non_test_or_persistent_composition(self):
        for config in (self.config(mode="development"),
                       self.config(persistent_slot="not-allowed"), None):
            with self.subTest(config=config), self.assertRaises(ValueError):
                with local_fixture_login(config):
                    self.fail("fixture login opened an unsupported store")


@unittest.skipUnless(os.environ.get("B62_BROWSER_BUNDLE"),
                     "requires the existing B12 Chromium/WebAuthn CI dependencies")
class FixtureLoginBrowser(unittest.TestCase):
    def test_existing_login_controls_from_real_launcher(self):
        import base64
        import hashlib
        import json
        import os
        import selectors
        import signal
        import subprocess
        import sys
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        from playwright.sync_api import sync_playwright

        repo = Path(__file__).resolve().parents[2]
        child = subprocess.Popen(
            [sys.executable, "-u", "scripts/start_ltm2_fixture.py", "--fixture", "small",
             "--https", "--portal-login"], cwd=repo, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(child.stdout, selectors.EVENT_READ)
                self.assertTrue(selector.select(timeout=45), "fixture startup timed out")
            line = child.stdout.readline()
            self.assertTrue(line, "fixture did not produce its ready record")
            ready = json.loads(line)
            self.assertIs(ready["portal_login"], True)
            self.assertIs(ready["sync"], False)
            cert = x509.load_pem_x509_certificate(Path(ready["portal_tls"]["certificate"]).read_bytes())
            key = cert.public_key().public_bytes(serialization.Encoding.DER,
                                                serialization.PublicFormat.SubjectPublicKeyInfo)
            pin = base64.b64encode(hashlib.sha256(key).digest()).decode()
            with sync_playwright() as pw:
                browser = pw.chromium.launch(args=["--ignore-certificate-errors-spki-list=" + pin],
                                             executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"))
                try:
                    context = browser.new_context(locale="en-US")
                    wrong = context.new_page()
                    origin = ready["portal"].split("#", 1)[0]
                    wrong.goto(origin + "#fixture-key=" + "0" * 64)
                    wrong.wait_for_load_state("networkidle")
                    self.assertFalse(wrong.get_by_role("button", name="Sign in with a passkey").is_visible())
                    wrong.close()

                    page = context.new_page()
                    cdp = context.new_cdp_session(page)
                    cdp.send("WebAuthn.enable")
                    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
                        "hasUserVerification": True, "isUserVerified": True,
                        "automaticPresenceSimulation": True,
                    }})
                    page.goto(ready["portal"])
                    page.get_by_role("button", name="I have an invitation").click()
                    code = ready["portal_invitation"]
                    self.assertNotIn(code, page.content())
                    page.get_by_label("Invitation code").fill(code)
                    page.get_by_role("button", name="Verify invitation").click()
                    page.get_by_text("Invitation verified. Now create a passkey.").wait_for()
                    page.get_by_role("button", name="Continue on this device").click()
                    page.get_by_text("Sign-in confirmed. This test does not display territory data.").wait_for()
                    page.get_by_role("button", name="Sign out of the test").click()
                    page.get_by_text("Test sign-in ended.").wait_for()
                    page.get_by_role("button", name="Sign in with a passkey").click()
                    page.get_by_role("button", name="Continue on this device").click()
                    page.get_by_text("Sign-in confirmed. This test does not display territory data.").wait_for()
                    page.get_by_role("button", name="Sign out of the test").click()
                    page.get_by_text("Test sign-in ended.").wait_for()
                    self.assertNotIn(code, page.url)
                    self.assertIsNone(page.evaluate("localStorage.getItem('invitation')"))
                finally:
                    browser.close()
        finally:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
            try:
                child.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate()
                raise
