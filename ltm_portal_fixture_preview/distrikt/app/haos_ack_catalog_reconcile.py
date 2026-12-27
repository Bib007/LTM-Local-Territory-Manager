"""Desktop ordinary private receipt import for both exact acknowledged cards."""
import json
from time import monotonic
from uuid import uuid4

from desktop_outbox import canonical,checked_uuid,delivery_config,delivery_high,digest,require,shared_group_offer
from portal.card_delivery import MAX_SYNC,NORMAL_CARD_HISTORY_LIMIT
from portal.haos_card_delivery_transport import _frame
from portal.haos_offer_ack_reconcile import ACK_CATALOG_PROGRESS
from portal.haos_shared_reservation import decode_shared_group_offer
from scripts.ltm2_fictional_next_group import capture_fictional_followup_snapshot
from scripts.ltm2_fictional_pair_marker import _pointer

from .desktop_inbox import _prepare_committed_portal_poll,adopt_portal_poll,high


def fetch_ack_catalog_progress(account_id,*,deadline):
    from .haos_card_workspace import _open_haos_desktop_card_store
    from .haos_reviewed_card_sender import _run_pending_exchange

    checked_uuid(account_id)
    def exchange(link,*,peers,credential_id,witness_key,deadline):
        peers.authorize_transport(link,credential_id)
        require(monotonic()<deadline)
        link.sendall(ACK_CATALOG_PROGRESS)
        _frame(link,b"U",36,deadline,account_id.encode("ascii"))
        with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,deadline=deadline) as store:
            return reconcile_ack_catalog(store,link,peers=peers,credential_id=credential_id,
                                         witness_key=witness_key,deadline=deadline)
    return _run_pending_exchange(exchange,deadline=deadline)


def reconcile_ack_catalog(store,link,*,peers,credential_id,witness_key,deadline):
    """Export a guarded full prefix and apply only the unreconciled suffix."""
    owned,registry,credential,authorize,compare,initial = store._haos_card_exchange
    require((owned,registry,credential)==(link,peers,credential_id))
    outbox = store._desktop_outbox
    binding = authorize()
    with outbox.lock:
        current = outbox.verify()
        cursor = high(outbox.db)
        require(current["stream_sequence"]==delivery_high(outbox.db)==8
                and current["card_offer_catalog"]["format"]=="haos-card-offer-catalog-fixture-v2")
        stream,_ = delivery_config(outbox.db)
        first = shared_group_offer(outbox.db,current,2)
        second = shared_group_offer(outbox.db,current,6,followup=True)
        _,batch = decode_shared_group_offer(second,card_pair=binding)
        snapshot = capture_fictional_followup_snapshot(store,peers,link,credential_id,marker=initial)
        body = {"receive_after":{"stream_id":stream,"sequence":0},"max_events":NORMAL_CARD_HISTORY_LIMIT}
        request = canonical(dict(installation_id=binding.desktop_id,peer_id=binding.portal_id,
            security_epoch_id=binding.epoch_id,contract_version=binding.contract_version,endpoint="/v1/sync/exchange",
            occurred_at=batch["events"][-1]["occurred_at"],payload_sha256=digest(body),body=body,
            **{key:str(uuid4()) for key in ("request_id","operation_id","idempotency_key")}))
    poll = _prepare_committed_portal_poll(store,peers,link,credential_id,request,
                                         witness_key=witness_key,recheck=authorize)
    for code,raw in ((b"T",first),(b"G",second),(b"O",snapshot),(b"Q",request)):
        _frame(link,code,MAX_SYNC,deadline,raw)
    response = _frame(link,b"E",MAX_SYNC,deadline)
    raw_mark = _frame(link,b"P",16384,deadline)
    mark = json.loads(raw_mark)
    require(canonical(mark)==raw_mark and mark["status"]=="committed"
            and mark["state"]["watermark"]==8)
    receipt = json.loads(_frame(link,b"R",16384,deadline))
    marker = compare()
    require(marker._pair["portal"]==_pointer("portal",mark)
            and mark["db_sha256"]==receipt["proof"]["guard_db_sha256"]
            and mark["state"]["revision"]==receipt["proof"]["guard_revision"])
    ack = adopt_portal_poll(poll,response,receipt)
    require(ack is not None and cursor<=ack["contiguous_sequence"]<=NORMAL_CARD_HISTORY_LIMIT)
    authorize()
    return ack
