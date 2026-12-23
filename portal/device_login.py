"""Opt-in disposable device sign-in only. No listener or installed app entry point."""
from contextlib import contextmanager
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from .app import FRONTEND
from .content_http import install_content_route
from .content_profile import digest
from .device_access import PlanError, approved_device_scope, private_device_app
from .fixture_login import _owned_fixture_login
from .session_security import SECURITY_HEADERS


@dataclass(frozen=True)
class DeviceLoginHandoff:
    url: str = field(repr=False)
    invitation: str | None = field(repr=False)


@contextmanager
def private_device_login(plan, *, enabled=False, bundle):
    """Reuse the established standalone B12/B62 login with fresh fictional keys.

    Separate from paired V2: no card/account transfer, protocol negotiation,
    persistent data, login fallback, or invitation delivery to the browser.
    A future launcher must provide verified direct TLS with proxy trust off.
    """
    if enabled is not True:
        raise PlanError("Private device sign-in requires explicit opt-in")
    scope = approved_device_scope(plan)
    with _device_fixture_login(scope.origin, scope.rp_id, bundle) as (app, handoff):
        yield private_device_app(app, plan, enabled=True), handoff


@contextmanager
def _device_fixture_login(origin, rp_id, bundle, *, fictional_cards=False, beta_config=None, paired_read=None,
                          paired_actions=False, existing_beta_login=False):
    """The device shell; each transport must install its own boundary."""
    if type(bundle) is not bytes or not 1 <= len(bundle) <= 2_000_000:
        raise PlanError("An exact staged browser bundle is required")
    from .paired_beta_read import PairedBetaRequestView
    paired_ib_display = (paired_actions is True and type(paired_read) is PairedBetaRequestView
                         and paired_read.fictional_ib_display)
    with _owned_fixture_login("small", origin=origin, rp_id=rp_id, with_card=fictional_cards,
                              card_journey_only=fictional_cards, beta_config=beta_config, paired_read=paired_read,
                              paired_actions=paired_actions, existing_beta_login=existing_beta_login) as auth:
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, debug=False)

        @app.middleware("http")
        async def private_headers(request: Request, call_next):
            response = await call_next(request)
            for key, value in SECURITY_HEADERS.items():
                response.headers[key] = value
            return response

        install_content_route(app, auth.transport)

        @app.get("/")
        async def index():
            return HTMLResponse((FRONTEND / "index.html").read_text(encoding="utf-8").replace(
                "</head>", '<script type="module" src="/device-login.mjs"></script></head>', 1))

        @app.get("/device-sign-in")
        async def descriptor():
            return JSONResponse({"account_id": auth.account_id, "descriptor": auth.transport.descriptor(),
                                 **({"fictional_cards": True} if fictional_cards else {}),
                                 **({"paired_fictional_ib_display": True} if paired_ib_display else {}),
                                 **({"paired_fictional_actions": True} if paired_actions else
                                    {"paired_fictional_read_only": True} if paired_read is not None else {})})

        @app.get("/device-content.mjs")
        async def content_bundle():
            return Response(bundle, media_type="text/javascript")

        assets = ("portal.css", "portal.js", "portal-login.mjs", "passkey.mjs", "device-login.mjs")
        if fictional_cards:
            assets += ("s12-front.mjs",)
        if paired_ib_display:
            assets += ("protected-ib-list.mjs",)
        for name in assets:
            def route_for(asset):
                async def asset_route():
                    media = "text/css" if asset.endswith(".css") else "text/javascript"
                    return FileResponse(FRONTEND / asset, media_type=media)
                return asset_route
            app.add_api_route("/" + name, route_for(name), methods=["GET"])

        fingerprint = digest(auth.transport.descriptor())
        yield app, DeviceLoginHandoff(f"{origin}/#device-key={fingerprint}", auth.invitation)
