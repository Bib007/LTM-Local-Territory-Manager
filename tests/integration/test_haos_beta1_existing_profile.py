"""One fictional same-app Desktop admission, with restart and restore fences."""
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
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

    def test_paper_fence_is_enforced_without_a_portal_connection(self):
        from haos_normal_desktop_issue import (bind_fictional_paper_fence, _persist_paper_fence,
                                              _remember_confirmed_publication)
        from store import Store

        with TemporaryDirectory() as work:
            volume = Path(work)
            deployment = volume / "ltm-deployment"
            root = volume / "ltm-2.0-beta-fictional" / "workspace"
            with closing(Store(root)) as source:
                held = source.mutate("card.save", {"number": "710", "name": "Portal fixture"})["id"]
                other = source.mutate("card.save", {"number": "711", "name": "Paper fixture"})["id"]
                publisher = source.mutate("publisher.save", {"name": "Fiktiv forkynder"})["id"]
                self.assertTrue(bind_fictional_paper_fence(source, deployment))
                source._check_paper_handoff(held)  # pairing has never been enabled
            deployment.mkdir(mode=0o700)
            _persist_paper_fence(deployment, held, "3d531180-1f30-445d-a649-496b5420fe58")

            # The restored paper profile has none of the Portal changes. The
            # external fence still applies before credentials, networking or
            # the card-issue routes are opened.
            with closing(Store(root)) as restored:
                self.assertIsNone(restored.get("cards", held).get("haos_portal_hold"))
                self.assertTrue(bind_fictional_paper_fence(restored, deployment))
                self.assertEqual(restored._haos_portal_publication_state(), (held,"unconfirmed"))
                with self.assertRaises(RuntimeError):
                    _remember_confirmed_publication(deployment, other, group=True)
                _remember_confirmed_publication(deployment, held, group=True)
                self.assertEqual(restored._haos_portal_publication_state(), (held,"group"))
                with self.assertRaisesRegex(ValueError, "spærret for papirudlån"):
                    restored.mutate("loan.issue", {"card_id": held, "publisher_id": publisher,
                                                   "from_box": True, "date": date.today().isoformat()})
                restored.mutate("loan.issue", {"card_id": other, "publisher_id": publisher,
                                               "from_box": True, "date": date.today().isoformat()})
                self.assertIsNone(restored.active_loan(held))
                self.assertIsNotNone(restored.active_loan(other))

    def test_versioned_paper_hold_mirror_preserves_the_legacy_fence_and_restored_profile(self):
        from haos_normal_desktop_issue import (_card_hold_name,_mirror_legacy_paper_fence,
                                               _paper_fence,_persist_paper_fence,bind_fictional_paper_fence)
        from store import Store

        with TemporaryDirectory() as work:
            volume = Path(work)
            deployment = volume/"ltm-deployment"
            deployment.mkdir(mode=0o700)
            root = volume/"ltm-2.0-beta-fictional"/"workspace"
            with closing(Store(root)) as source:
                held = source.mutate("card.save",{"number":"710","name":"Fictional held"})["id"]
                free = source.mutate("card.save",{"number":"711","name":"Fictional paper"})["id"]
                publisher = source.mutate("publisher.save",{"name":"Fictional publisher"})["id"]
            original = deployment/"paper-handoff.json"
            _persist_paper_fence(deployment,held,"3d531180-1f30-445d-a649-496b5420fe58")
            saved = original.read_bytes(),original.stat().st_ino
            with self.assertRaises(RuntimeError):
                _mirror_legacy_paper_fence(deployment,opt_in="other")
            for _ in range(2):
                self.assertEqual(_mirror_legacy_paper_fence(deployment,opt_in="paper-holds-v1"),held)
            self.assertEqual((original.read_bytes(),original.stat().st_ino),saved)
            copies = list((deployment/"paper-holds-v1").iterdir())
            self.assertEqual(len(copies),1)
            self.assertEqual(copies[0].read_bytes(),saved[0])
            self.assertEqual(copies[0].stat().st_mode & 0o777,0o600)
            self.assertTrue(_paper_fence(deployment,held))
            self.assertFalse(_paper_fence(deployment,free))
            # Model the paper profile before its local hold was ever written;
            # only the independent marker survives an ordinary profile restore.
            with closing(Store(root)) as restored:
                self.assertIsNone(restored.get("cards",held).get("haos_portal_hold"))
                self.assertTrue(bind_fictional_paper_fence(restored,deployment))
                with self.assertRaisesRegex(ValueError,"spærret for papirudlån"):
                    restored.mutate("loan.issue",{"card_id":held,"publisher_id":publisher,
                        "from_box":True,"date":date.today().isoformat()})
                restored.mutate("loan.issue",{"card_id":free,"publisher_id":publisher,
                    "from_box":True,"date":date.today().isoformat()})
                self.assertIsNotNone(restored.active_loan(free))
            misplaced = copies[0].parent/_card_hold_name(free)
            misplaced.touch(mode=0o600)
            misplaced.write_bytes(saved[0])
            self.assertTrue(_paper_fence(deployment,held))
            with self.assertRaises(RuntimeError):
                _paper_fence(deployment,free)
            with self.assertRaises(RuntimeError):
                _mirror_legacy_paper_fence(deployment,opt_in="paper-holds-v1")
            self.assertEqual((original.read_bytes(),original.stat().st_ino),saved)

    def test_interrupted_paper_profile_commit_keeps_independent_hold(self):
        from unittest.mock import patch

        from haos_normal_desktop_issue import bind_fictional_paper_fence, _hold_paper_source
        from store import Store

        with TemporaryDirectory() as work:
            volume = Path(work)
            deployment = volume / "ltm-deployment"
            deployment.mkdir(mode=0o700)
            root = volume / "ltm-2.0-beta-fictional" / "workspace"
            with closing(Store(root)) as source:
                held = source.mutate("card.save", {"number": "713", "name": "Portal fixture"})["id"]
                publisher = source.mutate("publisher.save", {"name": "Fiktiv forkynder"})["id"]
                with source.transaction():
                    source.put("cards", dict(source.require("cards", held),
                                            geo_polygon=[[9.75,55.55],[9.752,55.55],[9.752,55.553]]))
                transaction = source.transaction

                @contextmanager
                def before_commit_interrupted():
                    with transaction():
                        yield
                        raise OSError("Profile commit interrupted")

                with patch.object(source, "transaction", before_commit_interrupted):
                    with self.assertRaisesRegex(OSError, "Profile commit interrupted"):
                        _hold_paper_source(source, deployment, held,
                                           handoff_id="3d531180-1f30-445d-a649-496b5420fe58",
                                           expires=datetime.now(timezone.utc)+timedelta(seconds=30))

            with closing(Store(root)) as restored:
                self.assertIsNone(restored.get("cards", held).get("haos_portal_hold"))
                self.assertTrue(bind_fictional_paper_fence(restored, deployment))
                with self.assertRaisesRegex(ValueError, "spærret for papirudlån"):
                    restored.mutate("loan.issue", {"card_id": held, "publisher_id": publisher,
                                                   "from_box": True, "date": date.today().isoformat()})
                self.assertIsNone(restored.active_loan(held))
