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


def _prepared_reviewed_card(store, *, peers, connection, credential_id, binding, witness_key,
                            renewed_personal=False):
    require(type(renewed_personal) is bool)
    prior=2 if renewed_personal else 1
    last=prior+3
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        require(current["stream_sequence"] == last and delivery_high(outbox.db) == prior)
        offer = targeted_offer(outbox.db,current,prior+1)
        portal_stream,_ = delivery_config(outbox.db)
    recipient,batch = decode_targeted_offer(offer)
    require((recipient.desktop_id,recipient.installation_id,recipient.epoch_id) == binding.identity()[:3])
    require((batch["from_sequence"],batch["to_sequence"]) == (prior+1,last))
    # Refuse raw PDFs, IB or private material at the sender as well as receiver.
    projection = batch["events"][1]["payload"]
    require(projection.get("ib_count",0) == 0 and not projection.get("ib_entries"))
    verify_front_only(projection["card"])
    snapshot = _capture_snapshot(store,peers,connection,credential_id,targeted=offer,
                                 owned_card_profile=not renewed_personal,pending_owned_card=not renewed_personal,
                                 next_targeted_span=renewed_personal)
    if renewed_personal:
        with outbox.lock:
            ack=outbox.db.execute("SELECT commit_id FROM d21_delivery WHERE first_sequence=2 AND last_sequence=2").fetchone()
            require(ack is not None and outbox.verify()==current and recipient.authorization_revision==3)
            snapshot["directory_delivery_commit"]=ack[0]
    require(snapshot["state"] == current and snapshot["events"][prior:] == batch["events"])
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
    expires = datetime.fromisoformat(snapshot["events"][prior-1]["payload"]["expires_at"].replace("Z","+00:00"))
    return offer,raw_snapshot,request,expires,attempt


def _exchange_reviewed_card(store, *, peers, connection, credential_id, authorize, compare_versions,
                             witness_key, deadline, renewed_personal=False):
    binding = authorize()
    offer,snapshot,request,expires,attempt = _prepared_reviewed_card(store,peers=peers,
        connection=connection,credential_id=credential_id,binding=binding,witness_key=witness_key,
        renewed_personal=renewed_personal)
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
    from contextlib import ExitStack
    from concurrent.futures import ThreadPoolExecutor

    from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry
    from portal.haos_card_startup import _CARD_PORT
    from portal.haos_pair_setup import DESKTOP
    from portal.haos_peer_transport import _addresses, _paths, _relay
    from portal.peer_tls import private_key_path

    from portal.card_diagnostics import observe_common_preflight

    require(type(deadline) in (float,int) and monotonic() < deadline)
    deadline = min(deadline,monotonic()+7)
    with observe_common_preflight("desktop","LTM-CARD-337"):
        desktop,portal = _addresses()
    with observe_common_preflight("desktop","LTM-CARD-339"):
        peers = HAOSDesktopCardPeerRegistry()
        current = peers.transport_credential()
        initial = peers.binding(current)
        with open(private_key_path(DESKTOP/"card-startup-receipt.key"),"rb") as file:
            key = file.read(33)
        require(len(key) == 32)

    def relay_checked(listener):
        with observe_common_preflight("desktop","LTM-CARD-338"):
            _relay(listener,desktop,portal,deadline,port=_CARD_PORT,
                   byte_budget=4*MAX_SYNC+512*1024)

    with socket.socket() as listener:
        with observe_common_preflight("desktop","LTM-CARD-338"):
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            listener.bind(("127.0.0.1",initial.port))
            listener.listen(1)
        with ThreadPoolExecutor(max_workers=1) as pool, ExitStack() as stack:
            relay = pool.submit(relay_checked,listener)
            with observe_common_preflight("desktop","LTM-CARD-339"):
                link = stack.enter_context(peers.open_transport(current,**_paths(DESKTOP/"desktop-peer")))
                require(peers.authorize_transport(link,current) == initial)
            result = exchange(link,peers=peers,credential_id=current,witness_key=key,deadline=deadline)
            stack.close()
            relay.result(timeout=max(.1,deadline-monotonic()))
    return result


