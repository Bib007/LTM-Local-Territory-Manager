"""Build the common-card exchange on an existing authenticated HAOS link.

No send or listener is registered here. The caller must negotiate explicit
common-card readiness before taking a paper hold.
"""
from time import monotonic
from uuid import UUID, uuid5

from .assignment_sync import _capture_snapshot, _prepare_committed_exchange
from .desktop_outbox import canonical, delivery_config, delivery_high, digest, require
from portal.card_delivery import MAX_SYNC
from portal.haos_congregation_reservation import decode_congregation_offer


def congregation_card_request(batch, portal_stream):
    first,_,grant = batch["events"]
    body = {"batch":batch,"max_events":1,"receive_after":{"stream_id":portal_stream,"sequence":int(batch["from_sequence"] == 5)}}
    return canonical(dict(contract_version=batch["contract_version"],installation_id=batch["installation_id"],
        peer_id=batch["peer_id"],security_epoch_id=batch["security_epoch_id"],endpoint="/v1/sync/exchange",
        request_id=first["request_id"],operation_id=first["operation_id"],
        idempotency_key=str(uuid5(UUID(grant["event_id"]),"ltm-haos-congregation-card-offer")),
        occurred_at=grant["occurred_at"],payload_sha256=digest(body),body=body))


def prepare_congregation_delivery(store, *, peers, connection, credential_id, witness_key, deadline):
    outbox = store._desktop_outbox
    owned,registry,credential,authorize,_,marker = store._haos_card_exchange
    require(owned is connection and registry is peers and credential == credential_id and monotonic() < deadline)
    before = authorize()
    with outbox.lock:
        offer = outbox.pending_congregation_offer(marker=marker,deadline=deadline)
        audience,batch = decode_congregation_offer(offer)
        require((audience.desktop_id,audience.installation_id,audience.epoch_id) == before.identity()[:3])
        snapshot = canonical(_capture_snapshot(store,peers,connection,credential_id,
            owned_card_profile=True,pending_owned_card=True,congregation=offer))
        require(len(snapshot) <= MAX_SYNC)
        stream,_ = delivery_config(outbox.db)
        request = congregation_card_request(batch,stream)
        attempt = _prepare_committed_exchange(store,peers,connection,credential_id,request,
                                               witness_key=witness_key,congregation=offer)
    require(monotonic() < deadline and authorize() == before)
    return attempt,offer,snapshot,request


