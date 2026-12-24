"""Normal IB handoff must not acquire the Portal card slot recursively."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from portal.access_policy import AccessDenied
from portal.haos_ib_anchor import verify_active_portal_anchor
from portal.storage import _slot_lock
from scripts.ltm2_fictional_pair_marker import _pointer


class NormalIBAnchorTest(unittest.TestCase):
    def test_snapshot_releases_card_lock_before_final_live_pair_check(self):
        scope = SimpleNamespace(role="publisher", enabled=True, epoch_id="epoch",
                                account_id="account", publisher_id="publisher", group_id="group", revision=2)
        anchor = {
            "epoch_id": scope.epoch_id, "account_id": scope.account_id,
            "publisher_id": scope.publisher_id, "auth_revision": scope.revision,
            "handover_id": "handover", "card_revision": 9, "projection_revision": 10,
            "source_sha256": "fictional-checksum", "card_id": "card", "generation": 1, "loan_id": "loan",
        }
        mark = {"state": {"watermark": 4, "revision": 8}}
        marker = SimpleNamespace(_pair={"portal": _pointer("portal",mark)})
        registry, binding = object(), object()

        with TemporaryDirectory() as work:
            folder = Path(work)

            @contextmanager
            def snapshot(registry_arg, binding_arg):
                self.assertIs(registry_arg,registry)
                self.assertIs(binding_arg,binding)
                with _slot_lock(folder):
                    db = Mock()
                    db.execute.side_effect = [
                        Mock(fetchone=lambda: (
                            "handover",9,10,scope.account_id,scope.publisher_id,scope.group_id,2,
                        )),
                        Mock(fetchone=lambda: (1,)),
                        Mock(fetchone=lambda: ("fictional-checksum",)),
                    ]
                    yield db, lambda:mark

            def check_pair(second=binding):
                count = 0

                def authorize():
                    nonlocal count
                    with _slot_lock(folder):
                        count += 1
                        return binding if count == 1 else second
                return authorize

            args = dict(registry=registry,binding=binding,scope=scope,card_marker=marker)
            with patch("portal.haos_card_journal._open_portal_card_snapshot",snapshot):
                self.assertTrue(verify_active_portal_anchor(anchor,authorize=check_pair(),**args))
                with self.assertRaises(AccessDenied):
                    verify_active_portal_anchor(anchor,authorize=check_pair(second=object()),**args)
