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


def capture_first_targeted_source(store, peer_store, connection, credential_id, offer, *, receipt_key):
    """Export a synthetic journal prefix with the marker's exact recipient digest."""
    from portal.haos_targeted_reservation import decode_targeted_offer, encode_recipient_binding

    recipient, batch = decode_targeted_offer(offer)
    snapshot = capture_synthetic_snapshot(store,peer_store,connection,credential_id,targeted=offer)
    require(not any(snapshot[key] for key in ("inbound","ib_decisions","ib_updates","directory_admin"))
            and snapshot["events"] == batch["events"] and (batch["from_sequence"],batch["to_sequence"]) == (1,3)
            and snapshot["state"]["targeted_tail_sha256"] ==
                sha256(encode_recipient_binding(recipient)).hexdigest())
    outbox = store._desktop_outbox
    with outbox.lock:
        require(outbox.active is None and not outbox.db.in_transaction and outbox.verify() == snapshot["state"])
        _, key_hash = delivery_config(outbox.db)
        require(type(receipt_key) is bytes and len(receipt_key) == 32
                and hmac.compare_digest(sha256(receipt_key).hexdigest(),key_hash))
        mappings = [tuple(row) for row in outbox.db.execute(
            "SELECT account_id,publisher_id FROM main.d20_accounts LIMIT 2")]
        require(mappings == [BETA_ACTOR] and (recipient.account_id,recipient.publisher_id) == BETA_ACTOR)
    peer_store.authorize_transport(connection,credential_id)
    value = {name:snapshot[name] for name in ("state","events")}
    value["beta_actor_tag"] = _beta_actor_tag(receipt_key,value)
    raw = _pack(value)
    require(len(raw) <= MAX_BODY)
    return raw


def verified_first_targeted_source(raw,offer,inbox,*,browser=False):
    """Check correspondence; the caller must pin the result against G41."""
    from portal.haos_targeted_reservation import decode_targeted_offer, encode_recipient_binding

    require(type(browser) is bool)
    start = inbox.registry.clock()
    window = inbox.registry.deadlines.capture(start,int(start)+(5 if browser else 60))
    source = _decode_offer(raw,inbox,window,allow_beta_actor=True)
    recipient,batch = decode_targeted_offer(offer)
    require((recipient.account_id,recipient.publisher_id) == BETA_ACTOR
            and (batch["from_sequence"],batch["to_sequence"]) == (1,3)
            and batch["events"] == source.snapshot["events"]
            and source.snapshot["state"].get("targeted_tail_sha256") ==
                sha256(encode_recipient_binding(recipient)).hexdigest())
    return source, recipient, batch["events"][-1]["payload"]



def _first_owned_account_snapshot(raw, account_scope):
    """Only the committed first administrator authorization of the live account."""
    from portal.haos_owned_card_revision import first_card_authorization_revision
    from portal.haos_peer_transport import VerifiedDesktopScope

    require(type(account_scope) is VerifiedDesktopScope and account_scope.enabled is True
            and account_scope.invitation is None and account_scope.binding is not None
            and type(raw) is bytes and 0 < len(raw) <= MAX_BODY)
    snapshot = json.loads(raw)
    require(type(snapshot) is dict and _pack(snapshot) == raw and snapshot.keys() == {
        "state","events","cards","credential_id","desktop_pin","portal_pin",
        "inbound","ib_decisions","ib_updates","directory_admin"})
    require(snapshot["inbound"] == snapshot["ib_decisions"] == [] and snapshot["ib_updates"] == {}
            and type(snapshot["events"]) is list and len(snapshot["events"]) == 1
            and snapshot["state"]["stream_sequence"] == 1
            and snapshot["state"].get("targeted_tail_sha256") == "0"*64)
    account = (account_scope.account_id,account_scope.publisher_id,account_scope.group_id,
               first_card_authorization_revision(account_scope.revision))
    event, = snapshot["events"]
    body = event["payload"]
    require(event["event_type"] == "authorization.snapshot" and event["stream_sequence"] == 1
            and body["enabled"] is True and body["role"] == "publisher"
            and snapshot["directory_admin"] == [event["event_id"]]
            and (body["account_id"],body["publisher_id"],body["group_id"],body["auth_revision"]) == account)
    binding = account_scope.binding.checked()
    require((account_scope.installation_id,account_scope.epoch_id) == (binding.portal_id,binding.epoch_id))
    state = snapshot["state"]
    require((state["installation_id"],state["peer_id"],state["security_epoch_id"],
             snapshot["desktop_pin"],snapshot["portal_pin"]) ==
            (*binding.identity()[:3],binding.desktop_pin,binding.portal_pin))
    # Do not transfer a projection or reservation with the account.
    rows = snapshot["cards"]
    require(type(rows) is list and len(rows) <= 1
            and all(type(row) is list and row[1:] == ["desktop",1,0] for row in rows))
    return snapshot,event