def send_committed_congregation(connection, *, peers, credential_id, witness_key, deadline, _prepare=None,renewed_sponsor=False):
    """Send only to a paired Portal that explicitly opted into the rehearsal."""
    import os
    from .assignment_sync import _accept_committed_ack
    from .haos_card_workspace import _open_haos_desktop_card_store
    from portal.haos_congregation_card_transport import CONGREGATION_CARD, send_congregation_frames
    from portal.haos_card_startup import _RENEW_COMMON_CARD
    from portal.haos_peer_transport import _read
    from portal.peer_pairing import Binding

    require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1" and monotonic() < deadline)
    require(type(renewed_sponsor) is bool and
            (not renewed_sponsor or os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1"))
    observed = peers.authorize_transport(connection,credential_id)
    before = Binding(*(getattr(observed,key) for key in Binding.__dataclass_fields__)).checked()
    connection.settimeout(min(deadline-monotonic(),3))
    connection.sendall(_RENEW_COMMON_CARD if renewed_sponsor else CONGREGATION_CARD)
    with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                      deadline=deadline) as store:
        owned,registry,credential,authorize,compare,_ = store._haos_card_exchange
        require(owned is connection and registry is peers and credential == credential_id
                and authorize() == before)
        require(_read(connection,1,deadline) == b"1")
        authorize()
        if _prepare is not None:
            require(callable(_prepare))
            _prepare(store)
            authorize()
        attempt,offer,snapshot,request = prepare_congregation_delivery(store,peers=peers,
                    connection=connection,credential_id=credential_id,witness_key=witness_key,deadline=deadline)
        require(renewed_sponsor==(decode_congregation_offer(offer)[1]["from_sequence"]==3))
        response,receipt,marker = send_congregation_frames(connection,offer=offer,snapshot=snapshot,
            request=request,authorize=authorize,compare_versions=compare,deadline=deadline)
        outbox = store._desktop_outbox
        with outbox.lock:
            state = outbox.verify()
            require(outbox._haos_card_marker_observation == (marker,outbox._fixture_marker)
                    and outbox._fixture_marker("verify",None,state) is True)
            return _accept_committed_ack(attempt,response,receipt,recheck=authorize)


def _first_common_offer_history(current, delivered, portal_signal, *, pending_account):
    """Distinguish a lost reply from an incompatible journal without writing either."""
    require(type(delivered) is int and type(pending_account) is bool)
    position = (current["stream_sequence"],delivered,portal_signal)
    if position == (0,0,b"1"):
        return "empty"
    if position == (1,1,b"2"):
        return "account_acknowledged"
    require(pending_account and position in ((1,0,b"1"),(1,0,b"2")))
    return "account_receipt_pending"


def _assert_pending_first_account(store, *, peers, connection, credential_id, binding, reviewed_actor):
    from datetime import datetime, timezone
    from assignment_sync import _capture_snapshot as capture_account
    from portal.haos_card_account_intake import _account_source
    from haos_card_authorization import ExpiredFirstCardApproval

    require(type(reviewed_actor) is tuple and len(reviewed_actor)==4)
    account,publisher,group,verify = reviewed_actor
    require(callable(verify))
    snapshot = capture_account(store,peers,connection,credential_id)
    _,event,target = _account_source(canonical(snapshot),binding)
    require((target.account_id,target.publisher_id,target.group_id)==(account,publisher,group))
    if datetime.now(timezone.utc)>=datetime.fromisoformat(event["payload"]["expires_at"].replace("Z","+00:00")):
        raise ExpiredFirstCardApproval("Den ventende kortgodkendelse er udløbet. Intet kort er reserveret.")
    verify()



class CommonPublicationAnchorUnavailable(ValueError):
    """The reviewed account that anchors the existing journal is unavailable."""


def choose_congregation_publication_member(link, *, peers, credential_id, witness_key, deadline,
                                         approved, appending):
    """Choose existing journal provenance, not a recipient. Never enroll or reserve here."""
    from contextlib import ExitStack
    import json
    import os
    from .haos_card_workspace import _open_haos_desktop_card_store
    from .desktop_outbox import _targeted_journal_offer
    from portal.haos_congregation_card_transport import CONGREGATION_CAPABILITY, CONGREGATION_APPEND_CAPABILITY
    from portal.haos_peer_transport import _read
    from portal.haos_targeted_reservation import decode_targeted_offer

    from portal.card_diagnostics import observe_common_preflight

    require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL")=="1" and monotonic()<deadline
            and type(appending) is bool and type(approved) is tuple and len(approved)>0)
    before = peers.authorize_transport(link,credential_id)
    link.settimeout(min(deadline-monotonic(),3))
    link.sendall(CONGREGATION_APPEND_CAPABILITY if appending else CONGREGATION_CAPABILITY)
    with ExitStack() as stack:
        with observe_common_preflight("desktop","LTM-CARD-342"):
            store = stack.enter_context(_open_haos_desktop_card_store(
                link,peers=peers,credential_id=credential_id,deadline=deadline))
        with observe_common_preflight("desktop","LTM-CARD-343"):
            signal = _read(link,1,deadline)
        outbox = store._desktop_outbox
        with outbox.lock:
            with observe_common_preflight("desktop","LTM-CARD-340"):
                current = outbox.verify()
                high = delivery_high(outbox.db)
                if appending:
                    require(current["stream_sequence"]==high==4 and signal==b"1")
                    target,_ = decode_targeted_offer(_targeted_journal_offer(outbox.db,current,2))
                    member = target.account_id,target.publisher_id
                else:
                    mode = _first_common_offer_history(current,high,signal,
                        pending_account=current["stream_sequence"]==1 and high==0)
                    if mode=="empty":
                        member = None
                    else:
                        row = outbox.db.execute("SELECT body FROM d20_events WHERE sequence=1").fetchone()
                        require(row is not None)
                        event = json.loads(row[0])
                        require(event["event_type"]=="authorization.snapshot")
                        member = tuple(event["payload"][k] for k in ("account_id","publisher_id"))
            if member is None:
                selected = approved[0]
            else:
                row = outbox.db.execute("SELECT local_publisher_id FROM d20_accounts WHERE account_id=? AND publisher_id=?",
                                        member).fetchone()
                with observe_common_preflight("desktop","LTM-CARD-341"):
                    if row is None or row[0] not in approved:
                        raise CommonPublicationAnchorUnavailable(
                            "Portal-adgangen bag den eksisterende korthistorik kan ikke bekræftes. Intet kort er reserveret.")
                    selected = row[0]
            require(outbox.verify()==current)
        require(monotonic()<deadline and peers.authorize_transport(link,credential_id)==before)
    return selected


