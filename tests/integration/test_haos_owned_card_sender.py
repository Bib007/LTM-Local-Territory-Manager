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

    def test_browser_read_does_not_call_back_into_the_locked_account_owner(self):
        from contextlib import nullcontext
        import json
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from uuid import uuid4

        from portal.access_policy import AccessDenied
        from portal.haos_peer_transport import VerifiedDesktopScope
        from portal.haos_version_gate import VersionPointer
        from portal.peer_pairing import Binding
        from scripts import ltm2_haos_desktop_sync as tx

        desk, portal, epoch, account, publisher, group = (str(uuid4()) for _ in range(6))
        binding = Binding(desk,portal,epoch,"a"*64,"b"*64,"1.0.0")
        scope = VerifiedDesktopScope(account,publisher,group,1,True,portal,epoch,
                                    VersionPointer("desktop",1,"c"*64),binding=binding)
        read = Mock(side_effect=AssertionError("Account worker cannot service this callback"))
        db = Mock()
        db.execute.return_value = [("one-person",publisher,account)]
        store = SimpleNamespace(_desktop_outbox=SimpleNamespace(db=db),get=Mock(return_value={}))
        args = dict(scope=scope,read_current_scope=read,card="one-card",person="one-person")
        with TemporaryDirectory() as work:
            root = Path(work)
            capsule = root / "card-peer"
            capsule.mkdir(mode=0o700)
            config = capsule / "haos-sync.json"
            config.write_text(json.dumps({"profile":"ltm-haos-owned-card-read-1","receipt_key":"a"*64}))
            config.chmod(0o600)
            with (patch.dict(os.environ,{"LTM_PRIVATE_PAIR_CANDIDATE":"1"}),
                  patch("portal.haos_deployment.isolated_owned_cards_image",return_value=True),
                  patch.object(tx,"_HAOS_OWNED_CARD_DESKTOP",root / "workspace"),
                  patch.object(tx,"delivery_high",return_value=4),
                  patch("scripts.ltm2_haos_peer_bridge._metadata",return_value=(binding,"fixture")),
                  patch.object(tx,"open_owned_haos_card_workspace",return_value=nullcontext(store)),
                  patch.object(tx,"offer_owned_card_read",return_value=True) as offer):
                self.assertTrue(tx.do_installed_owned_card_step(**args,operation="read"))
                offer.assert_called_once_with(store,capsule=capsule)
                read.assert_not_called()
                with self.assertRaises(AccessDenied):
                    tx.do_installed_owned_card_step(**(args|{"person":"unrelated"}),operation="read")
                read.assert_not_called()
                with self.assertRaises(AssertionError):
                    tx.do_installed_owned_card_step(**args,operation="reservation")
                read.assert_called_once()