def _with_reviewed_transfer_card_link(ordinary_store, *, wake, desktop, portal, revalidate, deadline, joined, accept):
    from distrikt.app.haos_card_workspace import _authorize_haos_desktop_card_peer,_open_haos_desktop_card_store
    from portal.haos_card_startup import _TRANSFER_CARD_FENCE,_TRANSFER_JOINED_DRAIN
    from portal.haos_peer_transport import ReviewedGroupWake,_desktop_exchange,_read_scope_frame,_send_scope_frame
    from portal.haos_version_gate import VersionPointer

    require(type(wake) is ReviewedGroupWake and type(desktop) is type(portal) is VersionPointer
            and (desktop.role,portal.role)==("desktop","portal") and callable(revalidate)
            and type(joined) is bool and callable(accept))

    def exchange(connection,*,peers,credential_id,witness_key,deadline):
        require(revalidate(desktop,portal,deadline) is True)
        # The registry returns LocalBinding; the guarded store compares a
        # normalized Binding. Normalize via the same two-registry verifier
        # before and after the exchange, never by relaxing the comparison.
        binding,authorize_before,deadline=_authorize_haos_desktop_card_peer(connection,peers=peers,
                                                                             credential_id=credential_id,deadline=deadline)
        require(authorize_before()==binding)
        connection.settimeout(max(.001,deadline-monotonic()))
        connection.sendall(_TRANSFER_JOINED_DRAIN if joined else _TRANSFER_CARD_FENCE)
        _send_scope_frame(connection,{"wake":wake.body(),"desktop":desktop.request_value(),"portal":portal.request_value()},deadline)
        require(_read_scope_frame(connection,deadline)=={"status":"reviewed_scope_requested"})
        require(_desktop_exchange(verify_version=True,access_store=ordinary_store,expected_wake=(wake,(desktop,portal)))
                =="verified")
        with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,deadline=deadline) as store:
            _,_,_,authorize,compare,_=store._haos_card_exchange
            require(authorize()==binding)
            receipt=_read_scope_frame(connection,deadline)
            current=compare()
            require(authorize()==authorize_before()==binding and revalidate(desktop,portal,deadline) is True)
            return accept(store,receipt,binding,authorize,current,deadline)

    return _run_pending_exchange(exchange,deadline=deadline)


def prepare_first_reviewed_card_account(store,accounts,token,*,journal,local_id,wake,desktop,portal,gate,
                                        revalidate,deadline):
    """Reuse the stock first-card account exchange without issuing any card."""
    from distrikt.app.haos_card_account_sender import send_committed_first_card_account
    from haos_card_authorization import stage_normal_first_card_account
    from portal.haos_peer_transport import ReviewedGroupWake

    require(type(wake) is ReviewedGroupWake and callable(revalidate))

    def exchange(connection,*,deadline,**wire):
        require(revalidate(desktop,portal,deadline) is True)
        with journal.checked_live_card_target(store,accounts,token,publisher_id=local_id,gate=gate,
                                             portal_pointer=portal,deadline=deadline) as (member,check):
            require((member.account_id,member.publisher_id,member.group_id,member.revision,member.enabled)
                    ==(wake.account,wake.query.publisher_id,wake.query.old_group_id,wake.query.access_revision,True))
            check()

        return send_committed_first_card_account(connection,deadline=deadline,**wire,
            _prepare=lambda checked:stage_normal_first_card_account(checked,store,accounts,journal,token,
                    publisher_id=local_id,gate=gate,portal_pointer=portal,deadline=deadline,expected_access=member))

    receipt=_run_pending_exchange(exchange,deadline=deadline)
    require(type(receipt) is dict and receipt.get("contiguous_sequence")==1
            and receipt.get("committed_watermark")==1 and revalidate(desktop,portal,deadline) is True)
    return {"status":"first_card_account_confirmed"}


