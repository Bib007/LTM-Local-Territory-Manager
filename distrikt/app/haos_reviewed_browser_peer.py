"""Supply one acknowledged card to a waiting normal Portal browser read."""
from time import monotonic
import json

from assignment_sync import _capture_snapshot
from desktop_outbox import _targeted_journal_offer, canonical, delivery_high, require, shared_group_offer
from portal.card_delivery import MAX_SYNC
from portal.haos_card_delivery_transport import _frame
from portal.haos_card_startup import _BROWSER_READ, _EMPTY_BROWSER_OFFER
from portal.haos_peer_transport import _read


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
        owned, registry, credential, authorize, compare, _ = store._haos_card_exchange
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
            require(current["stream_sequence"] == high and high in (4,5))
            row = outbox.db.execute("SELECT binding FROM d20_targeted_recipients WHERE first_sequence=2").fetchone()
            require(row is not None)
            shared = json.loads(row[0]).get("kind") == "haos-beta-shared-reservation-1"
            require(shared or high == 4)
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
        require(result in ((b"1",b"3") if shared else (b"1",b"2")))
        if result == b"3":
            from desktop_outbox import checked_uuid

            account = checked_uuid(_frame(link,b"U",36,deadline).decode("ascii"))
            authorize()
            return ("shared_return_ready",account)
        authorize()
    return "return_ready" if result == b"2" else True


def supply_pending_card_read(*, deadline):
    """Offer data only on an explicit pending request from the paired Portal."""
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from portal.haos_pair_setup import DESKTOP

    if not (DESKTOP/"card-journal"/".workspace.d20-guard.json").is_file():
        return False
    return _run_pending_exchange(_answer_reviewed_read,deadline=deadline)
