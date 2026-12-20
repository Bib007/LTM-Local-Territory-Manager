"""Verify an independently supplied TLS identity without exposing or starting Portal."""
import argparse
import ipaddress
import json
import re
import socket
import ssl
import sys
from threading import Thread
from urllib.parse import urlsplit


def origin_identity(origin):
    parsed = urlsplit(origin)
    host, port = parsed.hostname, parsed.port
    if parsed.scheme != "https" or not host or parsed.path or parsed.query or parsed.fragment:
        raise ValueError("An exact HTTPS browser origin is required (no path, query or fragment)")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in host.split(".")
        ) or all(label.isdecimal() for label in host.split(".")):
            raise ValueError("Use a canonical DNS hostname or IP address") from None
        name, san_type = host, "DNS"
    else:
        name, san_type = address.compressed, "IP Address"
    authority = f"[{name}]" if ":" in name else name
    if port not in (None, 443):
        authority += f":{port}"
    if port == 0 or origin != f"https://{authority}":
        raise ValueError("Use the exact canonical browser origin, without credentials or default port")
    return name, san_type, port


def verified_server_context(origin, certificate, key, ca_bundle):
    host, san_type, port = origin_identity(origin)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.minimum_version = ssl.TLSVersion.TLSv1_2
    server.load_cert_chain(certificate, key, password=lambda: "")
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.minimum_version = ssl.TLSVersion.TLSv1_2
    client.hostname_checks_common_name = False
    client.verify_flags |= ssl.VERIFY_X509_STRICT
    client.load_verify_locations(cafile=ca_bundle)
    # A leaf supplied as trusted input is not independent CA-chain evidence.
    # Reject mixed stores before doing any handshake as well.
    store = client.cert_store_stats()
    if not store["x509_ca"] or store["x509"] != store["x509_ca"]:
        raise ValueError("The trust bundle must contain CA certificates only")
    trust_der = frozenset(client.get_ca_certs(binary_form=True))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.settimeout(4)
        listener.listen(1)
        errors = []

        def accept():
            try:
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(4)
                    with server.wrap_socket(connection, server_side=True) as peer:
                        peer.sendall(b"tls")
            except OSError as err:
                errors.append(err)

        worker = Thread(target=accept, daemon=True)
        worker.start()
        try:
            with socket.create_connection(listener.getsockname(), timeout=4) as connection:
                with client.wrap_socket(connection, server_hostname=host) as peer:
                    if peer.getpeercert(binary_form=True) in trust_der:
                        raise ValueError("The server certificate must not be a trust anchor")
                    names = peer.getpeercert().get("subjectAltName", ())
                    exact_names = []
                    for kind, value in names:
                        if kind == san_type:
                            exact_names.append(ipaddress.ip_address(value).compressed
                                               if kind == "IP Address" else value.lower())
                    if host not in exact_names:
                        raise ValueError("Certificate requires an exact SAN for the browser hostname")
                    with peer.makefile("rb") as response:
                        if response.read(3) != b"tls":
                            raise ValueError("TLS proof did not complete")
        finally:
            worker.join(timeout=5)
        if errors or worker.is_alive():
            raise ValueError("TLS proof did not complete")
    return server


def preflight(origin, certificate, key, ca_bundle):
    verified_server_context(origin, certificate, key, ca_bundle)
    host, _, port = origin_identity(origin)
    # Keep this aligned with portal/config.py and portal/app.py. It is not a
    # switch that can activate HA Ingress or change a WebAuthn RP ID.
    fixture_compatible = host == "localhost" and port is not None and 1024 <= port <= 65535 \
        and port not in {8787, 8788}
    return {
        "synthetic_only": True, "origin": origin,
        "tls_chain_and_exact_san_verified": True,
        "tested_socket": "127.0.0.1", "external_or_browser_reachability_verified": False,
        "local_fixture_origin_compatible": fixture_compatible,
        "haos_passkey_ready": False,
    }


def beta1_lan_preflight(origin, rp_id, certificate, key, ca_bundle):
    """Check a dedicated local Beta 1 identity without starting Portal or binding to LAN."""
    host, san_type, _ = origin_identity(origin)
    if (san_type != "DNS" or host != rp_id
            or not re.fullmatch(r"ltm-beta1(?:-[a-z0-9]+)*\.local", host)):
        raise ValueError("Beta 1 requires its own ltm-beta1*.local hostname and the exact same RP ID")
    report = preflight(origin, certificate, key, ca_bundle)
    report.update(profile="haos-beta1-lan", expected_rp_id=rp_id,
                  lan_binding_verified=False, mobile_passkey_verified=False)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--certificate", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--ca-bundle", required=True)
    parser.add_argument("--beta1-lan-rp", metavar="RP_ID",
                        help="Check a dedicated local Beta 1 identity, not reachability or passkeys")
    args = parser.parse_args()
    try:
        if args.beta1_lan_rp is None:
            result = preflight(args.origin, args.certificate, args.key, args.ca_bundle)
        else:
            result = beta1_lan_preflight(args.origin, args.beta1_lan_rp,
                                         args.certificate, args.key, args.ca_bundle)
    except (ValueError, OSError) as exc:
        print(f"TLS preflight failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