def check_congregation_first_offer_pair(connection, *, peers, credential_id, witness_key, deadline,
                                        reviewed_actor=None):
    """Require both peers to agree on empty or first-account-only history."""
    import os
    from .haos_card_workspace import _open_haos_desktop_card_store
    from portal.haos_congregation_card_transport import CONGREGATION_CAPABILITY
    from portal.haos_peer_transport import _read
    from portal.peer_pairing import Binding

    require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1" and monotonic() < deadline)
    observed = peers.authorize_transport(connection,credential_id)
    before = Binding(*(getattr(observed,key) for key in Binding.__dataclass_fields__)).checked()
    connection.settimeout(min(deadline-monotonic(),3))
    connection.sendall(CONGREGATION_CAPABILITY)
    with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                      deadline=deadline) as store:
        owned,registry,credential,authorize,_,_ = store._haos_card_exchange
        require(owned is connection and registry is peers and credential == credential_id
                and authorize() == before)
        current = store._desktop_outbox.verify()
        high = delivery_high(store.db)
        pending = current["stream_sequence"]==1 and high==0
        mode = _first_common_offer_history(current,high,_read(connection,1,deadline),pending_account=pending)
        if mode == "account_receipt_pending":
            _assert_pending_first_account(store,peers=peers,connection=connection,
                credential_id=credential_id,binding=before,reviewed_actor=reviewed_actor)
        if mode == "account_acknowledged":
            from desktop_directory import read_delivered_account_scope

            require(type(reviewed_actor) is tuple and len(reviewed_actor) == 4)
            account,publisher,group,verify = reviewed_actor
            read_delivered_account_scope(store,account_id=account,publisher_id=publisher,group_id=group,
                                         role="publisher",_normal_haos=True,_current_review=verify)
        authorize()
    return mode


def rehearse_first_congregation_offer(store,accounts,journal,token,*,publisher_id,expected,
                                      paper_removed,gate,portal_pointer,deadline,direct_common=False):
    """Run the bounded private peer exchange for the first common card."""
    import os
    from .haos_card_account_sender import send_committed_first_card_account
    from .haos_reviewed_card_sender import _run_pending_exchange
    from haos_card_authorization import stage_normal_first_card_account
    from haos_normal_desktop_issue import (_check_first_card_content,_planned_portal_cards,
                                           freeze_fictional_desktop_card)
    from haos_card_offer import CardOfferCandidate,_eligible_card

    require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1"
            and type(expected) is CardOfferCandidate and paper_removed is True and monotonic() < deadline
            and type(direct_common) is bool)
    args = dict(publisher_id=publisher_id,gate=gate,portal_pointer=portal_pointer)
    with journal.checked_live_card_target(store,accounts,token,deadline=deadline,**args) as (access,verify):
        require((access.account_id,access.publisher_id,access.group_id,store.revision) ==
                (expected.account_id,expected.publisher_id,expected.group_id,expected.workspace_revision)
                and (direct_common or expected.card_id in _planned_portal_cards(store.require("settings","config"))))
        _eligible_card(store,expected.card_id)
        _check_first_card_content(store,store.require("cards",expected.card_id))
        verify()

    def first(link,**wire):
        return send_committed_first_card_account(link,**wire,_prepare=lambda checked:stage_normal_first_card_account(
            checked,store,accounts,journal,token,deadline=wire["deadline"],**args))

    def recover_first_receipt(link,**wire):
        # Do not keep the ordinary Store/account locks during the exchange:
        # Portal may ask the Desktop account worker for the same live scope.
        from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry
        from portal.peer_pairing import Binding

        peers, credential_id = wire["peers"],wire["credential_id"]
        observed = peers.authorize_transport(link,credential_id)
        require(type(peers) is HAOSDesktopCardPeerRegistry)
        binding = Binding(*(getattr(observed,key) for key in Binding.__dataclass_fields__)).checked()

        def verify_pending(checked):
            with journal.checked_live_card_target(store,accounts,token,deadline=wire["deadline"],**args) as (access,verify):
                require((access.account_id,access.publisher_id,access.group_id,store.revision)==
                        (expected.account_id,expected.publisher_id,expected.group_id,expected.workspace_revision))
                require(delivery_high(checked.db)==0)
                _assert_pending_first_account(checked,peers=peers,connection=link,credential_id=credential_id,
                    binding=binding,reviewed_actor=(access.account_id,access.publisher_id,access.group_id,verify))

        return send_committed_first_card_account(link,**wire,_prepare=verify_pending)

    def issue(link,**wire):
        return send_committed_congregation(link,**wire,_prepare=lambda checked:freeze_fictional_desktop_card(
            checked,store,accounts,journal,token,expected=expected,paper_removed=True,congregation=True,
            deadline=wire["deadline"],direct_common=direct_common,**args))

    def preflight(link,**wire):
        with journal.checked_live_card_target(store,accounts,token,deadline=wire["deadline"],**args) as (access,verify):
            require((access.account_id,access.publisher_id,access.group_id,store.revision) ==
                    (expected.account_id,expected.publisher_id,expected.group_id,expected.workspace_revision))
            return check_congregation_first_offer_pair(link,**wire,
                reviewed_actor=(access.account_id,access.publisher_id,access.group_id,verify))

    state = _run_pending_exchange(preflight,deadline=deadline)
    require(state in ("empty","account_acknowledged","account_receipt_pending"))
    if state == "empty":
        require(_run_pending_exchange(first,deadline=deadline)["contiguous_sequence"] == 1)
    elif state == "account_receipt_pending":
        require(_run_pending_exchange(recover_first_receipt,deadline=deadline)["contiguous_sequence"] == 1)
    result = _run_pending_exchange(issue,deadline=deadline)
    require(result["contiguous_sequence"] == 4)
    return result



