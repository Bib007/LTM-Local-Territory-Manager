"""Private, one-request A05 exchange over an already bound fictional peer socket."""
from base64 import b64encode
from hashlib import sha256
import hmac
import json
import os
from time import monotonic

import h11

from distrikt.app.assignment_sync import capture_synthetic_snapshot
from distrikt.app.desktop_outbox import delivery_config
from portal.access_policy import require
from portal.assignment_inbox import SyntheticInbox, _mark, _read_guard
from portal.card_assignments import _pack
from portal.contract_version import V2
from portal.fixtures import fixture_id
from portal.peer_listener import _validator
from portal.storage import _slot_lock
from scripts.ltm2_fictional_pair_marker import PairMarker
from scripts.ltm2_fictional_sync_witness import CommittedSource

ENDPOINT = b"/v1/sync/exchange"
MAX_HEADER = 4096
MAX_BODY = 128 * 1024
WINDOW = 6
BETA_ACTOR = (fixture_id("account", 1), fixture_id("publisher", 1))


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


def _beta_actor_tag(key, value):
    require(type(key) is bytes and len(key) == 32)
    return hmac.digest(key, _pack(["ltm-fictional-existing-channel-actor-1", BETA_ACTOR, value]), "sha256").hex()


def capture_first_offer(store, peer_store, connection, credential_id, *, beta_receipt_key=None):
    """Provide Desktop's committed prefix to the private off-wire handoff."""
    snapshot = capture_synthetic_snapshot(store, peer_store, connection, credential_id)
    require(not any(snapshot[key] for key in ("inbound", "ib_decisions", "ib_updates", "directory_admin")))
    require(snapshot["state"]["stream_sequence"] == 3)
    offer = {key: snapshot[key] for key in ("state", "events")}
    if beta_receipt_key is not None:
        outbox = store._desktop_outbox
        with outbox.lock:
            require(outbox.active is None and not outbox.db.in_transaction and outbox.verify() == snapshot["state"])
            _, key_hash = delivery_config(outbox.db)
            require(type(beta_receipt_key) is bytes and len(beta_receipt_key) == 32
                    and hmac.compare_digest(sha256(beta_receipt_key).hexdigest(), key_hash))
            mappings = [tuple(row) for row in outbox.db.execute(
                "SELECT account_id,publisher_id FROM main.d20_accounts LIMIT 2")]
            require(mappings == [BETA_ACTOR])
            offer["beta_actor_tag"] = _beta_actor_tag(beta_receipt_key, offer)
        peer_store.authorize_transport(connection, credential_id)
    raw = _pack(offer)
    require(len(raw) <= MAX_BODY)
    return raw


def receive_exchange(connection, inbox, *, source=None, committed_offer=None, marker=None,
                     original_offer=None, offer_observer=None, authority, allow_beta_actor=False,
                     resume_terminal_return=False):
    """Portal writes via its inbox, never trusting a proof in the HTTP request."""
    require(type(allow_beta_actor) is bool and type(inbox) is SyntheticInbox and inbox.binding.contract_version == V2)
    require(inbox._fixture_marker is not None and type(resume_terminal_return) is bool)
    if resume_terminal_return:
        require(allow_beta_actor and committed_offer is not None and original_offer is None and offer_observer is None)
    if committed_offer is None:
        require(type(source) is CommittedSource and marker is None
                and original_offer is None and offer_observer is None)
    else:
        require(source is None and type(marker) is PairMarker
                and inbox._fixture_marker is marker.participant("portal"))
        inbox._live_transport(connection)
    start = inbox.registry.clock()
    window = inbox.registry.deadlines.capture(start, int(start) + 60)
    http = h11.Connection(h11.SERVER, max_incomplete_event_size=MAX_HEADER)
    deadline = monotonic() + WINDOW
    header, request = _read(connection, http, h11.Request, deadline)
    require((header.method, header.target, header.http_version) == (b"POST", ENDPOINT, b"1.1"))
    _validate_headers(header, request, authority)
    message = _request(request)
    if committed_offer is None:
        response = inbox.receive(request, endpoint=ENDPOINT.decode(), connection=connection, source=source)
    else:
        if resume_terminal_return:
            require(set(message["body"]) == {"receive_after", "max_events"}
                    and message["body"]["receive_after"] == {"stream_id": inbox.portal_stream, "sequence": 0}
                    and message["body"]["max_events"] >= 2)
            offer = _decode_offer(committed_offer, inbox, window, allow_beta_actor=True)
        elif original_offer is None:
            offer = _first_offer(committed_offer, inbox, message, window, allow_beta_actor=allow_beta_actor)
        else:
            require(offer_observer is None and "batch" not in message["body"]
                    and "ack" not in message["body"])
            offer = _reopen_offer(committed_offer, inbox, original_offer, allow_beta_actor=allow_beta_actor)
        with marker.desktop_offer(offer.snapshot["state"]):
            if resume_terminal_return:
                expected_return = _verify_terminal_return(inbox, offer)
            response = inbox.receive(request, endpoint=ENDPOINT.decode(), connection=connection, source=offer)
            if resume_terminal_return:
                require(json.loads(response).get("result", {}).get("batch", {}).get("events") == expected_return)
        if offer_observer is not None:
            offer_observer(offer)
    # This is only the exact A05 response. The separate durable receipt is not a wire header.
    _send(connection, http, deadline, h11.Response(status_code=200, headers=_headers(len(response))),
          h11.Data(data=response), h11.EndOfMessage())
    return request, response


