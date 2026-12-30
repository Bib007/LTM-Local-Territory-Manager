"""Private Desktop fetch of an addressed, completed Portal return."""
from time import monotonic
from uuid import uuid4

from assignment_sync import _capture_snapshot
from desktop_inbox import _prepare_committed_portal_poll, adopt_portal_poll, high
from desktop_outbox import (_targeted_journal_offer, canonical, delivery_config, delivery_high, digest,
                            require)
from portal.card_delivery import MAX_SYNC, NORMAL_CARD_HISTORY_LIMIT
from portal.haos_card_delivery_transport import send_reviewed_card_frames
from portal.haos_card_startup import _REVIEWED_RETURN, _REVIEWED_SURRENDER, _REVIEWED_ACTIVE_CLAIM
from portal.haos_targeted_reservation import decode_targeted_offer
from portal.peer_pairing import Binding


def _check_selected_return(target, expected, recheck):
    require((expected is None and recheck is None) or
            (type(expected) is tuple and len(expected)==3 and callable(recheck)))
    if expected is not None:
        require((target.account_id,target.publisher_id,target.group_id)==expected)
        recheck()


def _seal_closing_receipt(store, *, target, authorize, witness_key, challenge, deadline, release=False,
                          active_claim=False, renewed_personal=False):
    """Capture the exact adopted D23 return without returning stored loan content."""
    import json

    from desktop_inbox import d24_enabled
    from portal.haos_return_closure import seal_addressed_return_receipt
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(release) is type(active_claim) is type(renewed_personal) is bool and not (release and active_claim)
            and not (renewed_personal and active_claim))
    last=5 if renewed_personal else 4
    binding = authorize()
    require(binding.identity()[:3] == (target.desktop_id,target.installation_id,target.epoch_id))
    outbox = store._desktop_outbox
    with outbox.lock:
        require(monotonic()<deadline and outbox.active is None and not outbox.db.in_transaction)
        state = outbox.verify()
        require(d24_enabled(outbox.db) and state["stream_sequence"]==last+int(release) and delivery_high(outbox.db)==last)
        saved,_ = decode_targeted_offer(_targeted_journal_offer(outbox.db,state,last-2))
        require(saved == target)
        cursor = high(outbox.db)
        require(cursor==1 if active_claim else 2+int(release) <= cursor <= NORMAL_CARD_HISTORY_LIMIT-int(not release))
        first = outbox.db.execute("SELECT envelope FROM main.d23_inbox WHERE sequence=1").fetchone()
        row = outbox.db.execute("""SELECT envelope,envelope_sha256,commit_id FROM main.d23_inbox
            WHERE sequence=?""",(cursor,)).fetchone()
        require(first is not None and row is not None)
        claim, terminal = json.loads(first[0]), json.loads(row[0])
        if release:
            preceding = outbox.db.execute("SELECT envelope FROM main.d23_inbox WHERE sequence=?",(cursor-1,)).fetchone()
            require(preceding is not None and terminal["event_type"]=="reservation.surrender"
                    and terminal["payload"]["handover_id"]==target.handover_id
                    and terminal["payload"]["tombstone"] is True)
            returned = json.loads(preceding[0])
        else:
            returned = terminal
        portal_stream,_ = delivery_config(outbox.db)
        card_scope = (target.card_id,target.generation)
        if active_claim:
            from desktop_outbox import _common_append_predecessor

            predecessor,_,durable_claim = _common_append_predecessor(outbox.db,state)
            require(predecessor==target and durable_claim["claim"]==claim)
        require(claim["event_type"] == "digital.claim"
                and returned["event_type"] == ("digital.claim" if active_claim else "digital.return")
                and (claim["payload"]["account_id"],claim["payload"]["publisher_id"]) == (target.account_id,target.publisher_id)
                and tuple(claim["payload"][k] for k in ("card_id","generation")) == card_scope
                and tuple(returned["payload"][k] for k in ("card_id","generation")) == card_scope
                and claim["payload"]["loan_id"] == returned["payload"]["loan_id"]
                and tuple(terminal["payload"][k] for k in ("card_id","generation")) == card_scope
                and returned["stream_sequence"] == cursor-int(release)
                and returned["stream_id"] == terminal["stream_id"] == portal_stream
                and returned["security_epoch_id"] == terminal["security_epoch_id"] == binding.epoch_id
                and terminal["stream_sequence"]==cursor and digest(terminal)==row[1])
        ack = dict(stream_id=portal_stream,security_epoch_id=binding.epoch_id,contiguous_sequence=cursor,
                   committed_watermark=cursor,commit_id=row[2])
        result = seal_addressed_return_receipt(key=witness_key,target=target,desktop=_pointer("desktop",state),
                                              challenge=challenge,return_event_digest=row[1],ack=ack,
                                              stage="claim" if active_claim else "surrender" if release else "return")
        require(monotonic()<deadline and outbox.verify()==state and authorize()==binding)
        return result