def check_congregation_append_pair(link, *, peers, credential_id, witness_key, deadline,
                                    expected, predecessor, recheck):
    """Read both current journals before asking the operator to remove any paper card."""
    import os
    from .haos_card_workspace import _open_haos_desktop_card_store
    from .desktop_outbox import _targeted_journal_offer
    from portal.haos_congregation_card_transport import CONGREGATION_APPEND_CAPABILITY
    from portal.haos_peer_transport import _read
    from portal.haos_targeted_reservation import decode_targeted_offer

    require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL")=="1"
            and callable(recheck) and monotonic()<deadline)
    before = peers.authorize_transport(link,credential_id)
    link.settimeout(min(deadline-monotonic(),3))
    link.sendall(CONGREGATION_APPEND_CAPABILITY)
    with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,deadline=deadline) as cards:
        require(_read(link,1,deadline)==b"1" and peers.authorize_transport(link,credential_id)==before)
        outbox = cards._desktop_outbox
        with outbox.lock:
            current = outbox.verify()
            require(current["stream_sequence"]==delivery_high(outbox.db)==4)
            target,_ = decode_targeted_offer(_targeted_journal_offer(outbox.db,current,2))
            old = outbox.db.execute("SELECT local_id FROM d20_cards WHERE card_id=? AND ownership='reserved'",
                                     (target.card_id,)).fetchone()
            require(old is not None and (predecessor is None or old[0]==predecessor) and old[0]!=expected.card_id
                    and (target.account_id,target.publisher_id,target.group_id)==
                        (expected.account_id,expected.publisher_id,expected.group_id))
            require(outbox.verify()==current)
        recheck()
        require(monotonic()<deadline and peers.authorize_transport(link,credential_id)==before)
    return True