def _verify_terminal_return(inbox, offer):
    """Recover only the exact already durable D21 claim and return, not a browser lease."""
    with _slot_lock(inbox.path.parent), inbox._db() as db:
        require(not os.path.lexists(inbox.pending))
        mark = _read_guard(inbox.guard)
        require(mark == _mark(db) and mark["state"]["watermark"] == 3
                and inbox._identity(db, mark["state"]) == 2)
        inbox._independent_fixture_marker("verify", None, mark)
        receipts = db.execute("SELECT event_id,envelope_sha256 FROM c16_receipts ORDER BY event_id").fetchall()
        require(receipts == sorted((event["event_id"], sha256(_pack(event)).hexdigest())
                                   for event in offer.snapshot["events"]))
        rows = db.execute("SELECT o.envelope FROM events e JOIN c64_outbox o ON o.event_id=e.event_id "
                          "WHERE e.stream_id=? ORDER BY e.stream_sequence", (inbox.portal_stream,)).fetchall()
        require(len(rows) == 2)
        claim, returned = (json.loads(row[0]) for row in rows)
        require((claim["event_type"], returned["event_type"]) == ("digital.claim", "digital.return"))
        first, last = claim["payload"], returned["payload"]
        card = offer.snapshot["events"][1]["payload"]
        require(all(first[k] == last[k] == card[k] for k in ("card_id", "generation"))
                and first["loan_id"] == last["loan_id"]
                and (first["account_id"], first["publisher_id"]) == BETA_ACTOR)
        return [claim, returned]


def _first_offer(raw, inbox, request, window, *, allow_beta_actor=False):
    """Reconstruct only the first fictional offer from off-wire committed evidence.

    The caller must supply bytes from the Desktop journal, not an HTTP field.
    The independent pointer authenticates the state, whose journal hash binds
    the three events. Derive ownership, do not accept it from the caller.
    """
    offer = _decode_offer(raw, inbox, window, allow_beta_actor=allow_beta_actor)
    batch = request["body"].get("batch")
    require(batch is not None and batch["from_sequence"] == 1 and batch["to_sequence"] == 3
            and batch["events"] == offer.snapshot["events"])
    return offer


def _reopen_offer(raw, inbox, original, *, allow_beta_actor=False):
    """No Desktop state refresh extends the original Portal authorization."""
    require(type(original) is CommittedSource and original._registry.path == inbox.registry.path
            and original._registry.deadlines is inbox.registry.deadlines
            and original.binding == inbox.binding and original.credential_id == inbox.credential_id
            and original.desktop_stream == inbox.desktop_stream and original.portal_stream == inbox.portal_stream)
    original.check()
    offer = _decode_offer(raw, inbox, original.window, allow_beta_actor=allow_beta_actor)
    require(offer._accounts == original._accounts and offer.snapshot["events"] == original.snapshot["events"]
            and offer.snapshot["state"]["guard_revision"] >= original.snapshot["state"]["guard_revision"])
    return offer


def _decode_offer(raw, inbox, window, *, allow_beta_actor=False):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BODY)
    fictional_ib = inbox._synthetic_ib_enabled
    require(not fictional_ib or (allow_beta_actor and inbox._haos_fictional_slot))
    value = json.loads(raw)
    require(type(value) is dict and _pack(value) == raw)
    accounts = ()
    if allow_beta_actor:
        require(set(value) == {"state", "events", "beta_actor_tag"})
        tag = value.pop("beta_actor_tag")
        require(type(tag) is str and len(tag) == 64 and all(c in "0123456789abcdef" for c in tag) and
                hmac.compare_digest(tag, _beta_actor_tag(inbox._witness_key, value)))
        accounts = (BETA_ACTOR,)
    else:
        require(set(value) == {"state", "events"})
    state, events = value["state"], value["events"]
    require(type(state) is dict and type(events) is list and len(events) == 3)
    require([event["event_type"] for event in events] ==
            ["reservation.freeze", "card.projection.upsert", "reservation.grant"])
    _, projection, _ = (event["payload"] for event in events)
    material = projection["card"]
    base = material["base"]
    require(base["name"].startswith("TEST-D21-") and base["area"] == ""
            and base["boundary_simplified"] == [[[0,0],[0,1],[1,1],[0,0]]])
    if fictional_ib:
        from portal.haos_fictional_ib import check_projection
        check_projection(projection)
    else:
        require(not ({"ib_entries", "ib_count"} & projection.keys())
                and material["addresses"] == material["street_lines"] == []
                and material["s12_front"]["content_b64"] == b64encode(b"%PDF-fixture").decode())
    snapshot = dict(state=state, events=events,
        cards=[[projection["card_id"], "reserved", projection["card_revision"],
                projection["projection_revision"]]],
        credential_id=inbox.credential_id, desktop_pin=inbox.binding.desktop_pin,
        portal_pin=inbox.binding.portal_pin)
    return CommittedSource(snapshot, window, registry=inbox.registry, binding=inbox.binding,
        credential_id=inbox.credential_id, desktop_stream=inbox.desktop_stream,
        portal_stream=inbox.portal_stream, accounts=accounts, ib_enabled=fictional_ib)