def capture_first_owned_account(store, peer_store, connection, credential_id, *, account_scope):
    """Read the actual committed D66 prefix, not live settings or browser input."""
    raw = _pack(capture_synthetic_snapshot(store,peer_store,connection,credential_id))
    _first_owned_account_snapshot(raw,account_scope)
    return raw



def first_owned_account_request(raw, *, account_scope, binding, portal_stream):
    """Build the exact first A05 request from the bound journal, not UI input."""
    from scripts.ltm2_v2_peer_process_probe import _message

    snapshot,event = _first_owned_account_snapshot(raw,account_scope)
    state = snapshot["state"]
    require((state["installation_id"],state["peer_id"],state["security_epoch_id"],state["contract_version"])
            == binding.identity())
    batch = {key:state[key] for key in ("contract_version","installation_id","peer_id","security_epoch_id","stream_id")}
    batch.update(from_sequence=1,to_sequence=1,events=[event])
    body = {"receive_after":{"stream_id":portal_stream,"sequence":0},"max_events":1,"batch":batch}
    result = _pack(dict(_message(binding,snapshot,portal_stream),endpoint=ENDPOINT.decode(),body=body,
                        payload_sha256=sha256(_pack(body)).hexdigest()))
    _request(result)
    return result


def _check_first_owned_account_request(message, source, event):
    """Deny extra events, acknowledgements or polls before the inbox is called."""
    require(event == source.snapshot["events"][0])
    state = source.snapshot["state"]
    batch = {key:state[key] for key in ("contract_version","installation_id","peer_id","security_epoch_id","stream_id")}
    batch.update(from_sequence=1,to_sequence=1,events=[event])
    require(message["body"] == {"receive_after":{"stream_id":source.portal_stream,"sequence":0},
                                "max_events":1,"batch":batch})

def verified_first_owned_account_source(raw, inbox, *, account_scope):
    """Receiver still must verify the independent marker before applying."""
    require(type(inbox) is SyntheticInbox and not inbox._synthetic_ib_enabled)
    snapshot,event = _first_owned_account_snapshot(raw,account_scope)
    start = inbox.registry.clock()
    window = inbox.registry.deadlines.capture(start,int(start)+5)
    source = CommittedSource(snapshot,window,registry=inbox.registry,binding=inbox.binding,
        credential_id=inbox.credential_id,desktop_stream=inbox.desktop_stream,portal_stream=inbox.portal_stream,
        accounts=((account_scope.account_id,account_scope.publisher_id),),ib_enabled=False)
    return source,event

