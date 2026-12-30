"""Supply one acknowledged card to a waiting normal Portal browser read."""
from contextlib import contextmanager
from time import monotonic
import sqlite3
import json

from assignment_sync import _capture_snapshot
from desktop_outbox import _targeted_journal_offer, canonical, delivery_high, require, shared_group_offer
from portal.card_delivery import MAX_SYNC, NORMAL_CARD_HISTORY_LIMIT
from portal.haos_card_delivery_transport import _frame
from portal.haos_card_startup import _BROWSER_READ, _EMPTY_BROWSER_OFFER, _FIRST_ACCOUNT_EMPTY_OFFER
from portal.haos_peer_transport import _read


@contextmanager
def _desktop_browser_stage(stage):
    try:
        yield
    except (OSError, ValueError, TypeError, RuntimeError, sqlite3.Error):
        print(f"LTM-CARD-DESKTOP-HANDOFF {stage}", flush=True)
        raise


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


def _supply_isolated_v3_read(link, *, authorization, credential_id, receipt_view, opt_in,
                             adopt_progress=False,progress=None):
    """Send only the read-only ACK11 frame after independently rechecking both roles."""
    from dataclasses import replace
    from desktop_outbox import guard_path, read_guard
    from haos_normal_catalog_issue import (
        _IsolatedV3Receipt, _V3_RECEIPT_SEAL, _adopted_v3_manifest,
        _IsolatedV3Progress,_V3_PROGRESS_SEAL,capture_isolated_progress_v3_catalog,
        open_isolated_desktop_v3_progress,capture_isolated_adopted_v3_catalog,open_isolated_desktop_v3_receipt)
    from portal.haos_offer_ack_browser import CATALOG_V3_ACK_BROWSER,CATALOG_V3_PROGRESS_BROWSER
    from portal.haos_offer_expand import _OPT
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import _pointer, negotiate_congregation_card_marker

    binding, authorize, deadline = authorization
    require(opt_in==_OPT and type(receipt_view) is _IsolatedV3Receipt
            and receipt_view.seal is _V3_RECEIPT_SEAL and credential_id==receipt_view.credential_id
            and authorize()==binding==receipt_view.proof.binding
            and receipt_view.proof.floor.workspace==DESKTOP/"card-journal"/"workspace"
            and monotonic()<deadline)

    def current():
        guard = read_guard(guard_path(receipt_view.proof.floor.workspace))
        require(guard["status"]=="committed" and guard["state"]["stream_sequence"]==11
                and guard["state"]["card_offer_catalog"]==_adopted_v3_manifest(receipt_view.proof))
        return guard["state"]

    marker = negotiate_congregation_card_marker("desktop", link, local_journal=current,
                                               authorize=authorize, deadline=deadline)
    require(type(adopt_progress) is bool and (progress is None or adopt_progress
            and type(progress) is _IsolatedV3Progress and progress.seal is _V3_PROGRESS_SEAL
            and progress.original is receipt_view))
    active = receipt_view if progress is None else progress
    require(marker._pair["portal"]==_pointer("portal",active.portal_guard))
    refreshed = replace(active,marker=marker,authorize=authorize,deadline=deadline)
    opener = open_isolated_desktop_v3_receipt if progress is None else open_isolated_desktop_v3_progress
    capture = capture_isolated_adopted_v3_catalog if progress is None else capture_isolated_progress_v3_catalog
    with opener(refreshed) as store:
        owner = store._desktop_outbox
        with owner.lock:
            observed = owner.verify()
            require(observed==current())
            raw = capture(store,refreshed,credential_id=credential_id)
            authorize()
            _frame(link,b"T",MAX_SYNC,deadline,CATALOG_V3_PROGRESS_BROWSER if adopt_progress else CATALOG_V3_ACK_BROWSER)
            _frame(link,b"O",MAX_SYNC,deadline,raw)
            reply = _read(link,1,deadline)
            if reply==b"6" and adopt_progress:
                from desktop_outbox import checked_uuid

                # Only an authenticated hint. Portal's pointer may have
                # advanced; do not treat its former guard as a receipt.
                account = checked_uuid(_frame(link,b"U",36,deadline).decode("ascii"))
                require(current()==observed and authorize()==binding)
                return ("v3-progress-required",account,raw)
            require(reply==b"1" and owner.verify()==observed and current()==observed)
            authorize()
    return True


