"""D19 TLS primitives only; a TLS handshake is not peer authorization."""
import hashlib
import ssl
import os
import stat
import time
import tempfile
import threading
import weakref
from cryptography import x509

from .peer_deadlines import DeadlineBook
from pathlib import Path


def private_key_path(key_file):
    """POSIX synthetic gate; never silently accept an unprotected key."""
    path = Path(key_file)
    if os.name != "posix" or not path.is_absolute():
        raise ValueError("Peer key storage unavailable")
    try:
        info = path.lstat()
        parent = path.parent.lstat()
        if (path.resolve(strict=True) != path or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1 or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077
                or not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid()
                or stat.S_IMODE(parent.st_mode) & 0o077):
            raise ValueError("Peer key storage unavailable")
        for ancestor in path.parents:
            info = ancestor.lstat()
            if (not stat.S_ISDIR(info.st_mode) or
                    (info.st_mode & 0o022 and not
                     (info.st_mode & stat.S_ISVTX and info.st_uid == 0))):
                raise ValueError("Peer key storage unavailable")
        return str(path)
    except OSError:
        raise ValueError("Peer key storage unavailable") from None




def server_context(*, ca_file, cert_file, key_file):
    """Use explicit local trust material, never the browser trust store.

    Callers must provision private keys securely before creating the context.
    No listener is started and no application permission is granted here.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.verify_mode = ssl.CERT_REQUIRED
    context.num_tickets = 0
    context.load_verify_locations(cafile=str(ca_file))
    context.load_cert_chain(certfile=str(cert_file), keyfile=private_key_path(key_file), password=lambda: "")
    return context


def presented_client_fingerprint(connection):
    """Hash the actual TLS peer leaf; never accept an identity header.

    This is transport evidence only. A durable credential/peer/epoch lookup
    and independent restore proof are required before every authorization.
    """
    if (not isinstance(connection, ssl.SSLSocket)
            or not connection.server_side
            or connection.context.verify_mode != ssl.CERT_REQUIRED
            or connection.version() != "TLSv1.3"):
        raise ValueError("Peer transport rejected")
    certificate = connection.getpeercert(binary_form=True)
    info = connection.getpeercert()
    now = time.time()
    if (not certificate or not info
            or not ssl.cert_time_to_seconds(info["notBefore"]) <= now < ssl.cert_time_to_seconds(info["notAfter"])):
        raise ValueError("Peer transport rejected")
    return hashlib.sha256(certificate).hexdigest()

class BoundPortalTLS:
    """Synthetic acceptor; never adopt arbitrary established sockets.

    The leaf bytes loaded by OpenSSL are exactly those fingerprinted here.
    Each handshake gets a fresh context. Trusted local Python/OS process
    is the boundary, not a remote request.
    """
    def __init__(self, *, ca_file, cert_file, key_file):
        self._ca = Path(ca_file)
        self._key = Path(key_file)
        self._pem = Path(cert_file).read_bytes()
        if self._pem.count(b"-----BEGIN CERTIFICATE-----") != 1:
            raise ValueError("Peer transport rejected")
        self._leaf = x509.load_pem_x509_certificate(self._pem)
        self._pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(self._pem.decode("ascii"))).hexdigest()
        self._deadlines = DeadlineBook()
        self._connections = weakref.WeakKeyDictionary()
        self._lock = threading.RLock()

    def wrap(self, raw, *, binding, credential_id):
        binding.checked()
        if binding.portal_pin != self._pin:
            raw.close()
            raise ValueError("Peer transport rejected")
        try:
            now = self._now()
            local_before = self._leaf.not_valid_before_utc.timestamp()
            local_after = int(self._leaf.not_valid_after_utc.timestamp())
            if not local_before <= now < local_after:
                raise ValueError("Peer transport rejected")
            validity = self._deadlines.capture(now,local_after)
            with tempfile.TemporaryDirectory(prefix="ltm-d21-tls-") as directory:
                cert = Path(directory)/"leaf.pem"
                cert.write_bytes(self._pem)
                context = server_context(ca_file=self._ca,cert_file=cert,key_file=self._key)
            secure = context.wrap_socket(raw,server_side=True)
        except BaseException:
            raw.close()
            raise
        try:
            if presented_client_fingerprint(secure) != binding.desktop_pin:
                raise ValueError("Peer transport rejected")
            peer = secure.getpeercert()
            remote_before = int(ssl.cert_time_to_seconds(peer["notBefore"]))
            remote_after = int(ssl.cert_time_to_seconds(peer["notAfter"]))
            now = self._now()
            if not remote_before <= now < remote_after:
                raise ValueError("Peer transport rejected")
            validity = self._deadlines.narrow(validity,now,remote_after)
            with self._lock:
                self._connections[secure] = (context,secure._sslobj,secure.fileno(),binding,
                                              credential_id,validity,remote_before,remote_after)
            self.local_pin(secure,binding=binding,credential_id=credential_id)
            return secure
        except BaseException:
            secure.close()
            raise

    def _now(self):
        return time.time()

    def local_pin(self, connection, *, binding, credential_id, registry_now=None):
        if not isinstance(connection,ssl.SSLSocket):
            raise ValueError("Peer transport rejected")
        with self._lock:
            record = self._connections.get(connection)
            if (record is None or connection.fileno() < 0 or connection.context is not record[0]
                    or connection._sslobj is not record[1] or connection.fileno() != record[2]
                    or record[3:5] != (binding,credential_id) or binding.portal_pin != self._pin
                    or connection.session_reused):
                raise ValueError("Peer transport rejected")
            try:
                now = self._now()
                self._deadlines.check(record[5],now)
                peer = connection.getpeercert()
                if (not peer or (int(ssl.cert_time_to_seconds(peer["notBefore"])),
                                 int(ssl.cert_time_to_seconds(peer["notAfter"]))) != record[6:8]
                        or presented_client_fingerprint(connection) != binding.desktop_pin):
                    raise ValueError("Peer transport rejected")
                for sample in (now, now if registry_now is None else registry_now):
                    if (not self._leaf.not_valid_before_utc.timestamp() <= sample < self._leaf.not_valid_after_utc.timestamp()
                            or not record[6] <= sample < record[7]):
                        raise ValueError("Peer transport rejected")
                return self._pin
            except (ValueError,OSError,KeyError):
                # An observed expired/invalid socket may never revive after
                # a wall-clock correction. A new handshake is required.
                self._connections.pop(connection,None)
                raise ValueError("Peer transport rejected") from None


    def _local_domain_witness(self, connection, *, binding, credential_id, registry_now):
        """Detach only original certificate bounds from an exact live socket.

        This process-local witness can NEVER authenticate a sync request.
        The local domain dispatcher separately checks the original applied
        Desktop witness, guard, pairing, revocation and operation scope.
        """
        with self._lock:
            self.local_pin(connection,binding=binding,credential_id=credential_id,
                           registry_now=registry_now)
            record = self._connections[connection]
            return (self,binding,credential_id,*record[5:8])

    def _check_local_domain_witness(self, witness, *, binding, credential_id, registry_now):
        with self._lock:
            if (type(witness) is not tuple or len(witness) != 6
                    or witness[:3] != (self,binding,credential_id)
                    or binding.portal_pin != self._pin):
                raise ValueError("Peer transport rejected")
            now = self._now()
            self._deadlines.check(witness[3],now)
            for sample in (now,registry_now):
                if (not self._leaf.not_valid_before_utc.timestamp() <= sample < self._leaf.not_valid_after_utc.timestamp()
                        or not witness[4] <= sample < witness[5]):
                    raise ValueError("Peer transport rejected")
