"""Check actual fixture trust consumers and clean temporary key handling."""
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from portal.config import PRIVATE_FIXTURE_RP
from scripts.ltm2_v2_fictional_certificates import disposable_certificates
from scripts.ltm2_v2_fictional_pair import pair_trial_link
from scripts.ltm2_v2_fictional_chromium import chromium_profile
from scripts.preflight_ltm2_private_https import verified_server_context


class DisposableTrustTest(unittest.TestCase):
    def test_ephemeral_material_works_in_actual_browser_tls_and_peer_mtls(self):
        with disposable_certificates() as credentials:
            root = credentials["ca_bundle"].parent
            self.assertNotEqual(credentials["ca_bundle"].read_bytes(), credentials["peer_ca"].read_bytes())
            self.assertEqual(root.stat().st_mode & 0o077, 0)
            for name in ("key", "desktop_key", "portal_key"):
                self.assertEqual(credentials[name].stat().st_mode & 0o077, 0)
            browser = {key: credentials[key] for key in ("certificate", "key", "ca_bundle")}
            peers = {key: value for key, value in credentials.items() if key not in browser}
            origin = f"https://{PRIVATE_FIXTURE_RP}:18443"
            self.assertIsNotNone(verified_server_context(origin, **browser))
            with self.assertRaises(OSError):
                verified_server_context(origin, **(browser | {"ca_bundle": credentials["peer_ca"]}))
            with pair_trial_link(**peers) as (_, _, _, _, _, _, client, server):
                client.sendall(b"x")
                self.assertEqual(server.recv(1), b"x")
        self.assertFalse(Path(root).exists())

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("certutil"), "Linux NSS tooling")
    def test_browser_trust_is_in_the_disposable_profile_only(self):
        with disposable_certificates() as credentials, chromium_profile(credentials["ca_bundle"]) as (env, args):
            home = Path(env["HOME"])
            trust = subprocess.check_output(
                ["certutil", "-L", "-d", "sql:" + str(home / ".pki/nssdb")], env=env, text=True, timeout=5)
            self.assertIn("Disposable LTM V2 CA", trust)
            self.assertIn(f"--user-data-dir={home / 'profile'}", args)
            self.assertIn(f"--host-resolver-rules=MAP {PRIVATE_FIXTURE_RP} 127.0.0.1, MAP * ~NOTFOUND", args)
            self.assertTrue(all("ignore-certificate" not in arg and "no-sandbox" not in arg for arg in args))
        self.assertFalse(home.exists())
