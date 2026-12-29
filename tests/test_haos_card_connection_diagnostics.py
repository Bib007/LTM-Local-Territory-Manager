"""Private-link diagnostics on loopback only. No HAOS or live credentials."""
from contextlib import contextmanager, closing, redirect_stdout
from io import StringIO
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange


class CardConnectionDiagnosticsTests(unittest.TestCase):
    def test_address_failure_distinct_from_history(self):
        out = StringIO()
        with (redirect_stdout(out),
              patch("portal.haos_peer_transport._addresses",
                    side_effect=socket.gaierror("fictional private host")),
              self.assertRaises(socket.gaierror)):
            _run_pending_exchange(lambda *_: self.fail("No card exchange"),deadline=monotonic()+2)
        self.assertIn("LTM-CARD-337",out.getvalue())
        self.assertNotIn("LTM-CARD-340",out.getvalue())
        self.assertNotIn("fictional private host",out.getvalue())

    def test_refused_internal_port_is_recorded_before_card_exchange(self):
        with TemporaryDirectory() as work, closing(socket.socket()) as unavailable:
            # Holding a bound but non-listening endpoint guarantees a refusal.
            unavailable.bind(("127.0.0.1",0))
            with closing(socket.socket()) as reserve:
                reserve.bind(("127.0.0.1",0))
                local = reserve.getsockname()[1]
            root = Path(work)
            (root/"card-startup-receipt.key").write_bytes(b"f"*32)
            initial = SimpleNamespace(port=local)

            @contextmanager
            def unable_to_connect(*args, **kwargs):
                with socket.create_connection(("127.0.0.1",local),timeout=2) as link:
                    if link.recv(1)==b"":
                        raise ConnectionError("synthetic transport closed")
                    yield link

            peers = SimpleNamespace(transport_credential=lambda:object(),binding=lambda _:initial,
                                    open_transport=unable_to_connect)
            out = StringIO()
            with (redirect_stdout(out),
                  patch("portal.haos_pair_setup.DESKTOP",root),
                  patch("portal.peer_tls.private_key_path",side_effect=lambda path:path),
                  patch("portal.haos_card_startup._CARD_PORT",unavailable.getsockname()[1]),
                  patch("portal.haos_peer_transport._addresses",return_value=("127.0.0.1","127.0.0.1")),
                  patch("portal.haos_peer_transport._paths",return_value={}),
                  patch("distrikt.app.haos_peer_registry.HAOSDesktopCardPeerRegistry",return_value=peers),
                  self.assertRaises(ConnectionError)):
                _run_pending_exchange(lambda *_: self.fail("No card exchange"),deadline=monotonic()+3)
            logs=out.getvalue()
            self.assertIn("LTM-CARD-338",logs)
            self.assertIn("LTM-CARD-339",logs)
            self.assertNotIn("LTM-CARD-340",logs)
            self.assertNotIn("synthetic transport closed",logs)
