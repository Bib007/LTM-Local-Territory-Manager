"""Supervisor-only, persistent fictional preview; never serves Portal authentication."""
from contextlib import asynccontextmanager
import os
from pathlib import Path
import stat

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from ..storage import database_ready, persistent_store

INGRESS_PEER = "172.30.32.2"
PORT = 8099
ID = 10001
HOME = "ltm2-private-home"
SLOT = "haos-preview"
FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'self'; form-action 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def initialize_private_home(parent=Path("/data"), uid=ID, gid=ID):
    """Prepare only a newly created child of this app's private Supervisor volume."""
    flags = os.O_DIRECTORY | os.O_NOFOLLOW
    top = os.open(parent, flags)
    try:
        info = os.fstat(top)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o022:
            raise ValueError("Unsafe HAOS fixture volume")
        created = False
        try:
            os.mkdir(HOME, 0o700, dir_fd=top)
            created = True
        except FileExistsError:
            pass
        # On restart, the directory belongs to the dropped UID and is 0700.
        # Inspect only its metadata; do not grant root permission to read it.
        home_flags = flags if created else flags | getattr(os, "O_PATH", 0)
        fd = os.open(HOME, home_flags, dir_fd=top)
        try:
            info = os.fstat(fd)
            if created:
                if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                    raise ValueError("Unexpected new fixture home")
                if (info.st_uid, info.st_gid) != (uid, gid):
                    os.fchown(fd, uid, gid)
            info = os.fstat(fd)
            if (info.st_uid, info.st_gid) != (uid, gid) or stat.S_IMODE(info.st_mode) != 0o700:
                raise ValueError("Existing fixture home is not private or app-owned")
        finally:
            os.close(fd)
    finally:
        os.close(top)


def create_preview_app(*, store=persistent_store):
    @asynccontextmanager
    async def lifespan(app):
        with store("load", SLOT) as path:
            if not database_ready(path):
                raise RuntimeError("The isolated HAOS preview store could not start")
            app.state.path = path
            try:
                yield
            finally:
                app.state.path = None

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
                  debug=False, redirect_slashes=False)
    app.state.path = None

    @app.middleware("http")
    async def private_ingress(request: Request, call_next):
        peer = request.client.host if request.client else None
        if peer != INGRESS_PEER and not (peer == "127.0.0.1" and request.url.path == "/health"):
            return JSONResponse({"status": "denied"}, status_code=403, headers=HEADERS)
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.get("/health")
    def health():
        ok = app.state.path is not None and database_ready(app.state.path)
        return JSONResponse({"status": "ok" if ok else "unavailable",
                             "synthetic_only": True, "portal_login": False, "ib_enabled": False},
                            status_code=200 if ok else 503)

    @app.get("/")
    def preview():
        source = (FRONTEND / "index.html").read_text(encoding="utf-8")
        source = source.replace('href="/portal.css"', 'href="./portal.css"')
        source = source.replace('src="/portal.js"', 'src="./portal.js"')
        source = source.replace('<main class="frame content">', '''<main class="frame content">
      <aside class="panel">HAOS-prøve: fiktive data. Kun visning gennem Home Assistant.
      Intet Portal-login, ingen kortdata og ingen synkronisering.</aside>''')
        return HTMLResponse(source)

    @app.get("/portal.css")
    def css():
        return FileResponse(FRONTEND / "portal.css", media_type="text/css")

    @app.get("/portal.js")
    def js():
        script = (FRONTEND / "portal.js").read_text(encoding="utf-8")
        # The same Home Assistant Ingress session that served this page and its assets
        # must authenticate its relative health request. Leave the standalone Portal
        # script unchanged and never send credentials to a different origin.
        original = "fetch('/health', {cache: 'no-store', credentials: 'omit',"
        through_ingress = "fetch('./health', {cache: 'no-store', credentials: 'same-origin',"
        if script.count(original) != 1:
            raise RuntimeError("The HAOS preview health request needs updating")
        return Response(script.replace(original, through_ingress, 1), media_type="text/javascript")

    return app


if __name__ == "__main__":
    # No externally configured storage paths, proxy claims, credentials or ports.
    if os.getuid() != 0:
        raise SystemExit("The Supervisor image must initialize its own private volume")
    initialize_private_home()
    os.setgroups([])
    os.setgid(ID)
    os.setuid(ID)
    import signal
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(
        create_preview_app(), host="0.0.0.0", port=PORT, workers=1, reload=False,
        proxy_headers=False, forwarded_allow_ips="", access_log=False,
        server_header=False, ws="none", timeout_graceful_shutdown=5,
    ))
    # Uvicorn replays SIGTERM to the previous handler after completing shutdown.
    # Let that handler request the same normal shutdown instead of killing the
    # already-stopped app (143), which Supervisor reports as an error.
    previous_term = signal.signal(signal.SIGTERM, server.handle_exit)
    try:
        server.run()
    finally:
        signal.signal(signal.SIGTERM, previous_term)
    if not server.started:
        raise SystemExit(3)
