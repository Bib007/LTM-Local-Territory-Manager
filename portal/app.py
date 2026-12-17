"""Synthetic service only: no production endpoints, sessions or Desktop imports."""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import ALLOWED_HOSTS, PortalConfig
from .storage import database_ready, development_store, persistent_store
from .session_security import SECURITY_HEADERS

FRONTEND = Path(__file__).resolve().parent / "frontend"


def create_app(*, mode=None, profile="small", config=None, peer_listener=None):
    # Preserve the A06 factory entry point while sharing validation with the CLI.
    if config is None:
        config = PortalConfig(mode=mode, profile=profile)
    elif type(config) is not PortalConfig or mode is not None or profile != "small":
        raise ValueError("Pass one validated portal configuration")

    @asynccontextmanager
    async def lifespan(app):
        app.state.ready = False
        app.state.database_path = None
        store = (development_store(config.profile) if config.persistent_slot is None
                 else persistent_store(config.profile, config.persistent_slot))
        with store as path:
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
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(ALLOWED_HOSTS))

    @app.middleware("http")
    async def headers(request: Request, call_next):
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
        return FileResponse(FRONTEND / "index.html", media_type="text/html")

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

    return app