def _exchange_return(store, *, peers, connection, credential_id, authorize, compare_versions,
                     witness_key, deadline, record_progress=None, surrender_only=False, active_claim=False,
                     expected=None, recheck=None, renewed_personal=False):
    require(type(renewed_personal) is bool and not (renewed_personal and active_claim))
    last=5 if renewed_personal else 4
    binding = authorize()
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        require(current["stream_sequence"] == delivery_high(outbox.db) == last)
        offer = _targeted_journal_offer(outbox.db,current,last-2)
        portal_stream,_ = delivery_config(outbox.db)
        cursor = high(outbox.db)
    target,batch = decode_targeted_offer(offer)
    _check_selected_return(target,expected,recheck)
    snapshot = _capture_snapshot(store,peers,connection,credential_id,targeted=offer,
                                 owned_card_profile=not renewed_personal,terminal_return=not renewed_personal,
                                 renewed_personal_admitted=renewed_personal,
                                 renewed_return_ack=renewed_personal and surrender_only)
    require(snapshot["state"] == current and (target.desktop_id,target.installation_id,target.epoch_id)
            == binding.identity()[:3])
    def unexpired():
        # This is an import of the exact committed Portal receipt, not first
        # delivery. Portal must recheck the current scoped account; Desktop
        # still verifies the original bytes, live transport and new witness.
        require(monotonic() < deadline and authorize() == binding)
        _check_selected_return(target,expected,recheck)

    origin = batch["events"][-1]
    # Poll the whole bounded prefix until a separate Portal ACK exists.
    # Desktop verifies and deduplicates each previously adopted event.
    ids = {key:str(uuid4()) for key in ("request_id","operation_id","idempotency_key")}
    require(type(surrender_only) is bool and (not surrender_only or 2<=cursor<NORMAL_CARD_HISTORY_LIMIT))
    require(type(active_claim) is bool and (not active_claim or (not surrender_only and cursor in (0,1))))
    body = {"receive_after":{"stream_id":portal_stream,"sequence":cursor if surrender_only else 0},
            "max_events":1 if (surrender_only or active_claim) else NORMAL_CARD_HISTORY_LIMIT}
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
    if surrender_only:
        import json

        batch = json.loads(response)["result"]["batch"]
        event, = batch["events"]
        require(batch["from_sequence"]==batch["to_sequence"]==cursor+1
                and event["event_type"]=="reservation.surrender"
                and (event["payload"]["card_id"],event["payload"]["generation"],event["payload"]["handover_id"])
                    == (target.card_id,target.generation,target.handover_id))
    if active_claim:
        import json
        from portal.haos_congregation_claim_progress import check_common_claim_events

        result = json.loads(response)["result"]
        batch = result["batch"]
        require(result.get("more_available") is False and batch["from_sequence"]==batch["to_sequence"]==1)
        check_common_claim_events(batch["events"],audience=target,account_id=target.account_id,
                                   publisher_id=target.publisher_id,stream=portal_stream)
    ack = adopt_portal_poll(poll,response,proof)
    require(ack is not None and cursor <= ack["contiguous_sequence"] <= NORMAL_CARD_HISTORY_LIMIT)
    if surrender_only:
        with outbox.lock:
            state = outbox.verify()
            require(high(outbox.db)==cursor+1 and state["stream_sequence"]==last+1 and delivery_high(outbox.db)==last)
    if active_claim:
        require(ack["contiguous_sequence"]==1)
    if record_progress is not None:
        record_progress(store)
    return ack


