"""Verify transport inputs only; these fixture archives are not bootable images."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import tarfile
import tempfile
from unittest import TestCase

from scripts import stage_haos_portal_app as portal_app
from scripts import stage_haos_portal_offline as offline
from scripts import stage_ltm2_candidate as candidate


def _add(archive, name, data):
    entry = tarfile.TarInfo(name)
    entry.size = len(data)
    archive.addfile(entry, BytesIO(data))


class OfflinePortalStageTests(TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.work = Path(temp.name)
        cls.bundle = cls.work / "content.mjs"
        cls.bundle.write_bytes(b"export {};")
        cls.original = portal_app.stage(cls.bundle, output_parent=cls.work)
        cls.revision = candidate.git("rev-parse", "HEAD").decode().strip()
        cls.image = "sha256:" + "1"*64
        cls.inspect = cls.work / "inspect.json"
        cls.inspect.write_text(json.dumps([{"Id": cls.image, "Architecture": "amd64", "Os": "linux",
            "Config": {"Entrypoint": offline.ENTRYPOINT, "User": "10001:10001",
                       "WorkingDir": "/" + offline.APP_PATH, "Cmd": None,
                       "Env": [f"{k}={v}" for k, v in offline.ENVIRONMENT.items()],
                       "Labels": {"org.opencontainers.image.revision": cls.revision}}}]))

    def rootfs(self, name, *, tamper=None, extra=None):
        path = self.work / name
        with tarfile.open(self.original / "ltm2-fictional-v2.tar", "r:") as source, tarfile.open(path, "w:") as root:
            for member in source:
                if member.isfile():
                    body = source.extractfile(member).read()
                    _add(root, "opt/ltm/" + member.name, b"tampered" if member.name.endswith(tamper or "NOT USED") else body)
            for name, body in (("opt/ltm/content.mjs", self.bundle.read_bytes()),
                               ("usr/local/bin/python", b"fixture not executable"),
                               ("usr/bin/openssl", b"fixture not executable")):
                _add(root, name, body)
            if extra:
                _add(root, extra, b"must not transfer")
        return path

    def stage(self, rootfs, *, checksum=None, expected_image_id=None):
        return offline.stage(self.original, rootfs, self.inspect, expected_revision=self.revision,
                             expected_image_id=expected_image_id or self.image,
                             expected_rootfs_sha=checksum or sha256(rootfs.read_bytes()).hexdigest(),
                             output_parent=self.work)

    def test_scratch_wrapping_keeps_equivalent_app_manifest_and_no_online_build(self):
        rootfs = self.rootfs("exact.tar")
        out = self.stage(rootfs)
        self.assertEqual((out / "config.json").read_bytes(),
                         candidate.git("show", f"{self.revision}:{offline.MANIFEST}"))
        self.assertEqual((out / "rootfs.tar").read_bytes(), rootfs.read_bytes())
        docker = (out / "Dockerfile").read_text()
        self.assertEqual(docker.splitlines()[:2], ["FROM scratch", "ADD rootfs.tar /"])
        self.assertIn("USER 10001:10001", docker)
        self.assertNotIn("RUN ", docker)
        manifest = json.loads((out / "offline.json").read_text())
        self.assertFalse(manifest["supervisor_install_verified"])
        self.assertFalse(manifest["publishable"])
        self.assertEqual(manifest["sha256"]["rootfs.tar"], sha256(rootfs.read_bytes()).hexdigest())

    def test_bad_image_or_pin_or_rootfs_input_is_not_staged(self):
        rootfs = self.rootfs("unverified.tar")
        with self.assertRaisesRegex(ValueError, "rootfs SHA-256 mismatch"):
            self.stage(rootfs, checksum="0"*64)
        with self.assertRaisesRegex(ValueError, "Image is not"):
            self.stage(rootfs, expected_image_id="sha256:" + "2"*64)
        with self.assertRaisesRegex(ValueError, "differs from"):
            self.stage(self.rootfs("tampered.tar", tamper="scripts/ltm2_haos_portal_app.py"))
        with self.assertRaisesRegex(ValueError, "unexpected|Unexpected"):
            self.stage(self.rootfs("secret.tar", extra="opt/ltm/fixture.key"))