def fence_reviewed_group_cards(ordinary_store, *, wake, desktop, portal, revalidate, deadline):
    """Independent V2 card role + bounded V1 paired recheck for one reviewed intent."""
    from portal.haos_version_gate import VersionPointer

    def accept(store,receipt,binding,authorize,marker,deadline):
        require(receipt.keys()=={"status","card_pointer","cards_pending","card_ib_pending"}
                and receipt["status"]=="old_card_admissions_fenced"
                and all(type(receipt[key]) is bool for key in ("cards_pending","card_ib_pending"))
                and type(receipt["card_pointer"]) is dict and receipt["card_pointer"].keys()=={"revision","digest"})
        pointer=VersionPointer("portal",**receipt["card_pointer"])
        require(marker._pair["portal"]==pointer.request_value())
        return receipt

    return _with_reviewed_transfer_card_link(ordinary_store,wake=wake,desktop=desktop,portal=portal,
                        revalidate=revalidate,deadline=deadline,joined=False,accept=accept)


def prepare_or_retire_reviewed_group(ordinary,accounts,token,*,owner,local_id,wake,desktop,portal,
                                     revalidate,gate,deadline,retire):
    """Run exactly the owner's requested dry-read or separate old-scope retirement."""
    from dataclasses import replace
    from portal.haos_directory_receipts import DesktopDirectoryReceipts
    from portal.haos_peer_transport import VerifiedDesktopScope,VerifiedGroupIntent,WitnessedGroupDrain
    from portal.haos_version_gate import HAOSVersionGate
    from distrikt.app.haos_card_workspace import apply_reviewed_joined_group_drain

    require(type(retire) is bool)

    def accept(cards,receipt,binding,authorize,marker,deadline):
        require(receipt.keys()=={"status","report"} and receipt["status"]=="portal_joined_drain_observed")
        scope=VerifiedDesktopScope(wake.account,wake.query.publisher_id,wake.query.old_group_id,
            wake.query.access_revision,True,binding.portal_id,binding.epoch_id,desktop,binding=replace(binding,contract_version="1.0.0"))
        intent=VerifiedGroupIntent(scope,wake.query,wake.intent_revision,portal)
        observation=WitnessedGroupDrain.from_body(intent,receipt["report"])
        require(marker._pair["portal"]==observation.card_pointer.request_value())
        directory=DesktopDirectoryReceipts(gate=HAOSVersionGate.load(owner.root,role="desktop",channel="directory"),
            binding=binding,read_pair=lambda:observation.directory_pointer,recheck=authorize,deadline=deadline)
        return apply_reviewed_joined_group_drain(cards,directory,ordinary,accounts,token,local_publisher_id=local_id,
            observation=observation,account_gate=gate,read_portal=lambda:portal,authorize=authorize,deadline=deadline,
            retire=retire)

    return _with_reviewed_transfer_card_link(ordinary,wake=wake,desktop=desktop,portal=portal,revalidate=revalidate,
                                              deadline=deadline,joined=True,accept=accept)


