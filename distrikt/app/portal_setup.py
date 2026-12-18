"""Desktop setup helpers; the display origin is never a D19 peer address."""
from ipaddress import IPv4Address, IPv6Address
import re
from urllib.parse import urlsplit


def browser_origin(value):
    """Normalize a user-facing HTTPS origin without DNS, I/O or redirects."""
    message = 'Angiv en HTTPS-adresse til Portal uden sti eller login.'
    if type(value) is not str:
        raise ValueError(message)
    value = value.strip()
    if (not value or len(value) > 255 or not value.isascii()
            or any(ord(char) <= 32 or ord(char) == 127 for char in value)
            or any(char in value for char in ('\\', '%', '@', '?', '#'))):
        raise ValueError(message)
    try:
        split = urlsplit(value)
        host = split.hostname
        port = split.port
        authority = r'(?:\[[0-9a-f:.]+\]|[a-z0-9.-]+)(?::[0-9]{1,5})?'
        if (split.scheme != 'https' or not host or split.path not in ('', '/') or port == 0
                or not re.fullmatch(authority, split.netloc, re.IGNORECASE)):
            raise ValueError
        if ':' in host:
            host = '[' + IPv6Address(host).compressed + ']'
        elif all(char in '.0123456789' for char in host):
            host = str(IPv4Address(host))
        elif any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                 for label in host.split('.')):
            raise ValueError
        origin = 'https://' + host + (f':{port}' if port not in (None, 443) else '')
        return origin
    except ValueError:
        raise ValueError(message) from None


def probe_local_transport(peer_store, credential_id, *, ca_file, cert_file, key_file):
    """One explicit D19 probe, not a health monitor or sync authorization."""
    if __package__:
        from .peer_binding import PeerUnreachable
    else:
        from peer_binding import PeerUnreachable
    try:
        with peer_store.open_transport(credential_id, ca_file=ca_file,
                                       cert_file=cert_file, key_file=key_file) as connection:
            peer_store.authorize_transport(connection, credential_id)
    except PeerUnreachable:
        return "unreachable"
    except OSError:
        return "unverified"
    return "verified"


def verify_local_transport(peer_store, credential_id, *, ca_file, cert_file, key_file):
    """Compatibility helper for callers that only need verified/not verified."""
    return probe_local_transport(peer_store, credential_id, ca_file=ca_file, cert_file=cert_file,
                                 key_file=key_file) == "verified"
