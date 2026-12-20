"""Offline volume checks; never mounts or loads a guest or container."""
from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from scripts import stage_private_haos_desktop_transfer as transfer


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def docker_tar(self, *, arch="amd64", tag="local-beta10:ci", extra=None):
        target = self.work / "input.tar"
        config = json.dumps({"architecture": arch, "os": "linux"}).encode()
        entries = {"config.json": config, "layer.tar": b"synthetic fake layer",
                   "manifest.json": json.dumps([{"Config": "config.json", "Layers": ["layer.tar"],
                                                 "RepoTags": [tag]}]).encode()}
        with tarfile.open(target, "w") as archive:
            for name, body in entries.items():
                item = tarfile.TarInfo(name)
                item.size = len(body)
                archive.addfile(item, io.BytesIO(body))
            if extra:
                archive.addfile(extra)
        return target, sha256(config).hexdigest()

    def test_exact_archives_verify_platform_and_tag(self):
        source, config_hash = self.docker_tar()
        self.assertEqual(transfer.docker_archive(source, "local-beta10:ci", "amd64"), config_hash)
        for tag, arch in (("local-beta10:new", "amd64"), ("local-beta10:ci", "arm64")):
            with self.assertRaises(ValueError):
                transfer.docker_archive(source, tag, arch)
        source, config_hash = self.docker_tar(arch="arm64")
        self.assertEqual(transfer.docker_archive(source, "local-beta10:ci", "arm64"), config_hash)

    def test_bad_archive_paths_or_links_rejected_before_extraction(self):
        for name in ("/data/secret", "../escape", "folder/link"):
            item = tarfile.TarInfo(name)
            item.type, item.linkname = tarfile.SYMTYPE, "profile"
            source, _ = self.docker_tar(extra=item)
            with self.subTest(name=name), self.assertRaises(ValueError):
                transfer.docker_archive(source, "local-beta10:ci", "amd64")

    @unittest.skipUnless(shutil.which("mke2fs") and shutil.which("debugfs"), "offline e2fs tools not installed")
    def test_real_filesystem_round_trip_and_refusal_to_overwrite(self):
        # The real exact tracked source code is included only when Git objects
        # are available. The optional archive is a fake and never loaded.
        source, image_id = self.docker_tar()
        output = self.work / "out"
        with redirect_stdout(io.StringIO()):
            built = transfer.seal(output, "amd64",
                                  [("beta10-app", transfer.digest(source), "local-beta10:ci", source)])
        disk = output / "transfer.ext2"
        dumped = self.work / "restored"
        dumped.mkdir()
        subprocess.run(["debugfs", "-R", f"rdump / {dumped}", str(disk)], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=40)
        installed = json.loads((dumped / "transfer.json").read_text())
        self.assertEqual(installed, built)
        self.assertEqual(installed["beta10_source"], transfer.OLD)
        self.assertEqual(installed["desktop_candidate"], transfer.HEAD)
        self.assertFalse(installed["install_verified"])
        self.assertEqual(installed["image_archives"][0]["config_sha256"], image_id)
        self.assertEqual(transfer.digest(disk), (output / "transfer.ext2.sha256").read_text().split()[0])
        for path, digest in installed["files"].items():
            self.assertEqual(transfer.digest(dumped / path), digest)
        with self.assertRaises(FileExistsError):
            transfer.seal(output, "amd64", [])
        self.assertEqual(transfer.digest(disk), (output / "transfer.ext2.sha256").read_text().split()[0])

    @unittest.skipUnless(shutil.which("mke2fs"), "offline e2fs tool not installed")
    def test_wrong_digest_prevents_partial_transfer(self):
        output = self.work / "out"
        source, _ = self.docker_tar()
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "digest mismatch"):
            transfer.seal(output, "amd64", [("beta10-app", "0"*64, "local-beta10:ci", source)])
        self.assertFalse(output.exists())
