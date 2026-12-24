"""Desktop sends only an already frozen reviewed card on the paired HAOS link."""
from datetime import datetime, timezone
from time import monotonic
from uuid import UUID, uuid5

from assignment_sync import _accept_committed_ack, _capture_snapshot, _prepare_committed_exchange
from desktop_outbox import canonical, delivery_config, delivery_high, digest, require, targeted_offer
from portal.card_delivery import MAX_SYNC
from portal.haos_card_delivery_transport import send_reviewed_card_frames
from portal.haos_card_front import verify_front_only
from portal.haos_card_startup import _REVIEWED_CARD
from portal.haos_targeted_reservation import decode_targeted_offer
from portal.peer_pairing import Binding


def _prepared_reviewed_card(store, *, peers, connection, credential_id, binding, witness_key):
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        require(current["stream_sequence"] == 4 and delivery_high(outbox.db) == 1)
        offer = targeted_offer(outbox.db,current,2)
        portal_stream,_ = delivery_config(outbox.db)
    recipient,batch = decode_targeted_offer(offer)
    require((recipient.desktop_id,recipient.installation_id,recipient.epoch_id) == binding.identity()[:3])
    require((batch["from_sequence"],batch["to_sequence"]) == (2,4))
    # Refuse raw PDFs, IB or private material at the sender as well as receiver.
    projection = batch["events"][1]["payload"]
    require(projection.get("ib_count",0) == 0 and not projection.get("ib_entries"))
    verify_front_only(projection["card"])
    snapshot = _capture_snapshot(store,peers,connection,credential_id,targeted=offer,
                                 owned_card_profile=True,pending_owned_card=True)
    require(snapshot["state"] == current and snapshot["events"][1:] == batch["events"])
    raw_snapshot = canonical(snapshot)
    first,_,grant = batch["events"]
    body = {"batch":batch,"max_events":1,"receive_after":{"stream_id":portal_stream,"sequence":0}}
    request = canonical(dict(contract_version=binding.contract_version,installation_id=binding.desktop_id,
        peer_id=binding.portal_id,security_epoch_id=binding.epoch_id,endpoint="/v1/sync/exchange",
        request_id=first["request_id"],operation_id=first["operation_id"],
        idempotency_key=str(uuid5(UUID(grant["event_id"]),"ltm-haos-reviewed-card-offer")),
        occurred_at=grant["occurred_at"],payload_sha256=digest(body),body=body))
    require(all(0 < len(value) <= MAX_SYNC for value in (offer,raw_snapshot,request)))
    attempt = _prepare_committed_exchange(store,peers,connection,credential_id,request,
                                           witness_key=witness_key,targeted=offer)
    expires = datetime.fromisoformat(snapshot["events"][0]["payload"]["expires_at"].replace("Z","+00:00"))
    return offer,raw_snapshot,request,expires,attempt


def _exchange_reviewed_card(store, *, peers, connection, credential_id, authorize, compare_versions,
                             witness_key, deadline):
    binding = authorize()
    offer,snapshot,request,expires,attempt = _prepared_reviewed_card(store,peers=peers,
        connection=connection,credential_id=credential_id,binding=binding,witness_key=witness_key)
    rounds = []

    def unexpired():
        require(monotonic() < deadline and datetime.now(timezone.utc) < expires and authorize() == binding)

    def compare():
        unexpired()
        marker = compare_versions()
        rounds.append(marker._pair["portal"]["revision"])

    response, proof = send_reviewed_card_frames(connection,offer=offer,snapshot=snapshot,request=request,
        authorize=unexpired,compare_versions=compare,deadline=deadline)
    require(len(rounds) == 2 and rounds[1] == rounds[0]+1
            and proof["proof"]["guard_revision"] == rounds[1])
    return attempt,response,proof,unexpired


def send_committed_reviewed_card(connection, *, peers, credential_id, witness_key, deadline, _prepare=None):
    """Send and durably settle one already frozen first assignment.

    This does not select a card or remove it from paper circulation. It refuses
    a shared offer, an expired approval, missing account receipt, or another
    workspace. A lost or ambiguous response does not release paper ownership.
    """
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry

    require(type(peers) is HAOSDesktopCardPeerRegistry and monotonic() < deadline)
    before = peers.authorize_transport(connection,credential_id)
    remaining = deadline-monotonic()
    require(remaining > 0)
    connection.settimeout(min(remaining,3))
    connection.sendall(_REVIEWED_CARD)
    with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                      deadline=deadline) as store:
        owned, registry, credential, authorize, compare, _ = store._haos_card_exchange
        require((owned,registry,credential) == (connection,peers,credential_id)
                and authorize() == Binding(*(getattr(before,k) for k in Binding.__dataclass_fields__)))
        if _prepare is not None:
            require(callable(_prepare))
            _prepare(store)
            authorize()
        attempt,response,proof,unexpired = _exchange_reviewed_card(store,peers=peers,connection=connection,
            credential_id=credential_id,authorize=authorize,compare_versions=compare,
            witness_key=witness_key,deadline=deadline)
        return _accept_committed_ack(attempt,response,proof,recheck=unexpired)


def deliver_pending_reviewed_card(*, deadline):
    """Send from the configured HAOS add-on address only."""
    return _run_pending_exchange(send_committed_reviewed_card,deadline=deadline)


def _run_pending_exchange(exchange, *, deadline):
    """Use only the configured add-on link, with a bounded relay budget."""
    import socket
    from concurrent.futures import ThreadPoolExecutor

    from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry
    from portal.haos_card_startup import _CARD_PORT
    from portal.haos_pair_setup import DESKTOP
    from portal.haos_peer_transport import _addresses, _paths, _relay
    from portal.peer_tls import private_key_path

    require(type(deadline) in (float,int) and monotonic() < deadline)
    deadline = min(deadline,monotonic()+7)
    peers = HAOSDesktopCardPeerRegistry()
    current = peers.transport_credential()
    initial = peers.binding(current)
    desktop,portal = _addresses()
    with open(private_key_path(DESKTOP/"card-startup-receipt.key"),"rb") as file:
        key = file.read(33)
    require(len(key) == 32)
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        listener.bind(("127.0.0.1",initial.port))
        listener.listen(1)
        with ThreadPoolExecutor(max_workers=1) as pool:
            # Three input frames, one response frame, receipt and bounded TLS overhead.
            relay = pool.submit(_relay,listener,desktop,portal,deadline,port=_CARD_PORT,
                                byte_budget=4*MAX_SYNC+512*1024)
            with peers.open_transport(current,**_paths(DESKTOP/"desktop-peer")) as link:
                require(peers.authorize_transport(link,current) == initial)
                result = exchange(link,peers=peers,credential_id=current,witness_key=key,deadline=deadline)
            relay.result(timeout=max(.1,deadline-monotonic()))
    return result
