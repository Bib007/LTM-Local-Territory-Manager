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
