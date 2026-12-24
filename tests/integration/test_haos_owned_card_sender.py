"""Contract checks for the bounded fictional Desktop card read sender."""
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from portal.access_policy import AccessDenied
from scripts import ltm2_haos_desktop_sync as sender


class OwnedCardSenderTests(unittest.TestCase):
    def send(self, response, *, origin="https://ltm-beta-cards-version.test", current=True):
        store, binding, credential = object(), object(), object()
        snapshot = {"state": {"stream_sequence": 4}}
        link = Mock()
        link.recv.side_effect = response
        peer = Mock()
        peer.authorize_transport.side_effect = [binding, binding, binding if current else object()]
        marker = Mock()
        held = []

        @contextmanager
        def freeze(state):
            self.assertEqual(state,snapshot["state"])
            held.append(state)
            try:
                yield
            finally:
                held.pop()

        def frame(conn, kind, value):
            self.assertEqual(held,[snapshot["state"]])
            self.assertIs(conn,link)
            supplied.append((kind,value))

        marker.desktop_offer.side_effect = freeze
        supplied = []
        with (
            patch.dict(sender.os.environ, {"LTM_PRIVATE_PAIR_CANDIDATE": "1"}),
            patch("portal.haos_deployment.isolated_owned_login_image",return_value=True),
            patch.object(sender.BetaDataVersion,"from_haos_file",return_value=SimpleNamespace(origin=origin)),
            patch.object(sender,"_desktop_exchange_store",return_value=nullcontext(store)),
            patch.object(sender,"desktop_app_tls",return_value=nullcontext((peer,link,credential))) as connect,
            patch.object(sender,"_desktop_marker_round",return_value=marker) as negotiate,
            patch.object(sender,"_local_evidence_frame",side_effect=frame),
            patch("distrikt.app.assignment_sync.read_acknowledged_owned_card_fixture",return_value=b"offer") as offer,
            patch("distrikt.app.assignment_sync.capture_synthetic_snapshot",return_value=snapshot) as capture,
        ):
            if origin != "https://ltm-beta-cards-version.test":
                with self.assertRaises(AccessDenied):
                    sender.offer_owned_card_read(store,capsule=object())
                connect.assert_not_called()
            elif response == [b"0"]:
                self.assertIs(sender.offer_owned_card_read(store,capsule=object()),False)
                negotiate.assert_not_called()
                offer.assert_not_called()
            else:
                if current:
                    self.assertIs(sender.offer_owned_card_read(store,capsule=object()),True)
                    marker.participant.return_value.assert_called_once_with("verify",None,snapshot["state"])
                else:
                    with self.assertRaises(AccessDenied):
                        sender.offer_owned_card_read(store,capsule=object())
                capture.assert_called_once_with(store,peer,link,credential,targeted=b"offer",owned_card_profile=True)
                self.assertEqual(supplied,[(b"T",b"offer"),(b"O",sender._pack(snapshot))])
            self.assertEqual(held,[])

    def test_sends_current_acknowledged_snapshot_under_freeze(self):
        self.send([b"1",b"1"])

    def test_no_waiter_never_negotiates_or_reads_a_card(self):
        self.send([b"0"])

    def test_account_marker_cannot_be_substituted(self):
        self.send([],origin="https://ltm-beta-version.test")

    def test_changed_transport_does_not_confirm_the_read(self):
        self.send([b"1",b"1"],current=False)
