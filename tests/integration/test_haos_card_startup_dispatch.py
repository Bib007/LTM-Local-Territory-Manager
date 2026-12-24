"""Normal Portal's framed opcode dispatch for the installed card receiver."""
from contextlib import nullcontext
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
                     patch.object(journal, "_negotiate_portal_card_journal") as negotiate, \
                     patch.object(delivery, name) as receiver:
                    receiver.side_effect = lambda *a, **k: self.assertEqual(negotiate.call_count, 1)
                    handler.handle()

                self.assertEqual(connect.recv.call_count, 2)
                receiver.assert_called_once()
                self.assertEqual(receiver.call_args.args, (connect,))
                self.assertEqual(receiver.call_args.kwargs, {
                    **negotiate.call_args.kwargs, "runtime": runtime, "witness_key": key,
                })
