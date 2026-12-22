"""Public beta hostname for disposable invitation and a fictional card."""
from contextlib import contextmanager

from .device_access import PlanError
from .device_login import _device_fixture_login

BETA_HOST = "betaportal.localterritorymanager.com"
BETA_ORIGIN = "https://" + BETA_HOST
_HOST = BETA_HOST.encode("ascii")
_ORIGIN = BETA_ORIGIN.encode("ascii")


def _tunnel_socket_only(app):
    """A permission-restricted local TLS socket, not HA Ingress or LAN."""
    async def scoped(request, receive, send):
        kind = request["type"]
        if kind == "lifespan":
            return await app(request, receive, send)
        if kind == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        if kind != "http":
            raise ValueError("Unsupported beta request")
        headers = [(key.lower(), value) for key, value in request.get("headers", ())]
        origins = [value for key, value in headers if key == b"origin"]
        allowed = (
            request.get("scheme") == "https"
            and request.get("client") is None
            and request.get("root_path", "") == ""
            and not any(key == b"x-ingress-path" for key, _ in headers)
            and [value for key, value in headers if key == b"host"] == [_HOST]
            and (origins == [_ORIGIN] or (
                not origins and request.get("method") in ("GET", "HEAD")))
        )
        # Never pass client-IP or auth claims from a proxy into the application.
        if allowed:
            scoped_headers = [(key, value) for key, value in headers
                if key not in (b"forwarded", b"x-real-ip", b"cf-access-jwt-assertion")
                and not key.startswith((b"x-forwarded-", b"cf-"))]
            return await app({**request, "headers": scoped_headers}, receive, send)
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": b""})
    return scoped


@contextmanager
def public_beta_login(*, enabled=False, bundle, beta_config=None, paired_read=None, paired_actions=False):
    """Mount only on the owned, private TLS Unix socket with proxy handling off.

    Cloudflare can deliver browser code; this mode is restricted to disposable
    fictional data. The optional paired action composition requires an
    already-enrolled Beta login and a private guarded Desktop lease. It does
    not enable real data, IB or a sync endpoint.
    """
    if enabled is not True:
        raise PlanError("Public fictional beta sign-in requires explicit opt-in")
    with _device_fixture_login(BETA_ORIGIN, BETA_HOST, bundle, fictional_cards=True,
                               beta_config=beta_config, paired_read=paired_read, paired_actions=paired_actions,
                               existing_beta_login=paired_actions) as (app, handoff):
        yield _tunnel_socket_only(app), handoff