def stage_reviewed_transfer_sides(ordinary,*,owner,wake,desktop,portal,gate,revalidate,deadline,disabled_owner=None,active_owner=None,terminal=False):
    """Exchange guarded prospective side rows only, after both exact V1 commitments."""
    from dataclasses import replace

    from distrikt.app.haos_card_workspace import (_authorize_haos_desktop_card_peer,_open_haos_desktop_card_store,read_reviewed_group_card_side_stage,
                                                   stage_reviewed_group_card_remap)
    from portal.haos_card_startup import (_TRANSFER_SIDE_STAGE,_TRANSFER_DISABLED_STAGE,_TRANSFER_ACTIVE_STAGE,_TRANSFER_FINAL_STAGE)
    from portal.haos_directory_receipts import DesktopDirectoryReceipts,current_desktop_directory_pointer
    from portal.haos_peer_transport import (CommittedGroupRemap,GroupSideReceipt,VerifiedDesktopScope,VerifiedGroupRetirement,
        _desktop_exchange,_read_scope_frame,_send_scope_frame,checked_group_side_agreement)
    from portal.haos_version_gate import HAOSVersionGate,VersionPointer

    require((disabled_owner is None or (type(disabled_owner) is tuple and len(disabled_owner)==3))
            and (active_owner is None or (type(active_owner) is tuple and len(active_owner)==3))
            and (disabled_owner is None or active_owner is None)
            and type(terminal) is bool and (not terminal or active_owner is not None))
    def exchange(connection,*,peers,credential_id,witness_key,deadline):
        binding,authorize,deadline=_authorize_haos_desktop_card_peer(connection,peers=peers,
                                                                    credential_id=credential_id,deadline=deadline)
        require(revalidate(desktop,portal,deadline) is True)
        member=owner.read_portal_access(ordinary,account_id=wake.account,gate=gate,read_portal=lambda:portal,deadline=deadline)
        retired=owner.verified_group_retirement(account=wake.account,query=wake.query,member=member,current=desktop)
        target=owner.verified_reviewed_group_target(ordinary,account=wake.account,query=wake.query,member=member,current=desktop)
        digest=owner.verified_pending_group_remap(account=wake.account,target=target,revision=member.revision,current=desktop)
        scope=VerifiedDesktopScope(member.account_id,member.publisher_id,member.group_id,member.revision,False,
            binding.portal_id,binding.epoch_id,desktop,binding=replace(binding,contract_version="1.0.0"))
        plan=CommittedGroupRemap(VerifiedGroupRetirement(scope,wake.query,retired,portal,target,digest),digest)

        def current():
            require(authorize()==binding and revalidate(desktop,portal,deadline) is True)
            return plan

        directory_start=current_desktop_directory_pointer(owner.root/"directory-journal",binding,authorize=authorize)
        connection.settimeout(max(.001,deadline-monotonic()))
        connection.sendall(_TRANSFER_FINAL_STAGE if terminal else _TRANSFER_ACTIVE_STAGE if active_owner is not None else
                           _TRANSFER_SIDE_STAGE if disabled_owner is None else _TRANSFER_DISABLED_STAGE)
        _send_scope_frame(connection,{"wake":wake.body(),"desktop":desktop.request_value(),"portal":portal.request_value(),
            "directory":directory_start},deadline)
        require(_read_scope_frame(connection,deadline)=={"status":"reviewed_plan_requested"})
        require(_desktop_exchange(verify_version=True,access_store=ordinary,expected_wake=(wake,(desktop,portal)),
                                  _expected_side_plan=True)=="verified")
        with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,deadline=deadline) as store:
            _,_,_,_,compare,marker=store._haos_card_exchange
            if active_owner is not None:
                delivered=_deliver_reviewed_active_stage(store,ordinary,active_owner,plan,marker=marker,peers=peers,
                    connection=connection,credential_id=credential_id,witness_key=witness_key,authorize=authorize,
                    compare=compare,recheck=current,deadline=deadline,
                    directory_gate=HAOSVersionGate.load(owner.root,role="desktop",channel="directory"),
                    _terminal=terminal)
                if not terminal:
                    return delivered
                return _finish_reviewed_target_account(store,ordinary,active_owner,plan,delivered,
                    connection=connection,authorize=authorize,compare=compare,recheck=current,deadline=deadline,
                    owner=owner,account_gate=gate,serve_scope=lambda target:_desktop_exchange(
                        verify_version=True,access_store=ordinary,_expected_target=target)=="verified")
            preliminary=_read_scope_frame(connection,deadline)
            require(preliminary.keys()=={"status","directory"} and preliminary["status"]=="portal_side_prepared"
                    and type(preliminary["directory"]) is dict and preliminary["directory"].keys()=={"revision","digest"})
            directory_portal=VersionPointer("portal",**preliminary["directory"])
            directory=DesktopDirectoryReceipts(gate=HAOSVersionGate.load(owner.root,role="desktop",channel="directory"),
                binding=binding,read_pair=lambda:directory_portal,recheck=authorize,deadline=deadline)
            ddir=directory.stage_reviewed_group_remap(plan,recheck=current)
            _send_scope_frame(connection,{"directory":ddir.request_value()},deadline)
            compare()
            stage_reviewed_group_card_remap(store,plan=plan,recheck=current)
            _send_scope_frame(connection,{"status":"desktop_side_prepared"},deadline)
            marker=compare()
            receipt=_read_scope_frame(connection,deadline)
            require(receipt.keys()=={"status","old_card_revision","cards","directory"}
                    and receipt["status"]=="portal_sides_witnessed" and current()==plan
                    and receipt["cards"]==[marker._pair["desktop"],marker._pair["portal"]]
                    and receipt["directory"]==[ddir.request_value(),directory_portal.request_value()])
            card=read_reviewed_group_card_side_stage(store,plan=plan,recheck=current)
            dir_role=directory.read_reviewed_group_side_stage(plan,recheck=current)
            pcard=GroupSideReceipt(plan,"cards","portal",card.desktop,card.portal,receipt["old_card_revision"])
            pdir=GroupSideReceipt(plan,"directory","portal",dir_role.desktop,dir_role.portal)
            sides=(card,pcard,dir_role,pdir)
            checked=checked_group_side_agreement(plan,sides)
            if disabled_owner is None:
                return {"status":checked["status"]}
            return _deliver_reviewed_disabled_stage(store,ordinary,disabled_owner,plan,sides,peers=peers,
                connection=connection,credential_id=credential_id,witness_key=witness_key,authorize=authorize,
                compare=compare,recheck=current,deadline=deadline)

    return _run_pending_exchange(exchange,deadline=deadline)


