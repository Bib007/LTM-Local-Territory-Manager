"""Synthetic service only: no production endpoints, sessions or Desktop imports."""
from contextlib import asynccontextmanager, closing
from pathlib import Path
import sqlite3

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import ALLOWED_HOSTS, PortalConfig
from .storage import APPLICATION_ID, development_store

FRONTEND = Path(__file__).resolve().parent / "frontend"


def _database_ready(path):
    """Bounded, read-only probe of the owned temporary store; never creates a DB."""
    if path is None:
        return False
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True,
                                     timeout=0.25)) as connection:
            return (
                connection.execute("PRAGMA application_id").fetchone() == (APPLICATION_ID,)
                and connection.execute("PRAGMA user_version").fetchone() == (1,)
                and connection.execute("SELECT version FROM schema_migrations LIMIT 2").fetchall() == [(1,)]
                and connection.execute("SELECT ib_enabled FROM instance LIMIT 2").fetchall() == [(0,)]
                and all(connection.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() == (1,)
                        for table in ("groups", "publishers", "cards"))
            )
    except (sqlite3.Error, OSError, ValueError):
        return False


def create_app(*, mode=None, profile="small", config=None):
    # Preserve the A06 factory entry point while sharing validation with the CLI.
    if config is None:
        config = PortalConfig(mode=mode, profile=profile)
    elif type(config) is not PortalConfig or mode is not None or profile != "small":
        raise ValueError("Pass one validated portal configuration")

    @asynccontextmanager
    async def lifespan(app):
        app.state.ready = False
        app.state.database_path = None
        with development_store(config.profile) as path:
            if not _database_ready(path):
                raise RuntimeError("Synthetic portal database initialization failed")
            app.state.database_path = path
            app.state.ready = True
            try:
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
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/health")
    def health():
        ready = (app.state.ready and _database_ready(app.state.database_path)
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

    return app
