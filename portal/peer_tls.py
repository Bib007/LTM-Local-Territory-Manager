"""D19 TLS primitives only; a TLS handshake is not peer authorization."""
import hashlib
import ssl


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
    context.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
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
    if not certificate:
        raise ValueError("Peer transport rejected")
    return hashlib.sha256(certificate).hexdigest()