def verified_owned_targeted_source(raw, offer, inbox, *, account_scope, pending_delivery=False):
    """Match the signed-in person to a separately verified one-card D21 prefix.

    The caller must verify the card revisions against G41 and prove the
    D66 receipt on the same connection before serving it. During initial
    adoption that receipt is at watermark 1; a read requires watermark 4.
    """
    from portal.haos_owned_card_material import OWNED_CARD_NAME, OWNED_CARD_NUMBER, OWNED_FRONT
    from portal.haos_owned_card_revision import first_card_authorization_revision
    from portal.haos_peer_transport import VerifiedDesktopScope
    from portal.haos_targeted_reservation import decode_targeted_offer,encode_recipient_binding

    require(type(pending_delivery) is bool and type(account_scope) is VerifiedDesktopScope
            and account_scope.enabled is True and account_scope.invitation is None
            and account_scope.binding is not None
            and (pending_delivery or inbox._haos_fictional_slot) and not inbox._synthetic_ib_enabled
            and callable(inbox._trusted_recipient)
            and (account_scope.binding.identity()[:3],account_scope.binding.desktop_pin,
                 account_scope.binding.portal_pin) == (
                    inbox.binding.identity()[:3],inbox.binding.desktop_pin,inbox.binding.portal_pin))
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BODY)
    snapshot = json.loads(raw)
    require(type(snapshot) is dict and _pack(snapshot) == raw and snapshot.keys() == {
        "state","events","cards","credential_id","desktop_pin","portal_pin",
        "inbound","ib_decisions","ib_updates","directory_admin","directory_delivery_commit"})
    require(snapshot["inbound"] == snapshot["ib_decisions"] == [] and snapshot["ib_updates"] == {})
    recipient,batch = decode_targeted_offer(offer)
    account = (account_scope.account_id,account_scope.publisher_id,account_scope.group_id,
               first_card_authorization_revision(account_scope.revision))
    recipient.match_current_scope(account_scope,card_pair=inbox.binding,witnessed_card_revision=account[3])
    require((batch["from_sequence"],batch["to_sequence"]) == (2,4)
            and type(snapshot["events"]) is list and len(snapshot["events"]) == 4
            and snapshot["events"][1:] == batch["events"]
            and snapshot["state"]["targeted_tail_sha256"] == sha256(encode_recipient_binding(recipient)).hexdigest())
    event = snapshot["events"][0]
    body = event["payload"]
    require(event["event_type"] == "authorization.snapshot" and body["enabled"] is True
            and body["role"] == "publisher" and snapshot["directory_admin"] == [event["event_id"]]
            and (body["account_id"],body["publisher_id"],body["group_id"],body["auth_revision"]) == account)
    card = batch["events"][1]["payload"]["card"]
    base = card["base"]
    require((base["name"],base["number"]) == (OWNED_CARD_NAME,OWNED_CARD_NUMBER) and base["area"] == ""
            and base["boundary_simplified"] == [[[0,0],[0,1],[1,1],[0,0]]]
            and card["addresses"] == card["street_lines"] == []
            and card["s12_front"]["content_b64"] == b64encode(OWNED_FRONT).decode()
            and snapshot["cards"] == [[recipient.card_id,"reserved",recipient.card_revision,recipient.projection_revision]])
    start = inbox.registry.clock()
    window = inbox.registry.deadlines.capture(start,int(start)+5)
    source = CommittedSource(snapshot,window,registry=inbox.registry,binding=inbox.binding,
        credential_id=inbox.credential_id,desktop_stream=inbox.desktop_stream,portal_stream=inbox.portal_stream,
        accounts=(account[:2],),ib_enabled=False,owned_front=True)
    return source,recipient,batch["events"][-1]["payload"],event



def owned_targeted_request(offer, *, binding, portal_stream, snapshot):
    """Only the A05 request for the already captured targeted prefix 2..4."""
    from portal.haos_targeted_reservation import decode_targeted_offer
    from scripts.ltm2_v2_peer_process_probe import _message

    _,batch = decode_targeted_offer(offer)
    require((batch["from_sequence"],batch["to_sequence"]) == (2,4)
            and tuple(batch[key] for key in ("installation_id","peer_id","security_epoch_id","contract_version"))
                == binding.identity())
    body = {"receive_after":{"stream_id":portal_stream,"sequence":0},"max_events":1,"batch":batch}
    result = _pack(dict(_message(binding,snapshot,portal_stream),
                    endpoint=ENDPOINT.decode(),body=body,payload_sha256=sha256(_pack(body)).hexdigest()))
    _request(result)
    return result

