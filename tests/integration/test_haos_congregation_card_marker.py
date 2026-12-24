"""Normal beta card-version negotiation uses its own credentials and wire purpose."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from portal import haos_pair_setup
from portal.access_policy import AccessDenied
from portal.beta_data_version import BetaDataVersion
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.peer_pairing import Binding
from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker


class CongregationCardMarkerTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.origin = "https://witness.example.test"
        self.binding = Binding(*(str(uuid4()) for _ in range(3)), "a" * 64, "b" * 64, "2.0.0")
        self.roots = {}
        for role, token in (("desktop", "d" * 43), ("portal", "p" * 43)):
            root = self.home / role
            root.mkdir(mode=0o700)
            self.roots[role] = root
            HAOSDeployment(self.binding.desktop_id, role, BETA_ORIGIN, self.origin).write_new(root)
            card = root / "beta-card-data-version.json"
            card.write_text(json.dumps({"origin": self.origin, "role": role, "token": token}))
            card.chmod(0o600)
        self.enterContext(patch.object(haos_pair_setup, "DESKTOP", self.roots["desktop"]))
        self.enterContext(patch.object(haos_pair_setup, "PORTAL", self.roots["portal"]))
        self.enterContext(patch("portal.haos_deployment.isolated_owned_login_image", return_value=False))
        self.desktop = {"guard_revision": 5, "journal": "desktop card state"}
        self.portal = {"state": {"revision": 8}, "journal": "portal card state"}

    def test_both_apps_negotiate_only_the_card_pair(self):
        sent = []

        def marker(client, payload):
            sent.append((client.channel, client.role, payload))
            return True

        end = monotonic() + 5
        a, b = socket.socketpair()
        with a, b, patch.object(BetaDataVersion, "__call__", marker), ThreadPoolExecutor() as workers:
            calls = [
                workers.submit(negotiate_congregation_card_marker, role, conn,
                               local_journal=lambda state=state: state,
                               authorize=lambda: self.binding, deadline=end)
                for role, conn, state in (("desktop", a, self.desktop), ("portal", b, self.portal))
            ]
            for call in calls:
                call.result(timeout=5)
        self.assertEqual({(channel, role) for channel, role, _ in sent},
                         {("cards", "desktop"), ("cards", "portal")})
        self.assertEqual(sent[0][2], sent[1][2])
        self.assertEqual(set(sent[0][2]), {"op", "pair"})
        self.assertEqual(sent[0][2]["op"], "verify")
        self.assertEqual({key: value["revision"] for key, value in sent[0][2]["pair"].items()},
                         {"desktop": 5, "portal": 8})
        self.assertNotIn("journal", json.dumps(sent))

    def test_rejects_an_account_frame_before_contacting_the_marker(self):
        peer = MagicMock()
        peer.recv.return_value = b"LTMG41\x01"
        with patch.object(BetaDataVersion, "__call__") as marker, self.assertRaises(AccessDenied):
            negotiate_congregation_card_marker("desktop", peer, local_journal=lambda: self.desktop,
                                              authorize=lambda: self.binding, deadline=monotonic()+3)
        self.assertTrue(peer.sendall.call_args.args[0].startswith(b"LTMG41\x02"))
        marker.assert_not_called()

    def test_unrelated_pair_or_missing_card_config_does_not_send_anything(self):
        peer = MagicMock()
        with self.assertRaises(AccessDenied):
            negotiate_congregation_card_marker(
                "desktop", peer, local_journal=lambda: self.desktop,
                authorize=lambda: replace(self.binding, desktop_id=str(uuid4())), deadline=monotonic()+3)
        (self.roots["desktop"] / "beta-card-data-version.json").unlink()
        with self.assertRaises(AccessDenied):
            negotiate_congregation_card_marker("desktop", peer, local_journal=lambda: self.desktop,
                                              authorize=lambda: self.binding, deadline=monotonic()+3)
        peer.sendall.assert_not_called()


if __name__ == "__main__":
    unittest.main()
