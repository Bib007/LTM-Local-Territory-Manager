import datetime
import json
import socket
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


ROOT = Path(__file__).resolve().parents[2]


def issue(name, key, issuer, signer, *, san=None, ca=False, expired=False):
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer or subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=2))
            .not_valid_after(now + datetime.timedelta(hours=-1 if expired else 24))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False)
            .add_extension(x509.KeyUsage(digital_signature=not ca, content_commitment=False,
                                         key_encipherment=False, data_encipherment=False,
                                         key_agreement=False, key_cert_sign=ca, crl_sign=ca,
                                         encipher_only=False, decipher_only=False), critical=True))
    if san:
        cert = cert.add_extension(x509.SubjectAlternativeName([x509.DNSName(san)]), critical=False)
    return cert.sign(signer, hashes.SHA256())


class FixtureCA:
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ca_key = ec.generate_private_key(ec.SECP256R1())
        self.ca = issue("Fixture trust root", self.ca_key, None, self.ca_key, ca=True)
        self.ca_path = self.write("CA.pem", self.ca.public_bytes(serialization.Encoding.PEM))
        outsider = ec.generate_private_key(ec.SECP256R1())
        self.outsider = self.write("Other.pem", issue("Unrelated root", outsider, None, outsider, ca=True)
                                   .public_bytes(serialization.Encoding.PEM))
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.key_path = self.write("KEY.pem", self.key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

    def write(self, name, data):
        file = self.root / name
        file.write_bytes(data)
        return file


class PreflightTest(FixtureCA, unittest.TestCase):
    def run_cli(self, origin, san="localhost", *, ca_bundle=None, expired=False, opt_in=True,
                key_file=None, leaf_key=None, beta_rp=None):
        cert = issue("localhost", leaf_key or self.key, self.ca.subject, self.ca_key, san=san, expired=expired)
        chain = self.write("CERT.pem", cert.public_bytes(serialization.Encoding.PEM))
        argv = [sys.executable, "-I", ROOT / "scripts/preflight_ltm2_private_https.py",
                "--origin", origin, "--certificate", chain, "--key", key_file or self.key_path,
                "--ca-bundle", ca_bundle or self.ca_path]
        if opt_in:
            argv.append("--private-fictional")
        if beta_rp is not None:
            argv.extend(["--beta1-lan-rp", beta_rp])
        return subprocess.run(argv, cwd=self.root, capture_output=True, text=True, timeout=8)

    def test_beta1_lan_requires_dedicated_exact_identity_and_is_not_readiness(self):
        host = "ltm-beta1-test.local"
        result = self.run_cli("https://ltm-beta1-test.local:8443", host, beta_rp=host)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["profile"], "haos-beta1-lan")
        self.assertEqual(report["expected_rp_id"], host)
        self.assertIs(report["tls_chain_and_exact_san_verified"], True)
        for key in ("lan_binding_verified", "mobile_passkey_verified",
                    "external_or_browser_reachability_verified", "haos_passkey_ready",
                    "local_fixture_origin_compatible"):
            self.assertIs(report[key], False)

        for hostname, rp_id in ((host, "local"), (host, "ltm-beta1-other.local"),
                                ("homeassistant.local", "homeassistant.local"),
                                ("ltm-portal-fixture.test", "ltm-portal-fixture.test"),
                                ("192.168.10.5", "192.168.10.5")):
            with self.subTest(host=hostname, rp_id=rp_id):
                rejected = self.run_cli("https://" + hostname, hostname, beta_rp=rp_id)
                self.assertEqual(rejected.returncode, 1)
                self.assertIn("exact same RP ID", rejected.stderr)
                self.assertEqual(rejected.stdout, "")
        wrong_leaf = self.run_cli("https://" + host, "*.local", beta_rp=host)
        self.assertEqual(wrong_leaf.returncode, 1)
        self.assertEqual(wrong_leaf.stdout, "")

    def test_h46_fictional_cert_renewal_preserves_the_beta_origin(self):
        host = "ltm-beta1-renewal.local"
        origin = f"https://{host}:8443"
        expired = self.run_cli(origin, host, expired=True, beta_rp=host)
        self.assertEqual(expired.returncode, 1)
        self.assertEqual(expired.stdout, "")
        self.assertIn("expired", expired.stderr)

        renewal_key = ec.generate_private_key(ec.SECP256R1())
        renewal_path = self.write("RENEWAL.pem", renewal_key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        renewed = self.run_cli(origin, host, leaf_key=renewal_key, key_file=renewal_path, beta_rp=host)
        self.assertEqual(renewed.returncode, 0, renewed.stderr)
        report = json.loads(renewed.stdout)
        self.assertEqual((report["origin"], report["expected_rp_id"]), (origin, host))
        self.assertIs(report["tls_chain_and_exact_san_verified"], True)
        self.assertIs(report["external_or_browser_reachability_verified"], False)
        self.assertIs(report["mobile_passkey_verified"], False)

    def test_exact_local_identity_and_other_identity_do_not_claim_haos_readiness(self):
        for origin, name, compatible in (
            ("https://localhost:8790", "localhost", True),
            ("https://ha.example.test", "ha.example.test", False),
        ):
            with self.subTest(origin=origin):
                result = self.run_cli(origin, name)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report["origin"], origin)
                self.assertIs(report["tls_chain_and_exact_san_verified"], True)
                self.assertIs(report["local_fixture_origin_compatible"], compatible)
                self.assertIs(report["haos_passkey_ready"], False)
                self.assertIs(report["external_or_browser_reachability_verified"], False)

    def test_v2_requires_exact_listening_loopback_and_independent_tls(self):
        from portal.config import PRIVATE_FIXTURE_RP
        from scripts.ltm2_v2_loopback import prepare_listener

        cert = issue(PRIVATE_FIXTURE_RP, self.key, self.ca.subject, self.ca_key,
                     san=PRIVATE_FIXTURE_RP)
        chain = self.write("CERT.pem", cert.public_bytes(serialization.Encoding.PEM))
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            origin = f"https://{PRIVATE_FIXTURE_RP}:{port}"

            def prepare(url, bundle=self.ca_path):
                return prepare_listener(url, listener, certificate=chain,
                                        key=self.key_path, ca_bundle=bundle)

            with self.assertRaisesRegex(ValueError, "listening V2"):
                prepare(origin)
            listener.listen(1)
            for url in (f"https://localhost:{port}", f"https://{PRIVATE_FIXTURE_RP}:8791"):
                if url != origin:
                    with self.assertRaisesRegex(ValueError, "listening V2"):
                        prepare(url)
            verified = prepare(origin)
            self.assertIs(verified._consume(), listener)
            with self.assertRaisesRegex(ValueError, "already been used"):
                verified._consume()
            with self.assertRaisesRegex(OSError, "certificate verify failed"):
                prepare(origin, self.outsider)

    def test_no_downgrade_and_no_default_activation(self):
        for origin in ("http://localhost:8790", "https://localhost:8790/ingress",
                       "https://nobody@localhost:8790", "https://LOCALHOST:8790",
                       "https://localhost:443", "https://localhost:0", "https://localhost:8790#"):
            with self.subTest(origin=origin):
                self.assertEqual(self.run_cli(origin).returncode, 1)
        self.assertEqual(self.run_cli("https://localhost:8790", opt_in=False).returncode, 2)

    def test_leaf_and_mixed_leaf_bundle_are_not_independent_ca_evidence(self):
        leaf_only = self.write("Leaf.pem", issue("Fictitious leaf", self.key, None, self.key,
                                                san="localhost").public_bytes(serialization.Encoding.PEM))
        mixed = self.write("Mixed.pem", self.ca_path.read_bytes() + leaf_only.read_bytes())
        for ca_bundle in (leaf_only, mixed):
            with self.subTest(bundle=ca_bundle.name):
                result = self.run_cli("https://localhost:8790", ca_bundle=ca_bundle)
                self.assertEqual(result.returncode, 1)
                self.assertIn("trust bundle must contain CA certificates only", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_trust_san_expiry_and_private_key_all_required(self):
        cases = [
            ("https://localhost:8790", None, {}, "certificate verify failed"),
            ("https://localhost:8790", "else.example.test", {}, "certificate verify failed"),
            ("https://ha.example.test", "*.example.test", {}, "exact SAN"),
            ("https://localhost:8790", "localhost", {"expired": True}, "expired"),
            ("https://localhost:8790", "localhost", {"ca_bundle": self.outsider}, "certificate verify failed"),
            ("https://localhost:8790", "localhost", {"key_file": self.ca_path}, "TLS preflight failed"),
        ]
        for origin, san, options, diagnostic in cases:
            with self.subTest(origin=origin, san=san, options=options):
                result = self.run_cli(origin, san, **options)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(diagnostic, result.stderr)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
