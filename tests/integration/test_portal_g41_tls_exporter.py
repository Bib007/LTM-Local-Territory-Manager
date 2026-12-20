"""Two separately pinned TLS peers agree on RFC 9266 only on one connection."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import socket
import ssl
import unittest
from scripts.ltm2_fictional_tls_exporter import channel, require_same
from scripts.ltm2_v2_fictional_certificates import disposable_certificates


def leaf_pin(cert):
    return sha256(ssl.PEM_cert_to_DER_cert(Path(cert).read_text(encoding='ascii'))).hexdigest()


class TlsExporterTests(unittest.TestCase):
    def exchange(self, creds, *, desktop="desktop", expected_portal=None):
        d_pin = bytes.fromhex(leaf_pin(creds["desktop_cert"]))
        p_pin = expected_portal or bytes.fromhex(leaf_pin(creds["portal_cert"]))
        with socket.socket() as listener, ThreadPoolExecutor(1) as pool:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(4)
            def server():
                raw, _ = listener.accept()
                with channel(raw, server=True, ca_file=creds["peer_ca"],
                             cert_file=creds["portal_cert"], key_file=creds["portal_key"],
                             expected_pin=d_pin) as observation:
                    return observation
            future = pool.submit(server)
            raw = socket.create_connection(listener.getsockname(), timeout=4)
            with channel(raw, server=False, ca_file=creds["peer_ca"],
                         cert_file=creds[desktop + "_cert"], key_file=creds[desktop + "_key"],
                         expected_pin=p_pin) as local:
                remote = future.result(5)
                require_same(local, remote)
                return local

    def test_exact_connection_matches_but_reconnect_does_not(self):
        with disposable_certificates(alternate_desktop=True) as creds:
            first, second = self.exchange(creds), self.exchange(creds)
            with self.assertRaises(ValueError):
                require_same(first, second)
            with self.assertRaises(ValueError):
                self.exchange(creds, desktop="alternate")
            with self.assertRaises(ValueError):
                self.exchange(creds, expected_portal=bytes.fromhex(leaf_pin(creds["desktop_cert"])))