def rehearse_append_congregation_offer(store,accounts,journal,token,*,publisher_id,expected,
                                      paper_removed,gate,portal_pointer,deadline,predecessor=None,direct_common=False):
    """Private fixture only. Append one new card to the prior addressed loan."""
    import os
    from .haos_reviewed_card_sender import _run_pending_exchange
    from haos_normal_desktop_issue import freeze_fictional_desktop_card

    require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1"
            and paper_removed is True and monotonic() < deadline and type(direct_common) is bool)
    args = dict(publisher_id=publisher_id,gate=gate,portal_pointer=portal_pointer)

    def verify_legacy(link,**wire):
        with journal.checked_live_card_target(store,accounts,token,deadline=wire["deadline"],**args) as (access,verify):
            require((access.account_id,access.publisher_id,access.group_id)==recipient
                    and store.revision==expected.workspace_revision)
            return check_congregation_append_pair(link,**wire,expected=expected,
                predecessor=predecessor,recheck=verify)

    def append(link,**wire):
        return send_committed_congregation(link,**wire,_prepare=lambda checked:freeze_fictional_desktop_card(
            checked,store,accounts,journal,token,expected=expected,paper_removed=True,congregation=True,
            append_legacy=True,deadline=wire["deadline"],direct_common=direct_common,**args))

    from functools import partial
    from distrikt.app.haos_reviewed_card_return import pull_reviewed_card_return, send_reviewed_return_ack

    def current_recipient():
        with journal.checked_live_card_target(store,accounts,token,deadline=deadline,**args) as (access,verify):
            require((access.account_id,access.publisher_id,access.group_id)==recipient
                    and store.revision==expected.workspace_revision)
            verify()

    recipient = (expected.account_id,expected.publisher_id,expected.group_id)
    opts = dict(active_claim=True,expected=recipient,recheck=current_recipient)
    require(_run_pending_exchange(verify_legacy,deadline=deadline) is True)
    imported = _run_pending_exchange(partial(pull_reviewed_card_return,**opts),deadline=deadline)
    require(imported["contiguous_sequence"]==1)
    require(_run_pending_exchange(partial(send_reviewed_return_ack,**opts),deadline=deadline) is True)
    require(_run_pending_exchange(verify_legacy,deadline=deadline) is True)
    result = _run_pending_exchange(append,deadline=deadline)
    require(result["contiguous_sequence"] == 7)
    return result

def prepare_congregation_member_transfer(cards, *, peers, connection, credential_id, witness_key, deadline):
    """Seal the one pending member event against the acknowledged common offer."""
    from .desktop_outbox import _congregation_journal_offer

    owned,registry,credential,authorize,_,_ = cards._haos_card_exchange
    require(owned is connection and registry is peers and credential == credential_id and monotonic() < deadline)
    before = authorize()
    outbox = cards._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        starter = (3 if outbox.db.execute("""SELECT 1 FROM d20_targeted_recipients
            WHERE first_sequence=3 AND grant_sequence=5""").fetchone() is not None else 2)
        offer = _congregation_journal_offer(outbox.db,current,starter,pending=False)
        snapshot = _capture_snapshot(cards,peers,connection,credential_id,owned_card_profile=True,
                                     congregation=offer,congregation_member=True)
        stream,_ = delivery_config(cards.db)
        event = snapshot["events"][-1]
        batch = {key:current[key] for key in
            ("contract_version","installation_id","peer_id","security_epoch_id","stream_id")}
        sequence = event["stream_sequence"]
        batch.update(from_sequence=sequence,to_sequence=sequence,events=[event])
        body = {"batch":batch,"max_events":1,"receive_after":{"stream_id":stream,"sequence":0}}
        request = canonical(dict(contract_version=before.contract_version,installation_id=before.desktop_id,
            peer_id=before.portal_id,security_epoch_id=before.epoch_id,endpoint="/v1/sync/exchange",
            request_id=event["request_id"],operation_id=event["operation_id"],
            idempotency_key=str(uuid5(UUID(event["event_id"]),"ltm-haos-congregation-member")),
            occurred_at=event["occurred_at"],payload_sha256=digest(body),body=body))
        raw = canonical(snapshot)
        require(len(raw) <= MAX_SYNC)
        attempt = _prepare_committed_exchange(cards,peers,connection,credential_id,request,witness_key=witness_key)
    require(monotonic() < deadline and authorize() == before)
    return attempt,offer,raw,request


