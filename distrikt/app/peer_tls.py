"""D19 outbound TLS primitive; no sync or pairing state is modified."""
import hashlib
import hmac
import re
import socket
import ssl
import os
import stat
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




class PeerSocketUnreachable(ConnectionError):
    """The configured loopback TCP endpoint did not accept a connection."""


def connect_local_peer(*, port, endpoint, expected_fingerprint,
                       ca_file, cert_file, key_file):
    """Connect only to synthetic IPv4 loopback, with CA, endpoint and leaf pin.

    Trust material and the pin must come from authorized local provisioning,
    never the remote hello or a network-discovered value. The returned TLS
    socket does not prove a current peer binding or restore authorization.
    """
    if (type(port) is not int or not 1024 <= port <= 65535
            or type(endpoint) is not str or not endpoint
            or type(expected_fingerprint) is not str
            or re.fullmatch(r"[0-9a-f]{64}", expected_fingerprint) is None):
        raise ValueError("Peer transport rejected")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_verify_locations(cafile=str(ca_file))
    context.load_cert_chain(certfile=str(cert_file), keyfile=private_key_path(key_file), password=lambda: "")
    raw = None
    secure = None
    try:
        try:
            raw = socket.create_connection(("127.0.0.1", port), timeout=5)
        except (ConnectionRefusedError, TimeoutError):
            raise PeerSocketUnreachable("Local peer TCP connection unavailable") from None
        secure = context.wrap_socket(raw, server_hostname=endpoint)
        cert = secure.getpeercert(binary_form=True)
        if (secure.version() != "TLSv1.3" or not cert
                or not hmac.compare_digest(hashlib.sha256(cert).hexdigest(),
                                           expected_fingerprint)):
            raise ValueError("Peer transport rejected")
        return secure
    except BaseException:
        if secure is not None:
            secure.close()
        if raw is not None:
            raw.close()
        raise
