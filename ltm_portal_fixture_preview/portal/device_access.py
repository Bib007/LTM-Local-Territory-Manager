"""Private device connection boundary; independent of passkey and sync authority."""
from dataclasses import dataclass
import ipaddress
from ipaddress import IPv4Address, IPv4Network
import re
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


PROFILE = "ltm-beta1-private-device-plan-1"
PRIVATE = tuple(IPv4Network(a) for a in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
NONPUBLIC_SUFFIXES = {"arpa", "example", "internal", "invalid", "lan", "local", "localhost", "onion", "test"}
PLAN_KEYS = {"profile", "origin", "rp_id", "owned_suffix", "ha_control_origin", "reachability"}
EDGE_KEYS = {"dns_visibility", "transport", "edge_address", "allowed_clients", "wan_forwarding"}
class PlanError(ValueError):
    """Fixed, safe operator-facing diagnostic."""


def _require(condition, detail):
    if not condition:
        raise PlanError(detail)


def _private_ipv4(value):
    _require(type(value) is str, "Expected an exact private IPv4 address, not a CIDR or hostname")
    address = IPv4Address(value)
    _require(str(address) == value and any(address in network for network in PRIVATE),
             "Use only an exact RFC1918 IPv4 address for this profile")
    return address


def approved_device_scope(plan):
    _require(type(plan) is dict and set(plan) == PLAN_KEYS and plan["profile"] == PROFILE,
             "Unexpected device plan profile or fields")
    _require(all(type(plan[k]) is str for k in ("origin", "rp_id", "owned_suffix", "ha_control_origin")),
             "Expected exact origin and RP text")
    suffix, suffix_type, suffix_port = origin_identity("https://" + plan["owned_suffix"])
    control, _, _ = origin_identity(plan["ha_control_origin"])
    host, san_type, port = origin_identity(plan["origin"])
    _require(suffix_type == "DNS" and suffix_port is None and "." in suffix
             and suffix.rsplit(".", 1)[-1] not in NONPUBLIC_SUFFIXES and suffix == plan["owned_suffix"],
             "Declare an owned DNS suffix suitable for ordinary browser trust")
    _require(san_type == "DNS" and host == plan["rp_id"] == "beta." + suffix
             and port is None and host != control,
             "Use the dedicated Beta exact HTTPS origin and RP, distinct from HA/control")
    edge = plan["reachability"]
    _require(type(edge) is dict and set(edge) == EDGE_KEYS
             and edge["dns_visibility"] == "private-only" and edge["transport"] == "tls-passthrough"
             and edge["wan_forwarding"] is False,
             "Declare private DNS, TLS pass-through, and no WAN forwarding")
    address = _private_ipv4(edge["edge_address"])
    clients = edge["allowed_clients"]
    _require(type(clients) is list and 1 <= len(clients) <= 8,
             "Declare one to eight individually approved private clients")
    selected = {_private_ipv4(client) for client in clients}
    _require(len(selected) == len(clients) and address not in selected,
             "Declare distinct client addresses, separate from the edge")
    return DeviceScope(plan["origin"], host, str(address), frozenset(map(str, selected)))



@dataclass(frozen=True, slots=True)
class DeviceScope:
    origin: str
    rp_id: str
    address: str
    clients: frozenset[str]


def private_device_app(app, plan, *, enabled=False):
    """Wrap a separately composed beta app. This function never starts a socket.

    The caller must terminate verified TLS directly and disable proxy-header
    processing. The wrapper grants neither login nor account or sync authority.
    """
    if enabled is not True:
        raise PlanError("Private device access requires an explicit opt-in")
    if not callable(app):
        raise PlanError("Private device access requires a separate app")
    scope = approved_device_scope(plan)
    host = scope.rp_id.encode("ascii")
    origin = scope.origin.encode("ascii")
    forwarded = {b"forwarded", b"x-real-ip", b"x-ingress-path"}

    async def scoped(request, receive, send):
        kind = request["type"]
        if kind == "lifespan":
            return await app(request, receive, send)
        if kind == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        if kind != "http":
            raise ValueError("Unsupported private device request")
        headers = [(key.lower(), value) for key, value in request.get("headers", ())]
        peer = request.get("client")
        origin_headers = [value for key, value in headers if key == b"origin"]
        allowed = (
            request.get("scheme") == "https"
            and request.get("root_path", "") == ""
            and peer is not None and peer[0] in scope.clients
            and not any(key in forwarded or key.startswith(b"x-forwarded-") for key, _ in headers)
            and [value for key, value in headers if key == b"host"] == [host]
            and (origin_headers == [origin] or (
                not origin_headers and request.get("method") in ("GET", "HEAD")))
        )
        if allowed:
            return await app(request, receive, send)
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": b""})

    return scoped
