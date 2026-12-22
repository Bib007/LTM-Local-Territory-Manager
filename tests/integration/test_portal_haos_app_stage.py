from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import socket
import ssl
import tarfile
import tempfile
import time
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlsplit

from portal.config import PRIVATE_FIXTURE_RP
from scripts.ltm2_haos_portal_app import PEER_PROFILE, PROFILE, serve, strict_options
from scripts.ltm2_haos_private_browser_login import _credentials, provision
from scripts.ltm2_haos_private_runtime_probe import _get
from scripts.stage_haos_portal_app import stage


class PrivatePortalAppTests(TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.options = self.work / "options.json"
        self.trust = self.work / "trust"
        self.handoff = self.work / "handoff"
        self.bundle = self.work / "content.mjs"
        self.bundle.write_bytes(b"export {};")

    def options_at(self, profile, origin):
        self.options.write_text(json.dumps({"profile": profile, "origin": origin}))

    def test_exact_staged_folder_is_distinct_disabled_and_contains_no_keys(self):
        staged = stage(self.bundle, output_parent=self.work)
        manifest = json.loads((staged / "config.json").read_text())
        self.assertEqual(manifest["slug"], "ltm_portal_fixture_beta1")
        self.assertEqual(manifest["options"], {"profile": "disabled", "origin": ""})
        self.assertEqual(manifest["map"], [{"type":"app_config", "read_only":True}])
        self.assertFalse(manifest["ingress"])
        self.assertFalse(manifest["host_network"])
        self.assertNotIn("ports", manifest)
        self.assertNotIn("hassio_api", manifest)
        self.assertIn('ENTRYPOINT ["python", "-m", "scripts.ltm2_haos_portal_app"]',
                      (staged / "Dockerfile").read_text())
        stamp = json.loads((staged / "stage.json").read_text())
        self.assertFalse(stamp["device_reachable"])
        self.assertFalse(stamp["publishable"])
        self.assertEqual(stamp["browser_bundle_sha256"], sha256(self.bundle.read_bytes()).hexdigest())
        with tarfile.open(staged / stamp["archive"]) as archive:
            members = archive.getnames()
            self.assertTrue(any(name.endswith("/scripts/ltm2_haos_portal_app.py") for name in members))
            self.assertFalse(any(name.endswith((".key", ".pem", ".sqlite3")) for name in members))

    def test_unprovisioned_or_foreign_options_never_call_trial(self):
        with patch("scripts.ltm2_haos_portal_app.run_trial") as trial:
            self.options_at("disabled", "")
            self.assertEqual(serve(options_path=self.options, trust_dir=self.trust), "disabled")
            for origin in ("", "http://ltm-portal-fixture.test:9444", "https://homeassistant.local:9444",
                           f"https://{PRIVATE_FIXTURE_RP}:8099", f"https://{PRIVATE_FIXTURE_RP}:9243"):
                self.options_at(PROFILE, origin)
                with self.assertRaises(ValueError):
                    strict_options(self.options)
            self.options_at(PROFILE, f"https://{PRIVATE_FIXTURE_RP}:9444")
            with self.assertRaises(FileNotFoundError):
                serve(options_path=self.options, trust_dir=self.trust)
            trial.assert_not_called()

    def test_peer_profile_is_explicit_and_never_opens_browser_trial(self):
        self.options_at(PEER_PROFILE, "https://ltm-portal-fixture.test:9444")
        with self.assertRaises(ValueError):
            serve(options_path=self.options, peer_dir=self.trust)
        self.options_at(PEER_PROFILE, "")
        with patch("scripts.ltm2_haos_peer_bridge.portal_once") as peer, patch(
                "scripts.ltm2_haos_portal_app.run_trial") as browser:
            self.assertEqual(serve(options_path=self.options, peer_dir=self.trust), "peer_finished")
            peer.assert_called_once_with(self.trust, idle_timeout=30, bound=True)
            browser.assert_not_called()

    def test_paired_trial_entry_needs_explicit_peer_profile(self):
        from scripts.ltm2_haos_portal_app import serve_peer_fixture
        with patch("scripts.ltm2_haos_peer_bridge.portal_first_offer") as receive:
            self.options_at("disabled", "")
            with self.assertRaises(ValueError):
                serve_peer_fixture(self.options, self.trust, "offer")
            self.options_at(PEER_PROFILE, "")
            with self.assertRaises(ValueError):
                serve_peer_fixture(self.options, self.trust, "unexpected")
            receive.assert_not_called()

    def test_provisioned_runtime_serves_loopback_at_exact_origin_and_clears_handoff(self):
        self.trust.mkdir(mode=0o700)
        provision(self.trust)
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        origin = f"https://{PRIVATE_FIXTURE_RP}:{port}"
        self.options_at(PROFILE, origin)
        with ThreadPoolExecutor(max_workers=1) as pool:
            jobs = []
            def inspect(server, url, invitation):
                try:
                    deadline = time.monotonic() + 8
                    while not server.started and time.monotonic() < deadline:
                        time.sleep(.025)
                    self.assertTrue(server.started)
                    launch = self.handoff / "launch.json"
                    self.assertEqual(launch.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(json.loads(launch.read_bytes())["url"], url)
                    context = ssl.create_default_context(cafile=str(_credentials(self.trust)["ca_bundle"]))
                    code, metadata = _get(context, port, urlsplit(origin).netloc, "/fixture-v2-sign-in")
                    self.assertEqual(code, 200)
                    self.assertTrue(json.loads(metadata)["auth_only"])
                    self.assertNotIn(invitation.encode(), metadata)
                    self.assertEqual(_get(context, port, urlsplit(origin).netloc, "/v1/sync/exchange")[0], 404)
                finally:
                    server.stop()
            self.assertEqual(serve(options_path=self.options, trust_dir=self.trust, bundle_path=self.bundle,
                handoff=self.handoff, on_ready=lambda *values: jobs.append(pool.submit(inspect, *values))),
                "finished")
            self.assertEqual(len(jobs), 1)
            jobs[0].result(timeout=3)
        self.assertFalse((self.handoff / "launch.json").exists())