def _deliver_reviewed_disabled_stage(store,ordinary,owner_review,plan,sides,*,peers,connection,
                                      credential_id,witness_key,authorize,compare,recheck,deadline):
    from uuid import UUID,uuid5

    from assignment_sync import _accept_committed_ack,_prepare_committed_exchange
    from desktop_outbox import canonical,delivery_config,digest,delivery_high
    from distrikt.app.haos_card_workspace import write_reviewed_disabled_target_snapshot
    from portal.haos_card_delivery_transport import _frame,send_exact_reviewed_transfer_frames

    accounts,token,local=owner_review
    outbox=store._desktop_outbox
    before=outbox.verify()
    # A pending or unacknowledged prefix cannot be overwritten/replayed here.
    require(delivery_high(outbox.db)==before["stream_sequence"] and recheck()==plan)
    _frame(connection,b"P",8192,deadline,canonical(before))
    require(_frame(connection,b"A",1,deadline)==b"1")

    def current_sides():
        require(recheck()==plan and outbox.verify()==before)
        return sides

    event=write_reviewed_disabled_target_snapshot(store,ordinary,accounts,token,
        local_publisher_id=local,plan=plan,read_sides=current_sides)
    after=outbox.verify()
    require(event["stream_sequence"]==before["stream_sequence"]+1
            and outbox.db.execute("SELECT 1 FROM main.d66_directory_admin WHERE event_id=?",
                                (event["event_id"],)).fetchone() is not None)
    sequence=event["stream_sequence"]
    portal_stream,_=delivery_config(outbox.db)
    ids={k:after[k] for k in ("contract_version","installation_id","peer_id","security_epoch_id")}
    batch=dict(ids,stream_id=after["stream_id"],from_sequence=sequence,to_sequence=sequence,events=[event])
    body={"batch":batch,"max_events":1,"receive_after":{"stream_id":portal_stream,"sequence":0}}
    key=str(uuid5(UUID(event["event_id"]),"ltm-reviewed-disabled-target"))
    request=canonical(dict(ids,endpoint="/v1/sync/exchange",request_id=event["request_id"],
        operation_id=event["operation_id"],idempotency_key=key,occurred_at=event["occurred_at"],
        payload_sha256=digest(body),body=body))
    prepared=_prepare_committed_exchange(store,peers,connection,credential_id,request,witness_key=witness_key)
    response,receipt=send_exact_reviewed_transfer_frames(connection,request=request,after=after,
                                                  authorize=authorize,compare_versions=compare,deadline=deadline)
    ack=_accept_committed_ack(prepared,response,receipt,recheck=lambda:require(recheck()==plan))
    require(ack["contiguous_sequence"]==sequence)
    return {"status":"disabled_target_delivered"}


