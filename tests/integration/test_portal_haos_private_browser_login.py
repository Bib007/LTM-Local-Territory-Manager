from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import ssl
import tempfile
import time
from unittest import TestCase
from urllib.parse import urlsplit

from scripts.ltm2_haos_private_browser_login import _credentials, provision
from scripts.ltm2_haos_private_runtime_probe import _get
from scripts.ltm2_v2_fictional_run import run_trial


class PrivateBrowserLoginRuntimeTests(TestCase):
    def test_isolated_https_bootstrap_exposes_only_login_metadata(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        provision(directory)
        with self.assertRaises(ValueError):
            provision(directory)
        creds = _credentials(directory)
        with ThreadPoolExecutor(max_workers=1) as pool:
            jobs = []
            def inspect(server, url, invitation):
                try:
                    deadline = time.monotonic() + 8
                    while not server.started and time.monotonic() < deadline:
                        time.sleep(.025)
                    self.assertTrue(server.started)
                    target = urlsplit(url)
                    ssl_context = ssl.create_default_context(cafile=str(creds["ca_bundle"]))
                    code, metadata = _get(ssl_context, target.port, target.netloc, "/fixture-v2-sign-in")
                    self.assertEqual(code, 200)
                    descriptor = json.loads(metadata)
                    self.assertEqual(descriptor["descriptor"]["origin"], f"https://{target.netloc}")
                    self.assertTrue(descriptor["auth_only"])
                    self.assertFalse(descriptor["synthetic_ib_display"])
                    self.assertNotIn(invitation.encode(), metadata)
                    self.assertNotIn(target.fragment.encode(), metadata)
                    for path in ("/v1/sync/exchange", "/protected-ib-list.mjs"):
                        self.assertEqual(_get(ssl_context, target.port, target.netloc, path)[0], 404)
                    self.assertNotEqual(_get(ssl_context, target.port, "not-the-test-rp.test", "/")[0], 200)
                finally:
                    server.stop()
            self.assertEqual(run_trial(bundle=b"export {};", finish_in=16, auth_only=True, **creds,
                on_ready=lambda *values: jobs.append(pool.submit(inspect, *values))),
                {"desktop_confirmed": False, "desktop_committed_through": 0})
            self.assertEqual(len(jobs), 1)
            jobs[0].result(timeout=3)
