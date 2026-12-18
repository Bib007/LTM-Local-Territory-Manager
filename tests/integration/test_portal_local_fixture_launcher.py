"""Start the documented local launcher rather than a separate mock web app."""
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
import re
import selectors
import signal
import ssl
import subprocess
import sys
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPSHandler, ProxyHandler, Request

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(sys.platform != "win32", "SIGINT launch/cleanup smoke on POSIX")
class FixtureLauncher(unittest.TestCase):
    def test_load_fixture_starts_both_services_and_resets_on_restart(self):
        def request(origin, path, *, data=None, headers=None, tls=None):
            return build_opener(ProxyHandler({}), HTTPSHandler(context=tls)).open(Request(
                origin + path, data=None if data is None else json.dumps(data).encode(),
                headers={"Origin": origin, "Content-Type": "application/json", **(headers or {})},
            ), timeout=8)

        passwords = []
        old_trust = None
        old_fingerprint = None
        for secure in (False, True, True):
            args = ["--https"] if secure else []
            process = subprocess.Popen(
                [sys.executable, "-u", "scripts/start_ltm2_fixture.py", *args], cwd=ROOT,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                # The ready line is printed only once the real Portal starts.
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(timeout=45), "fixture startup timed out")
                line = process.stdout.readline()
                self.assertTrue(line, "fixture did not produce its ready record")
                ready = json.loads(line)
                self.assertIs(ready["synthetic_only"], True)
                self.assertIs(ready["portal_login"], False)
                self.assertIs(ready["sync"], False)
                self.assertNotEqual(ready["portal"], ready["desktop"])
                self.assertRegex(ready["desktop"], r"^http://127\.0\.0\.1:[0-9]+$")
                scheme = "https" if secure else "http"
                self.assertRegex(ready["portal"], rf"^{scheme}://127\.0\.0\.1:[0-9]+$")
                tls = None
                if secure:
                    cert = Path(ready["portal_tls"]["certificate"])
                    der = ssl.PEM_cert_to_DER_cert(cert.read_text())
                    self.assertEqual(hashlib.sha256(der).hexdigest(),
                                     ready["portal_tls"]["sha256"])
                    with self.assertRaises(URLError) as denied_cert:
                        request(ready["portal"], "/health")
                    self.assertIsInstance(denied_cert.exception.reason,
                                          ssl.SSLCertVerificationError)
                    tls = ssl.create_default_context(cafile=str(cert))
                    if old_trust is not None:
                        self.assertNotEqual(old_fingerprint, ready["portal_tls"]["sha256"])
                        with self.assertRaises(URLError) as denied_old_cert:
                            request(ready["portal"], "/health", tls=old_trust)
                        self.assertIsInstance(denied_old_cert.exception.reason,
                                              ssl.SSLCertVerificationError)
                    old_trust = tls
                    old_fingerprint = ready["portal_tls"]["sha256"]
                    # Both names are declared in the local certificate. Keep
                    # the identical host port and never resolve any LAN name.
                    local = urlsplit(ready["portal"])
                    with request(f"https://localhost:{local.port}", "/health", tls=tls) as response:
                        self.assertEqual(json.load(response)["status"], "ok")
                else:
                    self.assertIsNone(ready["portal_tls"])
                with request(ready["portal"], "/health", tls=tls) as response:
                    self.assertEqual(json.load(response),
                                     {"status": "ok", "synthetic_only": True, "ib_enabled": False})
                    self.assertIn("no-store", response.headers["Cache-Control"])
                with request(ready["portal"], "/", tls=tls) as response:
                    self.assertIn(b"portal-login", response.read())
                with self.assertRaises(HTTPError) as denied:
                    request(ready["desktop"], "/api/state")
                self.assertEqual(denied.exception.code, 401)
                passwords.append(ready["desktop_password"])
                with request(ready["desktop"], "/api/login", data={
                    "name": ready["desktop_admin"], "password": passwords[-1],
                }) as response:
                    self.assertTrue(json.load(response)["ok"])
                    cookie = response.headers["Set-Cookie"].split(";", 1)[0]
                headers = {"Cookie": cookie}
                with request(ready["desktop"], "/", headers=headers) as response:
                    html = response.read().decode()
                headers["X-Distrikt-Token"] = re.search(
                    r'<meta name="app-token" content="([^"]+)">', html).group(1)
                with request(ready["desktop"], "/api/state", headers=headers) as response:
                    state = json.load(response)
                self.assertEqual(len(state["publishers"]), 126)
                self.assertEqual(len(state["cards"]), 180)
                self.assertEqual(len({p["group"] for p in state["publishers"]}), 6)
                self.assertEqual(state["settings"]["portal_setup"]["state"], "disabled")
                if len(passwords) == 1:
                    with request(ready["desktop"], "/api/mutate", headers=headers, data={
                        "action": "portal.setup.enable", "data": {},
                        "profile_snapshot": state["profile"]["snapshot"],
                    }) as response:
                        self.assertTrue(json.load(response)["ok"])
                    with request(ready["desktop"], "/api/state", headers=headers) as response:
                        self.assertEqual(json.load(response)["settings"]["portal_setup"]["state"], "setup")
            finally:
                if process.poll() is None:
                    process.send_signal(signal.SIGINT)
                try:
                    _, errors = process.communicate(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()
                    raise
            self.assertEqual(process.returncode, 0, errors)
            self.assertNotIn("Traceback", errors)
            if secure:
                self.assertFalse(cert.exists())
            for key, path in (("desktop", "/api/ping"), ("portal", "/health")):
                with self.assertRaises(URLError):
                    request(ready[key], path)
        self.assertEqual(len(set(passwords)), len(passwords))
