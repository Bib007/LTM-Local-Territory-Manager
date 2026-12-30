"""Prepare the second explicitly approved group member on the existing card pair."""
from uuid import UUID, uuid5

from .assignment_sync import _capture_snapshot, _prepare_committed_exchange
from .desktop_outbox import canonical, delivery_config, digest, require, shared_group_offer
from portal.card_delivery import MAX_SYNC
from portal.peer_pairing import Binding


def prepare_shared_member_transfer(store, *, peers, connection, credential_id, witness_key):
    observed = peers.authorize_transport(connection,credential_id)
    binding = Binding(*(getattr(observed,k) for k in Binding.__dataclass_fields__)).checked()
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        offer = shared_group_offer(outbox.db,current,2)
        snapshot = _capture_snapshot(store,peers,connection,credential_id,shared_group=offer,
            owned_card_profile=True,terminal_return=True,shared_member=True)
        portal_stream,_ = delivery_config(outbox.db)
    event = snapshot["events"][-1]
    require(event["stream_sequence"] == 5 and event["event_type"] == "authorization.snapshot")
    batch = {key:current[key] for key in ("contract_version","installation_id","peer_id","security_epoch_id","stream_id")}
    batch.update(from_sequence=5,to_sequence=5,events=[event])
    body = {"batch":batch,"max_events":1,"receive_after":{"stream_id":portal_stream,"sequence":0}}
    request = canonical(dict(contract_version=binding.contract_version,installation_id=binding.desktop_id,
        peer_id=binding.portal_id,security_epoch_id=binding.epoch_id,endpoint="/v1/sync/exchange",
        request_id=event["request_id"],operation_id=event["operation_id"],
        idempotency_key=str(uuid5(UUID(event["event_id"]),"ltm-haos-shared-member")),
        occurred_at=event["occurred_at"],payload_sha256=digest(body),body=body))
    raw = canonical(snapshot)
    require(max(len(offer),len(raw),len(request)) <= MAX_SYNC)
    attempt = _prepare_committed_exchange(store,peers,connection,credential_id,request,witness_key=witness_key)
    return attempt,offer,raw,request


def send_committed_shared_member(connection, *, peers, credential_id, witness_key, deadline, _prepare=None):
    """Only on the normal authenticated card pair and within its existing lease."""
    from time import monotonic

    from .assignment_sync import _accept_committed_ack
    from .haos_card_workspace import _open_haos_desktop_card_store
    from portal.haos_card_delivery_transport import send_shared_group_reservation_frames
    from portal.haos_card_startup import _SHARED_MEMBER

    require(monotonic() < deadline)
    before = peers.authorize_transport(connection,credential_id)
    connection.settimeout(min(deadline-monotonic(),3))
    connection.sendall(_SHARED_MEMBER)
    with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                      deadline=deadline) as store:
        owned, registry, credential, authorize, compare, _ = store._haos_card_exchange
        require((owned,registry,credential) == (connection,peers,credential_id)
                and authorize() == Binding(*(getattr(before,k) for k in Binding.__dataclass_fields__)))
        if _prepare is not None:
            require(callable(_prepare))
            _prepare(store)
            authorize()
        attempt,offer,snapshot,request = prepare_shared_member_transfer(store,peers=peers,
                    connection=connection,credential_id=credential_id,witness_key=witness_key)
        response,receipt,marker = send_shared_group_reservation_frames(connection,offer=offer,
            snapshot=snapshot,request=request,authorize=authorize,compare_versions=compare,deadline=deadline)
        require(marker._pair["portal"]["revision"] == receipt["proof"]["guard_revision"])
        return _accept_committed_ack(attempt,response,receipt,recheck=authorize)
