"""Adopt only the exact signed common claim through Desktop's D23 inbox."""
from .desktop_inbox import _Evidence, _validated, adopt_portal_poll
from .desktop_outbox import _congregation_journal_offer, canonical, delivery_high, require
from portal.haos_congregation_claim_progress import check_common_claim_events
from portal.haos_congregation_member import MAX_COMMON_SEQUENCE
from portal.haos_congregation_reservation import decode_congregation_offer



def _read_common_offer(db,state):
    """Select the only common span, never a legacy addressed offer."""
    import json

    rows = db.execute("SELECT first_sequence,binding FROM d20_targeted_recipients").fetchall()
    choices = [first for first,raw in rows if json.loads(raw).get("kind") == "haos-beta-congregation-reservation-1"]
    require(len(choices)==1 and choices[0] in (2,3,5))
    first, = choices
    return first,_congregation_journal_offer(db,state,first,pending=False)

def adopt_congregation_claim(poll, response, receipt, *, account_id):
    require(type(receipt) is dict and receipt.keys() == {"proof","signature"})
    owner = poll.store._desktop_outbox
    with owner.lock:
        poll.final_check()
        state = owner.verify()
        require(state["stream_sequence"] == delivery_high(owner.db) and 4 <= state["stream_sequence"] <= MAX_COMMON_SEQUENCE)
        first,offer = _read_common_offer(owner.db,state)
        sequence = 2 if first == 5 else 1
        audience,_ = decode_congregation_offer(offer)
        mapping = owner.db.execute("SELECT publisher_id FROM main.d20_accounts WHERE account_id=?",
                                   (account_id,)).fetchone()
        require(mapping is not None)
        evidence = _Evidence(poll,response,canonical(receipt["proof"]),receipt["signature"])
        events,_,_ = _validated(owner,state,evidence)
        check_common_claim_events(events,audience=audience,account_id=account_id,publisher_id=mapping[0],
                                  stream=poll.store._desktop_outbox.db.execute(
                                      "SELECT portal_stream FROM main.d21_config WHERE singleton=1").fetchone()[0],sequence=sequence)
        require(owner.verify() == state)
        result = adopt_portal_poll(poll,response,receipt)
        require(result is not None and result["contiguous_sequence"] == sequence)
        from haos_normal_desktop_issue import _record_adopted_card_progress
        from portal.haos_pair_setup import DESKTOP

        local, = owner.db.execute("SELECT local_id FROM d20_cards WHERE card_id=?",
                                  (audience.card_id,)).fetchone()
        _record_adopted_card_progress(poll.store,DESKTOP,common_claim=True,
                                      common_card=local if first == 5 else None)
        return result


def fetch_congregation_claim(account_id, *, deadline):
    """Fetch the exact common claim after a read or a successful Portal take."""
    import os
    from time import monotonic
    from uuid import uuid4
    from .assignment_sync import _capture_snapshot
    from .desktop_inbox import _prepare_committed_portal_poll, high
    from .desktop_outbox import checked_uuid,delivery_config,digest
    from .haos_card_workspace import _open_haos_desktop_card_store
    from .haos_reviewed_card_sender import _run_pending_exchange
    from portal.haos_card_delivery_transport import _frame,send_shared_group_reservation_frames
    from portal.haos_card_startup import _COMMON_CLAIM
    from portal.haos_peer_transport import _read
    from portal.peer_pairing import Binding
    import json

    require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1")
    checked_uuid(account_id)

    def exchange(link, *, peers, credential_id, witness_key, deadline):
        observed = peers.authorize_transport(link,credential_id)
        before = Binding(*(getattr(observed,key) for key in Binding.__dataclass_fields__)).checked()
        link.settimeout(min(deadline-monotonic(),3))
        link.sendall(_COMMON_CLAIM)
        with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,deadline=deadline) as store:
            _,_,_,authorize,compare,_ = store._haos_card_exchange
            require(authorize() == before and _read(link,1,deadline) == b"1")
            outbox = store._desktop_outbox
            with outbox.lock:
                state = outbox.verify()
                require(state["stream_sequence"] == delivery_high(outbox.db) and 4 <= state["stream_sequence"] <= MAX_COMMON_SEQUENCE)
                first,offer = _read_common_offer(outbox.db,state)
                offset = 1 if first == 5 else 0
                snapshot = _capture_snapshot(store,peers,link,credential_id,owned_card_profile=True,congregation=offer)
                actors = [event["payload"] for event in snapshot["events"]
                          if event["event_type"] == "authorization.snapshot" and event["payload"]["account_id"] == account_id]
                require(len(actors) == 1)
                actor, = actors
                cursor = high(outbox.db)
                require(cursor in (offset,offset+1))
                if cursor == offset+1:
                    old, = outbox.db.execute("SELECT envelope FROM main.d23_inbox WHERE sequence=?",(cursor,)).fetchone()
                    require(json.loads(old)["payload"]["account_id"] == account_id)
                stream,_ = delivery_config(outbox.db)
            ids = {key:str(uuid4()) for key in ("request_id","operation_id","idempotency_key")}
            body = {"receive_after":{"stream_id":stream,"sequence":offset},"max_events":1}
            request = canonical(dict(installation_id=before.desktop_id,peer_id=before.portal_id,
                security_epoch_id=before.epoch_id,contract_version=before.contract_version,endpoint="/v1/sync/exchange",
                occurred_at=snapshot["events"][first+1]["occurred_at"],payload_sha256=digest(body),body=body,**ids))

            def recheck():
                require(monotonic() < deadline and authorize() == before)

            poll = _prepare_committed_portal_poll(store,peers,link,credential_id,request,
                witness_key=witness_key,recheck=recheck)
            for key in ("account_id","publisher_id","group_id"):
                _frame(link,b"U",36,deadline,checked_uuid(actor[key]).encode("ascii"))
            response,receipt,marker = send_shared_group_reservation_frames(link,offer=offer,
                snapshot=canonical(snapshot),request=request,authorize=recheck,
                compare_versions=compare,deadline=deadline)
            require(receipt["proof"]["guard_revision"] == marker._pair["portal"]["revision"])
            return adopt_congregation_claim(poll,response,receipt,account_id=account_id)

    return _run_pending_exchange(exchange,deadline=deadline)
