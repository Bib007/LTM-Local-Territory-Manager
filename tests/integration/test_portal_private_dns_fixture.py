"""Use the real dedicated fixture launcher; browser execution is an opt-in CI test."""
from datetime import datetime, timezone
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import selectors
import socket
import ssl
import subprocess
import sys
import unittest
from urllib.parse import urlsplit

from portal.config import PortalConfig, PRIVATE_FIXTURE_RP
from portal.content_transport import Reply
from portal.session_security import COOKIE
from test_portal_content_encryption import Client
from test_portal_private_https_preflight import FixtureCA


ROOT = Path(__file__).resolve().parents[2]


class PrivateDNSFixture(FixtureCA, unittest.TestCase):
    def launch(self):
        name = PRIVATE_FIXTURE_RP
        from cryptography.hazmat.primitives import serialization
        from test_portal_private_https_preflight import issue

        certificate = issue(name, self.key, self.ca.subject, self.ca_key, san=name)
        chain = self.write("CERT.pem", certificate.public_bytes(serialization.Encoding.PEM))
        command = [sys.executable, "-u", str(ROOT / "scripts/start_ltm2_private_dns_fixture.py"),
                   "--private-fictional", "--certificate", chain,
                   "--key", self.key_path, "--ca-bundle", self.ca_path]
        proc = subprocess.Popen(command, cwd=self.root, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop, proc)
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=45), "fixture startup timed out")
        line = proc.stdout.readline()
        self.assertTrue(line, proc.stderr.read() if not line else "")
        return json.loads(line)

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.communicate(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    @unittest.skipUnless(os.environ.get("PORTAL_PRIVATE_DNS_LAUNCHER") == "1", "requires the B12 Node fixture bundle")
    def test_https_launcher_serves_exact_origin_and_encrypted_registration(self):
        state = self.launch()
        origin = state["portal"].split("/#", 1)[0]
        base = urlsplit(origin)
        self.assertEqual((base.scheme, base.hostname, state["bind"]),
                         ("https", PRIVATE_FIXTURE_RP, "127.0.0.1"))
        self.assertIs(state["haos_passkey_ready"], False)

        class DirectLoopbackHTTPS(HTTPSConnection):
            def connect(conn):
                raw = socket.create_connection(("127.0.0.1", base.port), timeout=3)
                try:
                    conn.sock = conn._context.wrap_socket(raw, server_hostname=base.hostname)
                except BaseException:
                    raw.close()
                    raise

        ca = ssl.create_default_context(cafile=str(self.ca_path))

        def exchange(path, *, context=ca, method="GET", body=None, headers=None):
            conn = DirectLoopbackHTTPS(base.hostname, base.port, timeout=3, context=context)
            try:
                conn.request(method, path, body=body, headers=headers or {})
                response = conn.getresponse()
                return response.status, response.read(), dict(response.getheaders())
            finally:
                conn.close()

        status, body, _ = exchange("/fixture-sign-in")
        self.assertEqual(status, 200)
        identity = json.loads(body)
        self.assertEqual(identity["descriptor"]["origin"], origin)
        self.assertIn(b"/fixture-login.mjs", exchange("/")[1])
        self.assertEqual(exchange("/fixture-sign-in", headers={"Host": "localhost"})[0], 400)
        self.assertEqual(exchange("/fixture-sign-in", headers={"Host": f"{base.hostname}:9999"})[0], 400)
        with self.assertRaises(ssl.SSLCertVerificationError):
            exchange("/health", context=ssl.create_default_context(cafile=str(self.outsider)))

        class Remote:
            @staticmethod
            def clock():
                return datetime.now(timezone.utc)

            @staticmethod
            def exchange(browser_origin, token, body):
                headers = {"Content-Type": "application/jose", "Origin": browser_origin}
                if token:
                    headers["Cookie"] = f"{COOKIE}={token}"
                code, payload, received = exchange("/v1/content", method="POST",
                                                    body=body, headers=headers)
                return Reply(code, payload.decode("ascii"),
                             encrypted=received.get("content-type") == "application/jose",
                             cookie=received.get("set-cookie"))

        remote = Remote()
        remote.transport = remote
        client = Client(remote, descriptor=identity["descriptor"])
        client.begin()
        invitation = client.send("auth.invitation.verify", {"invitation_token": state["portal_invitation"]})
        self.assertEqual(invitation["kind"], "recovery_only")
        message = client.prepare("auth.options", {"account_id": identity["account_id"]})
        other_origin = client.wire(message, origin=f"https://localhost:{base.port}")
        self.assertEqual((other_origin.status, other_origin.body), (400, "DENIED"))
        options = client.open(client.wire(message), message)
        self.assertEqual(options["publicKey"]["rp"]["id"], PRIVATE_FIXTURE_RP)

    def test_mode_cannot_activate_in_normal_or_persistent_config(self):
        self.assertEqual(PortalConfig(mode="test").fixture_rp, "localhost")
        for options in ({"mode": "development"}, {"mode": "test", "persistent_slot": "no"},
                        {"mode": "test", "host": "0.0.0.0"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                PortalConfig(**options, private_fixture_dns=True)

    @unittest.skipUnless(os.environ.get("PORTAL_PRIVATE_DNS_BROWSER") == "1", "dedicated trusted-RP CI only")
    def test_browser_registers_and_signs_in_with_the_dedicated_rp(self):
        from playwright.sync_api import sync_playwright

        state = self.launch()
        home = self.root / "browser-home"
        nss = home / ".pki/nssdb"
        nss.mkdir(parents=True)
        xdg_nss = home / ".local/share/pki/nssdb"
        xdg_nss.parent.mkdir(parents=True)
        xdg_nss.symlink_to(nss, target_is_directory=True)
        db = f"sql:{nss}"
        subprocess.run(["certutil", "-N", "--empty-password", "-d", db], check=True)
        subprocess.run(["certutil", "-A", "-d", db, "-n", "Disposable Portal test CA",
                        "-t", "C,,", "-i", self.ca_path], check=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                env={**os.environ, "HOME": str(home), "XDG_DATA_HOME": str(home / ".local/share")},
                args=[f"--host-resolver-rules=MAP {PRIVATE_FIXTURE_RP} 127.0.0.1",
                      "--no-proxy-server"],
            )
            context = browser.new_context(locale="en-US", ignore_https_errors=False)
            try:
                page = context.new_page()
                cdp = context.new_cdp_session(page)
                cdp.send("WebAuthn.enable")
                cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                    "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
                    "hasUserVerification": True, "isUserVerified": True,
                    "automaticPresenceSimulation": True,
                }})
                page.goto(state["portal"])
                self.assertTrue(page.evaluate("window.isSecureContext"))
                page.get_by_role("button", name="I have an invitation").click()
                page.get_by_label("Invitation code").fill(state["portal_invitation"])
                page.get_by_role("button", name="Verify invitation").click()
                page.get_by_text("Invitation verified. Now create a passkey.").wait_for()
                page.get_by_role("button", name="Continue on this device").click()
                confirmed = page.get_by_text(
                    "Sign-in confirmed. This test does not display territory data.", exact=True)
                confirmed.wait_for()
                page.get_by_role("button", name="Sign out of the test").click()
                page.get_by_text("Test sign-in ended.").wait_for()
                page.get_by_role("button", name="Sign in with a passkey").click()
                page.get_by_role("button", name="Continue on this device").click()
                confirmed.wait_for()
            finally:
                browser.close()
