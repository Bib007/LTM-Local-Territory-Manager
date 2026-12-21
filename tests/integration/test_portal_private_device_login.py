"""Fictional beta sign-in over the actual B62 ASGI transport; no LAN listener."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import unittest

from portal.content_transport import Reply
from portal.device_access import PROFILE, PlanError
from portal.device_login import private_device_login
from test_portal_content_encryption import Client
from test_portal_haos_smoke import request

HOST = "beta.example.com"
ORIGIN = "https://" + HOST
PEER = "192.168.10.5"


def plan():
    return dict(profile=PROFILE, origin=ORIGIN, rp_id=HOST, owned_suffix="example.com",
                ha_control_origin="https://homeassistant.local:8123",
                reachability=dict(dns_visibility="private-only", transport="tls-passthrough",
                                  edge_address="192.168.10.2", allowed_clients=[PEER],
                                  wan_forwarding=False))


def call(app, path, *, peer=PEER, headers=(), method="GET", body=b""):
    return asyncio.run(request(app, peer, path, method=method, body=body, scheme="https",
                               headers=[(b"host", HOST.encode()), *headers]))


class DeviceLoginTests(unittest.TestCase):
    def test_device_http_bootstrap_and_invitation_are_bound_to_beta(self):
        class Clock:
            @staticmethod
            def clock():
                return datetime.now(timezone.utc)

        class HttpClient(Client):
            def wire(self, message):
                headers = [(b"content-type", b"application/jose"), (b"origin", ORIGIN.encode())]
                if self.token:
                    from portal.session_security import COOKIE
                    headers.append((b"cookie", (COOKIE + "=" + self.token).encode()))
                code, response_headers, data = call(app, "/v1/content", headers=headers,
                                                   method="POST", body=self.seal(message).encode())
                return Reply(code, data.decode(),
                             cookie=response_headers.get(b"set-cookie", b"").decode() or None,
                             encrypted=response_headers.get(b"content-type", b"").startswith(b"application/jose"))

        with self.assertRaises(PlanError), private_device_login(plan(), bundle=b"// fixture"):
            self.fail("default-off")
        with private_device_login(plan(), enabled=True, bundle=b"// fixture") as (app, handoff):
            code, headers, raw = call(app, "/device-sign-in")
            self.assertEqual(code, 200)
            self.assertEqual(headers[b"cache-control"], b"no-store")
            self.assertNotIn(handoff.invitation.encode(), raw)
            self.assertNotIn(handoff.url.split("=")[-1].encode(), raw)
            self.assertNotIn(handoff.invitation, repr(handoff))
            self.assertEqual(call(app, "/device-sign-in", peer="192.168.10.6")[0], 403)
            self.assertEqual(call(app, "/fixture-sign-in")[0], 404)
            self.assertEqual(call(app, "/s12-front.mjs")[0], 404)
            meta = json.loads(raw)
            self.assertEqual(meta["descriptor"]["origin"], ORIGIN)
            self.assertNotIn("fictional_cards", meta)
            c = HttpClient(Clock(), descriptor=meta["descriptor"])
            c.begin()
            result = c.send("auth.invitation.verify", {"invitation_token": handoff.invitation})
            self.assertEqual(result["kind"], "recovery_only")
            opts = c.send("auth.options", {"account_id": meta["account_id"]})
            self.assertEqual(opts["publicKey"]["rp"]["id"], HOST)
            self.assertEqual(opts["publicKey"]["authenticatorSelection"]["userVerification"], "required")
            self.assertNotIn("cards", c.send("cards.mine", {}) or {})
            other = HttpClient(Clock(), descriptor=meta["descriptor"])
            other.begin()
            self.assertNotEqual((other.send("auth.invitation.verify",
                                            {"invitation_token": handoff.invitation}) or {}).get("kind"),
                                "recovery_only")

    @unittest.skipUnless(os.environ.get("B62_BROWSER_BUNDLE"), "requires B12 Chromium/WebAuthn CI")
    def test_chromium_passkey_signup_and_signin_at_private_beta_origin(self):
        from playwright.sync_api import sync_playwright

        bundle = Path(os.environ["B62_BROWSER_BUNDLE"]).read_bytes()
        with (private_device_login(plan(), enabled=True, bundle=bundle) as (app, handoff),
              ThreadPoolExecutor(max_workers=1) as worker, sync_playwright() as pw):
            browser = pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"))
            page = browser.new_page(locale="en-US")

            def fulfill(route):
                from urllib.parse import urlsplit
                req = route.request
                incoming = [(key.encode(), value.encode()) for key, value in req.all_headers().items()
                            if key.lower() != "host"]
                code, headers, data = worker.submit(
                    call, app, urlsplit(req.url).path, method=req.method,
                    headers=incoming, body=req.post_data_buffer or b"").result(timeout=10)
                route.fulfill(status=code, headers={k.decode(): v.decode() for k, v in headers.items()}, body=data)

            # Browser uses the actual HTTPS origin and WebAuthn API; only the
            # packet path is in-process ASGI, not a physical HAOS/TLS connection.
            page.route(ORIGIN + "/**", fulfill)
            cdp = page.context.new_cdp_session(page)
            cdp.send("WebAuthn.enable")
            cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
                "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True,
            }})
            page.goto(handoff.url)
            page.get_by_role("button", name="I have an invitation").click()
            page.get_by_label("Invitation code").fill(handoff.invitation)
            page.get_by_role("button", name="Verify invitation").click()
            page.get_by_text("Invitation verified. Now create a passkey.").wait_for()
            page.get_by_role("button", name="Continue on this device").click()
            signed = "Sign-in confirmed. This test does not display territory data."
            page.get_by_text(signed, exact=True).wait_for()
            page.get_by_role("button", name="Sign out of the test").click()
            page.get_by_text("Test sign-in ended.").wait_for()
            page.get_by_role("button", name="Sign in with a passkey").click()
            page.get_by_role("button", name="Continue on this device").click()
            page.get_by_text(signed, exact=True).wait_for()
            self.assertFalse(page.get_by_role("button", name="Load available territories").is_visible())