def pull_reviewed_card_return(connection, *, peers, credential_id, witness_key, deadline, surrender_only=False, active_claim=False, expected=None, recheck=None):
    """Fetch one verified terminal return on an existing HAOS peer link."""
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry

    from haos_normal_desktop_issue import _record_adopted_card_progress
    from portal.haos_pair_setup import DESKTOP

    def record_progress(store):
        _record_adopted_card_progress(store,DESKTOP,common_claim=active_claim)

    require(type(peers) is HAOSDesktopCardPeerRegistry and monotonic() < deadline)
    before = peers.authorize_transport(connection,credential_id)
    remaining = deadline-monotonic()
    require(remaining > 0)
    connection.settimeout(min(remaining,3))
    require(type(surrender_only) is bool)
    require(type(active_claim) is bool and not (active_claim and surrender_only))
    if active_claim:
        import os
        require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL")=="1")
    connection.sendall(_REVIEWED_ACTIVE_CLAIM if active_claim else
                       _REVIEWED_SURRENDER if surrender_only else _REVIEWED_RETURN)
    with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                      deadline=deadline) as store:
        owned, registry, credential, authorize, compare, _ = store._haos_card_exchange
        require((owned,registry,credential) == (connection,peers,credential_id)
                and authorize() == Binding(*(getattr(before,k) for k in Binding.__dataclass_fields__)))
        return _exchange_return(store,peers=peers,connection=connection,credential_id=credential_id,
            authorize=authorize,compare_versions=compare,witness_key=witness_key,deadline=deadline,record_progress=None if surrender_only else record_progress,
            surrender_only=surrender_only,active_claim=active_claim,expected=expected,recheck=recheck)


def fetch_reviewed_card_return(*, deadline):
    """One bounded private check, not an automatic retry or a paper release."""
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange

    return _run_pending_exchange(pull_reviewed_card_return,deadline=deadline)


def fetch_reviewed_card_surrender(*, deadline, expected=None, recheck=None):
    """Import only the independently witnessed terminal surrender of the same card."""
    from functools import partial
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange

    return _run_pending_exchange(partial(pull_reviewed_card_return,surrender_only=True,expected=expected,recheck=recheck),deadline=deadline)


def send_reviewed_return_ack(connection, *, peers, credential_id, witness_key, deadline, release=False, active_claim=False, expected=None, recheck=None):
    """Send the stored addressed return receipt once, without returning paper custody."""
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry
    from portal.haos_card_startup import _REVIEWED_CLOSING_ACK, _REVIEWED_RELEASE, _REVIEWED_CLAIM_ACK

    require(type(peers) is HAOSDesktopCardPeerRegistry and type(release) is bool and monotonic()<deadline)
    before = peers.authorize_transport(connection,credential_id)
    remaining = deadline-monotonic()
    require(remaining>0)
    connection.settimeout(min(remaining,3))
    require(type(active_claim) is bool and not (active_claim and release))
    if active_claim:
        import os
        require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL")=="1")
    connection.sendall(_REVIEWED_CLAIM_ACK if active_claim else _REVIEWED_RELEASE if release else _REVIEWED_CLOSING_ACK)
    with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,deadline=deadline) as store:
        owned, registry, credential, authorize, compare, initial = store._haos_card_exchange
        binding = authorize()
        require((owned,registry,credential)==(connection,peers,credential_id)
                and binding==Binding(*(getattr(before,k) for k in Binding.__dataclass_fields__)))
        return _exchange_addressed_ack(store,peers=peers,connection=connection,credential_id=credential_id,
            authorize=authorize,compare=compare,initial=initial,witness_key=witness_key,deadline=deadline,
            release=release,active_claim=active_claim,expected=expected,recheck=recheck)