def receive_exchange(connection, inbox, *, source=None, committed_offer=None, marker=None,
                     original_offer=None, offer_observer=None, authority, allow_beta_actor=False,
                     resume_terminal_return=False, targeted_offer=None, targeted_return=False,
                     first_owned_account=None, owned_return_scope=None):
    """Portal writes via its inbox, never trusting authority from the HTTP request."""
    if targeted_offer is not None:
        # Only the separately bound private exchange can supply this frame.
        # An application-owned source/recipient provider is still required.
        from portal.haos_targeted_reservation import decode_targeted_offer

        require(committed_offer is None and not allow_beta_actor and not resume_terminal_return)
        decode_targeted_offer(targeted_offer)
    require(type(allow_beta_actor) is bool and type(inbox) is SyntheticInbox and inbox.binding.contract_version == V2)
    require(inbox._fixture_marker is not None and type(resume_terminal_return) is bool)
    require(type(targeted_return) is bool)
    if owned_return_scope is not None:
        from portal.haos_peer_transport import VerifiedDesktopScope

        require(targeted_return and type(owned_return_scope) is VerifiedDesktopScope
                and owned_return_scope.enabled is True and not inbox._synthetic_ib_enabled)
    if targeted_return:
        require(committed_offer is None and not resume_terminal_return and targeted_offer is None
                and callable(inbox._trusted_recipient))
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
    if first_owned_account is not None:
        require(committed_offer is None and type(source) is CommittedSource
                and targeted_offer is None and not targeted_return and not allow_beta_actor
                and not inbox._synthetic_ib_enabled)
        _check_first_owned_account_request(message,source,first_owned_account)
    if committed_offer is None:
        if targeted_offer is None:
            if targeted_return:
                require(set(message["body"]) == {"receive_after","max_events"}
                        and message["body"]["receive_after"] == {"stream_id":inbox.portal_stream,"sequence":0}
                        and message["body"]["max_events"] >= 2)
                expected_return = _verify_terminal_return(inbox,source,owned_scope=owned_return_scope)
            response = inbox.receive(request, endpoint=ENDPOINT.decode(), connection=connection, source=source)
            if targeted_return:
                require(json.loads(response).get("result",{}).get("batch",{}).get("events") == expected_return)
        else:
            response = inbox.receive_targeted(request, targeted_offer, connection=connection, source=source)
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


def _verify_terminal_return(inbox, offer, *, owned_scope=None, normal_review_history=False,
                            include_verified_surrender=False, release_source=False):
    """Recover only the exact already durable D21 claim and return, not a browser lease."""
    from portal.haos_shared_card_source import SharedCardSource
    from portal.haos_shared_card_intake import SharedCardIntake

    from portal.card_delivery import NORMAL_CARD_HISTORY_LIMIT

    require(type(normal_review_history) is bool and (not normal_review_history or owned_scope is not None))
    require(type(include_verified_surrender) is bool and (not include_verified_surrender or normal_review_history))
    require(type(release_source) is bool and (not release_source or include_verified_surrender))
    events = offer.snapshot["events"]
    count = 4 if owned_scope is not None else 3
    if getattr(offer,"opening_account_sequence",1)==2:
        from portal.haos_card_source import ReviewedCardSource
        require(type(offer) is ReviewedCardSource and normal_review_history)
        count=5
    if type(offer) is SharedCardSource:
        require(type(inbox) is SharedCardIntake and owned_scope is not None
                and offer.history_watermark in (4,5))
        offer.group.match_live_group(owned_scope,card_pair=inbox.binding)
        count = offer.history_watermark
    require(len(events)==count+int(release_source))
    if release_source:
        require(owned_scope is not None and type(offer) is not SharedCardSource
                and events[-1]["event_type"]=="reservation.release")
    with _slot_lock(inbox.path.parent), inbox._db() as db:
        require(not os.path.lexists(inbox.pending))
        mark = _read_guard(inbox.guard)
        require(mark==_mark(db) and mark["state"]["watermark"] in ((count,count+1) if release_source else (count,)))
        portal_high = inbox._identity(db, mark["state"])
        require(2 <= portal_high <= NORMAL_CARD_HISTORY_LIMIT if normal_review_history else portal_high == 2)
        inbox._independent_fixture_marker("verify", None, mark)
        for event in events[:mark["state"]["watermark"]]:
            receipt = inbox._desktop_receipt(db,event["stream_sequence"])
            require(receipt is not None and receipt[:2] == (event["event_id"],sha256(_pack(event)).hexdigest()))
        rows = db.execute("SELECT o.envelope FROM events e JOIN c64_outbox o ON o.event_id=e.event_id "
                          "WHERE e.stream_id=? ORDER BY e.stream_sequence", (inbox.portal_stream,)).fetchall()
        if normal_review_history:
            require(len(rows) == portal_high)
            projection, = (event["payload"] for event in events if event["event_type"] == "card.projection.upsert")
            history = [json.loads(row[0]) for row in rows]
            actor = (owned_scope.account_id,owned_scope.publisher_id)
            if include_verified_surrender and history[-1]["event_type"] == "reservation.surrender":
                # Retrieve the original accepted D24 ACK, never a request
                # cursor or a caller-provided approximation of the receipt.
                ack = inbox._accepted_acks(db).get(len(history)-1)
                verify_normal_card_surrender(history,projection,actor=actor,accepted_ack=ack)
                closure = db.execute("""SELECT proof_event_id,proof_kind,surrender_ack
                    FROM c64_closures WHERE card_id=? AND generation=?""",
                    (projection["card_id"], projection["generation"])).fetchone()
                require(closure == (history[-1]["event_id"],"surrender",_pack(ack)))
            else:
                _verify_normal_card_progress(history,projection,actor=actor)
            return history
        require(len(rows) == 2)
        claim, returned = (json.loads(row[0]) for row in rows)
        require((claim["event_type"], returned["event_type"]) == ("digital.claim", "digital.return"))
        first, last = claim["payload"], returned["payload"]
        card, = (event["payload"] for event in events if event["event_type"] == "card.projection.upsert")
        actor = BETA_ACTOR if owned_scope is None else (owned_scope.account_id,owned_scope.publisher_id)
        require(all(first[k] == last[k] == card[k] for k in ("card_id", "generation"))
                and first["loan_id"] == last["loan_id"] and (first["account_id"], first["publisher_id"]) == actor)
        return [claim, returned]


