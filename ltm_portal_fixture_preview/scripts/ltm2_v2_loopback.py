"""Serve the fictional V2 trial on a verified, direct loopback TLS socket."""
import socket

from portal.config import LOOPBACK, PRIVATE_FIXTURE_RP
from portal.fixture_v2_channel import _FixtureV2AuthTransport
from portal.fixture_v2_http import create_fixture_v2_trial_app
from scripts.preflight_ltm2_private_https import origin_identity, verified_server_context

import uvicorn


def _check_listener(origin, listener):
    host, _, port = origin_identity(origin)
    if (host != PRIVATE_FIXTURE_RP or port is None or not 1024 <= port <= 65535
            or port in {8787, 8788} or listener.family != socket.AF_INET
            or listener.type != socket.SOCK_STREAM
            or listener.getsockname() != (LOOPBACK, port)
            or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)):
        raise ValueError("An exact, listening V2 fixture loopback socket is required")
    return port


class _PreparedListener:
    def __init__(self, origin, listener, tls):
        self._origin = origin
        self._listener = listener
        self._tls = tls
        self._consumed = False

    def _consume(self):
        if self._consumed:
            raise ValueError("This V2 fixture listener has already been used")
        _check_listener(self._origin, self._listener)
        self._consumed = True
        return self._listener


def prepare_listener(origin, listener, *, certificate, key, ca_bundle):
    """Check independent TLS trust and stage the same socket before the proof window."""
    _check_listener(origin, listener)
    tls = verified_server_context(origin, certificate, key, ca_bundle)
    return _PreparedListener(origin, listener, tls)


class _TrialServer:
    def __init__(self, verified, server):
        self._verified = verified
        self._server = server

    @property
    def started(self):
        return self._server.started

    def stop(self):
        self._server.should_exit = True

    def run(self):
        self._server.run(sockets=[self._verified._consume()])


def trial_server(transport, *, verified, account_id, bundle):
    """Tie the dedicated trial app to the previously verified socket and TLS context."""
    if type(verified) is not _PreparedListener:
        raise ValueError("A verified V2 fixture listener is required")
    if type(transport) is not _FixtureV2AuthTransport or transport.descriptor()["origin"] != verified._origin:
        raise ValueError("The live paired V2 fixture must have the verified origin")
    port = _check_listener(verified._origin, verified._listener)
    app = create_fixture_v2_trial_app(transport, account_id=account_id, bundle=bundle)
    config = uvicorn.Config(
        app, host=LOOPBACK, port=port, workers=1, loop="asyncio",
        proxy_headers=False, forwarded_allow_ips="", lifespan="off",
        access_log=False, server_header=False, ws="none",
        timeout_graceful_shutdown=5, log_level="critical",
    )
    config.load()
    config.ssl = verified._tls
    return _TrialServer(verified, uvicorn.Server(config))
