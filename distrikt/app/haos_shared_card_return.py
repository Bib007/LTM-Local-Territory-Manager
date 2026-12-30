"""Fetch the witnessed terminal return for one acknowledged shared HAOS card."""
from time import monotonic
from uuid import uuid4

from .assignment_sync import _capture_snapshot
from .desktop_inbox import _prepare_committed_portal_poll, adopt_portal_poll, high
from .desktop_outbox import canonical, checked_uuid, delivery_config, delivery_high, digest, require, shared_group_offer
from portal.haos_card_delivery_transport import _frame, send_shared_group_reservation_frames
from portal.peer_pairing import Binding
from portal.card_delivery import NORMAL_CARD_HISTORY_LIMIT


def _exchange_shared_return(store, *, peers, connection, credential_id, account_id, authorize,
                            compare_versions, witness_key, deadline, record_progress=None):
    binding = authorize()
    checked_uuid(account_id)
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        require(current["stream_sequence"] == delivery_high(outbox.db) and current["stream_sequence"] in (4,5))
        require(outbox.db.execute("SELECT 1 FROM main.d20_accounts WHERE account_id=?",(account_id,)).fetchone()
                is not None)
        offer = shared_group_offer(outbox.db,current,2)
        portal_stream,_ = delivery_config(outbox.db)
        cursor = high(outbox.db)
        snapshot = _capture_snapshot(store,peers,connection,credential_id,shared_group=offer,
                                     owned_card_profile=True,terminal_return=True)
    require(snapshot["state"] == current)
    origin = snapshot["events"][3]
    # Poll the whole bounded prefix until a separate Portal ACK exists.
    # Desktop verifies and deduplicates each previously adopted event.
    ids = {key:str(uuid4()) for key in ("request_id","operation_id","idempotency_key")}
    body = {"receive_after":{"stream_id":portal_stream,"sequence":0},"max_events":NORMAL_CARD_HISTORY_LIMIT}
    request = canonical(dict(installation_id=binding.desktop_id,peer_id=binding.portal_id,
        security_epoch_id=binding.epoch_id,contract_version=binding.contract_version,endpoint="/v1/sync/exchange",
        occurred_at=origin["occurred_at"],payload_sha256=digest(body),body=body,**ids))

    def recheck():
        require(monotonic() < deadline and authorize() == binding)

    poll = _prepare_committed_portal_poll(store,peers,connection,credential_id,request,
                witness_key=witness_key,recheck=recheck)
    _frame(connection,b"U",36,deadline,account_id.encode("ascii"))
    response,proof,marker = send_shared_group_reservation_frames(connection,offer=offer,
        snapshot=canonical(snapshot),request=request,authorize=recheck,
        compare_versions=compare_versions,deadline=deadline)
    require(proof["proof"]["guard_revision"] == marker._pair["portal"]["revision"])
    ack = adopt_portal_poll(poll,response,proof)
    require(ack is not None and cursor <= ack["contiguous_sequence"] <= NORMAL_CARD_HISTORY_LIMIT)
    if record_progress is not None:
        record_progress(store)
    return ack


def fetch_shared_group_return(account_id, *, deadline):
    from .haos_card_workspace import _open_haos_desktop_card_store
    from .haos_reviewed_card_sender import _run_pending_exchange
    from portal.haos_card_startup import _SHARED_RETURN

    from haos_normal_desktop_issue import _record_adopted_card_progress
    from portal.haos_pair_setup import DESKTOP

    def record_progress(store):
        _record_adopted_card_progress(store,DESKTOP)

    checked_uuid(account_id)

    def poll(connection, *, peers, credential_id, witness_key, deadline):
        require(monotonic() < deadline)
        original = peers.authorize_transport(connection,credential_id)
        connection.settimeout(min(deadline-monotonic(),3))
        connection.sendall(_SHARED_RETURN)
        with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                          deadline=deadline) as store:
            owned, registry, credential, authorize, compare, _ = store._haos_card_exchange
            require((owned,registry,credential) == (connection,peers,credential_id)
                    and authorize() == Binding(*(getattr(original,k) for k in Binding.__dataclass_fields__)))
            return _exchange_shared_return(store,peers=peers,connection=connection,credential_id=credential_id,
                authorize=authorize,compare_versions=compare,witness_key=witness_key,
                account_id=account_id,deadline=deadline,record_progress=record_progress)

    return _run_pending_exchange(poll,deadline=deadline)