def _verify_normal_card_progress(history, projection, *, actor):
    """Match one D21 claim and its ordered retains/return to the exact offer."""
    from portal.card_delivery import NORMAL_CARD_HISTORY_LIMIT

    require(type(history) is list and 2 <= len(history) <= NORMAL_CARD_HISTORY_LIMIT)
    first = history[0]["payload"]
    require(history[0]["event_type"] == "digital.claim" and history[0]["stream_sequence"] == 1
            and (first["card_id"],first["generation"]) == (projection["card_id"],projection["generation"])
            and (first["account_id"],first["publisher_id"]) == actor
            and first["loan_revision"] == first["cycle_revision"] == 1)
    for count,event in enumerate(history[1:],1):
        payload,kind = event["payload"],event["event_type"]
        require(kind in ("digital.retain","digital.return") and event["stream_sequence"] == count + 1
                and (payload["card_id"],payload["generation"],payload["loan_id"])
                    == (first["card_id"],first["generation"],first["loan_id"])
                and payload["expected_loan_revision"] == payload["expected_cycle_revision"] == count)
        if kind == "digital.retain":
            require(payload["next_cycle_revision"] == count + 1)
        else:
            require(kind == "digital.return" and count == len(history)-1)


def verify_normal_card_surrender(history, projection, *, actor, accepted_ack):
    """Verify terminal custody history after the receiver found its accepted ACK.

    This is not an ACK verifier or release permission. The guarded receiver
    must still compare the live witness and the saved closure before export.
    """
    from portal.card_delivery import NORMAL_CARD_HISTORY_LIMIT
    from portal.access_policy import uuid

    require(type(history) is list and 3<=len(history)<=NORMAL_CARD_HISTORY_LIMIT
            and type(accepted_ack) is dict and accepted_ack.keys()=={
                "stream_id","security_epoch_id","contiguous_sequence","committed_watermark","commit_id"})
    claim_to_return,surrender = history[:-1],history[-1]
    _verify_normal_card_progress(claim_to_return,projection,actor=actor)
    returned=claim_to_return[-1]
    sequence=len(claim_to_return)
    require(returned["event_type"]=="digital.return" and surrender["event_type"]=="reservation.surrender"
            and type(surrender["stream_sequence"]) is int and surrender["stream_sequence"]==sequence+1
            and type(accepted_ack["contiguous_sequence"]) is int
            and type(accepted_ack["committed_watermark"]) is int
            and accepted_ack["contiguous_sequence"]==accepted_ack["committed_watermark"]==sequence
            and returned["stream_id"]==surrender["stream_id"]==uuid(accepted_ack["stream_id"])
            and returned["security_epoch_id"]==surrender["security_epoch_id"]==uuid(accepted_ack["security_epoch_id"]))
    proof=surrender["payload"]
    require(type(proof) is dict and proof.keys()=={"card_id","generation","handover_id",
                "closing_stream_id","closing_watermark","closing_commit_id","tombstone"}
            and all(proof[k]==projection[k] for k in ("card_id","generation","handover_id"))
            and type(proof["closing_watermark"]) is int and proof["closing_watermark"]==sequence
            and proof["tombstone"] is True and proof["closing_stream_id"]==accepted_ack["stream_id"]
            and proof["closing_commit_id"]==uuid(accepted_ack["commit_id"]))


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
