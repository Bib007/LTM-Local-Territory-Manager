"""The existing HAOS app can opt in to one exact public beta route."""
from pathlib import Path
from tempfile import TemporaryDirectory
import stat
import unittest

from portal.container.haos_preview import _device_login_modes
from portal.container.haos_public_beta_tunnel import _ephemeral_origin_identity, tunnel_config
from scripts.preflight_ltm2_private_https import verified_server_context
from portal.public_beta_login import BETA_HOST


class HaosPublicBetaTunnelTests(unittest.TestCase):
    def test_only_the_beta_hostname_and_verified_tls_are_configured(self):
        tunnel = "c57ca30a-90ad-4b91-965a-1cf024604be6"
        config = tunnel_config(Path("/config/public-beta/tunnel.json"),
                               Path("/config/public-beta/run-fiction"),
                               Path("/config/public-beta/origin-ca.pem"), tunnel=tunnel)
        entry, fallback = config["ingress"]
        self.assertEqual(config["tunnel"], tunnel)
        self.assertEqual(config["metrics"], "127.0.0.1:0")
        self.assertEqual(entry["hostname"], BETA_HOST)
        self.assertEqual(entry["service"], "unix+tls:/config/public-beta/run-fiction/beta-origin.sock")
        self.assertEqual(entry["originRequest"], {
            "originServerName": BETA_HOST,
            "caPool": "/config/public-beta/origin-ca.pem",
            "noTLSVerify": False,
        })
        self.assertEqual(fallback, {"service": "http_status:404"})
        self.assertNotIn("TunnelSecret", config)
        with self.assertRaises(ValueError):
            tunnel_config(None, Path("/tmp"), None, tunnel="not-a-tunnel-id")

    def test_local_origin_certificate_needs_no_installed_browser_trust(self):
        with TemporaryDirectory() as work:
            folder = Path(work)
            leaf, key, ca = _ephemeral_origin_identity(folder)
            self.assertEqual({stat.S_IMODE(path.stat().st_mode) for path in (leaf, key, ca)}, {0o600})
            verified_server_context("https://" + BETA_HOST, leaf, key, ca)

    def test_public_and_lan_cannot_be_enabled_together(self):
        with TemporaryDirectory() as work:
            settings = Path(work) / "options.json"
            settings.write_text('{"private_device_login":false,"public_beta_login":false}')
            self.assertEqual(_device_login_modes(settings, public_supported=True), (False, False))
            settings.write_text('{"private_device_login":false,"public_beta_login":true}')
            self.assertEqual(_device_login_modes(settings, public_supported=True), (False, True))
            with self.assertRaises(ValueError):
                _device_login_modes(settings)
            settings.write_text('{"private_device_login":true,"public_beta_login":true}')
            with self.assertRaises(ValueError):
                _device_login_modes(settings, public_supported=True)
