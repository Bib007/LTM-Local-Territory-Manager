"""Configuration and WebPKI-like fixture verification without opening sockets."""
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from cryptography.x509.verification import Store

from scripts import preflight_ltm2_device_origin as probe

HOST = "beta.example.com"


def _cert(now, *, parent=None, name="Synthetic test CA", role="root", days=30, dns=(HOST,)):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    issuer, signer = (parent[0].subject, parent[1]) if parent else (subject, key)
    ca = role != "server"
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=days))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=(1 if role == "root" else 0)
                                                    if ca else None), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False)
               .add_extension(x509.KeyUsage(digital_signature=not ca, content_commitment=False,
                   key_encipherment=False, data_encipherment=False, key_agreement=False, key_cert_sign=ca,
                   crl_sign=ca, encipher_only=False, decipher_only=False), critical=True))
    if not ca:
        builder = (builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(a) for a in dns]), False)
                   .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False))
    return builder.sign(signer, hashes.SHA256()), key


def _pem(*certs):
    return b"".join(c.public_bytes(serialization.Encoding.PEM) for c in certs)


class DeviceOriginPreflightTests(TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.root = _cert(self.now)
        self.issuer = _cert(self.now, parent=self.root, name="Synthetic issuing CA", role="intermediate")
        self.leaf = _cert(self.now, parent=self.issuer, name=HOST, role="server")[0]
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan = dict(profile=probe.PROFILE, origin=f"https://{HOST}", rp_id=HOST,
                         owned_suffix="example.com", ha_control_origin="https://homeassistant.local:8123",
                         reachability=dict(dns_visibility="private-only", transport="tls-passthrough",
                                           edge_address="192.168.20.2", allowed_clients=["192.168.20.5"],
                                           wan_forwarding=False))
        self.config = self.work / "plan.json"
        self.chain = self.work / "chain.pem"
        self.config.write_text(json.dumps(self.plan))
        self.chain.write_bytes(_pem(self.leaf, self.issuer[0]))

    def run_cli(self, roots=None):
        output, error = StringIO(), StringIO()
        with patch("sys.argv", ["preflight", "--plan", str(self.config), "--server-chain", str(self.chain)]), \
                patch("sys.stdout", output), patch("sys.stderr", error), \
                patch("socket.socket", side_effect=AssertionError("not a network preflight")), \
                patch("socket.getaddrinfo", side_effect=AssertionError("not a DNS preflight")), \
                patch.object(probe, "_reference_roots", wraps=probe._reference_roots if roots is None else
                             lambda: (Store(roots), "fake-root-only-in-test")):
            code = probe.main()
        return code, output.getvalue(), error.getvalue()

    def test_exact_intent_and_chain_pass_without_granting_readiness(self):
        code, result, error = self.run_cli(roots=[self.root[0]])
        self.assertEqual((code, error), (0, ""))
        result = json.loads(result)
        self.assertEqual(result["origin"], self.plan["origin"])
        self.assertTrue(result["private_intent_checked"])
        self.assertTrue(result["reference_tls_chain_checked"])
        for flag in ("network_checked", "key_match_checked", "device_trust_checked",
                     "origin_ownership_checked", "revocation_checked", "passkeys_checked", "ready_to_enable"):
            self.assertIs(result[flag], False)

    def test_caller_supplied_chain_cannot_add_its_own_trust_root(self):
        independent_root = _cert(self.now, name="Unrelated fixture reference root")[0]
        self.assertEqual(self.run_cli(roots=[independent_root])[0], 1)
        self.chain.write_bytes(_pem(self.leaf, self.issuer[0], self.root[0]))
        self.assertEqual(self.run_cli(roots=[independent_root])[0], 1)
        self.chain.write_bytes(_pem(self.leaf))  # never fetch missing issuer
        self.assertEqual(self.run_cli(roots=[self.root[0]])[0], 1)

    def test_wildcard_shared_san_and_short_lifetime_fail(self):
        for dns, days in ((("*.example.com",), 30), ((HOST, "homeassistant.example.com"), 30), ((HOST,), 3)):
            with self.subTest(dns=dns, days=days):
                leaf, _ = _cert(self.now, parent=self.issuer, name=HOST, role="server", dns=dns, days=days)
                self.chain.write_bytes(_pem(leaf, self.issuer[0]))
                self.assertEqual(self.run_cli(roots=[self.root[0]])[0], 1)

    def test_foreign_origins_and_broad_edge_policies_fail_before_chain(self):
        for update in ({"rp_id": "example.com"}, {"origin": f"https://{HOST}:9444"},
                       {"origin": f"https://{HOST}/api/hassio_ingress"},
                       {"ha_control_origin": f"https://{HOST}"},
                       {"origin": "https://beta.example.local", "rp_id": "beta.example.local",
                        "owned_suffix": "example.local"}):
            with self.subTest(update=update):
                self.config.write_text(json.dumps({**self.plan, **update}))
                self.assertEqual(self.run_cli(roots=[self.root[0]])[0], 1)
        for change in ({"allowed_clients": ["0.0.0.0/0"]}, {"edge_address": "8.8.8.8"},
                       {"wan_forwarding": True}, {"transport": "ingress"}):
            with self.subTest(change=change):
                self.config.write_text(json.dumps(dict(self.plan, reachability={**self.plan["reachability"], **change})))
                self.assertEqual(self.run_cli(roots=[self.root[0]])[0], 1)
