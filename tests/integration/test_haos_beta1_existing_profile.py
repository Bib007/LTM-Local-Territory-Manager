"""One fictional same-app Desktop admission, with restart and restore fences."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.haos_beta10_upgrade import upgrade_entry as entry


class ExistingBetaProfileTests(unittest.TestCase):
    def test_exact_fictional_upgrade_reopens_after_a_write_but_refuses_a_replaced_profile(self):
        from access import Access
        from store import Store

        with TemporaryDirectory() as work:
            volume = Path(work)
            root, deployment = volume/entry.TRACK, volume/"ltm-deployment"
            deployment.mkdir(mode=0o700)
            with closing(Store(root)) as source:
                original = source.mutate("card.save",{"number":"700","name":"Earlier fictional card"})["id"]
            password = "Fictional-test-password-2026"
            Access(root,password)
            original_bytes = {x.name:x.read_bytes() for x in root.iterdir()}
            with self.assertRaises((ValueError,FileNotFoundError)):
                entry.paired_existing_profile(volume,"a"*40)
            self.assertFalse((root/".ltm-beta1-fictional-profile").exists())
            backup = volume/"fictional-beta10-backup.zip"
            backup.write_bytes(b"disposable matching backup proof for path-admission only")
            backup.chmod(0o600)
            receipt = volume/entry.RECEIPT
            revision = "a"*40
            value = {"private_fictional":True,"source":entry.BETA10,"candidate":revision,
                     "profile":entry.inventory(root),"backup_sha256":sha256(backup.read_bytes()).hexdigest(),
                     "rollback":"beta10-identical-record-digest"}
            receipt.touch(mode=0o600)
            receipt.write_text(json.dumps(value))
            self.assertEqual(entry.paired_existing_profile(volume,revision),root)
            self.assertFalse(receipt.exists())
            with closing(Store(root)) as current:
                self.assertEqual(current.require("cards",original)["name"],"Earlier fictional card")
                added = current.mutate("card.save",{"number":"701","name":"Later fictional card"})["id"]
            self.assertEqual(entry.paired_existing_profile(volume,revision),root)
            self.assertTrue(Access(root).verify(password))
            self.assertEqual((root/"access.json").read_bytes(),original_bytes["access.json"])
            with closing(Store(root)) as restarted:
                self.assertEqual(restarted.require("cards",added)["name"],"Later fictional card")
            with self.assertRaises(ValueError):
                entry.paired_existing_profile(volume,"b"*40)
            with TemporaryDirectory(dir=volume) as replacement:
                for key,raw in original_bytes.items():
                    path = Path(replacement)/key
                    path.touch(mode=0o600)
                    path.write_bytes(raw)
                root.rename(volume/"preserved")
                Path(replacement).rename(root)
                with self.assertRaises((ValueError,FileNotFoundError)):
                    entry.paired_existing_profile(volume,revision)
