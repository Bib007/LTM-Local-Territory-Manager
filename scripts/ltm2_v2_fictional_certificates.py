"""Fresh certificate material for these private V2 fixtures, not a system trust installer."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from portal.config import LOOPBACK, PRIVATE_FIXTURE_RP


def _name(label):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])


def _write(path, content):
    with path.open("xb") as file:
        path.chmod(0o600)
        file.write(content)
    return path


def _authority(folder, label, now):
    key = ec.generate_private_key(ec.SECP256R1())
    name = _name("Fictional V2 " + label)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                   .public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + timedelta(minutes=20))
                   .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                   .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                   .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
                                                key_encipherment=False, data_encipherment=False,
                                                key_agreement=False, key_cert_sign=True, crl_sign=True,
                                                encipher_only=False, decipher_only=False), critical=True)
                   .sign(key, hashes.SHA256()))
    return certificate, key, _write(folder / (label + ".pem"),
                                    certificate.public_bytes(serialization.Encoding.PEM))


def _leaf(folder, label, ca, signing_key, now, san, usage):
    key = ec.generate_private_key(ec.SECP256R1())
    certificate = (x509.CertificateBuilder().subject_name(_name("Fictional V2 " + label))
                   .issuer_name(ca.subject).public_key(key.public_key())
                   .serial_number(x509.random_serial_number())
                   .not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + timedelta(minutes=15))
                   .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                   .add_extension(x509.SubjectAlternativeName(san if isinstance(san, tuple) else [san]), critical=False)
                   .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                   .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signing_key.public_key()),
                                  critical=False)
                   .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                                                key_encipherment=False, data_encipherment=False,
                                                key_agreement=False, key_cert_sign=False, crl_sign=False,
                                                encipher_only=False, decipher_only=False), critical=True)
                   .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
                   .sign(signing_key, hashes.SHA256()))
    return (_write(folder / (label + ".pem"), certificate.public_bytes(serialization.Encoding.PEM)),
            _write(folder / (label + ".key"), key.private_bytes(serialization.Encoding.PEM,
                   serialization.PrivateFormat.PKCS8, serialization.NoEncryption())))


@contextmanager
def disposable_certificates(*, alternate_desktop=False):
    """Keep distinct browser/peer roots in a private temporary directory."""
    with tempfile.TemporaryDirectory(prefix="ltm-v2-fictional-trust-") as work:
        folder = Path(work)
        now = datetime.now(timezone.utc)
        ca, signer, ca_bundle = _authority(folder, "browser-test-ca", now)
        certificate, key = _leaf(folder, "browser-test", ca, signer, now, x509.DNSName(PRIVATE_FIXTURE_RP),
                                 ExtendedKeyUsageOID.SERVER_AUTH)
        ca, signer, peer_ca = _authority(folder, "peer-test-ca", now)
        desktop_cert, desktop_key = _leaf(folder, "desktop-test", ca, signer, now,
                                          x509.DNSName("desktop-fixture.test"), ExtendedKeyUsageOID.CLIENT_AUTH)
        portal_cert, portal_key = _leaf(folder, "portal-test", ca, signer, now,
                                        x509.IPAddress(ip_address(LOOPBACK)), ExtendedKeyUsageOID.SERVER_AUTH)
        credentials = dict(certificate=certificate, key=key, ca_bundle=ca_bundle, peer_ca=peer_ca,
                           desktop_cert=desktop_cert, desktop_key=desktop_key,
                           portal_cert=portal_cert, portal_key=portal_key)
        if alternate_desktop:
            refused_cert, refused_key = _leaf(folder, "alternate-desktop-test", ca, signer, now,
                                              x509.DNSName("other-desktop-fixture.test"),
                                              ExtendedKeyUsageOID.CLIENT_AUTH)
            credentials.update(alternate_cert=refused_cert, alternate_key=refused_key)
        del ca, signer
        yield credentials
