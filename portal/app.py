"""No production endpoints, sessions, Desktop imports or network clients."""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .fixtures import SIZES
from .storage import development_store

FRONTEND = Path(__file__).resolve().parent / "frontend"


def create_app(*, mode, profile="small"):
    if mode not in ("development", "test") or profile not in SIZES:
        raise ValueError("Explicit synthetic development/test configuration required")

    @asynccontextmanager
    async def lifespan(app):
        with development_store(profile) as path:
            app.state.database_path = path
            try:
                yield
            finally:
                del app.state.database_path

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/health")
    async def health():
        return {"status": "ok", "synthetic_only": True, "ib_enabled": False}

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
