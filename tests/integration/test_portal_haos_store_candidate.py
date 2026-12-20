from hashlib import sha256
import json
from pathlib import Path
import tarfile
import tempfile
from unittest import TestCase

from scripts import stage_haos_portal_store_candidate as store


class PrivateStoreLayoutTests(TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bundle = self.work / "content.mjs"
        self.bundle.write_bytes(b"export {};")
        self.revision = store.candidate.git("rev-parse", "HEAD").decode("ascii").strip()
        self.digest = sha256(self.bundle.read_bytes()).hexdigest()

    def stage(self, **overrides):
        args = dict(bundle=self.bundle, output_parent=self.work, expected_revision=self.revision,
                    expected_bundle_sha256=self.digest)
        return store.stage(**(args | overrides))

    def test_exact_one_app_source_only_layout_is_deterministic(self):
        first, second = self.stage(), self.stage()
        def files(root):
            return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        self.assertEqual(files(first), files(second))
        self.assertEqual(set(files(first)), {"repository.json", "README.md", "LICENSE", "source-layout.json",
            *(f"{store.SLUG}/{name}" for name in ("config.json", "Dockerfile", "DOCS.md", "ltm2-fictional-v2.tar",
                                                  "content.mjs"))})
        self.assertEqual(json.loads((first / "repository.json").read_bytes()), {"name": store.REPOSITORY_NAME})
        config = json.loads((first / store.SLUG / "config.json").read_bytes())
        self.assertEqual(config["slug"], store.SLUG)
        self.assertEqual(config["options"], {"profile":"disabled", "origin":""})
        self.assertFalse(config["ingress"])
        self.assertFalse(config["host_network"])
        self.assertNotIn("ports", config)
        self.assertNotIn("image", config)
        proof = json.loads((first / "source-layout.json").read_bytes())
        self.assertFalse(proof["hosted"])
        self.assertFalse(proof["publishable"])
        self.assertTrue(all(sha256((first / name).read_bytes()).hexdigest() == digest
                            for name, digest in proof["sha256"].items()))
        with tarfile.open(first / store.SLUG / "ltm2-fictional-v2.tar", "r:") as source:
            names = source.getnames()
            self.assertTrue(any(name.endswith("/scripts/ltm2_haos_portal_app.py") for name in names))
            self.assertFalse(any(name.endswith((".key", ".pem", ".sqlite3", "/config.json")) for name in names))

    def test_wrong_pins_never_leave_a_store_tree(self):
        with self.assertRaises(ValueError):
            self.stage(expected_revision="0"*40)
        with self.assertRaises(ValueError):
            self.stage(expected_bundle_sha256="0"*64)
        self.assertEqual(list(self.work.iterdir()), [self.bundle])
