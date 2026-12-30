"""Private Supervisor fixture checks; no device, Docker or HA instance touched."""
import asyncio
import json
from pathlib import Path
import unittest

from portal.container.haos_smoke import SUPERVISOR_IP, create_smoke_app

ROOT = Path(__file__).resolve().parents[2]


async def request(app, peer, path, *, method="GET", headers=(), body=b"", scheme="http"):
    sent = []
    first = True

    async def receive():
        nonlocal first
        if first:
            first = False
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        sent.append(message)

    await app({
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": method, "path": path, "raw_path": path.encode(),
        "root_path": "", "query_string": b"", "headers": list(headers),
        "scheme": scheme, "client": (peer, 61234) if peer is not None else None, "server": ("fixture", 8099),
    }, receive, send)
    return sent[0]["status"], dict(sent[0]["headers"]), b"".join(x.get("body", b"") for x in sent[1:])


class HaosSmoke(unittest.IsolatedAsyncioTestCase):
    async def test_only_status_and_health_from_the_intended_peers(self):
        app = create_smoke_app()
        reply = await request(app, SUPERVISOR_IP, "/health")
        self.assertEqual(reply[0], 503)
        db_path = None
        async with app.router.lifespan_context(app):
            db_path = app.state.path
            ok, headers, body = await request(app, SUPERVISOR_IP, "/")
            self.assertEqual(ok, 200)
            self.assertEqual(headers[b"cache-control"], b"no-store")
            self.assertIn(b"HAOS", body)
            self.assertEqual(json.loads((await request(app, SUPERVISOR_IP, "/health"))[2]),
                             {"status": "ok", "synthetic_only": True})
            self.assertEqual((await request(app, "127.0.0.1", "/health"))[0], 200)
            self.assertEqual((await request(app, "127.0.0.1", "/"))[0], 403)
            self.assertEqual((await request(app, "172.30.33.41", "/", headers=[
                (b"x-forwarded-for", SUPERVISOR_IP.encode()), (b"x-remote-user-name", b"fake"),
            ]))[0], 403)
            self.assertEqual((await request(app, SUPERVISOR_IP, "/v1/content", method="POST"))[0], 404)
            self.assertEqual((await request(app, SUPERVISOR_IP, "/fixture-sign-in"))[0], 404)
            self.assertNotIn(str(db_path).encode(), body)
        self.assertFalse(db_path.exists())

    async def test_manifest_template_does_not_expose_ports_or_privileged_access(self):
        template = ROOT / "portal/container/haos-smoke.manifest.json.in"
        manifest = json.loads(template.read_text())
        self.assertEqual(manifest["boot"], "manual_only")
        self.assertEqual(set(manifest["arch"]), {"amd64", "aarch64"})
        self.assertEqual(manifest["ingress_port"], 8099)
        self.assertEqual(manifest["watchdog"], "http://[HOST]:[PORT:8099]/health")
        for key in ("host_network", "ports", "image", "map", "privileged",
                    "hassio_api", "homeassistant_api", "docker_api", "auth_api", "devices"):
            self.assertNotIn(key, manifest)
        self.assertFalse((ROOT / "portal/container/config.json").exists())
