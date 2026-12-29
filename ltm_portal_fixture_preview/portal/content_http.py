"""Shared ASGI framing; operator events are enabled only by the HAOS browser adapter."""
from time import monotonic
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response

from .content_profile import LIMIT
from .content_transport import ContentTransport, Reply
from .session_security import COOKIE, SECURITY_HEADERS


def install_content_route(app, transport, *, direct_socket=False):
    if type(transport) is not ContentTransport:
        raise TypeError("Trusted transport required")

    _install_checked_content_route(app, transport, direct_socket=direct_socket, use_otp=transport._otp is not None)


_AUDIT_EVENTS = frozenset({"passkey-accepted", "passkey-denied", "signed-out",
                           "card-list-served", "card-list-denied", "transport-unavailable"})


def _install_checked_content_route(app, transport, *, direct_socket=False, use_otp=False,
                                   thread_safe=False, operator_log=False):
    """Shared HTTP framing. Only call after checking the exact transport type."""
    last_event = {}

    def record(reply):
        # A fixed vocabulary only: no URLs, IPs, cookies, account or payload
        # details. Limit repeat noise (and memory) in the Supervisor log.
        event = "transport-unavailable" if reply.status == 503 else reply.audit_event if reply.status == 200 else None
        if type(event) is not str or event not in _AUDIT_EVENTS:
            return
        now = monotonic()
        if event in last_event and now - last_event[event] < 5:
            return
        last_event[event] = now
        try:
            print("LTM-PORTAL-EVENT " + event, flush=True)
        except (OSError, ValueError):
            pass  # An unavailable log sink must not change the checked reply.

    def response(reply):
        if operator_log:
            record(reply)
        headers = dict(SECURITY_HEADERS)
        if reply.cookie is not None:
            headers["Set-Cookie"] = reply.cookie
        return Response(reply.body, status_code=reply.status, headers=headers,
                        media_type="application/jose" if reply.encrypted else "text/plain")

    @app.post("/v1/content")
    async def content(request: Request):
        try:
            peer = None
            if use_otp:
                from .limited_otp import direct_peer
                if direct_socket is not True:
                    return response(Reply(400, "DENIED"))
                peer = direct_peer(request.scope["client"], request.scope["headers"])
            if (request.url.query or request.headers.getlist("content-type") != ["application/jose"]
                    or len(request.headers.getlist("origin")) != 1
                    or len(request.headers.getlist("cookie")) > 1):
                return response(Reply(400, "DENIED"))
            tokens = [part.partition("=")[2].strip() for part in request.headers.get("cookie", "").split(";")
                      if part.partition("=")[0].strip() == COOKIE]
            if len(tokens) > 1:
                return response(Reply(400, "DENIED"))
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > LIMIT:
                    return response(Reply(400, "DENIED"))
                raw.extend(chunk)
            args = (request.headers["origin"], tokens[0] if tokens else None, raw.decode("ascii"))
            if thread_safe:
                reply = await run_in_threadpool(transport.exchange, *args, peer=peer)
            else:
                reply = transport.exchange(*args, peer=peer)
            return response(reply)
        except Exception:
            return response(Reply(400, "DENIED"))