def _deliver_reviewed_active_stage(store,ordinary,owner_review,plan,*,marker,peers,connection,
                                    credential_id,witness_key,authorize,compare,recheck,deadline,directory_gate,_terminal=False):
    import json
    from uuid import UUID,uuid5

    from assignment_sync import _accept_committed_ack,_prepare_committed_exchange
    from desktop_outbox import canonical,delivery_config,digest,delivery_high
    from distrikt.app.haos_card_workspace import read_acknowledged_disabled_target,write_reviewed_target_activation
    from portal.haos_card_delivery_transport import _frame,send_exact_reviewed_transfer_frames
    from portal.haos_directory_receipts import DesktopDirectoryReceipts
    from portal.haos_peer_transport import (AcknowledgedDisabledTarget,GroupSideReceipt,_read_scope_frame,_send_scope_frame)
    from portal.haos_version_gate import VersionPointer

    accounts,token,local=owner_review
    outbox=store._desktop_outbox
    before=outbox.verify()
    high=delivery_high(outbox.db)
    require(high==before["stream_sequence"] and recheck()==plan)
    raw=outbox.db.execute("SELECT body FROM main.d20_events WHERE sequence=?",(high,)).fetchone()
    require(raw is not None)
    disabled=json.loads(raw[0])
    dack=read_acknowledged_disabled_target(store,plan=plan,event=disabled,recheck=recheck)
    wire={"disabled_sequence":dack.sequence,"disabled_event_id":dack.event_id,
          "disabled_event_sha256":dack.event_sha256,"disabled_commit_id":dack.commit_id}
    _send_scope_frame(connection,wire,deadline)
    _frame(connection,b"D",8192,deadline,canonical(disabled))
    _frame(connection,b"P",8192,deadline,canonical(before))
    response=_read_scope_frame(connection,deadline)
    require(response.keys()=={"status","prior","directory"} and response["status"]=="disabled_target_witnessed"
            and response["prior"]==wire and type(response["directory"]) is list and len(response["directory"])==2)
    peer_dir=VersionPointer("portal",**response["directory"][1])
    directory=DesktopDirectoryReceipts(gate=directory_gate,binding=authorize(),read_pair=lambda:peer_dir,
                                       recheck=authorize,deadline=deadline)
    portal_ack=AcknowledgedDisabledTarget(GroupSideReceipt(plan,"cards","portal",dack.side.desktop,dack.side.portal),
        dack.sequence,dack.event_id,dack.event_sha256,dack.commit_id)

    def read_current():
        actual=directory.read_reviewed_group_side_stage(plan,recheck=recheck)
        require(response["directory"]==[actual.desktop.request_value(),actual.portal.request_value()]
                and outbox.verify()==before and marker._pair["desktop"]==dack.side.desktop.request_value()
                and marker._pair["portal"]==dack.side.portal.request_value())
        return (read_acknowledged_disabled_target(store,plan=plan,event=disabled,recheck=recheck),portal_ack,
                (actual,GroupSideReceipt(plan,"directory","portal",actual.desktop,actual.portal)))

    event=write_reviewed_target_activation(store,ordinary,accounts,token,local_publisher_id=local,
        plan=plan,disabled_event=disabled,read_current=read_current)
    after=outbox.verify()
    sequence=event["stream_sequence"]
    require(sequence==high+1 and outbox.db.execute("SELECT 1 FROM main.d66_directory_admin WHERE event_id=?",
                                                  (event["event_id"],)).fetchone() is not None)
    portal_stream,_=delivery_config(outbox.db)
    ids={k:after[k] for k in ("contract_version","installation_id","peer_id","security_epoch_id")}
    batch=dict(ids,stream_id=after["stream_id"],from_sequence=sequence,to_sequence=sequence,events=[event])
    body={"batch":batch,"max_events":1,"receive_after":{"stream_id":portal_stream,"sequence":0}}
    key=str(uuid5(UUID(event["event_id"]),"ltm-reviewed-enabled-target"))
    request=canonical(dict(ids,endpoint="/v1/sync/exchange",request_id=event["request_id"],operation_id=event["operation_id"],
        idempotency_key=key,occurred_at=event["occurred_at"],payload_sha256=digest(body),body=body))
    prepared=_prepare_committed_exchange(store,peers,connection,credential_id,request,witness_key=witness_key)
    response,receipt=send_exact_reviewed_transfer_frames(connection,request=request,after=after,
        authorize=authorize,compare_versions=compare,deadline=deadline)
    ack=_accept_committed_ack(prepared,response,receipt,recheck=lambda:require(recheck()==plan))
    require(ack["contiguous_sequence"]==sequence)
    if _terminal:
        return (event,dack,directory,ack)
    return {"status":"active_target_cards_delivered"}


