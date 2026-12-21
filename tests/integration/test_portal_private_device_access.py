"""Normal HTTP routing and transport requirements for a fictional beta app."""
import asyncio
import unittest

from portal.device_access import PROFILE, PlanError, private_device_app

HOST = b"beta.example.com"
ORIGIN = b"https://beta.example.com"


class PrivateDeviceAccessTests(unittest.TestCase):
    def setUp(self):
        self.plan = dict(profile=PROFILE, origin=ORIGIN.decode(), rp_id=HOST.decode(),
                         owned_suffix="example.com", ha_control_origin="https://homeassistant.local:8123",
                         reachability=dict(dns_visibility="private-only", transport="tls-passthrough",
                                           edge_address="192.168.10.2", allowed_clients=["192.168.10.5"],
                                           wan_forwarding=False))
        self.calls = []
        self.app = private_device_app(self.application, self.plan, enabled=True)

    async def application(self, scope, receive, send):
        self.calls.append(scope["path"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"fictional sign-in surface"})

    def call(self, **update):
        scope = {"type": "http", "method": "GET", "scheme": "https", "client": ("192.168.10.5", 40001),
                 "root_path": "", "path": "/", "headers": [(b"host", HOST)], **update}
        sent = []

        async def send(message):
            sent.append(message)

        async def receive():
            return {"type": "http.request", "body": b""}

        asyncio.run(self.app(scope, receive, send))
        return sent[0]["status"]

    def test_exact_private_device_can_open_sign_in_and_submit_same_origin(self):
        self.assertEqual(self.call(), 200)
        self.assertEqual(self.call(method="POST", path="/session",
                                   headers=[(b"host", HOST), (b"origin", ORIGIN)]), 200)
        self.assertEqual(self.calls, ["/", "/session"])

    def test_ordinary_http_other_devices_and_ha_ingress_are_not_the_beta_origin(self):
        for change in ({"scheme": "http"}, {"client": ("192.168.10.6", 40001)}, {"client": None},
                       {"root_path": "/api/hassio_ingress/a"},
                       {"headers": [(b"host", b"homeassistant.local:8123")]},
                       {"headers": [(b"host", HOST), (b"x-forwarded-proto", b"https")]},
                       {"method": "POST"}, {"headers": [(b"host", HOST), (b"origin", b"https://ha.example.com")]}):
            with self.subTest(change=change):
                self.assertEqual(self.call(**change), 403)
        self.assertEqual(self.calls, [])

    def test_explicit_opt_in_and_policy_snapshot(self):
        with self.assertRaises(PlanError):
            private_device_app(self.application, self.plan)
        self.plan["reachability"]["allowed_clients"].append("192.168.10.6")
        self.assertEqual(self.call(client=("192.168.10.6", 40001)), 403)
        self.assertEqual(self.call(), 200)