def _exchange_addressed_ack(store, *, peers, connection, credential_id, authorize, compare, initial, witness_key,
                              deadline, release=False, active_claim=False, expected=None, recheck=None,
                              renewed_personal=False):
    from datetime import datetime, timezone
    import json
    from portal.access_policy import uuid
    from portal.haos_card_delivery_transport import _frame

    require(type(renewed_personal) is bool and not (renewed_personal and active_claim))
    last=5 if renewed_personal else 4
    binding = authorize()
    outbox = store._desktop_outbox
    with outbox.lock:
        state = outbox.verify()
        require(state["stream_sequence"]==last+int(release) and delivery_high(outbox.db)==last)
        offer = _targeted_journal_offer(outbox.db,state,last-2)
    target,_ = decode_targeted_offer(offer)
    _check_selected_return(target,expected,recheck)
    snapshot = _capture_snapshot(store,peers,connection,credential_id,targeted=offer,
                                 owned_card_profile=not renewed_personal,terminal_return=not renewed_personal,
                                 addressed_release=release,renewed_personal_admitted=renewed_personal,
                                 renewed_return_ack=renewed_personal)
    require(snapshot["state"]==state)
    _frame(connection,b"T",MAX_SYNC,deadline,offer)
    _frame(connection,b"O",MAX_SYNC,deadline,canonical(snapshot))
    challenge = uuid(_frame(connection,b"H",36,deadline).decode("ascii"))
    wire = _seal_closing_receipt(store,target=target,authorize=authorize,witness_key=witness_key,
                                 challenge=challenge,deadline=deadline,release=release,active_claim=active_claim,
                                 renewed_personal=renewed_personal)
    from scripts.ltm2_fictional_pair_marker import _pointer
    ack_body = json.loads(wire)["body"]
    require(ack_body["desktop"]==initial._pair["desktop"]==_pointer("desktop",state))
    ids = {key:str(uuid4()) for key in ("request_id","operation_id","idempotency_key")}
    endpoint = "/v1/sync/exchange" if release else "/v1/sync/ack"
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if release:
        from assignment_sync import _prepare_committed_exchange
        from desktop_outbox import delivery_batch

        with outbox.lock:
            require(outbox.verify()==state)
            batch,_ = delivery_batch(outbox.db,state,last+1,last+1,None)
        event,=batch["events"]
        require(event==snapshot["events"][-1] and event["event_type"]=="reservation.release")
        ids = {"request_id":event["request_id"],"operation_id":event["operation_id"],
               "idempotency_key":event["event_id"]}
        timestamp=event["occurred_at"]
        body=dict(batch=batch,receive_after={"stream_id":ack_body["ack"]["stream_id"],"sequence":0},max_events=1)
    else:
        body={"ack":ack_body["ack"]}
    message = dict(installation_id=binding.desktop_id,peer_id=binding.portal_id,
        security_epoch_id=binding.epoch_id,contract_version=binding.contract_version,endpoint=endpoint,
        occurred_at=timestamp,payload_sha256=digest(body),body=body,**ids)
    request=canonical(message)
    if release:
        attempt=_prepare_committed_exchange(store,peers,connection,credential_id,request,witness_key=witness_key)
    authorize()
    _check_selected_return(target,expected,recheck)
    _frame(connection,b"C",2048,deadline,wire)
    _frame(connection,b"Q",8192,deadline,request)
    before_write = compare()
    after_write = compare()
    require(before_write._pair["desktop"]==after_write._pair["desktop"]==ack_body["desktop"]
            and after_write._pair["portal"]["revision"]in (before_write._pair["portal"]["revision"],before_write._pair["portal"]["revision"]+1))
    raw = _frame(connection,b"E",MAX_SYNC,deadline)
    if release:
        from assignment_sync import _accept_committed_ack

        proof_raw=_frame(connection,b"R",16384,deadline)
        proof=json.loads(proof_raw)
        require(canonical(proof)==proof_raw and proof["proof"]["guard_revision"]==after_write._pair["portal"]["revision"])
        def check():
            require(authorize()==binding)
            _check_selected_return(target,expected,recheck)

        receipt=_accept_committed_ack(attempt,raw,proof,recheck=check)
        with outbox.lock:
            require(receipt["contiguous_sequence"]==delivery_high(outbox.db)==last+1)
            outbox.verify()
        return True
    result = json.loads(raw)
    require(type(result) is dict and canonical(result)==raw and result.get("status")=="committed"
            and all(result.get(field)==message[field] for field in
                    ("request_id","operation_id","endpoint","contract_version"))
            and result.get("result",{}).get("accepted_ack")==body["ack"]
            and authorize()==binding and monotonic()<deadline)
    return True