def _finish_reviewed_target_account(store,ordinary,owner_review,plan,delivered,*,connection,authorize,compare,recheck,
                                     deadline,owner,account_gate,serve_scope):
    from distrikt.app.haos_card_workspace import read_acknowledged_active_target
    from portal.haos_peer_transport import (AcknowledgedActiveTarget,GroupSideReceipt,_read_scope_frame,_send_scope_frame,
                                            checked_active_target_agreement)

    accounts,token,local=owner_review
    active,predecessor,directory,ack=delivered
    require(callable(serve_scope) and recheck()==plan)
    _send_scope_frame(connection,{"sequence":ack["contiguous_sequence"],"commit":ack["commit_id"]},deadline)
    marker=compare()
    observed=_read_scope_frame(connection,deadline)
    require(observed.keys()=={"status","commit","revision","directory"}
            and observed["status"]=="active_ack_witnessed" and observed["commit"]==ack["commit_id"]
            and observed["revision"]==active["payload"]["auth_revision"])

    def read_current():
        require(recheck()==plan and monotonic()<deadline)
        desktop=read_acknowledged_active_target(store,plan=plan,event=active,recheck=recheck,predecessor=predecessor)
        require((desktop.side.desktop.request_value(),desktop.side.portal.request_value())
                ==(marker._pair["desktop"],marker._pair["portal"]))
        old_portal=_acknowledged_disabled_counterpart(predecessor,plan)
        portal=AcknowledgedActiveTarget(GroupSideReceipt(plan,"cards","portal",desktop.side.desktop,desktop.side.portal),
            desktop.sequence,desktop.event_id,desktop.event_sha256,desktop.commit_id,old_portal,desktop.card_revision)
        ddir=directory.read_reviewed_group_side_stage(plan,recheck=recheck)
        require(observed["directory"]==[ddir.desktop.request_value(),ddir.portal.request_value()])
        return (desktop,portal,(ddir,GroupSideReceipt(plan,"directory","portal",ddir.desktop,ddir.portal)))

    receipts=read_current()
    checked_active_target_agreement(plan,*receipts,read_current=read_current)
    published=owner.publish_reviewed_transfer_access(ordinary,accounts,token,local_id=local,plan=plan,
        active_receipts=receipts,read_active=read_current,gate=account_gate,
        read_portal=lambda:plan.retired.portal_pointer,deadline=deadline)
    require(published.enabled is True and authorize() is not None)
    _send_scope_frame(connection,{"status":"desktop_target_published"},deadline)
    require(_read_scope_frame(connection,deadline)=={"status":"target_scope_requested"})
    require(serve_scope((published.account_id,published.publisher_id,published.group_id,published.revision)) is True)
    result=_read_scope_frame(connection,deadline)
    require(result=={"status":"reviewed_target_credential_published"} and authorize() is not None)
    return result


def _acknowledged_disabled_counterpart(predecessor,plan):
    """Counterpart record checked on the same pinned disabled+active stream."""
    from portal.haos_peer_transport import AcknowledgedDisabledTarget,GroupSideReceipt

    return AcknowledgedDisabledTarget(GroupSideReceipt(plan,"cards","portal",predecessor.side.desktop,predecessor.side.portal),
        predecessor.sequence,predecessor.event_id,predecessor.event_sha256,predecessor.commit_id)
