"""Loopback-only HTTP adapter, explicit fictional V2 app, never installed by create_app."""
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import Response

from .config import LOOPBACK
from .content_profile import LIMIT
from .content_transport import Reply
from .fixture_content_v2 import ENDPOINT
from .fixture_v2_channel import FIXTURE_V2_COOKIE, _FixtureV2AuthTransport
from .session_security import SECURITY_HEADERS


def create_fixture_v2_content_app(transport):
    if type(transport) is not _FixtureV2AuthTransport:
        raise TypeError("Paired V2 fixture required")
    descriptor = transport.descriptor()
    origin = descriptor["origin"]
    authority = urlsplit(origin).netloc
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None,
                  debug=False, redirect_slashes=False)

    def reply(result):
        headers = dict(SECURITY_HEADERS)
        if result.cookie is not None:
            headers["Set-Cookie"] = result.cookie
        return Response(result.body, status_code=result.status, headers=headers,
                        media_type="application/jose" if result.encrypted else "text/plain")

    def denied():
        return reply(Reply(400, "DENIED"))

    @app.middleware("http")
    async def direct_fixture_peer(request: Request, call_next):
        # The trusted launcher owns its TLS listener. Proxy headers do not
        # authorize this app; direct peer and exact certificate origin only.
        if (request.scope["scheme"] != "https" or not request.client
                or request.client.host != LOOPBACK
                or request.headers.getlist("host") != [authority]
                or request.headers.getlist("forwarded")
                or any(name.startswith(b"x-forwarded-") for name, _ in request.scope["headers"])):
            return denied()
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    @app.post(ENDPOINT)
    async def content(request: Request):
        try:
            if (request.url.query or request.headers.getlist("origin") != [origin]
                    or request.headers.getlist("content-type") != ["application/jose"]
                    or len(request.headers.getlist("cookie")) > 1):
                return denied()
            tokens = [part.partition("=")[2].strip() for part in request.headers.get("cookie", "").split(";")
                      if part.partition("=")[0].strip() == FIXTURE_V2_COOKIE]
            if len(tokens) > 1:
                return denied()
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > LIMIT:
                    return denied()
                raw.extend(chunk)
            return reply(transport.exchange(origin, tokens[0] if tokens else None, raw.decode("ascii")))
        except (UnicodeError, ValueError):
            return denied()

    return app


def create_fixture_v2_trial_app(transport, *, account_id, bundle):
    """Fixed fictional login/card shell. Its trusted launch pin is never served."""
    from pathlib import Path
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

    from .content_profile import uuid

    uuid(account_id)
    if type(bundle) is not bytes or not 1 <= len(bundle) <= 2_000_000:
        raise ValueError("An exact locally staged V2 browser bundle is required")
    app = create_fixture_v2_content_app(transport)
    frontend = Path(__file__).resolve().parent / "frontend"
    display = "ib.entries" in transport._routes

    @app.get("/")
    async def index():
        return HTMLResponse("""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Private fictional LTM V2 trial</title><link rel="stylesheet" href="/portal.css">
<script type="module" src="/fixture-v2-start.mjs"></script>
</head><body><main class="frame content">
<p>Private fictional trial. Do not enter real names or addresses.</p>
<p id="fixture-state">Open the exact private URL supplied by the test launcher.</p>
<section class="panel" id="login"></section>
</main></body></html>""")

    @app.get("/fixture-v2-sign-in")
    async def sign_in():
        # This is public descriptor metadata inside a private loopback app,
        # not a trust root, passkey proof, invitation or session secret.
        metadata = {"descriptor":transport.descriptor(), "account_id":account_id,
                    "synthetic_ib_display":display}
        if transport._auth_only:
            metadata["auth_only"] = True
        return JSONResponse(metadata)

    @app.get("/crypto.mjs")
    async def crypto():
        return Response(bundle, media_type="text/javascript")

    assets = {"/fixture-v2-start.mjs": ("fixture-v2-start.mjs","text/javascript"),
              "/login.mjs": ("portal-login.mjs","text/javascript"),
              "/passkey.mjs": ("passkey.mjs","text/javascript"),
              "/s12-front.mjs": ("s12-front.mjs","text/javascript"),
              "/portal.css": ("portal.css","text/css")}
    if display:
        assets["/protected-ib-list.mjs"] = ("protected-ib-list.mjs","text/javascript")

    # Capture an exact file and MIME per route. Never resolve a request path
    # to an arbitrary file, and do not expose fixture artifacts or secrets.
    def serve(name, media):
        async def route():
            return FileResponse(frontend/name, media_type=media)
        return route

    for url, (name, media) in assets.items():
        app.add_api_route(url,serve(name,media),methods=["GET"])
    return app
