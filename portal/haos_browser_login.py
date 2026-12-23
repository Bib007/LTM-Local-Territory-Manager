"""HAOS Beta sign-in UI for the guarded account store, not the fixture login."""
from contextlib import contextmanager
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

from .access_policy import uuid
from .app import FRONTEND
from .content_http import _install_checked_content_route
from .content_profile import digest
from .haos_login import _VersionedLogin
from .haos_account_runtime import HAOSAccountRuntime, open_haos_account_runtime
from .haos_publisher_invitation import PublisherInvitation
from .public_beta_login import BETA_ORIGIN, _tunnel_socket_only
from .session_security import SECURITY_HEADERS


def _descriptor(login):
    internal = login._login if type(login) is HAOSAccountRuntime else login
    if type(internal) is not _VersionedLogin or not hasattr(internal, "_gate") or internal._routes:
        raise TypeError("An account-only, version-guarded HAOS transport is required")
    descriptor = login.descriptor()
    if descriptor.get("origin") != BETA_ORIGIN:
        raise ValueError("Unexpected HAOS beta origin")
    return descriptor


def publisher_start_link(login, invitation):
    """Private invitation handoff. The one-time code is never put in the URL."""
    if type(invitation) is not PublisherInvitation or invitation.origin != BETA_ORIGIN:
        raise ValueError("A local Beta invitation is required")
    id_ = uuid(invitation.account_id)
    return BETA_ORIGIN + "/#" + urlencode({"account": id_, "device-key": digest(_descriptor(login))})


def create_haos_browser_login(login, *, bundle):
    """Mount only on the owned tunnel socket; no startup, cards or account lookup."""
    descriptor = _descriptor(login)
    if type(bundle) is not bytes or not 1 <= len(bundle) <= 2_000_000:
        raise ValueError("A staged browser bundle is required")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, debug=False)

    @app.middleware("http")
    async def private_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    _install_checked_content_route(app, login, thread_safe=type(login) is HAOSAccountRuntime)

    @app.get("/")
    async def index():
        return HTMLResponse("""<!doctype html>
<html lang="da"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LTM Portal Beta</title><link rel="stylesheet" href="/portal.css">
<script type="module" src="/haos-login.mjs"></script></head>
<body><main class="frame content"><h1>LTM Portal Beta</h1>
<label>Sprog / Language <select id="language"><option value="da">Dansk</option>
<option value="en">English</option></select></label>
<p id="login-help" role="status">Åbn det personlige startlink fra din invitation.</p>
<section id="portal-login" class="panel" hidden></section>
<p id="login-shortcut" hidden></p></main></body></html>""")

    @app.get("/haos-sign-in")
    async def sign_in():
        # No default account, account enumeration or invitation information.
        return {"descriptor": descriptor}

    @app.get("/device-content.mjs")
    async def content_bundle():
        return Response(bundle, media_type="text/javascript")

    for name in ("portal.css", "haos-login.mjs", "portal-login.mjs", "passkey.mjs"):
        def route_for(asset):
            async def asset_route():
                media = "text/css" if asset.endswith(".css") else "text/javascript"
                return FileResponse(FRONTEND / asset, media_type=media)
            return asset_route
        app.add_api_route("/" + name, route_for(name), methods=["GET"])

    return _tunnel_socket_only(app)


@contextmanager
def serve_haos_paired_sign_in(store, gate, *, bundle, read_desktop, verify_desktop_decision,
                              freshness_for, on_committed, clock=None):
    """Compose the isolated browser and peer surfaces into one account runtime.

    Entry-point code must supply checked Desktop authority before exposing this
    through its owned TLS socket. No ordinary preview or fallback is started.
    """
    from .haos_peer_transport import portal_transport_service

    with open_haos_account_runtime(store, gate, read_desktop=read_desktop,
            verify_desktop_decision=verify_desktop_decision, freshness_for=freshness_for,
            on_committed=on_committed, clock=clock) as runtime:
        app = create_haos_browser_login(runtime, bundle=bundle)
        with portal_transport_service(enrollment_rechecked=runtime.receive, account_pointer=runtime.pointer):
            yield app, runtime