def process_renewed_haos_return(profile, *, root, deadline):
    """Run only for the separately admitted three-to-five personal offer."""
    import os
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from portal.haos_card_startup import (_RENEW_RETURN_POLL,_RENEW_RETURN_ACK,
                                          _RENEW_RETURN_SURRENDER,_RENEW_RETURN_RELEASE)
    from portal.haos_pair_setup import DESKTOP

    require(os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1" and root==DESKTOP)
    def step(tag):
        def exchange(link, *, peers, credential_id, witness_key, deadline):
            require(monotonic()<deadline)
            link.settimeout(min(3,deadline-monotonic()))
            link.sendall(tag)
            with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,
                                               deadline=deadline) as store:
                owned,registry,credential,authorize,compare,initial=store._haos_card_exchange
                require((owned,registry,credential)==(link,peers,credential_id))
                fields=dict(peers=peers,connection=link,credential_id=credential_id,authorize=authorize,
                            witness_key=witness_key,deadline=deadline,renewed_personal=True)
                if tag in (_RENEW_RETURN_POLL,_RENEW_RETURN_SURRENDER):
                    return _exchange_return(store,compare_versions=compare,
                        surrender_only=tag==_RENEW_RETURN_SURRENDER,**fields)
                released=tag==_RENEW_RETURN_RELEASE
                require(_exchange_addressed_ack(store,compare=compare,initial=initial,release=released,**fields) is True)
                if released:
                    return _complete_renewed_paper_return(profile,store,root,authorize=authorize,deadline=deadline)
                return True
        return _run_pending_exchange(exchange,deadline=deadline)

    require(step(_RENEW_RETURN_POLL)["contiguous_sequence"]==2)
    require(step(_RENEW_RETURN_ACK) is True)
    require(step(_RENEW_RETURN_SURRENDER)["contiguous_sequence"]==3)
    try:
        return step(_RENEW_RETURN_RELEASE)
    except TimeoutError:
        # Resend only the durable terminal release, with the original event
        # and idempotency identifiers. The peer must prove its exact receipt
        # if it already committed. Never create or resend an approval.
        require(monotonic()<deadline)
        return step(_RENEW_RETURN_RELEASE)


def _complete_renewed_paper_return(profile, store, root, *, authorize, deadline):
    """Project only a durably acknowledged renewed personal release to paper."""
    import json
    from desktop_inbox import high
    from haos_normal_desktop_issue import (_fictional_source, _paper_return_name, _read_card_sidecar,
                                            _record_adopted_card_progress, _write_card_sidecar)

    outbox = store._desktop_outbox
    require(_fictional_source(profile,root) and outbox.root==root/"card-journal"/"workspace"
            and callable(authorize) and monotonic()<deadline)
    binding = authorize()
    with profile.lock,outbox.lock:
        state = outbox.verify()
        require(state["stream_sequence"]==delivery_high(outbox.db)==6 and high(outbox.db)==3)
        target,_ = decode_targeted_offer(_targeted_journal_offer(outbox.db,state,3))
        require((target.desktop_id,target.installation_id,target.epoch_id)==binding.identity()[:3]
                and target.authorization_revision==3)
        row = outbox.db.execute("""SELECT local_id,ownership,projected_loan_id,projected_account_id
            FROM d20_cards WHERE card_id=?""",(target.card_id,)).fetchone()
        require(row is not None and tuple(row[1:])==("desktop",None,None))
        local_id = row[0]
        fence = {"card_id":local_id,"handoff_id":target.card_id}
        require(_read_card_sidecar(root,"paper-handoff.json",set(fence))==fence)
        release, = outbox.db.execute("SELECT body FROM d20_events WHERE sequence=6").fetchone()
        event = json.loads(release)
        receipt, = outbox.db.execute("""SELECT commit_id FROM d21_delivery
            WHERE first_sequence=6 AND last_sequence=6""").fetchone()
        adopted = outbox.db.execute("SELECT event_id,commit_id FROM d23_inbox WHERE sequence=3").fetchone()
        data = event["payload"]
        require(event["event_type"]=="reservation.release"
                and (data["card_id"],data["generation"],data["handover_id"])
                    ==(target.card_id,target.generation,target.handover_id)
                and (data["target"],data["proof_kind"])==("in_box","surrender")
                and tuple(adopted)==(data["proof_event_id"],data["closing_commit_id"]))
        record = dict(fence,guard_sha256=digest(state),release_event_id=event["event_id"],portal_commit_id=receipt)
        name = _paper_return_name(fence["handoff_id"])
        saved = _read_card_sidecar(root,name,set(record))
        require(saved in (None,record))

        def check():
            require(monotonic()<deadline and authorize()==binding and outbox.verify()==state
                    and _read_card_sidecar(root,"paper-handoff.json",set(fence))==fence)

        # Write the return history first. A failure at any point keeps at
        # least one hold in place, and the same exact receipt can be retried.
        _record_adopted_card_progress(store,root)
        with profile.transaction():
            profile._clear_returned_portal_hold(local_id,fence["handoff_id"],check=check)
        check()
        if saved is None:
            try:
                _write_card_sidecar(root,name,record)
            except FileExistsError:
                require(_read_card_sidecar(root,name,set(record))==record)
        return local_id


