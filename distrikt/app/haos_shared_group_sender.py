"""Prepare the first explicit group offer for the matched private card link."""
from .assignment_sync import _capture_snapshot
from .desktop_outbox import canonical, require
from portal.card_delivery import MAX_SYNC
from portal.haos_card_front import verify_front_only
from portal.haos_shared_reservation import decode_shared_reservation, encode_shared_group_offer
from portal.peer_pairing import Binding


def prepare_shared_group_transfer(store, *, peers, connection, credential_id):
    """Emit the exact held offer and journal snapshot, not an ACK or a publish."""
    observed = peers.authorize_transport(connection,credential_id)
    binding = Binding(*(getattr(observed,k) for k in Binding.__dataclass_fields__)).checked()
    outbox = store._desktop_outbox
    with outbox.lock:
        raw,batch = outbox.pending_shared_group_batch(binding)
        scope = decode_shared_reservation(raw)
        projection = batch["events"][1]["payload"]
        require(projection.get("ib_count",0) == 0 and not projection.get("ib_entries"))
        verify_front_only(projection["card"])
        offer = encode_shared_group_offer(scope,batch,card_pair=binding)
        snapshot = canonical(_capture_snapshot(store,peers,connection,credential_id,
            shared_group=offer,owned_card_profile=True,pending_owned_card=True))
    require(len(snapshot) <= MAX_SYNC)
    return offer,snapshot


def shared_group_request(batch, portal_stream):
    """Create the same A05 request on retry, distinct from addressed delivery."""
    from uuid import UUID, uuid5

    from .desktop_outbox import digest

    first,_,grant = batch["events"]
    body = {"batch":batch,"max_events":1,"receive_after":{"stream_id":portal_stream,"sequence":0}}
    return canonical(dict(contract_version=batch["contract_version"],installation_id=batch["installation_id"],
        peer_id=batch["peer_id"],security_epoch_id=batch["security_epoch_id"],endpoint="/v1/sync/exchange",
        request_id=first["request_id"],operation_id=first["operation_id"],
        idempotency_key=str(uuid5(UUID(grant["event_id"]),"ltm-haos-shared-group-card-offer")),
        occurred_at=grant["occurred_at"],payload_sha256=digest(body),body=body))


def prepare_shared_group_delivery(store, *, peers, connection, credential_id, witness_key):
    """Prepare a pending group exchange without changing Desktop state."""
    from .assignment_sync import _prepare_committed_exchange
    from .desktop_outbox import delivery_config
    from portal.haos_shared_reservation import decode_shared_group_offer

    offer,snapshot = prepare_shared_group_transfer(store,peers=peers,connection=connection,
                                                   credential_id=credential_id)
    observed = peers.authorize_transport(connection,credential_id)
    binding = Binding(*(getattr(observed,k) for k in Binding.__dataclass_fields__)).checked()
    _,batch = decode_shared_group_offer(offer,card_pair=binding)
    with store._desktop_outbox.lock:
        stream,_ = delivery_config(store._desktop_outbox.db)
    request = shared_group_request(batch,stream)
    attempt = _prepare_committed_exchange(store,peers,connection,credential_id,request,
                                           witness_key=witness_key,shared=offer)
    return attempt,offer,snapshot,request


def adopt_shared_group_receipt(attempt, response, receipt, *, marker, recheck):
    """Settle only the exact group receipt after both peers reobserve their guards."""
    from .assignment_sync import _SyntheticAttempt, _accept_committed_ack
    from scripts.ltm2_fictional_pair_marker import PairMarker

    require(type(attempt) is _SyntheticAttempt and attempt.targeted is None and type(attempt.shared) is bytes
            and type(marker) is PairMarker and marker._writer_role == "desktop" and callable(recheck)
            and marker._pair is not None and type(receipt) is dict and type(receipt.get("proof")) is dict
            and receipt["proof"].get("guard_revision") == marker._pair["portal"]["revision"])
    outbox = attempt.store._desktop_outbox
    with outbox.lock:
        require(outbox._fixture_marker is marker.participant("desktop")
                or getattr(outbox,"_haos_card_marker_observation",None) == (marker,outbox._fixture_marker))
        state = outbox.verify()
        require(marker.participant("desktop")("verify",None,state) is True)
        return _accept_committed_ack(attempt,response,receipt,recheck=recheck)


def send_committed_shared_group(connection, *, peers, credential_id, witness_key, deadline, _prepare=None):
    """Existing private HAOS card link only, with no automatic reconnect."""
    from time import monotonic

    from .haos_card_workspace import _open_haos_desktop_card_store
    from portal.haos_card_delivery_transport import send_shared_group_reservation_frames
    from portal.haos_card_startup import _REVIEWED_GROUP
    from portal.haos_peer_transport import _read

    require(monotonic() < deadline)
    before = peers.authorize_transport(connection,credential_id)
    connection.settimeout(min(deadline-monotonic(),3))
    connection.sendall(_REVIEWED_GROUP)
    with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                      deadline=deadline) as store:
        owned, registry, credential, authorize, compare, _ = store._haos_card_exchange
        require((owned,registry,credential) == (connection,peers,credential_id)
                and authorize() == Binding(*(getattr(before,k) for k in Binding.__dataclass_fields__)))
        # Old guarded Portal schemas do not admit shared reservations.
        # Prove matched readiness before the operator's physical hold is stored.
        require(_read(connection,1,deadline) == b"1")
        authorize()
        if _prepare is not None:
            require(callable(_prepare))
            _prepare(store)
            authorize()
        attempt,offer,snapshot,request = prepare_shared_group_delivery(store,
                    peers=peers,connection=connection,credential_id=credential_id,witness_key=witness_key)
        response,receipt,marker = send_shared_group_reservation_frames(connection,offer=offer,
            snapshot=snapshot,request=request,authorize=authorize,compare_versions=compare,deadline=deadline)
        return adopt_shared_group_receipt(attempt,response,receipt,marker=marker,recheck=authorize)

def check_empty_shared_group_pair(connection, *, peers, credential_id, witness_key, deadline):
    """Check readiness for a first group operation without touching either profile."""
    from time import monotonic

    from .desktop_outbox import delivery_high
    from .haos_card_workspace import _open_haos_desktop_card_store
    from portal.haos_card_startup import _GROUP_CAPABILITY
    from portal.haos_peer_transport import _read

    require(monotonic() < deadline)
    before = peers.authorize_transport(connection,credential_id)
    connection.settimeout(min(deadline-monotonic(),3))
    connection.sendall(_GROUP_CAPABILITY)
    with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                      deadline=deadline) as store:
        owned, registry, credential, authorize, _, _ = store._haos_card_exchange
        require((owned,registry,credential) == (connection,peers,credential_id)
                and authorize() == Binding(*(getattr(before,k) for k in Binding.__dataclass_fields__)))
        current = store._desktop_outbox.verify()
        require(current["stream_sequence"] == delivery_high(store.db) == 0
                and _read(connection,1,deadline) == b"1")
        authorize()
    return True
