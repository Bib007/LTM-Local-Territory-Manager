"""Actual subprocess, HTTPS edge/origin and Chromium CDP virtual passkey."""
import base64
import hashlib
import http.client
import json
from pathlib import Path
import queue
import ssl
import subprocess
import sys
import threading
import unittest
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.sync_api import sync_playwright, expect
from manual.server import validate_bind

ROOT = Path(__file__).resolve().parents[1]


class ManualTests(unittest.TestCase):
    def test_bind_defaults_and_lan_opt_in(self):
        validate_bind("localhost", "127.0.0.1", False)
        for host, ip, lan in (
            ("localhost", "0.0.0.0", False), ("localhost", "192.168.1.1", False),
            ("ltm-a61.test", "0.0.0.0", True), ("ltm.example.com", "192.168.1.1", True),
            ("192.168.1.1", "192.168.1.1", True), ("ltm-a61.test", "8.8.8.8", True),
        ):
            with self.subTest(host=host, ip=ip), self.assertRaises(ValueError):
                validate_bind(host, ip, lan)

    def test_startup_browser_proxy_and_reset(self):
        proc = subprocess.Popen([sys.executable, "-u", "-m", "manual.server", "--port", "0"],
                                cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        lines = queue.Queue()
        def read():
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            line = lines.get(timeout=30)
            self.assertTrue(line and line.startswith("READY "), line)
            info = json.loads(line.removeprefix("READY "))
            url = info["url"]
            port = urlsplit(url).port
            self.assertEqual(info["rp_id"], "localhost")
            self.assertFalse(info["lan"])
            self.assertTrue(Path(info["ca_file"]).is_file())
            def request(path, headers=None, body=None, context=None):
                conn = http.client.HTTPSConnection("localhost", port,
                    context=context or ssl.create_default_context(cafile=info["ca_pem"]), timeout=5)
                try:
                    conn.request("GET" if body is None else "POST", path, body=body, headers=headers or {})
                    res = conn.getresponse()
                    return res.status, res.read(), res.getheader("Cache-Control")
                finally:
                    conn.close()
            self.assertEqual(request("/")[0], 200)
            self.assertEqual(request("/")[2], "no-store")
            self.assertEqual(request("/v1/sync/status")[0], 404)
            self.assertEqual(request("/../storage.py")[0], 404)
            self.assertEqual(request("/jose/../../../../storage.py")[0], 404)
            with self.assertRaises(ssl.SSLCertVerificationError):
                request("/", context=ssl.create_default_context())
            headers = {"Origin": url, "Content-Type": "application/json", "X-A61-Gate": info["gate"]}
            self.assertEqual(request("/keys", {"Origin":url, "Content-Type":"application/json"}, "{}")[:2], (400,b"DENIED"))
            self.assertEqual(request("/keys", dict(headers, Origin="https://wrong.test"), "{}")[:2], (400,b"DENIED"))
            self.assertEqual(request("/exchange", dict(headers, **{"Content-Type":"application/jose"}), "plaintext")[:2], (400,b"DENIED"))
            # Trust only the specific ephemeral TLS leaf SPKI in this Chromium fixture.
            cert = x509.load_pem_x509_certificate(Path(info["edge_cert"]).read_bytes())
            der = cert.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
            pin = base64.b64encode(hashlib.sha256(der).digest()).decode()
            with sync_playwright() as pw:
                browser = pw.chromium.launch(args=["--ignore-certificate-errors-spki-list="+pin])
                try:
                    ctx = browser.new_context(viewport={"width":390,"height":844})
                    page = ctx.new_page()
                    page.goto(url)
                    expect(page.locator("#https")).to_have_text("Sikker kontekst")
                    expect(page.locator("#webauthn")).to_have_text("API tilgængelig")
                    canary = page.locator("#sample").inner_text()
                    self.assertRegex(canary, r"^LTM_A61_SYNTHETIC_[0-9a-f]{32}$")
                    self.assertNotIn(canary.encode(), request("/")[1])
                    self.assertNotIn(canary.encode(), request("/app.js")[1])
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    cdp = ctx.new_cdp_session(page)
                    cdp.send("WebAuthn.enable")
                    cdp.send("WebAuthn.addVirtualAuthenticator", {"options":{
                        "protocol":"ctap2","transport":"internal","hasResidentKey":True,
                        "hasUserVerification":True,"isUserVerified":True,"automaticPresenceSimulation":True}})
                    def connect(fingerprint):
                        page.locator("#gate").fill(info["gate"])
                        page.locator("#pin").fill(fingerprint)
                        page.locator("#connect").click()
                    connect("0"*64)
                    expect(page.locator("#notice")).to_contain_text("Fingerprint matcher ikke")
                    expect(page.locator("#register")).to_be_disabled()
                    connect(info["jose_fingerprint"])
                    expect(page.locator("#connection")).to_have_text("Verificeret HTTPS")
                    page.locator("#register").click()
                    expect(page.locator("#identity")).to_have_text("Test-passkey registreret", timeout=15000)
                    page.locator("#login").click()
                    expect(page.locator("#auth")).to_have_text("Passkey verificeret", timeout=15000)
                    page.locator("#send").click()
                    expect(page.locator("#result")).to_have_text("Verificeret krypteret svar: "+canary)
                    expect(page.locator("#crypto")).to_have_text("JWS + JWE verificeret begge retninger")
                    for button, label in (("tamper","Manipulation"),("wrong","Forkert nøgle"),("replay","Replay")):
                        page.locator("#"+button).click()
                        expect(page.locator("#result")).to_have_text(label+": korrekt afvist (DENIED)")
                    page.locator("#inspect").click()
                    expect(page.locator("#visibility")).to_contain_text("Syntetisk klartekst ikke fundet")
                    captures = json.loads(page.locator("#capture").inner_text())
                    self.assertEqual([x["status"] for x in captures[-4:]], [200,400,400,400])
                    self.assertEqual(captures[-4]["request"], captures[-1]["request"])
                    self.assertNotIn(canary, json.dumps(captures))
                    self.assertEqual(len(captures[-4]["response"].split(".")), 5)
                    # Capture an unused valid request and abort before it reaches the proxy.
                    # Its later rejection cannot be explained by replay of an already seen token.
                    unused = []
                    def abort_exchange(route):
                        unused.append(route.request.post_data)
                        route.abort()
                    page.route("**/exchange", abort_exchange)
                    page.locator("#send").click()
                    expect(page.locator("#notice")).to_contain_text("Test ikke gennemført")
                    page.unroute("**/exchange", abort_exchange)
                    self.assertEqual(len(unused), 1)
                    # Verify server-side logout, not merely a disabled UI.
                    with page.expect_request(lambda req: req.url == url+"/logout") as logout:
                        page.locator("#logout").click()
                    session = logout.value.header_value("x-a61-session")
                    self.assertTrue(session)
                    expect(page.locator("#auth")).to_have_text("Logget ud")
                    expect(page.locator("#send")).to_be_disabled()
                    self.assertEqual(request("/exchange", dict(headers, **{"Content-Type":"application/jose", "X-A61-Session":session}), unused[0])[:2], (400,b"DENIED"))
                    page.locator("#login").click()
                    expect(page.locator("#auth")).to_have_text("Passkey verificeret", timeout=15000)
                    page.locator("#confirm").fill("RESET SYNTHETIC")
                    page.locator("#reset").click()
                    expect(page.locator("#identity")).to_have_text("Testdata nulstillet")
                    page.locator("#inspect").click()
                    expect(page.locator("#visibility")).to_have_text("Ingen exchange-observationer")
                    page.locator("#login").click()
                    expect(page.locator("#notice")).to_contain_text("Afvist af testserver")
                    expect(page.locator("#auth")).to_have_text("Logget ud")
                finally:
                    browser.close()
        finally:
            # SIGINT follows the same graceful cleanup as Ctrl-C on Mac.
            if proc.poll() is None:
                import signal
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            reader.join(timeout=5)
            proc.stdout.close()
        self.assertEqual(proc.returncode, 0)
        self.assertFalse(Path(info["ca_file"]).exists())


if __name__ == "__main__":
    unittest.main()
