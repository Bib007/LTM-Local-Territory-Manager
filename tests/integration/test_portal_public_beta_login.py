"""Public beta origin tests over a private disposable socket, never Cloudflare."""
import asyncio
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPResponse
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID

from portal.device_access import PlanError
from portal.public_beta_login import BETA_HOST, BETA_ORIGIN, public_beta_login
from scripts.ltm2_public_beta_login import SOCKET_NAME, run
from scripts.ltm2_v2_fictional_certificates import _authority, _leaf
from test_portal_haos_smoke import request


def _packaged_request(sock, tls, method, path, headers=(), body=b""):
    with socket.socket(socket.AF_UNIX) as raw:
        raw.settimeout(4)
        raw.connect(str(sock))
        with tls.wrap_socket(raw, server_hostname=BETA_HOST) as stream:
            fields = [(b"Host", BETA_HOST.encode()), (b"Connection", b"close")]
            fields += [(k, v) for k, v in headers if k.lower() not in
                       {b"host", b"connection", b"content-length", b"transfer-encoding", b"accept-encoding"}]
            if body or method == "POST":
                fields.append((b"Content-Length", str(len(body)).encode()))
            stream.sendall(f"{method} {path} HTTP/1.1\r\n".encode("ascii") +
                           b"".join(k + b": " + v + b"\r\n" for k, v in fields) + b"\r\n" + body)
            with HTTPResponse(stream) as reply:
                reply.begin()
                return reply.status, {k: v for k, v in reply.getheaders() if k.lower() not in
                                      {"transfer-encoding", "content-length", "connection"}}, reply.read()


@contextmanager
def _staged_beta(app, config, name, certificate, key, roots):
    """Run the actual staged app launcher, no real tunnel or Supervisor."""
    runtime = config / ("run-" + name)
    runtime.mkdir(mode=0o700)
    handoff = runtime / "portal-device-login.json"
    process = subprocess.Popen([
        sys.executable, "-m", "scripts.ltm2_public_beta_login", "--public-beta-fictional",
        "--bundle", str(app / "content.mjs"), "--runtime-directory", str(runtime),
        "--beta-config", str(config), "--certificate", str(certificate), "--key", str(key),
        "--ca-bundle", str(roots),
    ], cwd=app, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
    try:
        deadline = time.monotonic() + 10
        while not handoff.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.025)
        if not handoff.exists():
            raise RuntimeError("Staged fictional beta process did not start")
        # _handoff creates the file before writing it. Wait for a complete line.
        while not (raw := handoff.read_bytes()).endswith(b"\n") and time.monotonic() < deadline:
            time.sleep(.025)
        data = SimpleNamespace(**json.loads(raw))
        sock = runtime / SOCKET_NAME
        tls = ssl.create_default_context(cafile=str(roots))
        yield (sock, tls), data
    finally:
        process.terminate()
        try:
            process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate(timeout=4)


