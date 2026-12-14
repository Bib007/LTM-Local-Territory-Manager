"""D19 outbound TLS primitive; no sync or pairing state is modified."""
import hashlib
import hmac
import re
import socket
import ssl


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
    context.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
    raw = None
    secure = None
    try:
        raw = socket.create_connection(("127.0.0.1", port), timeout=5)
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
