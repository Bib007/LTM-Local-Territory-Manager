"""Separate, loopback-only D19 listener.

Uses h11 for HTTP framing, OpenSSL for TLS, and the normative A05 request
schema. No sync effects are installed; G41 independent proof is unavailable.
The browser app never mounts this listener's routes.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import socketserver
import ssl
import threading
import time
from uuid import uuid4

import h11
import rfc8785
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from .access_policy import AccessDenied
from .config import DESKTOP_PORTS, LOOPBACK
from .peer_pairing import Binding, PairingRegistry, Quarantined
from .peer_tls import presented_client_fingerprint, server_context

POST_ROUTES = frozenset((b"/v1/sync/hello", b"/v1/sync/exchange",
                         b"/v1/sync/ack", b"/v1/sync/reconcile"))
GET_ROUTES = frozenset((b"/v1/sync/status",))
MAX_BODY = 8 * 1024 * 1024
MAX_HEADER = 16 * 1024
REQUEST_SECONDS = 5
MAX_REQUESTS = 16


@dataclass(frozen=True)
class LocalListenerConfig:
    port: int
    ca_file: Path
    cert_file: Path
    key_file: Path
    admin_public_key: Ed25519PublicKey


def _validator(contract_version="1.0.0", *, definition="request"):
    from .contract_version import directory
    folder = Path(__file__).resolve().parents[1] / "shared/contracts" / directory(contract_version)
    messages, events = [json.loads((folder / name).read_text(encoding="utf-8"))
                        for name in ("messages.schema.json", "events.schema.json")]
    registry = Registry().with_resources((s["$id"], Resource.from_contents(s))
                                         for s in (messages, events))
    return Draft202012Validator({"$ref": messages["$id"] + "#/$defs/" + definition},
                                registry=registry, format_checker=FormatChecker())


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Invalid request")
        result[key] = value
    return result


def _invalid_constant(_):
    raise ValueError("Invalid request")


def _reply(connection, sock, status, payload=None):
    raw = b"" if payload is None else json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers = [(b"content-length", str(len(raw)).encode("ascii")),
               (b"cache-control", b"no-store")]
    if raw:
        headers.append((b"content-type", b"application/json"))
    for event in (h11.Response(status_code=status, headers=headers),
                  h11.Data(data=raw), h11.EndOfMessage()):
        sock.sendall(connection.send(event))


class _Handler(socketserver.BaseRequestHandler):
    contract_version = "1.0.0"
    post_routes = POST_ROUTES
    get_routes = GET_ROUTES

    def handle(self):
        sock = self.request
        http = h11.Connection(h11.SERVER, max_incomplete_event_size=MAX_HEADER)
        try:
            for _ in range(MAX_REQUESTS):
                deadline = time.monotonic() + REQUEST_SECONDS
                request = None
                body = bytearray()
                while True:
                    event = http.next_event()
                    if event is h11.NEED_DATA:
                        left = deadline - time.monotonic()
                        if left <= 0:
                            return
                        sock.settimeout(left)
                        data = sock.recv(16384)
                        if not data:
                            return
                        http.receive_data(data)
                    elif isinstance(event, h11.Request):
                        request = event
                        if sum(len(k) + len(v) for k, v in event.headers) > MAX_HEADER:
                            return
                        if any(k in (b"expect", b"upgrade") for k, _ in event.headers):
                            return
                        if not ((event.method == b"POST" and event.target in self.post_routes)
                                or (event.method == b"GET" and event.target in self.get_routes)):
                            _reply(http, sock, 404)
                            return
                    elif isinstance(event, h11.Data):
                        body.extend(event.data)
                        if len(body) > MAX_BODY:
                            return
                    elif isinstance(event, h11.EndOfMessage):
                        if request is None:
                            return
                        self._dispatch(http, sock, request, bytes(body))
                        break
                    else:
                        return
                if http.our_state is not h11.DONE or http.their_state is not h11.DONE:
                    return
                http.start_next_cycle()
        except (OSError, ValueError, h11.ProtocolError, AccessDenied, RecursionError):
            return

    def _dispatch(self, http, sock, request, raw):
        # A05 GET has no request envelope. Until status has its durable
        # correlation/guard provider, return an empty transport-level denial.
        if request.method == b"GET":
            if raw:
                _reply(http, sock, 400)
                return
            try:
                self.server.registry.authorize_status(sock, local_pin=self.server.local_pin())
            except Quarantined:
                _reply(http, sock, 503)
            except (AccessDenied, ValueError):
                _reply(http, sock, 403)
            return
        try:
            message = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs,
                                 parse_constant=_invalid_constant)
            if not isinstance(message, dict):
                raise ValueError("Invalid request")
            if message.get("contract_version") != self.contract_version:
                _reply(http, sock, 400)
                return
            if (not self.server.validator.is_valid(message)
                    or message["endpoint"].encode("ascii") != request.target
                    or hashlib.sha256(rfc8785.dumps(message["body"])).hexdigest() != message["payload_sha256"]):
                raise ValueError("Invalid request")
        except (ValueError, TypeError, UnicodeError, RecursionError, rfc8785.CanonicalizationError):
            _reply(http, sock, 400)
            return
        try:
            local_pin = self.server.local_pin()
            binding = Binding(message["installation_id"], message["peer_id"],
                              message["security_epoch_id"], presented_client_fingerprint(sock),
                              local_pin, message["contract_version"])
            self.server.registry.authorize_sync(sock, local_pin=local_pin, binding=binding)
        except Quarantined:
            code, status = "QUARANTINED", 503
        except (AccessDenied, ValueError):
            code, status = "FORBIDDEN", 403
        else:
            # No production provider or mutation handler in D19.
            code, status = "QUARANTINED", 503
        _reply(http, sock, status, {
            "contract_version": self.contract_version,
            "request_id": message["request_id"],
            "operation_id": message["operation_id"],
            "endpoint": message["endpoint"],
            "status": "rejected",
            "error": {"code": code, "message": "Peer request denied",
                      "retryable": False, "correlation_id": str(uuid4())},
        })


class _Server(socketserver.TCPServer):
    allow_reuse_address = False
    request_queue_size = 8

    def get_request(self):
        raw, address = super().get_request()
        try:
            raw.settimeout(REQUEST_SECONDS)
            secure = self.context.wrap_socket(raw, server_side=True)
            return secure, address
        except BaseException:
            raw.close()
            raise

    def local_pin(self):
        now = datetime.now(timezone.utc)
        if not self.leaf.not_valid_before_utc <= now < self.leaf.not_valid_after_utc:
            raise AccessDenied()
        return self.leaf.fingerprint(hashes.SHA256()).hex()

    def handle_error(self, request, client_address):
        # No exception, peer address, request, credential or secret logging.
        pass


@contextmanager
def local_listener(path, config, *, browser_port, clock=time.time, deadlines=None):
    if (type(config) is not LocalListenerConfig or type(config.port) is not int
            or not 1024 <= config.port <= 65535
            or config.port in DESKTOP_PORTS or config.port == browser_port):
        raise ValueError("Invalid local peer listener configuration")
    context = server_context(ca_file=config.ca_file, cert_file=config.cert_file,
                             key_file=config.key_file)
    leaf = x509.load_pem_x509_certificate(config.cert_file.read_bytes())
    # Configuration paths must be trusted, immutable during listener lifetime.
    with _Server((LOOPBACK, config.port), _Handler) as server:
        server.context = context
        server.leaf = leaf
        server.registry = PairingRegistry(path, admin_public_key=config.admin_public_key, clock=clock,
                                          deadlines=deadlines)
        server.validator = _validator()
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1},
                                  name="ltm-d19-local-listener", daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()
