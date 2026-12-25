"""Private Desktop fetch of an addressed, completed Portal return."""
from time import monotonic
from uuid import uuid4

from assignment_sync import _capture_snapshot
from desktop_inbox import _prepare_committed_portal_poll, adopt_portal_poll, high
from desktop_outbox import (_targeted_journal_offer, canonical, delivery_config, delivery_high, digest,
                            require)
from portal.card_delivery import MAX_SYNC, NORMAL_CARD_HISTORY_LIMIT
from portal.haos_card_delivery_transport import send_reviewed_card_frames
from portal.haos_card_startup import _REVIEWED_RETURN
from portal.haos_targeted_reservation import decode_targeted_offer
from portal.peer_pairing import Binding


def _exchange_return(store, *, peers, connection, credential_id, authorize, compare_versions,
                     witness_key, deadline, record_progress=None):
    binding = authorize()
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        require(current["stream_sequence"] == delivery_high(outbox.db) == 4)
        offer = _targeted_journal_offer(outbox.db,current,2)
        portal_stream,_ = delivery_config(outbox.db)
        cursor = high(outbox.db)
    target,batch = decode_targeted_offer(offer)
    snapshot = _capture_snapshot(store,peers,connection,credential_id,targeted=offer,
                                 owned_card_profile=True,terminal_return=True)
    require(snapshot["state"] == current and (target.desktop_id,target.installation_id,target.epoch_id)
            == binding.identity()[:3])
    def unexpired():
        # This is an import of the exact committed Portal receipt, not first
        # delivery. Portal must recheck the current scoped account; Desktop
        # still verifies the original bytes, live transport and new witness.
        require(monotonic() < deadline and authorize() == binding)

    origin = batch["events"][-1]
    # Poll the whole bounded prefix until a separate Portal ACK exists.
    # Desktop verifies and deduplicates each previously adopted event.
    ids = {key:str(uuid4()) for key in ("request_id","operation_id","idempotency_key")}
    body = {"receive_after":{"stream_id":portal_stream,"sequence":0},"max_events":NORMAL_CARD_HISTORY_LIMIT}
    request = canonical(dict(installation_id=binding.desktop_id,peer_id=binding.portal_id,
        security_epoch_id=binding.epoch_id,contract_version=binding.contract_version,endpoint="/v1/sync/exchange",
        occurred_at=origin["occurred_at"],payload_sha256=digest(body),body=body,**ids))
    packed = canonical(snapshot)
    require(all(0 < len(value) <= MAX_SYNC for value in (offer,packed,request)))
    poll = _prepare_committed_portal_poll(store,peers,connection,credential_id,request,
                                          witness_key=witness_key,recheck=unexpired)
    rounds = []

    def compare():
        unexpired()
        marker = compare_versions()
        rounds.append(marker._pair["portal"]["revision"])

    response, proof = send_reviewed_card_frames(connection,offer=offer,snapshot=packed,request=request,
        authorize=unexpired,compare_versions=compare,deadline=deadline)
    require(len(rounds) == 2 and rounds[1] in (rounds[0],rounds[0]+1)
            and proof["proof"]["guard_revision"] == rounds[1])
    ack = adopt_portal_poll(poll,response,proof)
    require(ack is not None and cursor <= ack["contiguous_sequence"] <= NORMAL_CARD_HISTORY_LIMIT)
    if record_progress is not None:
        record_progress(store)
    return ack


def pull_reviewed_card_return(connection, *, peers, credential_id, witness_key, deadline):
    """Fetch one verified terminal return on an existing HAOS peer link."""
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry

    from haos_normal_desktop_issue import _record_adopted_card_progress
    from portal.haos_pair_setup import DESKTOP

    def record_progress(store):
        _record_adopted_card_progress(store,DESKTOP)

    require(type(peers) is HAOSDesktopCardPeerRegistry and monotonic() < deadline)
    before = peers.authorize_transport(connection,credential_id)
    remaining = deadline-monotonic()
    require(remaining > 0)
    connection.settimeout(min(remaining,3))
    connection.sendall(_REVIEWED_RETURN)
    with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                      deadline=deadline) as store:
        owned, registry, credential, authorize, compare, _ = store._haos_card_exchange
        require((owned,registry,credential) == (connection,peers,credential_id)
                and authorize() == Binding(*(getattr(before,k) for k in Binding.__dataclass_fields__)))
        return _exchange_return(store,peers=peers,connection=connection,credential_id=credential_id,
            authorize=authorize,compare_versions=compare,witness_key=witness_key,deadline=deadline,record_progress=record_progress)


def fetch_reviewed_card_return(*, deadline):
    """One bounded private check, not an automatic retry or a paper release."""
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange

    return _run_pending_exchange(pull_reviewed_card_return,deadline=deadline)