class PublicBetaLoginTests(unittest.TestCase):
    def test_persistent_beta_keeps_start_url_and_refuses_missing_state(self):
        from portal.public_beta_state import KEYS_NAME, STATE_NAME

        with tempfile.TemporaryDirectory() as work:
            config = Path(work)
            def start():
                return public_beta_login(enabled=True, bundle=b"// fictional", beta_config=config)

            with start() as (_, original):
                self.assertIsNotNone(original.invitation)
            with start() as (_, restored):
                self.assertEqual(restored.url, original.url)
                self.assertNotEqual(restored.invitation, original.invitation)
            (config / STATE_NAME / KEYS_NAME).unlink()
            with self.assertRaises((OSError, ValueError)), start():
                self.fail("A partial state must not create another login")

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
                self.assertIs(json.loads(raw)["fictional_cards"], True)
                self.assertNotIn(handoff.invitation.encode(), raw)
                status, asset_headers, module = await request(
                    local, None, "/s12-front.mjs", headers=headers, scheme="https")
                self.assertEqual((status, asset_headers[b"cache-control"]), (200, b"no-store"))
                self.assertIn(b"export async function renderS12Front", module)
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
                self.assertIs(json.loads(raw)["fictional_cards"], True)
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

    @unittest.skipUnless(os.environ.get("B62_BROWSER_BUNDLE"), "requires B12 Chromium/WebAuthn CI")
    def test_public_beta_signed_in_user_can_open_one_fictional_map(self):
        from playwright.sync_api import sync_playwright
        from scripts import stage_haos_device_preview as stage

        bundle = Path(os.environ["B62_BROWSER_BUNDLE"]).resolve()
        with (tempfile.TemporaryDirectory(prefix="ltm-update-", dir="/tmp") as work,
              ExitStack() as lifetime, sync_playwright() as pw):
            base = Path(work)
            config = base / "config"
            config.mkdir(mode=0o700)
            now = datetime.now(timezone.utc)
            ca, signer, roots = _authority(base, "package-rehearsal-ca", now)
            certificate, key = _leaf(base, "package-rehearsal", ca, signer, now, x509.DNSName(BETA_HOST),
                                     ExtendedKeyUsageOID.SERVER_AUTH)
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
            def prepare(payload):
                return stage.stage(payload, expected_revision=revision, output_parent=base,
                    expected_bundle_sha256=sha256(payload.read_bytes()).hexdigest(), public_tunnel=True)

            previous = os.environ.get("LTM_PORTAL_PREVIOUS_APP")
            if previous:
                original = Path(previous).resolve(strict=True)
            else:
                # Local callers may rehearse with the same code in an older package.
                with patch.object(stage, "PUBLIC_VERSION", "0.1.4"):
                    original = prepare(bundle)
            installed = json.loads((original / "config.json").read_bytes())
            self.assertEqual(installed["version"], "0.1.4")
            updated = prepare(bundle)
            next_config = json.loads((updated / "config.json").read_bytes())
            self.assertEqual(installed, {**next_config, "version": installed["version"]})
            self.assertNotEqual(installed["version"], next_config["version"])
            endpoint, handoff = lifetime.enter_context(_staged_beta(original, config, "old", certificate, key, roots))
            original_url = handoff.url
            browser = pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"))
            try:
                page = browser.new_page(locale="en-US", viewport={"width": 390, "height": 780})

                def fulfill(route):
                    req = route.request
                    headers = [(k.encode(), v.encode()) for k, v in req.all_headers().items()]
                    code, headers, body = _packaged_request(*endpoint, req.method, urlsplit(req.url).path,
                                                          headers, req.post_data_buffer or b"")
                    route.fulfill(status=code, headers=headers, body=body)

                page.route(BETA_ORIGIN + "/**", fulfill)
                cdp = page.context.new_cdp_session(page)
                cdp.send("WebAuthn.enable")
                cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                    "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
                    "hasUserVerification": True, "isUserVerified": True,
                    "automaticPresenceSimulation": True,
                }})
                page.goto(handoff.url)
                self.assertFalse(page.get_by_role("button", name="Load available territories").is_visible())
                self.assertFalse(page.get_by_text("Save this Beta start link", exact=True).is_visible())
                page.get_by_role("button", name="I have an invitation").click()
                page.get_by_label("Invitation code").fill(handoff.invitation)
                page.get_by_role("button", name="Verify invitation").click()
                page.get_by_text("Invitation verified. Now create a passkey.").wait_for()
                page.get_by_role("button", name="Continue on this device").click()
                shortcut = page.get_by_text("Save this Beta start link", exact=True)
                page.get_by_role("button", name="Load available territories").click()
                page.get_by_text("TEST-001", exact=False).wait_for()
                page.get_by_role("button", name="Take territory · Territory TEST-001", exact=True).click()
                page.get_by_role("button", name="Confirm assignment", exact=True).click()
                page.get_by_text("Test card saved here. Nothing was sent to Desktop.", exact=True).wait_for()
                page.get_by_role("button", name="View map · Territory TEST-001", exact=True).click()
                page.get_by_role("heading", name="Territory map · TEST-001", exact=True).wait_for()
                page.locator("[data-map-body]").wait_for(state="visible")
                page.get_by_role("button", name="Show S-12 front", exact=True).click()
                front = page.locator("[data-front-view] canvas")
                front.wait_for(state="visible")
                self.assertGreater(front.evaluate("canvas => canvas.width"), 0)
                self.assertEqual(page.locator("[data-back], [data-map-ib], a[download]").count(), 0)
                page.get_by_role("button", name="Hide S-12 front", exact=True).click()
                front.wait_for(state="detached")
                self.assertFalse(page.get_by_text("Fiktiv adresse A", exact=True).is_visible())
                lifetime.close()
                endpoint, handoff = lifetime.enter_context(_staged_beta(updated, config, "new", certificate, key, roots))
                self.assertEqual(handoff.url, original_url)
                self.assertIsNone(handoff.invitation)
                self.assertEqual(_packaged_request(*endpoint, "GET", "/device-content.mjs")[2], bundle.read_bytes())
                page.reload()
                self.assertFalse(shortcut.is_visible())
                page.get_by_role("button", name="Sign in with a passkey", exact=True).click()
                page.get_by_role("button", name="Continue on this device", exact=True).click()
                shortcut.click()
                self.assertEqual(page.locator("[data-beta-start-shortcut] a").get_attribute("href"), original_url)
                shortcut.click()
                page.get_by_role("button", name="View map · Territory TEST-001", exact=True).click()
                page.get_by_role("heading", name="Territory map · TEST-001", exact=True).wait_for()
            finally:
                browser.close()
