"""Real loopback TLS tests; no production data, no persistent key artifacts."""
import hashlib
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest

from distrikt.app.peer_tls import connect_local_peer
from portal.peer_tls import presented_client_fingerprint, server_context


@unittest.skipUnless(shutil.which("openssl"), "OpenSSL CLI required")
class PeerTLSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.issue_ca("ca")
        cls.issue_ca("other")
        cls.issue("portal", "ca", "serverAuth", "IP:127.0.0.1")
        cls.issue("desktop", "ca", "clientAuth", "DNS:desktop.test")
        cls.issue("unknown", "other", "clientAuth", "DNS:unknown.test")

    @classmethod
    def openssl(cls, *args):
        subprocess.run(["openssl", *args], cwd=cls.root, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @classmethod
    def issue_ca(cls, name):
        cls.openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-days", "1", "-subj", "/CN=" + name,
                    "-keyout", name + ".key", "-out", name + ".pem",
                    "-addext", "basicConstraints=critical,CA:TRUE",
                    "-addext", "keyUsage=critical,keyCertSign,cRLSign")

    @classmethod
    def issue(cls, name, ca, usage, san):
        cls.openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=" + name,
                    "-keyout", name + ".key", "-out", name + ".csr")
        ext = cls.root / (name + ".ext")
        ext.write_text("basicConstraints=critical,CA:FALSE\n"
                       "keyUsage=critical,digitalSignature\n"
                       "extendedKeyUsage=" + usage + "\nsubjectAltName=" + san + "\n")
        cls.openssl("x509", "-req", "-in", name + ".csr", "-CA", ca + ".pem",
                    "-CAkey", ca + ".key", "-CAcreateserial", "-days", "1",
                    "-extfile", ext.name, "-out", name + ".pem")

    def pin(self, name):
        pem = (self.root / (name + ".pem")).read_text()
        return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()

    def listener(self):
        context = server_context(ca_file=self.root / "ca.pem",
                                 cert_file=self.root / "portal.pem",
                                 key_file=self.root / "portal.key")
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(8)
        self.addCleanup(listener.close)
        results = []

        def serve():
            try:
                with listener.accept()[0] as raw:
                    raw.settimeout(5)
                    with context.wrap_socket(raw, server_side=True) as secure:
                        fingerprint = presented_client_fingerprint(secure)
                        if secure.recv(1) == b"x":
                            results.append(fingerprint)
                            secure.sendall(b"y")
            except (OSError, ValueError):
                pass

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 9)
        return listener.getsockname()[1], results, thread

    def connect(self, port, **overrides):
        args = dict(port=port, endpoint="127.0.0.1",
                    expected_fingerprint=self.pin("portal"),
                    ca_file=self.root / "ca.pem", cert_file=self.root / "desktop.pem",
                    key_file=self.root / "desktop.key")
        args.update(overrides)
        return connect_local_peer(**args)

    def test_real_mutual_tls(self):
        port, results, thread = self.listener()
        with self.connect(port) as secure:
            self.assertEqual(secure.version(), "TLSv1.3")
            secure.sendall(b"x")
            self.assertEqual(secure.recv(1), b"y")
        thread.join(6)
        self.assertEqual(results, [self.pin("desktop")])

    def test_wrong_endpoint_and_pin(self):
        for overrides in ({"endpoint": "wrong.test"}, {"expected_fingerprint": "0" * 64}):
            with self.subTest(overrides=overrides):
                port, results, thread = self.listener()
                with self.assertRaises((ssl.SSLError, ValueError)):
                    self.connect(port, **overrides)
                thread.join(6)
                self.assertEqual(results, [])

    def test_unknown_server_ca(self):
        port, results, thread = self.listener()
        with self.assertRaises(ssl.SSLError):
            self.connect(port, ca_file=self.root / "other.pem")
        thread.join(6)
        self.assertEqual(results, [])

    def test_unknown_client_ca(self):
        port, results, thread = self.listener()
        try:
            with self.connect(port, cert_file=self.root / "unknown.pem",
                              key_file=self.root / "unknown.key") as secure:
                secure.sendall(b"x")
                self.assertEqual(secure.recv(1), b"")
        except (ssl.SSLError, ConnectionResetError, BrokenPipeError):
            pass
        thread.join(6)
        self.assertEqual(results, [])

    def test_missing_client_certificate_and_tls12(self):
        for maximum in (ssl.TLSVersion.TLSv1_3, ssl.TLSVersion.TLSv1_2):
            with self.subTest(maximum=maximum):
                port, results, thread = self.listener()
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.maximum_version = maximum
                context.load_verify_locations(cafile=str(self.root / "ca.pem"))
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
                        with context.wrap_socket(raw, server_hostname="127.0.0.1") as secure:
                            secure.sendall(b"x")
                            self.assertEqual(secure.recv(1), b"")
                except (ssl.SSLError, ConnectionResetError, BrokenPipeError):
                    pass
                thread.join(6)
                self.assertEqual(results, [])

    def test_plain_socket_is_not_transport_evidence(self):
        with socket.socket() as raw:
            with self.assertRaises(ValueError):
                presented_client_fingerprint(raw)


if __name__ == "__main__":
    unittest.main()