def _next_common_member(db, state, candidates, *, publisher_id=None):
    """Retry the exact pending member first; never replace it with a different one."""
    import json
    from portal.haos_congregation_member import MAX_COMMON_SEQUENCE

    high = delivery_high(db)
    sequence = state["stream_sequence"]
    require(type(candidates) is tuple and len(set(candidates)) == len(candidates)
            and 4 <= high <= sequence <= MAX_COMMON_SEQUENCE and sequence-high <= 1)
    mappings = dict(db.execute("SELECT local_publisher_id,account_id FROM main.d20_accounts"))
    if sequence != high:
        raw, = db.execute("SELECT body FROM main.d20_events WHERE sequence=?", (sequence,)).fetchone()
        event = json.loads(raw)
        require(event["event_type"] == "authorization.snapshot" and event["stream_sequence"] == sequence)
        pending = [local for local,account in mappings.items() if account == event["payload"]["account_id"]]
        require(len(pending) == 1 and pending[0] in candidates and publisher_id in (None,pending[0]))
        return pending[0]
    if publisher_id is not None:
        require(publisher_id in candidates)
        candidates = (publisher_id,)
    selected = next((local for local in candidates if local not in mappings),None)
    require(selected is None or high < MAX_COMMON_SEQUENCE)
    return selected


def rehearse_add_congregation_member(store,accounts,journal,token,*,publisher_id=None,gate,portal_pointer,deadline):
    """Reconcile the next existing live approval; never create or enable a Portal account."""
    import json
    import os
    from .assignment_sync import _accept_committed_ack
    from .haos_card_workspace import _open_haos_desktop_card_store
    from .haos_reviewed_card_sender import _run_pending_exchange
    from haos_card_authorization import stage_normal_first_card_account
    from portal.haos_card_delivery_transport import send_shared_group_reservation_frames
    from portal.haos_card_startup import _COMMON_MEMBER
    from portal.haos_peer_transport import _read
    from portal.peer_pairing import Binding

    require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1")

    def exchange(link, *, peers, credential_id, witness_key, deadline):
        observed = peers.authorize_transport(link,credential_id)
        before = Binding(*(getattr(observed,key) for key in Binding.__dataclass_fields__)).checked()
        link.settimeout(min(deadline-monotonic(),3))
        link.sendall(_COMMON_MEMBER)
        with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,deadline=deadline) as cards:
            owned,registry,credential,authorize,compare,_ = cards._haos_card_exchange
            require(owned is link and registry is peers and credential == credential_id and authorize() == before
                    and _read(link,1,deadline) == b"1")
            outbox = cards._desktop_outbox
            candidates = journal.approved_common_card_members(store,accounts,token)
            with outbox.lock:
                current = outbox.verify()
                selected = _next_common_member(outbox.db,current,candidates,publisher_id=publisher_id)
                pending = current["stream_sequence"] != delivery_high(cards.db)
            if selected is None:
                authorize()
                link.sendall(b"0")
                return None
            if not pending:
                stage_normal_first_card_account(cards,store,accounts,journal,token,publisher_id=selected,
                    gate=gate,portal_pointer=portal_pointer,deadline=deadline,congregation_member=True)
            link.sendall(b"1")
            authorize()
            attempt,offer,raw,request = prepare_congregation_member_transfer(cards,peers=peers,
                connection=link,credential_id=credential_id,witness_key=witness_key,deadline=deadline)
            event = json.loads(request)["body"]["batch"]["events"][0]

            def verify_member():
                with journal.checked_live_card_target(store,accounts,token,publisher_id=selected,
                        gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (access,recheck):
                    require((access.account_id,access.publisher_id,access.group_id) ==
                            tuple(event["payload"][k] for k in ("account_id","publisher_id","group_id")))
                    recheck()

            verify_member()
            response,receipt,marker = send_shared_group_reservation_frames(link,offer=offer,
                snapshot=raw,request=request,authorize=authorize,compare_versions=compare,deadline=deadline)
            require(marker._pair["portal"]["revision"] == receipt["proof"]["guard_revision"])
            verify_member()
            return _accept_committed_ack(attempt,response,receipt,recheck=authorize)

    return _run_pending_exchange(exchange,deadline=deadline)



def rehearse_sync_congregation_members(store,accounts,journal,token,*,gate,portal_pointer,deadline,max_transfers=4):
    """Bound one operator-started rehearsal; preserve already committed work on retry."""
    require(type(max_transfers) is int and 1 <= max_transfers <= 16 and monotonic() < deadline)
    completed = 0
    while completed < max_transfers and monotonic() < deadline:
        receipt = rehearse_add_congregation_member(store,accounts,journal,token,
                    gate=gate,portal_pointer=portal_pointer,deadline=deadline)
        if receipt is None:
            return dict(adopted=completed,up_to_date=True)
        completed += 1
    return dict(adopted=completed,up_to_date=False)
