"""Normal Portal's framed opcode dispatch for the installed card receiver."""
from contextlib import nullcontext
from contextvars import ContextVar
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from portal import haos_card_delivery_transport as delivery
from portal import haos_card_journal as journal
from portal import haos_card_startup as startup


class CardStartupDispatchTest(unittest.TestCase):
    def test_fragmented_header_selects_matching_guarded_receiver(self):
        for opcode, name in (
            (startup._ACCOUNT, "receive_first_account_frames"),
            (startup._REVIEWED_CARD, "receive_reviewed_card_frames"),
            (startup._REVIEWED_RETURN, "receive_reviewed_return_frames"),
        ):
            with self.subTest(name=name), TemporaryDirectory() as work:
                root = Path(work)
                key = b"K" * 32
                (root / "card-startup-receipt.key").write_bytes(key)
                connect = Mock()
                connect.recv.side_effect = [opcode[:5], opcode[5:]]
                tls = Mock()
                tls.wrap.return_value = nullcontext(connect)
                binding, credential = object(), object()
                registry = SimpleNamespace(path=root / "card-journal" / "cards.sqlite3")
                runtime = object()
                handler = object.__new__(startup._CardCheck)
                handler.request = Mock()
                handler.server = SimpleNamespace(
                    pair=lambda: (binding, credential), tls=tls, registry=registry, runtime=runtime
                )

                with patch.object(startup, "private_key_path", side_effect=lambda path: path), \
                     patch.object(journal, "_negotiate_portal_card_journal", return_value=(object(), 1)) as negotiate, \
                     patch.object(delivery, name) as receiver:
                    receiver.side_effect = lambda *a, **k: self.assertEqual(negotiate.call_count, 1)
                    handler.handle()

                self.assertEqual(connect.recv.call_count, 2)
                receiver.assert_called_once()
                self.assertEqual(receiver.call_args.args, (connect,))
                self.assertEqual(receiver.call_args.kwargs, {
                    **negotiate.call_args.kwargs, "runtime": runtime, "witness_key": key,
                })


class ReviewedCardFenceScopeTest(unittest.TestCase):
    def test_exact_peer_source_and_read_only_action_are_bound(self):
        from portal.domain_guard import _owned_reviewed_card_action
        from portal.haos_peer_transport import CommittedGroupRemap, VerifiedGroupIntent
        from portal.haos_targeted_intake import _CongregationIntake

        inbox = object.__new__(_CongregationIntake)
        inbox._reviewed_card_action = ContextVar("test_exact_card_fence", default=None)
        inbox._live_transport = Mock()
        source = object.__new__(delivery._TransferFenceSource)
        source._intent = object.__new__(VerifiedGroupIntent)
        source.check = Mock()
        link, other_link, commit = object(), object(), object()

        def run_read():
            self.assertTrue(_owned_reviewed_card_action(inbox, link, source, None))
            self.assertFalse(_owned_reviewed_card_action(inbox, link, source, commit))
            self.assertFalse(_owned_reviewed_card_action(inbox, other_link, source, None))
            self.assertFalse(_owned_reviewed_card_action(inbox, None, source, None))
            self.assertFalse(_owned_reviewed_card_action(inbox, link, object(), None))
            raise RuntimeError("abort the read")

        self.assertFalse(_owned_reviewed_card_action(inbox, link, source, None))
        with self.assertRaises(RuntimeError):
            delivery._with_reviewed_card_action(inbox, link, source, "read", run_read)
        self.assertIsNone(inbox._reviewed_card_action.get())

        def run_fence():
            self.assertTrue(_owned_reviewed_card_action(inbox, link, source, None))
            self.assertTrue(_owned_reviewed_card_action(inbox, link, source, commit))

        delivery._with_reviewed_card_action(inbox, link, source, "fence", run_fence)
        self.assertFalse(_owned_reviewed_card_action(inbox, link, source, commit))
        self.assertEqual(inbox._live_transport.call_count, 2)
        self.assertEqual(source.check.call_count, 2)

        # A reviewed request cannot stand in for the later committed plan.
        from portal.access_policy import AccessDenied
        with self.assertRaises(AccessDenied):
            delivery._with_reviewed_card_action(inbox,link,source,"stage",run_fence)
        source._intent=object.__new__(CommittedGroupRemap)
        with self.assertRaises(AccessDenied):
            delivery._with_reviewed_card_action(inbox,link,source,"fence",run_fence)
        with self.assertRaises(RuntimeError):
            delivery._with_reviewed_card_action(inbox,link,source,"read_stage",run_read)
        delivery._with_reviewed_card_action(inbox,link,source,"stage",run_fence)
        self.assertIsNone(inbox._reviewed_card_action.get())
