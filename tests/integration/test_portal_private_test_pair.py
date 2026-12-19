"""Both fictional archives are reproducible, traceable and deliberately separate."""
import hashlib
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

from scripts import prepare_haos_private_preview, stage_ltm2_private_test_pair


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

    def test_prepare_haos_handoff_verifies_before_writing(self):
        pair = self.stage()
        report = json.loads((pair / "test-pair.json").read_text())
        entry = report["artifacts"]["haos"]
        archive = pair / entry["file"]
        revision = report["source_revision"]
        command = [sys.executable, "-m", "scripts.prepare_haos_private_preview",
                   "--archive", str(archive), "--sha256", entry["sha256"], "--revision", revision]
        with tempfile.TemporaryDirectory() as work:
            output = Path(work)
            prepare = prepare_haos_private_preview.prepare
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                prepare(archive, sha256="0" * 64, revision=revision, output_parent=output)
            with self.assertRaisesRegex(ValueError, "source commit"):
                prepare(archive, sha256=entry["sha256"], revision="0" * 40, output_parent=output)
            wrong = pair / report["artifacts"]["computer"]["file"]
            with self.assertRaisesRegex(ValueError, "archive entry"):
                prepare(wrong, sha256=report["artifacts"]["computer"]["sha256"],
                        revision=revision, output_parent=output)
            self.assertEqual(list(output.iterdir()), [])
            staged = prepare(archive, sha256=entry["sha256"], revision=revision, output_parent=output)
            self.assertEqual(staged.name, "ltm_portal_fixture_preview")
            with tarfile.open(archive, "r:") as source:
                for member in source:
                    if member.isfile():
                        name = PurePosixPath(member.name).relative_to(staged.name)
                        self.assertEqual((staged / name).read_bytes(), source.extractfile(member).read())

        denied = subprocess.run(command, capture_output=True, timeout=15)
        self.assertEqual(denied.returncode, 2)
        accepted = subprocess.run([*command, "--private-fictional"], capture_output=True, text=True, timeout=15)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        app = Path(accepted.stdout.strip())
        self.addCleanup(shutil.rmtree, app.parent)
        self.assertTrue((app / "config.json").is_file())

    def test_prepare_rejects_non_private_app_configuration(self):
        pair = self.stage()
        report = json.loads((pair / "test-pair.json").read_text())
        original = pair / report["artifacts"]["haos"]["file"]
        changed = pair / "non-private.tar"
        with tarfile.open(original, "r:") as source, tarfile.open(changed, "w") as target:
            for member in source:
                content = source.extractfile(member) if member.isfile() else None
                if member.name.endswith("/config.json"):
                    config = json.load(content)
                    config["boot"] = "auto"
                    content = BytesIO(json.dumps(config).encode())
                    member.size = content.getbuffer().nbytes
                target.addfile(member, content)
        with tempfile.TemporaryDirectory() as work:
            output = Path(work)
            with self.assertRaisesRegex(ValueError, "private status-only"):
                prepare_haos_private_preview.prepare(
                    changed, sha256=hashlib.sha256(changed.read_bytes()).hexdigest(),
                    revision=report["source_revision"], output_parent=output)
            self.assertEqual(list(output.iterdir()), [])

    def test_cli_requires_explicit_fictional_opt_in(self):
        root = Path(__file__).resolve().parents[2]
        result = subprocess.run([sys.executable, "-m", "scripts.stage_ltm2_private_test_pair"],
                                cwd=root, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--private-fictional", result.stderr)
