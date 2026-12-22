from pathlib import Path
import tempfile
from unittest import TestCase

from portal.access_policy import AccessDenied
from scripts.ltm2_haos_peer_bridge import _address, _metadata, prepare, DESKTOP, PORTAL


class PrivateBridgeTests(TestCase):
    def test_exact_supervisor_alias_cannot_resolve_to_lan_wildcard_or_mixed_answer(self):
        def lookup(*answers):
            return lambda *_: [(None, None, None, None, (a, 9243)) for a in answers]
        self.assertEqual(_address(PORTAL, lookup("172.30.33.6")), "172.30.33.6")
        self.assertEqual(_address(DESKTOP, lookup("172.30.32.9")), "172.30.32.9")
        for host, answers in ((PORTAL, ("192.168.1.1",)), (PORTAL, ("127.0.0.1",)),
                              (PORTAL, ("172.30.32.2",)), (PORTAL, ("172.30.33.6", "8.8.8.8")),
                              (PORTAL, ("0.0.0.0",)), ("supervisor", ("172.30.33.6",))):
            with self.subTest(host=host, answers=answers), self.assertRaises(AccessDenied):
                _address(host, lookup(*answers))

    def test_offline_capsules_are_distinct_and_never_adopt_existing_data(self):
        desktop = Path(self.enterContext(tempfile.TemporaryDirectory()))
        portal = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare(portal, desktop)
        self.assertEqual(_metadata(portal), _metadata(desktop))
        self.assertNotEqual((portal / "app.key").read_bytes(), (desktop / "app.key").read_bytes())
        self.assertFalse((desktop / "portal.sqlite3").exists())
        self.assertFalse((desktop / "admin.pub").exists())
        with self.assertRaises(AccessDenied):
            prepare(portal, desktop)

    def test_durable_journal_can_be_reopened_but_not_silently_reprovisioned(self):
        from scripts.ltm2_haos_peer_bridge import durable_hello, prepare_journal

        desktop = Path(self.enterContext(tempfile.TemporaryDirectory()))
        portal = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare(portal, desktop)
        with self.assertRaises(FileNotFoundError):
            durable_hello(desktop)
        prepare_journal(desktop)
        first, second = [durable_hello(desktop) for _ in range(2)]
        self.assertEqual(first["body"], second["body"])
        self.assertNotEqual(first["request_id"], second["request_id"])
        self.assertEqual(first["body"]["state"]["outbound"]["sequence"], 3)
        with self.assertRaises(AccessDenied):
            prepare_journal(desktop)

    def test_paired_application_ports_exchange_actual_a05_and_deny_mutation(self):
        # Exercise the exact socket entry points on loopback aliases when no
        # Docker exists. H44 uses a real internal bridge and Supervisor names.
        import socket
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        from scripts import ltm2_haos_peer_bridge as bridge

        desktop = Path(self.enterContext(tempfile.TemporaryDirectory()))
        portal = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare(portal, desktop)
        bridge.prepare_journal(desktop)
        addresses = {PORTAL: "127.0.0.2", DESKTOP: "127.0.0.3"}
        for mode, status in (("hello", 503), ("write", 404)):
            with socket.socket() as test_socket:
                test_socket.bind((addresses[PORTAL], 0))
                port = test_socket.getsockname()[1]
            from threading import Event
            ready = Event()
            with patch.object(bridge, "_address", addresses.__getitem__), patch.object(bridge, "PORT", port), \
                    patch.object(bridge, "print", lambda *_a, **_kw: ready.set(), create=True), ThreadPoolExecutor(1) as pool:
                server = pool.submit(bridge.portal_once, portal)
                self.assertTrue(ready.wait(5))
                client = bridge.desktop_once(desktop, mode, durable=(mode == "hello"))
                bridge.check(server.result(5), client, status)

    def test_paired_application_link_preserves_desktop_and_portal_socket_evidence(self):
        import socket
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import patch
        from scripts import ltm2_haos_peer_bridge as bridge

        desktop = Path(self.enterContext(tempfile.TemporaryDirectory()))
        portal = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare(portal, desktop)
        addresses = {PORTAL: "127.0.0.2", DESKTOP: "127.0.0.3"}
        with socket.socket() as test_socket:
            test_socket.bind((addresses[PORTAL], 0))
            port = test_socket.getsockname()[1]
        ready = Event()

        def run_portal():
            with bridge.portal_app_tls(portal, on_ready=ready.set) as (tls, link, binding, credential):
                self.assertEqual(tls.local_pin(link, binding=binding, credential_id=credential), binding.portal_pin)
                self.assertEqual(link.recv(4), b"test")
                link.sendall(b"okay")

        with patch.object(bridge, "_address", addresses.__getitem__), patch.object(bridge, "PORT", port), \
                ThreadPoolExecutor(max_workers=1) as pool:
            other = pool.submit(run_portal)
            self.assertTrue(ready.wait(5))
            with bridge.desktop_app_tls(desktop) as (store, link, credential):
                self.assertEqual(store.authorize_transport(link, credential).portal_pin, _metadata(portal)[0].portal_pin)
                link.sendall(b"test")
                self.assertEqual(link.recv(4), b"okay")
            other.result(timeout=5)
