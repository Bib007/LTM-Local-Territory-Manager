"""Supply one acknowledged card to a waiting normal Portal browser read."""
from time import monotonic
import json

from assignment_sync import _capture_snapshot
from desktop_outbox import _targeted_journal_offer, canonical, delivery_high, require, shared_group_offer
from portal.card_delivery import MAX_SYNC, NORMAL_CARD_HISTORY_LIMIT
from portal.haos_card_delivery_transport import _frame
from portal.haos_card_startup import _BROWSER_READ, _EMPTY_BROWSER_OFFER
from portal.haos_peer_transport import _read


def _shared_progress_hint(link, result, deadline, *, adopted):
    from desktop_outbox import checked_uuid

    require(result in (b"3",b"4") and type(adopted) is int and 0 <= adopted <= NORMAL_CARD_HISTORY_LIMIT)
    size = 37 if result == b"4" else 36
    raw = _frame(link,b"U",size,deadline)
    require(len(raw)==size)
    account = checked_uuid(raw[:36].decode("ascii"))
    if result == b"4":
        cycle = raw[-1]
        require(1 < cycle < NORMAL_CARD_HISTORY_LIMIT)
        if adopted >= cycle:
            return True
    return ("shared_return_ready",account)


def _answer_reviewed_read(link, *, peers, credential_id, witness_key, deadline):
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store

    require(monotonic() < deadline)
    peers.authorize_transport(link,credential_id)
    link.settimeout(deadline-monotonic())
    link.sendall(_BROWSER_READ)
    hint = _read(link,1,deadline)
    if hint == b"0":
        return False
    require(hint == b"1")
    with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,deadline=deadline) as store:
        owned, registry, credential, authorize, compare, initial = store._haos_card_exchange
        require((owned,registry,credential) == (link,peers,credential_id))
        outbox = store._desktop_outbox
        with outbox.lock:
            current = outbox.verify()
            high = delivery_high(outbox.db)
            if (current["guard_revision"], current["commit_watermark"], current["stream_sequence"], high) == (1,0,0,0):
                # The initial comparison witnessed this exact sealed baseline.
                # Keep the Desktop store and live transport pinned until
                # Portal publishes its independently checked response.
                authorize()
                _frame(link,b"T",MAX_SYNC,deadline,_EMPTY_BROWSER_OFFER)
                require(_read(link,1,deadline) == b"1")
                require(outbox.verify() == current)
                authorize()
                return True
            if (current["stream_sequence"]==high==8
                    and current.get("card_offer_catalog",{}).get("format")=="haos-card-offer-catalog-fixture-v2"):
                from portal.haos_offer_ack_browser import CATALOG_ACK_BROWSER
                from scripts.ltm2_fictional_next_group import capture_fictional_followup_snapshot

                first = shared_group_offer(outbox.db,current,2)
                second = shared_group_offer(outbox.db,current,6,followup=True)
                evidence = capture_fictional_followup_snapshot(store,peers,link,credential_id,marker=initial)
                authorize()
                for code,raw in ((b"T",CATALOG_ACK_BROWSER),(b"T",first),(b"T",second),(b"O",evidence)):
                    _frame(link,code,MAX_SYNC,deadline,raw)
                result = _read(link,1,deadline)
                require(result in (b"1",b"5") and outbox.verify()==current)
                if result==b"5":
                    from desktop_outbox import checked_uuid

                    account = checked_uuid(_frame(link,b"U",36,deadline).decode("ascii"))
                    authorize()
                    return ("catalog_progress_ready",account)
                authorize()
                return True
            require(current["stream_sequence"] == high and high in (4,5))
            row = outbox.db.execute("SELECT binding FROM d20_targeted_recipients WHERE first_sequence=2").fetchone()
            require(row is not None)
            shared = json.loads(row[0]).get("kind") == "haos-beta-shared-reservation-1"
            require(shared or high == 4)
            from distrikt.app.desktop_inbox import high as adopted_high
            adopted = adopted_high(outbox.db) if shared else 0
            offer = (shared_group_offer if shared else _targeted_journal_offer)(outbox.db,current,2)
        evidence = _capture_snapshot(store,peers,link,credential_id,
                                     shared_group=offer if shared else None,targeted=None if shared else offer,
                                     owned_card_profile=True,terminal_return=True)
        require(evidence["state"] == current)
        authorize()
        _frame(link,b"T",MAX_SYNC,deadline,offer)
        _frame(link,b"O",MAX_SYNC,deadline,canonical(evidence))
        compare()
        result = _read(link,1,deadline)
        require(result in ((b"1",b"3",b"4") if shared else (b"1",b"2")))
        if result in (b"3",b"4"):
            # The terminal snapshot above verified a contiguous one-card
            # prefix: claim=1, then one event per completed cycle. A normal
            # read need not enqueue a duplicate poll after successful adoption.
            progress = _shared_progress_hint(link,result,deadline,adopted=adopted)
            authorize()
            return progress
        authorize()
    return "return_ready" if result == b"2" else True


def supply_pending_card_read(*, deadline):
    """Offer data only on an explicit pending request from the paired Portal."""
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from portal.haos_pair_setup import DESKTOP

    if not (DESKTOP/"card-journal"/".workspace.d20-guard.json").is_file():
        return False
    return _run_pending_exchange(_answer_reviewed_read,deadline=deadline)
