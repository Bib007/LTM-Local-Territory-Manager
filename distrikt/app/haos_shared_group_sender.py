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