def acknowledge_reviewed_card_return(*, deadline, expected=None, recheck=None):
    """One stock private exchange; callers must separately witness any later release."""
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange

    from functools import partial

    return _run_pending_exchange(partial(send_reviewed_return_ack,expected=expected,recheck=recheck),deadline=deadline)



def deliver_reviewed_card_release(*, deadline, expected=None, recheck=None):
    """Deliver one exact already committed Desktop release event."""
    from functools import partial
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange

    return _run_pending_exchange(partial(send_reviewed_return_ack,release=True,expected=expected,recheck=recheck),deadline=deadline)



def reconcile_return_for_group(*, wake, root, recheck, deadline):
    """Complete only the already returned personal card of this reviewed publisher."""
    from haos_normal_desktop_issue import _portal_progress_state, _portal_publication_state
    from portal.haos_peer_transport import ReviewedGroupWake

    require(type(wake) is ReviewedGroupWake and callable(recheck) and monotonic()<deadline)
    selected=_portal_publication_state(root)
    if selected is None or selected[1]!="personal":
        return False
    progress=_portal_progress_state(root,selected[0])
    if progress is None or progress.get("state")!="returned":
        return False
    expected=(wake.account,wake.query.publisher_id,wake.query.old_group_id)
    fields=dict(expected=expected,recheck=recheck,deadline=deadline)
    # The progress sidecar is a scheduling hint only. The original signed
    # addressed offer and exact guarded receipt must agree on every link.
    phase="acknowledge"
    try:
        require(recheck() is not False and acknowledge_reviewed_card_return(**fields) is True)
        phase="surrender"
        fetched=fetch_reviewed_card_surrender(**fields)
        require(type(fetched) is dict and type(fetched.get("contiguous_sequence")) is int)
        phase="release"
        require(deliver_reviewed_card_release(**fields) is True)
        recheck()
    except Exception as error:
        from pathlib import Path
        from traceback import extract_tb

        known={"haos_reviewed_card_return.py","haos_card_delivery_transport.py","haos_publisher_selection.py",
               "haos_peer_transport.py","haos_reviewed_card_sender.py","assignment_sync.py","desktop_outbox.py",
               "desktop_inbox.py","ltm2_fictional_pair_marker.py","haos_card_workspace.py","haos_card_source.py",
               "haos_return_closure.py","haos_targeted_reservation.py","access_policy.py"}
        sites=[f"{Path(site.filename).name}:{site.lineno}" for site in extract_tb(error.__traceback__)
               if Path(site.filename).name in known]
        print(f"LTM-ADDRESSED-CLOSURE-CHECKPOINT desktop {phase} {' '.join(sites[-4:])}",flush=True)
        raise
    print("LTM-ADDRESSED-CLOSURE-CHECKPOINT desktop completed",flush=True)
    return True
