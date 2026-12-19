"""Both fictional archives are reproducible, traceable and deliberately separate."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import unittest

from scripts import stage_ltm2_private_test_pair


class PrivateTestPair(unittest.TestCase):
    def stage(self):
        directory = stage_ltm2_private_test_pair.stage()
        self.addCleanup(shutil.rmtree, directory)
        return directory

    def test_exact_commit_archives_have_distinct_test_boundaries(self):
        first, second = self.stage(), self.stage()
        report = json.loads((first / "test-pair.json").read_text())
        self.assertEqual((first / "test-pair.json").read_bytes(), (second / "test-pair.json").read_bytes())
        self.assertEqual(report["source_revision"], subprocess.check_output(["git", "rev-parse", "HEAD"]).decode().strip())
        self.assertEqual(report["source_tree"], subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"]).decode().strip())
        self.assertIs(report["fictional_only"], True)
        self.assertIs(report["shared_runtime"], False)
        self.assertIs(report["release"], False)
        for key, entry in report["artifacts"].items():
            artifact = first / entry["file"]
            self.assertEqual(hashlib.sha256(artifact.read_bytes()).hexdigest(), entry["sha256"])
            self.assertEqual(artifact.read_bytes(), (second / artifact.name).read_bytes())
            with tarfile.open(artifact) as archive:
                files = set()
                for member in archive:
                    path = PurePosixPath(member.name)
                    self.assertFalse(path.is_absolute() or ".." in path.parts)
                    self.assertTrue(member.isfile() or member.isdir())
                    self.assertFalse(path.suffix in {".pem", ".key", ".sqlite", ".sqlite3", ".db"})
                    self.assertFalse({".git", "tests"} & set(path.parts))
                    if member.isfile():
                        files.add(member.name)
                if key == "haos":
                    prefix = "ltm_portal_fixture_preview/"
                    self.assertIn(prefix + "Dockerfile", files)
                    self.assertIn(prefix + "portal/container/haos_preview.py", files)
                    self.assertNotIn(prefix + "portal/fixture_v2_channel.py", files)
                    manifest = json.load(archive.extractfile(prefix + "config.json"))
                    self.assertIs(manifest["ingress"], True)
                    self.assertNotIn("ports", manifest)
                    self.assertNotIn("map", manifest)
                else:
                    self.assertIn("ltm2-fictional-v2/scripts/ltm2_v2_fictional_run.py", files)
                    self.assertNotIn("ltm2-fictional-v2/config.json", files)

    def test_cli_requires_explicit_fictional_opt_in(self):
        root = Path(__file__).resolve().parents[2]
        result = subprocess.run([sys.executable, "-m", "scripts.stage_ltm2_private_test_pair"],
                                cwd=root, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--private-fictional", result.stderr)
