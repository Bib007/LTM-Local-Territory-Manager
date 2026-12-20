"""Verify the safe staged context and the actual local TLS startup entry point."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

from scripts import ltm2_haos_private_runtime_probe, stage_haos_v2_runtime_probe


class PrivateHaosRuntimeProbe(unittest.TestCase):
    def test_exact_stage_contains_the_runtime_but_has_no_supervisor_manifest(self):
        with tempfile.TemporaryDirectory() as work:
            bundle = Path(work) / "content.mjs"
            bundle.write_bytes(b"// Test-only module; CI builds the real browser bundle")
            output = stage_haos_v2_runtime_probe.stage(bundle, output_parent=work)
            files = {path.name for path in output.iterdir()}
            self.assertEqual(files, {"Dockerfile", "content.mjs", "ltm2-fictional-v2.tar", "probe.json"})
            manifest = json.loads((output / "probe.json").read_text())
            self.assertFalse(manifest["haos_installable"])
            self.assertFalse(manifest["release"])
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
            self.assertEqual(manifest["source_revision"], head)
            self.assertEqual(sha256(bundle.read_bytes()).hexdigest(), manifest["browser_bundle_sha256"])
            archive = output / manifest["archive"]
            self.assertEqual(sha256(archive.read_bytes()).hexdigest(), manifest["sha256"])
            with tarfile.open(archive, "r:") as source:
                self.assertIn("ltm2-fictional-v2/scripts/ltm2_haos_private_runtime_probe.py",
                              source.getnames())
                self.assertNotIn("ltm2-fictional-v2/config.json", source.getnames())
            dockerfile = (output / "Dockerfile").read_text()
            self.assertIn(f'org.opencontainers.image.revision="{head}"', dockerfile)
            self.assertIn("USER 10001:10001", dockerfile)
            self.assertNotIn("EXPOSE ", dockerfile)

    def test_runtime_starts_only_the_actual_private_browser_entry_point(self):
        self.assertEqual(ltm2_haos_private_runtime_probe.probe(b"// Test-only module"),
                         {"portal_https": True, "desktop_invitation": True,
                          "mode": "private-fictional-loopback", "desktop_actions": "not_exercised",
                          "haos_installable": False, "passkey_sign_in_exercised": False,
                          "paired_restart_exercised": False})
