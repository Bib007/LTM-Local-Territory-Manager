"""Synthetic service only: no production endpoints, sessions or Desktop imports."""
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import ALLOWED_HOSTS, PortalConfig
from .storage import database_ready, development_store, persistent_store
from .session_security import SECURITY_HEADERS

FRONTEND = Path(__file__).resolve().parent / "frontend"


def create_app(*, mode=None, profile="small", config=None, peer_listener=None,
               synthetic_login=None, synthetic_bundle=None, synthetic_proposal_delivery=False):
    # Preserve the A06 factory entry point while sharing validation with the CLI.
    if config is None:
        config = PortalConfig(mode=mode, profile=profile)
    elif type(config) is not PortalConfig or mode is not None or profile != "small":
        raise ValueError("Pass one validated portal configuration")

    if config.private_fixture_dns and (synthetic_login is None or synthetic_proposal_delivery):
        raise ValueError("Dedicated fixture DNS requires an isolated Portal login fixture")
    if synthetic_proposal_delivery and not getattr(synthetic_login, "has_proposals", False):
        raise ValueError("Synthetic delivery requires the group fixture")
    if synthetic_login is not None or synthetic_bundle is not None:
        from .fixture_login import FixtureLogin
        if (type(synthetic_login) is not FixtureLogin or type(synthetic_bundle) is not bytes
                or not 1 <= len(synthetic_bundle) <= 2_000_000 or config.mode != "test"
                or config.persistent_slot is not None or peer_listener is not None
                or synthetic_login.transport.descriptor()["origin"] != config.fixture_origin):
            raise ValueError("Invalid local synthetic login configuration")

    @asynccontextmanager
    async def lifespan(app):
        app.state.ready = False
        app.state.database_path = None
        store = (development_store(config.profile) if config.persistent_slot is None
                 else persistent_store(config.profile, config.persistent_slot))
        with (store if synthetic_login is None else nullcontext(synthetic_login.path)) as path:
            if not database_ready(path):
                raise RuntimeError("Synthetic portal database initialization failed")
            app.state.database_path = path
            app.state.ready = True
            try:
                if peer_listener is None:
                    yield
                else:
                    # Explicit trusted local composition; never browser input.
                    from .peer_listener import local_listener
                    with local_listener(path, peer_listener, browser_port=config.port):
                        yield
            finally:
                # Mark unavailable before the owned temporary store is removed.
                app.state.ready = False
                app.state.database_path = None

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
                  debug=False)
    app.state.ready = False
    app.state.database_path = None
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=[config.fixture_rp] if config.private_fixture_dns else list(ALLOWED_HOSTS))

    @app.middleware("http")
    async def headers(request: Request, call_next):
        if config.private_fixture_dns and (request.scope["scheme"] != "https"
                or request.headers.getlist("host") != [f"{config.fixture_rp}:{config.port}"]):
            response = JSONResponse({"error": "HTTPS fixture authority required"}, status_code=400)
        else:
            response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        return response

    @app.get("/health")
    def health():
        ready = (app.state.ready and database_ready(app.state.database_path)
                 and app.state.ready)
        return JSONResponse(
            status_code=200 if ready else 503,
            content={"status": "ok" if ready else "unavailable",
                     "synthetic_only": config.synthetic_only,
                     "ib_enabled": config.ib_enabled},
        )

    @app.get("/")
    async def index():
        if synthetic_login is None:
            return FileResponse(FRONTEND / "index.html", media_type="text/html")
        from fastapi.responses import HTMLResponse
        return HTMLResponse((FRONTEND / "index.html").read_text(encoding="utf-8").replace(
            "</head>", '<script type="module" src="/fixture-login.mjs"></script></head>', 1))

    @app.get("/portal.css")
    async def css():
        return FileResponse(FRONTEND / "portal.css", media_type="text/css")

    @app.get("/portal.js")
    async def js():
        return FileResponse(FRONTEND / "portal.js", media_type="text/javascript")

    @app.get("/portal-login.mjs")
    async def login_view():
        return FileResponse(FRONTEND / "portal-login.mjs", media_type="text/javascript")

    @app.get("/passkey.mjs")
    async def passkey_view():
        return FileResponse(FRONTEND / "passkey.mjs", media_type="text/javascript")

    if synthetic_login is not None:
        from fastapi.responses import Response
        from .content_http import install_content_route
        install_content_route(app, synthetic_login.transport)

        @app.get("/fixture-login.mjs")
        async def fixture_script():
            return FileResponse(FRONTEND / "fixture-login.mjs", media_type="text/javascript")

        @app.get("/fixture-content.mjs")
        async def fixture_bundle():
            return Response(synthetic_bundle, media_type="text/javascript")

        @app.get("/fixture-sign-in")
        async def fixture_sign_in():
            return JSONResponse({"account_id": synthetic_login.account_id,
                                 "descriptor": synthetic_login.transport.descriptor(),
                                 "has_card": synthetic_login.has_card,
                                 "has_ib": synthetic_login.has_ib,
                                 "has_proposals": synthetic_login.has_proposals,
                                 "has_statistics": synthetic_login.has_statistics,
                                 **({"has_proposal_delivery": True} if synthetic_proposal_delivery else {})})

        @app.get("/s12-front.mjs")
        async def fixture_front():
            return FileResponse(FRONTEND / "s12-front.mjs", media_type="text/javascript")

        if synthetic_login.has_proposals:
            @app.get("/fixture-group.mjs")
            async def fixture_group():
                return FileResponse(FRONTEND / "fixture-group.mjs", media_type="text/javascript")

            @app.get("/group-roster.mjs")
            async def fixture_group_model():
                return FileResponse(FRONTEND / "group-roster.mjs", media_type="text/javascript")

            @app.get("/group-roster-view.mjs")
            async def fixture_group_view():
                return FileResponse(FRONTEND / "group-roster-view.mjs", media_type="text/javascript")

            @app.get("/group-publisher-proposal.mjs")
            async def fixture_proposal():
                return FileResponse(FRONTEND / "group-publisher-proposal.mjs", media_type="text/javascript")

        if synthetic_login.has_statistics:
            @app.get("/fixture-statistics.mjs")
            async def fixture_statistics():
                return FileResponse(FRONTEND / "fixture-statistics.mjs", media_type="text/javascript")

            @app.get("/congregation-stats-view.mjs")
            async def fixture_statistics_view():
                return FileResponse(FRONTEND / "congregation-stats-view.mjs", media_type="text/javascript")

        if synthetic_login.has_ib:
            @app.get("/protected-ib-list.mjs")
            async def fixture_ib_list():
                return FileResponse(FRONTEND / "protected-ib-list.mjs", media_type="text/javascript")

            @app.get("/ib-case-summary.mjs")
            async def fixture_ib_cases():
                return FileResponse(FRONTEND / "ib-case-summary.mjs", media_type="text/javascript")

            @app.get("/ib-note.mjs")
            async def fixture_ib_note():
                return FileResponse(FRONTEND / "ib-note.mjs", media_type="text/javascript")

    return app
