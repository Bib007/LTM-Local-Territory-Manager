"""Public beta origin tests over a private disposable socket, never Cloudflare."""
import asyncio
from datetime import datetime, timezone
from http.client import HTTPResponse
import json
from pathlib import Path
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import unittest

from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID

from portal.device_access import PlanError
from portal.public_beta_login import BETA_HOST, BETA_ORIGIN, public_beta_login
from scripts.ltm2_public_beta_login import SOCKET_NAME, run
from scripts.ltm2_v2_fictional_certificates import _authority, _leaf
from test_portal_haos_smoke import request


class PublicBetaLoginTests(unittest.TestCase):
    def test_explicit_opt_in(self):
        with self.assertRaises(PlanError), public_beta_login(bundle=b"// fictional"):
            self.fail("Public beta was not enabled")
        with self.assertRaises(PlanError):
            run(bundle=b"// fictional", certificate=None, key=None, ca_bundle=None,
                runtime_directory=None)

    def test_exact_origin_and_no_direct_network_transport(self):
        async def exercise():
            with public_beta_login(enabled=True, bundle=b"// fictional") as (app, handoff):
                self.assertTrue(handoff.url.startswith(BETA_ORIGIN + "/#device-key="))
                headers = [(b"host", BETA_HOST.encode())]

                async def local(scope, receive, send):
                    return await app({**scope, "client": None}, receive, send)

                status, response_headers, raw = await request(
                    local, None, "/device-sign-in", headers=headers, scheme="https")
                self.assertEqual(status, 200)
                self.assertEqual(response_headers[b"cache-control"], b"no-store")
                self.assertEqual(json.loads(raw)["descriptor"]["origin"], BETA_ORIGIN)
                self.assertNotIn(handoff.invitation.encode(), raw)
                self.assertEqual((await request(app, "192.168.10.2", "/device-sign-in",
                                                headers=headers, scheme="https"))[0], 403)
                self.assertEqual((await request(local, None, "/device-sign-in",
                                                headers=headers))[0], 403)
                self.assertEqual((await request(local, None, "/device-sign-in",
                    headers=[(b"host", b"portal.localterritorymanager.com")], scheme="https"))[0], 403)
                self.assertEqual((await request(local, None, "/v1/content", method="POST",
                    headers=[*headers, (b"origin", b"https://portal.localterritorymanager.com")],
                    scheme="https"))[0], 403)
                self.assertEqual((await request(local, None, "/v1/sync/exchange",
                                                headers=headers, scheme="https"))[0], 404)

        asyncio.run(exercise())

    def test_exact_fictional_login_on_private_tls_socket(self):
        try:
            with socket.socket(socket.AF_UNIX):
                pass
        except PermissionError:
            self.skipTest("Runner disallows private Unix sockets")
        # Keep test socket paths within the OS sockaddr_un limit.
        with tempfile.TemporaryDirectory(prefix="ltm-beta-", dir="/tmp") as work:
            folder = Path(work)
            now = datetime.now(timezone.utc)
            ca, signer, roots = _authority(folder, "beta-gateway-ca", now)
            certificate, key = _leaf(folder, "public-beta", ca, signer, now, x509.DNSName(BETA_HOST),
                                     ExtendedKeyUsageOID.SERVER_AUTH)
            bundle = folder / "bundle.mjs"
            bundle.write_bytes(b"// isolated browser payload")
            sock = folder / SOCKET_NAME
            handoff_path = folder / "portal-device-login.json"
            process = subprocess.Popen([
                sys.executable, "-m", "scripts.ltm2_public_beta_login", "--public-beta-fictional",
                "--bundle", str(bundle), "--runtime-directory", str(folder),
                "--certificate", str(certificate), "--key", str(key), "--ca-bundle", str(roots),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 10
                while not handoff_path.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(.025)
                if not handoff_path.exists():
                    if process.poll() is not None:
                        _, detail = process.communicate(timeout=1)
                        self.fail(detail.decode(errors="replace"))
                    self.fail("Beta HTTPS origin failed to start")
                self.assertEqual(stat.S_IMODE(sock.stat().st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(handoff_path.stat().st_mode), 0o600)
                handoff = json.loads(handoff_path.read_bytes())
                self.assertTrue(handoff["url"].startswith(BETA_ORIGIN + "/#device-key="))
                tls = ssl.create_default_context(cafile=str(roots))

                def request(path, *, host=BETA_HOST, extra="", method="GET"):
                    with socket.socket(socket.AF_UNIX) as raw:
                        raw.settimeout(4)
                        raw.connect(str(sock))
                        with tls.wrap_socket(raw, server_hostname=BETA_HOST) as stream:
                            stream.sendall(f"{method} {path} HTTP/1.1\r\nHost: {host}\r\n"
                                           f"Connection: close\r\n{extra}\r\n".encode("ascii"))
                            with HTTPResponse(stream) as reply:
                                reply.begin()
                                return reply.status, reply.getheader("Cache-Control"), reply.read()

                status, cache, raw = request("/device-sign-in")
                self.assertEqual((status, cache), (200, "no-store"))
                self.assertEqual(json.loads(raw)["descriptor"]["origin"], BETA_ORIGIN)
                self.assertNotIn(handoff["invitation"].encode(), raw)
                self.assertEqual(request("/device-sign-in", host="portal.localterritorymanager.com")[0], 403)
                self.assertEqual(request("/device-sign-in", extra="X-Ingress-Path: /ha\r\n")[0], 403)
                self.assertEqual(request("/v1/content", method="POST",
                                         extra="Origin: https://portal.localterritorymanager.com\r\n")[0], 403)
                self.assertEqual(request("/v1/sync/exchange")[0], 404)
                self.assertEqual(request("/portal-device-login.json")[0], 404)
            finally:
                process.terminate()
                try:
                    _, log = process.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    _, log = process.communicate(timeout=4)
                self.assertFalse(handoff_path.exists(), log.decode(errors="replace"))
                self.assertFalse(sock.exists())
