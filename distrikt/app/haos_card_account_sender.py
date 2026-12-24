"""Desktop sends a single already committed D66 authorization and adopts its receipt."""
from datetime import datetime, timezone
from time import monotonic
from uuid import UUID, uuid5

from assignment_sync import _accept_committed_ack, _capture_snapshot, _prepare_committed_exchange
from desktop_outbox import canonical, digest, require
from portal.haos_card_account_intake import _account_source
from portal.haos_card_delivery_transport import send_first_account_frames
from portal.haos_card_startup import _ACCOUNT
from portal.peer_pairing import Binding


def _request_for_committed_account(snapshot, event, portal_stream):
    state = snapshot["state"]
    ids = {k:state[k] for k in ("contract_version","installation_id","peer_id","security_epoch_id")}
    batch = dict(ids,stream_id=state["stream_id"],from_sequence=1,to_sequence=1,events=[event])
    body = {"batch":batch,"max_events":1,"receive_after":{"stream_id":portal_stream,"sequence":0}}
    # Recover the exact request after a dropped response without transmitting
    # a new logical operation or extending the original authorization lease.
    key = str(uuid5(UUID(event["event_id"]),"ltm-haos-first-d66-account"))
    raw = canonical(dict(ids,endpoint="/v1/sync/exchange",request_id=event["request_id"],
        operation_id=event["operation_id"],idempotency_key=key,occurred_at=event["occurred_at"],
        payload_sha256=digest(body),body=body))
    return raw


def _send_sealed_account(store, *, peers, connection, credential_id, authorize, compare_versions,
                         witness_key, deadline):
    from desktop_outbox import delivery_config

    binding = authorize()
    raw = canonical(_capture_snapshot(store,peers,connection,credential_id))
    snapshot,event,_ = _account_source(raw,binding)
    with store.lock:
        portal_stream,_ = delivery_config(store.db)
        request = _request_for_committed_account(snapshot,event,portal_stream)
    attempt = _prepare_committed_exchange(store,peers,connection,credential_id,request,witness_key=witness_key)
    cutoff = datetime.fromisoformat(event["payload"]["expires_at"].replace("Z","+00:00"))
    rounds = []

    def unexpired():
        require(monotonic() < deadline and datetime.now(timezone.utc) < cutoff and authorize() == binding)

    def compare():
        unexpired()
        marker = compare_versions()
        rounds.append(marker._pair["portal"]["revision"])

    response, proof = send_first_account_frames(connection,evidence=raw,request=request,authorize=unexpired,
        compare_versions=compare,deadline=deadline,header_sent=True)
    require(len(rounds) == 2 and rounds[1] in (rounds[0],rounds[0]+1)
            and proof["proof"]["guard_revision"] == rounds[1])
    return _accept_committed_ack(attempt,response,proof,recheck=unexpired)


def send_committed_first_card_account(connection, *, peers, credential_id, witness_key, deadline, _prepare=None):
    """Run the exact first Account exchange on an existing private HAOS card link.

    Does not create an approval, select a recipient, reserve any card or
    reconnect on ambiguous outcome. The caller must stage the first journal
    event from an approved normal Desktop selection before calling this.
    """
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry

    require(type(peers) is HAOSDesktopCardPeerRegistry and monotonic() < deadline)
    before = peers.authorize_transport(connection,credential_id)
    remaining = deadline-monotonic()
    require(remaining > 0)
    connection.settimeout(min(remaining,3))
    connection.sendall(_ACCOUNT)
    with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                      deadline=deadline) as store:
        owned, registry, credential, authorize, compare, _ = store._haos_card_exchange
        require((owned,registry,credential) == (connection,peers,credential_id)
                and authorize() == Binding(*(getattr(before,k) for k in Binding.__dataclass_fields__)))
        if _prepare is not None:
            require(callable(_prepare))
            _prepare(store)
            authorize()
        return _send_sealed_account(store,peers=peers,connection=connection,credential_id=credential_id,
            authorize=authorize,compare_versions=compare,witness_key=witness_key,deadline=deadline)