def _empty_offer_for_current_journal(db,current,high):
    prefix=(current["guard_revision"],current["commit_watermark"],current["stream_sequence"],high)
    if prefix==(1,0,0,0):
        return _EMPTY_BROWSER_OFFER
    if prefix!=(3,2,1,1):
        return None
    rows=db.execute("SELECT body FROM main.d20_events ORDER BY sequence LIMIT 2").fetchall()
    if len(rows)!=1:
        return None
    event=json.loads(rows[0][0])
    payload=event.get("payload",{})
    if ((event.get("event_type"),event.get("stream_sequence"),payload.get("role"))
            != ("authorization.snapshot",1,"publisher") or payload.get("enabled") is not True):
        return None
    return _FIRST_ACCOUNT_EMPTY_OFFER


def _answer_reviewed_read(link, *, peers, credential_id, witness_key, deadline,
                          v3_receipt_view=None, v3_rehearsal=None, v3_progress_mode=False, v3_progress=None):
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store

    require(monotonic() < deadline)
    peers.authorize_transport(link,credential_id)
    link.settimeout(deadline-monotonic())
    with _desktop_browser_stage("lease-request"):
        link.sendall(_BROWSER_READ)
        hint = _read(link,1,deadline)
        if hint == b"0":
            return False
        require(hint == b"1")
    if v3_rehearsal is not None or v3_receipt_view is not None:
        from distrikt.app.haos_card_workspace import _authorize_haos_desktop_card_peer

        authorization = _authorize_haos_desktop_card_peer(link,peers=peers,
            credential_id=credential_id,deadline=deadline)
        return _supply_isolated_v3_read(link,authorization=authorization,credential_id=credential_id,
                                        receipt_view=v3_receipt_view,opt_in=v3_rehearsal,
                                        adopt_progress=v3_progress_mode,progress=v3_progress)
    with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,deadline=deadline) as store:
        owned, registry, credential, authorize, compare, initial = store._haos_card_exchange
        require((owned,registry,credential) == (link,peers,credential_id))
        outbox = store._desktop_outbox
        with outbox.lock:
            current = outbox.verify()
            high = delivery_high(outbox.db)
            renewed=outbox.db.execute("""SELECT binding FROM d20_targeted_recipients
                WHERE first_sequence=3 AND grant_sequence=5""").fetchone()
            renewed_common=(renewed is not None
                and json.loads(renewed[0]).get("kind")=="haos-beta-congregation-reservation-1")
            if current["stream_sequence"]==high==5 and renewed is not None and not renewed_common:
                import os

                require(os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1")
                offer=_targeted_journal_offer(outbox.db,current,3)
                from desktop_inbox import high as adopted_high

                cursor=adopted_high(outbox.db)
                require(cursor in (0,2))
                evidence=_capture_snapshot(store,peers,link,credential_id,targeted=offer,
                    renewed_personal_admitted=True,renewed_return_ack=cursor==2)
                require(evidence["state"]==current)
                authorize()
                _frame(link,b"T",MAX_SYNC,deadline,offer)
                _frame(link,b"O",MAX_SYNC,deadline,canonical(evidence))
                compare()
                hint=_read(link,1,deadline)
                require(hint in (b"1",b"8") and outbox.verify()==current)
                authorize()
                return "renewed_return_ready" if hint==b"8" else True
            empty_offer=_empty_offer_for_current_journal(outbox.db,current,high)
            if empty_offer is not None:
                # The initial comparison witnessed this exact sealed baseline.
                # Keep the Desktop store and live transport pinned until
                # Portal publishes its independently checked response.
                authorize()
                with _desktop_browser_stage("empty-offer-send"):
                    _frame(link,b"T",MAX_SYNC,deadline,empty_offer)
                with _desktop_browser_stage("empty-reader-ack"):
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
            with _desktop_browser_stage("offer-selection"):
                from portal.haos_congregation_member import MAX_COMMON_SEQUENCE

                if not (current["stream_sequence"] == high and 4 <= high <= MAX_COMMON_SEQUENCE):
                    print("LTM-CARD-DESKTOP-HANDOFF no-supported-offer "
                          f"revision={current['guard_revision']} "
                          f"journal_sequence={current['stream_sequence']} acknowledged={high}", flush=True)
                require(current["stream_sequence"] == high and 4 <= high <= MAX_COMMON_SEQUENCE)
                row = (renewed if renewed_common else
                       outbox.db.execute("SELECT binding FROM d20_targeted_recipients WHERE first_sequence=2").fetchone())
                require(row is not None)
                kind = json.loads(row[0]).get("kind")
                extension = outbox.db.execute("SELECT binding FROM d20_targeted_recipients WHERE first_sequence=5").fetchone()
                common_append = (extension is not None and
                                 json.loads(extension[0]).get("kind") == "haos-beta-congregation-reservation-1")
                common = kind == "haos-beta-congregation-reservation-1" or common_append
                shared = kind == "haos-beta-shared-reservation-1" and not common_append
                require(common or (shared and high in (4,5)) or high == 4)
                from distrikt.app.desktop_inbox import high as adopted_high
                adopted = adopted_high(outbox.db) if shared else 0
                if common:
                    import os
                    from desktop_outbox import _congregation_journal_offer

                    require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1")
                    if renewed_common:
                        require(os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1" and not common_append)
                    offer = _congregation_journal_offer(outbox.db,current,3 if renewed_common else 5 if common_append else 2,
                                                        pending=False)
                else:
                    offer = (shared_group_offer if shared else _targeted_journal_offer)(outbox.db,current,2)
        with _desktop_browser_stage("snapshot-validation"):
            evidence = _capture_snapshot(store,peers,link,credential_id,
                                         shared_group=offer if shared else None,
                                         targeted=None if shared or common else offer,
                                         congregation=offer if common else None,
                                         owned_card_profile=True,terminal_return=not common)
            require(evidence["state"] == current)
        with _desktop_browser_stage("offer-and-snapshot-send"):
            authorize()
            _frame(link,b"T",MAX_SYNC,deadline,offer)
            _frame(link,b"O",MAX_SYNC,deadline,canonical(evidence))
        with _desktop_browser_stage("reader-ack"):
            compare()
            result = _read(link,1,deadline)
            require(result in ((b"1",b"7") if common else (b"1",b"3",b"4") if shared else (b"1",b"2")))
        if common and result == b"7":
            from desktop_outbox import checked_uuid
            from desktop_inbox import high as adopted_high

            account = checked_uuid(_frame(link,b"U",36,deadline).decode("ascii"))
            authorize()
            require(outbox.verify() == current)
            if adopted_high(outbox.db) == 0:
                return ("common_claim_ready",account)
            from haos_normal_desktop_issue import _record_adopted_card_progress
            from portal.haos_pair_setup import DESKTOP

            _record_adopted_card_progress(store,DESKTOP,common_claim=True)
            return True
        if result in (b"3",b"4"):
            # The terminal snapshot above verified a contiguous one-card
            # prefix: claim=1, then one event per completed cycle. A normal
            # read need not enqueue a duplicate poll after successful adoption.
            progress = _shared_progress_hint(link,result,deadline,adopted=adopted)
            authorize()
            return progress
        authorize()
    return "return_ready" if result == b"2" else True


def supply_pending_card_read(*, deadline, v3_receipt_view=None, v3_rehearsal=None):
    """Offer data only on an explicit pending request from the paired Portal."""
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from portal.haos_pair_setup import DESKTOP

    if not (DESKTOP/"card-journal"/".workspace.d20-guard.json").is_file():
        return False
    if v3_receipt_view is None and v3_rehearsal is None:
        return _run_pending_exchange(_answer_reviewed_read,deadline=deadline)
    from functools import partial
    from portal.haos_offer_expand import _OPT

    require(v3_rehearsal==_OPT and v3_receipt_view is not None)
    return _run_pending_exchange(partial(_answer_reviewed_read,v3_receipt_view=v3_receipt_view,
                                         v3_rehearsal=v3_rehearsal),deadline=deadline)



def serve_disposable_v3_member_work(handoff, *, deadline):
    """One browser lease and at most one receipt poll; never repeat an action."""
    from functools import partial
    import os
    from uuid import uuid4
    from desktop_outbox import canonical,digest
    from distrikt.app.haos_card_workspace import _authorize_haos_desktop_card_peer
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from haos_normal_catalog_issue import (DesktopV3ReceiptHandoff,fetch_isolated_v3_progress_evidence,
                                            import_isolated_v3_progress_evidence)
    from portal.haos_offer_expand import _OPT
    from datetime import datetime,timezone

    require(type(handoff) is DesktopV3ReceiptHandoff and
            os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1" and
            os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1")
    with handoff.flight():
        original,previous = handoff.current(),handoff.progress()
        require(original is not None)
        read = partial(_answer_reviewed_read,v3_receipt_view=original,v3_rehearsal=_OPT,
                       v3_progress_mode=True,v3_progress=previous)
        result = _run_pending_exchange(read,deadline=deadline)
        if result is True or result is False:
            return result
        require(type(result) is tuple and len(result)==3 and result[0]=="v3-progress-required")
        _,account,raw = result

        def receive(link,*,peers,credential_id,witness_key,deadline):
            binding,authorize,end = _authorize_haos_desktop_card_peer(link,peers=peers,
                credential_id=credential_id,deadline=deadline)
            require(binding==original.proof.binding)
            body = {"receive_after":{"stream_id":original.portal_guard["state"]["portal_stream"],"sequence":0},
                    "max_events":3}
            request = canonical(dict(installation_id=binding.desktop_id,peer_id=binding.portal_id,
                security_epoch_id=binding.epoch_id,contract_version=binding.contract_version,endpoint="/v1/sync/exchange",
                payload_sha256=digest(body),body=body,occurred_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                **{name:str(uuid4()) for name in ("request_id","operation_id","idempotency_key")}))
            progress = fetch_isolated_v3_progress_evidence(link,view=original,snapshot=raw,request=request,
                account_id=account,credential_id=credential_id,authorize=authorize,deadline=end,opt_in=_OPT,
                previous=previous)
            adopted,_ = import_isolated_v3_progress_evidence(progress,peers=peers,connection=link,
                credential_id=credential_id,witness_key=witness_key)
            handoff._advance(previous,progress)
            return adopted

        return _run_pending_exchange(receive,deadline=monotonic()+7)


def _answer_owned_catalog_browser_read(link, *, peers, credential_id, witness_key, deadline,
                                      allow_member_action=False,shared=False):
    """Normal member lease from newly rehydrated owner-scoped evidence."""
    import json,os
    from desktop_outbox import canonical,guard_path,read_guard
    from distrikt.app.haos_card_workspace import _authorize_haos_desktop_card_peer
    from haos_normal_catalog_issue import (_d23_reopen_filename, _verify_boot_owner_review,
        _verify_boot_shared_group_review,
        capture_isolated_adopted_v3_catalog,capture_isolated_progress_v3_catalog,
        reopen_v3_ack11_from_durable_material,reopen_v3_d23_from_durable_material)
    from portal.card_delivery import MAX_SYNC
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_card_startup import (CATALOG_OWNED_V3_BROWSER_READ,CATALOG_OWNED_V3_BROWSER_CLAIM,
                                           CATALOG_SHARED_V3_BROWSER_READ,CATALOG_SHARED_V3_BROWSER_CLAIM)
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import _pointer,negotiate_congregation_card_marker

    binding,authorize,deadline = _authorize_haos_desktop_card_peer(link,peers=peers,
                                              credential_id=credential_id,deadline=deadline)
    folder = DESKTOP/"card-journal"
    def current():
        guard = read_guard(guard_path(folder/"workspace"))
        require(guard["status"]=="committed" and guard["state"]["stream_sequence"]==11
                and guard["state"]["card_offer_catalog"]["format"]=="haos-card-offer-catalog-v3-adopted")
        return guard["state"]

    current()
    authorize()
    link.settimeout(deadline-monotonic())
    link.sendall(_BROWSER_READ)
    pending = _read(link,1,deadline)
    if pending==b"0":
        return False
    require(pending==b"1")
    marker = negotiate_congregation_card_marker("desktop",link,local_journal=current,
                                               authorize=authorize,deadline=deadline)
    require(type(allow_member_action) is bool and type(shared) is bool)
    shared_tag = CATALOG_SHARED_V3_BROWSER_CLAIM if allow_member_action else CATALOG_SHARED_V3_BROWSER_READ
    _frame(link,b"T",MAX_SYNC,deadline,shared_tag if shared else (
                CATALOG_OWNED_V3_BROWSER_CLAIM if allow_member_action else CATALOG_OWNED_V3_BROWSER_READ))
    payload = _frame(link,b"P",16384,deadline)
    guard = json.loads(payload)
    require(canonical(guard)==payload and marker._pair["portal"]==_pointer("portal",guard))
    args = dict(binding=binding,marker=marker,authorize=authorize,deadline=deadline,
                credential_id=credential_id,witness_key=witness_key)
    verify_review = _verify_boot_shared_group_review if shared else _verify_boot_owner_review
    if any(os.path.lexists(folder/_d23_reopen_filename(i)) for i in (1,2,3)):
        with reopen_v3_d23_from_durable_material(**args) as (store,view,progress):
            verify_review(store,view)
            raw = capture_isolated_progress_v3_catalog(store,progress,credential_id=credential_id)
    else:
        with reopen_v3_ack11_from_durable_material(**args) as (store,view):
            verify_review(store,view)
            raw = capture_isolated_adopted_v3_catalog(store,view,credential_id=credential_id)
    require(authorize()==binding and marker._pair["desktop"]==_pointer("desktop",current()))
    _frame(link,b"O",MAX_SYNC,deadline,raw)
    reply = _read(link,1,deadline)
    require(reply in ((b"1",b"6") if allow_member_action else (b"1",)) and authorize()==binding)
    return "portal-claim-possible" if reply==b"6" else True


def serve_owned_catalog_browser_read(*, deadline):
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange

    return _run_pending_exchange(_answer_owned_catalog_browser_read,deadline=deadline)


def serve_owned_catalog_member_work(*, deadline):
    """Serve an exact owned portal lease, then passively adopt a verified receipt.

    A response hint alone never acknowledges a digital action. If the private
    reply is lost, the bounded receipt poll can recover without replaying the
    member intent. This task runs apart from the live account-scope worker.
    """
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from haos_normal_catalog_issue import poll_next_owned_catalog_settlement

    def browser(link,**inputs):
        return _answer_owned_catalog_browser_read(link,allow_member_action=True,**inputs)

    try:
        outcome = _run_pending_exchange(browser,deadline=deadline)
    except (OSError,ValueError,RuntimeError):
        # This is a distinct read purpose, never a retry of the browser intent.
        return poll_next_owned_catalog_settlement(deadline=monotonic()+7)
    if outcome == "portal-claim-possible" or outcome is False:
        return poll_next_owned_catalog_settlement(deadline=monotonic()+7)
    return outcome


def serve_reviewed_shared_catalog_member_work(*, deadline):
    """Exact shared-member stock worker, composed separately from private V3.

    Discovery is a new authenticated read, and never authorizes the D23
    import by itself. Never retry a member mutation after an unknown reply.
    """
    from distrikt.app.haos_card_workspace import _authorize_haos_desktop_card_peer
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from haos_normal_catalog_issue import (discover_shared_catalog_winner_link,
        next_owned_catalog_settlement_step,settle_owned_first_claim_link)

    def browser(link,**inputs):
        return _answer_owned_catalog_browser_read(link,allow_member_action=True,shared=True,**inputs)

    try:
        hint = _run_pending_exchange(browser,deadline=deadline)
    except (OSError,ValueError,RuntimeError):
        hint = False
    # A successful availability/Mine read is not proof that earlier
    # receipts are current. It may be the only fresh scope lookup after
    # a previous response was lost or another browser used the same port.
    # Discover a committed winner on a distinct read-only connection.

    def discover(link,*,peers,credential_id,witness_key,deadline):
        binding,authorize,deadline = _authorize_haos_desktop_card_peer(
            link,peers=peers,credential_id=credential_id,deadline=deadline)
        return discover_shared_catalog_winner_link(link,binding=binding,authorize=authorize,deadline=deadline)

    winner = _run_pending_exchange(discover,deadline=monotonic()+7)
    if winner is None:
        return hint is True

    def settle(link,*,peers,credential_id,witness_key,deadline):
        binding,authorize,deadline = _authorize_haos_desktop_card_peer(
            link,peers=peers,credential_id=credential_id,deadline=deadline)
        step = next_owned_catalog_settlement_step(binding=binding,authorize=authorize,witness_key=witness_key)
        if step is None or step>winner["step"]:
            return False
        # The existing D23 verifier refuses interleaving or any mismatch with
        # observed commit. Discovery never authorizes skipping a prefix.
        require(step==winner["step"])
        return settle_owned_first_claim_link(link,binding=binding,authorize=authorize,peers=peers,
            credential_id=credential_id,witness_key=witness_key,deadline=deadline,step=step,
            shared_account=winner["account_id"])

    return _run_pending_exchange(settle,deadline=monotonic()+7)
