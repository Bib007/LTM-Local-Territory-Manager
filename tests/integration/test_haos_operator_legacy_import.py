"""Normal operator import admission without a fixture receipt or live paths."""
from contextlib import closing
from datetime import date
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import tempfile
import unittest

from access import Access
from operator_legacy_import import OPERATOR_ARCHIVE, OPERATOR_PROOF, OPERATOR_ROOT, operator_workspace
from portable import snapshot
from store import Store


class OperatorProofTest(unittest.TestCase):
    def test_beta3_keeps_only_the_exact_beta2_import_and_same_backup(self):
        from operator_legacy_import import _matches_operator_proof

        wanted = {"format":"ltm-operator-beta10-import-v1","source":"1.16.0-beta.10",
                  "revision":"d"*40, "target":"2.0.0-beta.3", "portable_sha256":"a"*64}
        live = dict(wanted, target="2.0.0-beta.2", revision="a2d13c65480c42ecc220d3c914b15f08165ea8ed")
        self.assertTrue(_matches_operator_proof(live, wanted))
        self.assertFalse(_matches_operator_proof(dict(live, portable_sha256="b"*64), wanted))
        self.assertFalse(_matches_operator_proof(dict(live, revision="a"*40), wanted))
        b4 = dict(wanted, target="2.0.0-beta.4")
        b3 = dict(wanted, revision="d6232e852ae3013f15bac11c6255edbbc6dc981d")
        self.assertTrue(_matches_operator_proof(live, b4))
        self.assertTrue(_matches_operator_proof(b3, b4))
        self.assertFalse(_matches_operator_proof(dict(b3,portable_sha256="b"*64), b4))
        self.assertFalse(_matches_operator_proof(live, dict(wanted, target="2.0.0-beta.5")))
        b5 = dict(wanted, target="2.0.0-beta.5")
        published_b4 = dict(b4, revision="5c3568664b0e42702cfe2740499088c17b1b95d7")
        self.assertTrue(_matches_operator_proof(published_b4, b5))
        self.assertFalse(_matches_operator_proof(dict(published_b4, revision="e"*40), b5))
        self.assertFalse(_matches_operator_proof(dict(published_b4, portable_sha256="b"*64), b5))
        self.assertFalse(_matches_operator_proof(b5, published_b4))


@unittest.skipUnless(os.geteuid() == 0, "root only in isolated fake HAOS workspace")
class NormalOperatorImportTest(unittest.TestCase):
    def test_operator_import_preserves_legacy_source_and_existing_access_after_restart(self):
        with tempfile.TemporaryDirectory() as work:
            volume = Path(work)
            source = volume / "distrikt-beta"
            archive = volume / OPERATOR_ARCHIVE
            password = "Fictional-test-password-2026"
            version = "2.0.0-beta.1"
            with closing(Store(source)) as old:
                card = old.mutate("card.save", {"number": "TEST-10", "temporary": True})["id"]
                who = old.mutate("publisher.save", {"name": "Fiktiv test"})["id"]
                old.mutate("loan.issue", {"card_id": card, "publisher_id": who,
                                         "date": date.today().isoformat(), "initial": True})
                old.mutate("ib.save", {"card_id": card, "road": "Fiktiv vej",
                                      "number": "42", "date": date.today().isoformat()})
                archive.write_bytes(snapshot(old, "1.16.0-beta.10"))
            archive.chmod(0o600)
            (source / "app.lock").touch(mode=0o600)
            Access(source, password)

            def inventory():
                return {p.name: sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}

            before = inventory()
            checksum = sha256(archive.read_bytes()).hexdigest()

            def run(digest=checksum, revision="a"*40):
                return operator_workspace(volume, digest, revision=revision, version=version,
                                          uid=os.geteuid())

            with (source / "app.lock").open("rb") as held:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    run()
            self.assertFalse((volume / OPERATOR_ROOT).exists())
            with self.assertRaises(ValueError):
                run("0"*64)
            self.assertFalse((volume / OPERATOR_ROOT).exists())

            new = run()
            self.assertNotEqual(source, new)
            self.assertTrue(Access(new).verify(password))
            self.assertEqual(((new.parent / OPERATOR_PROOF).stat().st_mode & 0o777), 0o600)
            with closing(Store(new)) as data:
                self.assertEqual(data.require("cards", card)["number"], "TEST-10")
                self.assertEqual(len(data.all("loans")), 1)
                self.assertEqual(len(data.all("ib")), 1)
                inserted = data.mutate("card.save", {"number": "TEST-20", "temporary": True})["id"]
            self.assertEqual(run(), new)
            with closing(Store(new)) as data:
                self.assertEqual(data.require("cards", inserted)["number"], "TEST-20")
            with self.assertRaises(ValueError):
                run(revision="b"*40)
            self.assertEqual(inventory(), before)
            self.assertEqual(sha256(archive.read_bytes()).hexdigest(), checksum)
            self.assertFalse((volume / "fictional-beta10-proof.json").exists())
