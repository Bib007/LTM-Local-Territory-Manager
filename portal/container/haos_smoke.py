"""Private H44 Supervisor smoke. No login, territory, IB or sync routes."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from ..storage import database_ready, development_store

SUPERVISOR_IP = "172.30.32.2"
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
PAGE = """<!doctype html><html lang="da"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LTM Portal · HAOS-prøve</title>
<h1>LTM Portal · HAOS-prøve</h1>
<p>Det fiktive testlager er startet. Der bruges ingen virkelige data.</p>
<p>Denne prøve viser kun opstartsstatus. Login, kort og synkronisering er ikke åbnet.</p>
</html>"""


def create_smoke_app():
    @asynccontextmanager
    async def lifespan(app):
        with development_store("load") as path:
            if not database_ready(path):
                raise RuntimeError("The disposable HAOS fixture did not start")
            app.state.path = path
            try:
                yield
            finally:
                app.state.path = None

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
                  debug=False, redirect_slashes=False)
    app.state.path = None

    @app.middleware("http")
    async def limit_peer(request, call_next):
        # Trust the socket peer only. The runtime below never imports proxy
        # headers, and no identifying HA user headers enter HTML or logs.
        peer = request.client.host if request.client else None
        health_from_loopback = peer == "127.0.0.1" and request.url.path == "/health"
        if peer != SUPERVISOR_IP and not health_from_loopback:
            return JSONResponse({"status": "denied"}, status_code=403, headers=HEADERS)
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.get("/health")
    def health():
        ready = database_ready(app.state.path)
        return JSONResponse({"status": "ok" if ready else "unavailable", "synthetic_only": True},
                            status_code=200 if ready else 503)

    @app.get("/")
    def status_panel():
        if not database_ready(app.state.path):
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return HTMLResponse(PAGE)

    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(create_smoke_app(), host="0.0.0.0", port=8099, workers=1, reload=False,
                proxy_headers=False, forwarded_allow_ips="", access_log=False,
                server_header=False, ws="none", timeout_graceful_shutdown=5)
