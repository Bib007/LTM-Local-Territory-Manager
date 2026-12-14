"""D19 TLS primitives only; a TLS handshake is not peer authorization."""
import hashlib
import ssl
import os
import stat
import time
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
