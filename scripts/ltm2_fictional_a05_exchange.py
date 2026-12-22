"""Private, one-request A05 exchange over an already bound fictional peer socket."""
import json
from time import monotonic

import h11

from portal.access_policy import require
from portal.assignment_inbox import SyntheticInbox
from portal.card_assignments import _pack
from portal.contract_version import V2
from portal.peer_listener import _validator

ENDPOINT = b"/v1/sync/exchange"
MAX_HEADER = 4096
MAX_BODY = 128 * 1024
WINDOW = 6


def _send(sock, http, deadline, *events):
    for event in events:
        remaining = deadline - monotonic()
        require(remaining > 0)
        sock.settimeout(remaining)
        sock.sendall(http.send(event))


def _read(sock, http, expected, deadline):
    header = None
    data = bytearray()
    while True:
        remaining = deadline - monotonic()
        require(remaining > 0)
        event = http.next_event()
        if event is h11.NEED_DATA:
            sock.settimeout(remaining)
            part = sock.recv(16384)
            require(part)
            http.receive_data(part)
        elif isinstance(event, expected) and header is None:
            header = event
            require(sum(len(k) + len(v) for k, v in header.headers) <= MAX_HEADER)
        elif isinstance(event, h11.Data) and header is not None:
            data.extend(event.data)
            require(len(data) <= MAX_BODY)
        elif isinstance(event, h11.EndOfMessage) and header is not None:
            require(not event.headers and http.trailing_data == (b"", False))
            return header, bytes(data)
        else:
            require(False)


def _headers(length, authority=None):
    fields = [(b"content-type", b"application/json"), (b"content-length", str(length).encode())]
    if authority is not None:
        fields.append((b"host", authority))
    else:
        fields.append((b"cache-control", b"no-store"))
    return fields


def _validate_headers(message, payload, authority=None):
    fields = list(message.headers)
    require(0 < len(payload) <= MAX_BODY and sorted(fields) == sorted(_headers(len(payload), authority)))


def _request(raw):
    value = json.loads(raw)
    require(_pack(value) == raw and _validator(V2).is_valid(value) and
            value["endpoint"] == ENDPOINT.decode() and value["contract_version"] == V2)
    return value


def send_exchange(connection, raw, *, authority):
    """Desktop sends exact request bytes and reads a correlated A05 response."""
    request = _request(raw)
    http = h11.Connection(h11.CLIENT, max_incomplete_event_size=MAX_HEADER)
    deadline = monotonic() + WINDOW
    _send(connection, http, deadline, h11.Request(method=b"POST", target=ENDPOINT,
          headers=_headers(len(raw), authority)), h11.Data(data=raw), h11.EndOfMessage())
    header, result = _read(connection, http, h11.Response, deadline)
    require(header.status_code == 200 and header.http_version == b"1.1")
    _validate_headers(header, result)
    value = json.loads(result)
    require(_pack(value) == result and _validator(V2, definition="syncResponse").is_valid(value)
            and value["status"] == "committed" and all(value[key] == request[key]
                for key in ("contract_version", "endpoint", "request_id", "operation_id")))
    return result


def receive_exchange(connection, inbox, *, source, authority):
    """Portal writes via the real inbox; no source or witness is accepted over HTTP."""
    require(type(inbox) is SyntheticInbox and inbox.binding.contract_version == V2)
    require(inbox._fixture_marker is not None)
    http = h11.Connection(h11.SERVER, max_incomplete_event_size=MAX_HEADER)
    deadline = monotonic() + WINDOW
    header, request = _read(connection, http, h11.Request, deadline)
    require((header.method, header.target, header.http_version) == (b"POST", ENDPOINT, b"1.1"))
    _validate_headers(header, request, authority)
    _request(request)
    response = inbox.receive(request, endpoint=ENDPOINT.decode(), connection=connection, source=source)
    # This is only the exact A05 response. The separate durable receipt is not a wire header.
    _send(connection, http, deadline, h11.Response(status_code=200, headers=_headers(len(response))),
          h11.Data(data=response), h11.EndOfMessage())
