"""Isolated RFC 9266 transport primitive; not a D19 listener or authorizer."""
from contextlib import contextmanager
import hmac
from pathlib import Path
from select import select
from time import monotonic

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import ExtendedKeyUsageOID
from OpenSSL import SSL

from portal.config import LOOPBACK
from portal.peer_tls import private_key_path


def _operation(call, raw, deadline):
    while True:
        try:
            if monotonic() >= deadline:
                raise ValueError("Fictional peer transport timed out")
            return call()
        except SSL.WantReadError:
            read, write = [raw], []
        except SSL.WantWriteError:
            read, write = [], [raw]
        remaining = deadline - monotonic()
        if remaining <= 0 or not any(select(read, write, [], remaining)):
            raise ValueError("Fictional peer transport timed out")


@contextmanager
def _channel(raw, *, server, ca_file, cert_file, key_file, expected_pin, local_pin=None, deadline=None, _fixture_addresses=None):
    """Use one TLS 1.3 binding per freshly handshaken disposable connection.

    The caller owns an already-connected IPv4 loopback socket. The socket
    is closed at exit; the binding is never usable as a key or admission.
    """
    deadline = monotonic() + 4 if deadline is None else deadline
    with raw:
        local, peer, expected_name = _fixture_addresses or (LOOPBACK, LOOPBACK, LOOPBACK)
        if (type(server) is not bool or raw.getpeername()[0] != peer
                or raw.getsockname()[0] != local or type(expected_pin) is not bytes
                or len(expected_pin) != 32):
            raise ValueError("Fictional peer transport rejected")
        context = SSL.Context(SSL.TLS_SERVER_METHOD if server else SSL.TLS_CLIENT_METHOD)
        context.set_min_proto_version(SSL.TLS1_3_VERSION)
        context.set_max_proto_version(SSL.TLS1_3_VERSION)
        context.set_options(SSL.OP_NO_TICKET)
        context.set_session_cache_mode(SSL.SESS_CACHE_OFF)
        context.load_verify_locations(str(ca_file))
        pem = Path(cert_file).read_bytes()
        if pem.count(b"-----BEGIN CERTIFICATE-----") != 1:
            raise ValueError("Expected one fictional TLS leaf")
        cert = x509.load_pem_x509_certificate(pem)
        if local_pin is not None and not hmac.compare_digest(cert.fingerprint(hashes.SHA256()), local_pin):
            raise ValueError("Fictional local peer pin rejected")
        context.use_certificate(cert)
        context.use_privatekey_file(private_key_path(key_file))
        context.check_privatekey()
        mode = SSL.VERIFY_PEER | (SSL.VERIFY_FAIL_IF_NO_PEER_CERT if server else 0)
        context.set_verify(mode, lambda _c, _cert, _errno, _depth, ok: ok)
        raw.setblocking(False)
        connection = SSL.Connection(context, raw)
        if server:
            connection.set_accept_state()
        else:
            connection.set_connect_state()
        try:
            _operation(connection.do_handshake, raw, deadline)
            certificate = connection.get_peer_certificate(as_cryptography=True)
        except (SSL.Error, OSError):
            raise ValueError("Fictional peer transport rejected") from None
        if connection.get_protocol_version_name() != "TLSv1.3" or certificate is None:
            raise ValueError("Fictional peer transport rejected")
        usage = ExtendedKeyUsageOID.CLIENT_AUTH if server else ExtendedKeyUsageOID.SERVER_AUTH
        try:
            if (not hmac.compare_digest(certificate.fingerprint(hashes.SHA256()), expected_pin)
                    or usage not in certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
                    or (not server and not _matches_server_name(certificate, expected_name))):
                raise ValueError("Fictional peer transport rejected")
        except x509.ExtensionNotFound:
            raise ValueError("Fictional peer transport rejected") from None
        binding = connection.export_keying_material(b"EXPORTER-Channel-Binding", 32, b"")
        if type(binding) is not bytes or len(binding) != 32:
            raise ValueError("Fictional peer transport rejected")
        yield _BoundConnection(raw, connection, deadline, binding)


def _matches_server_name(certificate, expected):
    names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    if expected == LOOPBACK:
        return expected in {str(ip) for ip in names.get_values_for_type(x509.IPAddress)}
    return expected in names.get_values_for_type(x509.DNSName)


class _BoundConnection:
    """One local handshake and one bounded A05 request/response."""
    def __init__(self, raw, connection, deadline, binding):
        self._raw, self._connection, self._deadline = raw, connection, deadline
        self.binding = binding

    def sendall(self, block):
        if len(block) > 8192:
            raise ValueError("Fictional frame too large")
        while block:
            sent = _operation(lambda: self._connection.send(block), self._raw, self._deadline)
            if sent <= 0:
                raise ValueError("Fictional peer transport closed")
            block = block[sent:]

    def recv(self, size):
        return _operation(lambda: self._connection.recv(min(size, 8192)), self._raw, self._deadline)


@contextmanager
def channel(raw, **kwargs):
    with _channel(raw, **kwargs) as connection:
        yield connection.binding


def require_same(left, right):
    if (type(left) is not bytes or type(right) is not bytes or len(left) != 32 or len(right) != 32
            or not hmac.compare_digest(left, right)):
        raise ValueError("Different fictional peer connections")
