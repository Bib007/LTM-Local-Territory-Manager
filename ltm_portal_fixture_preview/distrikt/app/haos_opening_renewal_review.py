"""Desktop-side no-write review of an opening-card renewal."""
from contextlib import contextmanager
from datetime import datetime, timezone
from time import monotonic
from uuid import UUID

from desktop_outbox import require
from haos_card_offer import _eligible_card, CardOfferCandidate
from haos_normal_desktop_issue import _check_first_card_content, _paper_fence
from haos_publisher_approvals import DesktopPublisherApprovals
from portal.haos_opening_account_recovery import OpeningRenewalIntent, desktop_opening_checkpoint


@contextmanager
def review_opening_renewal(cards, workspace, accounts, journal, token, *,
                           expected, publisher_id, audience, gate, portal_pointer, deadline):
    """Pin current operator approval and historical evidence, without holding paper."""
    outbox = cards._desktop_outbox
    require(type(expected) is CardOfferCandidate and type(journal) is DesktopPublisherApprovals
            and cards is not workspace and cards.root==journal.root/"card-journal"/"workspace"
            and getattr(cards,"_haos_card_exchange",None) is not None
            and audience in ("personal","congregation") and monotonic()<deadline)
    authorize = cards._haos_card_exchange[3]
    binding = authorize()
    require(binding.desktop_id==journal.settings.installation)
    with journal.checked_live_card_target(workspace,accounts,token,publisher_id=publisher_id,
            gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (access,verify), outbox.lock:
        def current_intent():
            require(monotonic()<deadline and authorize()==binding and access.enabled is True
                    and (access.account_id,access.publisher_id,access.group_id,workspace.revision)
                    == (expected.account_id,expected.publisher_id,expected.group_id,expected.workspace_revision))
            _eligible_card(workspace,expected.card_id)
            require(not _paper_fence(journal.root,expected.card_id))
            _check_first_card_content(workspace,workspace.require("cards",expected.card_id))
            verify()
            state=outbox.verify()
            require((state["installation_id"],state["peer_id"],state["security_epoch_id"],state["contract_version"])
                    == binding.identity())
            prior=desktop_opening_checkpoint(outbox.db,state,now=datetime.now(timezone.utc))
            return OpeningRenewalIntent(prior,str(UUID(expected.card_id)),audience,
                access.account_id,access.publisher_id,access.group_id,access.revision).checked()

        reviewed=current_intent()
        yield reviewed
        require(current_intent()==reviewed)


def exchange_opening_renewal_review(link, *, peers, credential_id, deadline, operation_id,
                                    workspace,accounts,journal,token,expected,publisher_id,
                                    audience,gate,portal_pointer,return_intent=False):
    """Send an exact review on the paired card link, without claiming success."""
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from portal.haos_opening_renewal_receipt import OpeningReviewStore,send_opening_review

    with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,
                                      deadline=deadline) as cards:
        authorize=cards._haos_card_exchange[3]
        binding=authorize()
        options=dict(expected=expected,publisher_id=publisher_id,audience=audience,
                     gate=gate,portal_pointer=portal_pointer,deadline=deadline)
        with review_opening_renewal(cards,workspace,accounts,journal,token,**options) as intent:
            before=intent
        # Do not keep the ordinary operator/account locks while Portal
        # makes its independent live V1 request back to Desktop.
        receipt=send_opening_review(link,OpeningReviewStore(journal.root,role="desktop"),
            operation_id,before,verify_pair=lambda: authorize()==binding,deadline=deadline)
        with review_opening_renewal(cards,workspace,accounts,journal,token,**options) as current:
            require(current==before)
        return (receipt,before) if return_intent else receipt


def stage_verified_opening_renewal(cards, workspace, accounts, journal, token, *,
                                  expected, publisher_id, audience, gate, portal_pointer,
                                  deadline, operation_id, peer_receipt):
    """Append one new live approval; not a card transfer or Portal commit."""
    from haos_card_authorization import _InitialCardAccount
    from portal.haos_opening_renewal_receipt import OpeningReviewStore

    options=dict(expected=expected,publisher_id=publisher_id,audience=audience,
                 gate=gate,portal_pointer=portal_pointer,deadline=deadline)
    with review_opening_renewal(cards,workspace,accounts,journal,token,**options) as reviewed:
        import json

        require(OpeningReviewStore(journal.root,role="desktop").confirmed_peer_review(
            operation_id,reviewed,peer_receipt))
        original=json.loads(cards.db.execute("SELECT body FROM d20_events WHERE sequence=1").fetchone()[0])["payload"]
        old=(original["account_id"],original["publisher_id"],original["group_id"])
        new=(reviewed.account_id,reviewed.publisher_id,reviewed.group_id)
        require(old==new or (reviewed.audience=="congregation" and old[0]!=new[0] and old[1]!=new[1]))
    with journal._checked_live_card_selection(workspace,accounts,token,publisher_id=publisher_id,
            gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (access,verify,selection):
        authorize=cards._haos_card_exchange[3]
        binding=authorize()

        def recheck():
            require(monotonic()<deadline and authorize()==binding
                    and (access.account_id,access.publisher_id,access.group_id,access.revision,workspace.revision)
                    == (reviewed.account_id,reviewed.publisher_id,reviewed.group_id,
                        reviewed.account_revision,expected.workspace_revision))
            _eligible_card(workspace,expected.card_id)
            require(not _paper_fence(journal.root,expected.card_id))
            verify()

        decision=_InitialCardAccount(selection.publisher_id,selection.group,selection.actor,access,
            datetime.now(timezone.utc).replace(microsecond=0),deadline).checked()
        with cards.transaction():
            cards._desktop_outbox._stage_opening_account_renewal(decision,reviewed=reviewed,operation_id=operation_id,
                                                               recheck=recheck,now=datetime.now(timezone.utc))
            if cards._desktop_outbox.active.opening_common_sponsor:
                cards.put("publishers",{"id":decision.local_id,"group":selection.group})
    return "renewal_staged_on_desktop"


def send_committed_opening_renewal(cards, *, peers, connection, credential_id, authorize, compare_versions,
                                   witness_key, deadline, operation_id, intent):
    """Send only the witnessed sequence-two renewal; never a reservation."""
    from uuid import uuid5
    from assignment_sync import _accept_committed_ack,_capture_snapshot,_prepare_committed_exchange
    from desktop_outbox import canonical,delivery_config,delivery_high,digest
    from portal.card_assignments import _time
    from portal.haos_card_delivery_transport import send_first_account_frames

    binding=authorize()
    snapshot=_capture_snapshot(cards,peers,connection,credential_id)
    state=snapshot["state"]
    require(len(snapshot["events"])==2 and snapshot["cards"]==[] and state["stream_sequence"]==2
            and delivery_high(cards.db)==1)
    base,event=snapshot["events"]
    identity=("account_id","publisher_id","group_id")
    alternate=any(base["payload"][k]!=event["payload"][k] for k in identity)
    if alternate:
        require(intent.audience=="congregation" and all(
            base["payload"][k]!=event["payload"][k] for k in identity[:2]))
    require(event["operation_id"]==operation_id and event["event_type"]=="authorization.snapshot")
    require((event["payload"]["account_id"],event["payload"]["publisher_id"],
             event["payload"]["group_id"],event["payload"]["auth_revision"])==
            (intent.account_id,intent.publisher_id,intent.group_id,2 if alternate else 3))
    portal_stream,_=delivery_config(cards.db)
    batch={key:state[key] for key in ("contract_version","installation_id","peer_id","security_epoch_id","stream_id")}
    batch.update(from_sequence=2,to_sequence=2,events=[event])
    body={"batch":batch,"max_events":1,"receive_after":{"stream_id":portal_stream,"sequence":0}}
    request=canonical(dict(contract_version=binding.contract_version,installation_id=binding.desktop_id,
        peer_id=binding.portal_id,security_epoch_id=binding.epoch_id,endpoint="/v1/sync/exchange",
        operation_id=operation_id,request_id=event["request_id"],
        idempotency_key=str(uuid5(UUID(event["event_id"]),"ltm-opening-renewal")),
        occurred_at=event["occurred_at"],payload_sha256=digest(body),body=body))
    attempt=_prepare_committed_exchange(cards,peers,connection,credential_id,request,witness_key=witness_key)
    expiry=_time(event["payload"]["expires_at"])
    def current():
        require(monotonic()<deadline and datetime.now(timezone.utc)<expiry and authorize()==binding)

    response, proof=send_first_account_frames(connection,evidence=canonical(snapshot),request=request,
        authorize=current,compare_versions=compare_versions,deadline=deadline,header_sent=True)
    return _accept_committed_ack(attempt,response,proof,recheck=current)


def confirmed_opening_renewal(cards,journal,expected,access,opening_renewal,*,congregation=False):
    """Match the witnessed receipt of the actual renewal, before fencing paper."""
    import json
    from desktop_outbox import delivery_high
    from portal.card_assignments import _time
    from portal.haos_opening_renewal_receipt import OpeningReviewStore

    operation_id,intent,receipt=opening_renewal
    require(type(congregation) is bool and type(intent) is OpeningRenewalIntent
            and intent.audience==("congregation" if congregation else "personal")
            and str(UUID(expected.card_id))==intent.card_id
            and (access.account_id,access.publisher_id,access.group_id,access.revision)
              ==(intent.account_id,intent.publisher_id,intent.group_id,intent.account_revision))
    require(OpeningReviewStore(journal.root,role="desktop").confirmed_peer_review(operation_id,intent,receipt))
    outbox=cards._desktop_outbox
    with outbox.lock:
        state=outbox.verify()
        require(state["stream_sequence"]==delivery_high(outbox.db)==2
                and state["stream_id"]==intent.prior.desktop_stream)
        require(tuple(outbox.db.execute("SELECT commit_id FROM d21_delivery WHERE first_sequence=1 AND last_sequence=1").fetchone())
                ==(intent.prior.commit_id,))
        event=json.loads(outbox.db.execute("SELECT body FROM d20_events WHERE sequence=2").fetchone()[0])
        require(event["operation_id"]==operation_id and event["event_type"]=="authorization.snapshot")
        payload=event["payload"]
        old=json.loads(outbox.db.execute("SELECT body FROM d20_events WHERE sequence=1").fetchone()[0])["payload"]
        require((old["account_id"]!=payload["account_id"] and old["publisher_id"]!=payload["publisher_id"])
                if congregation else all(old[k]==payload[k] for k in ("account_id","publisher_id","group_id")))
        require((payload["account_id"],payload["publisher_id"],payload["group_id"],payload["auth_revision"],payload["role"])
                  ==(intent.account_id,intent.publisher_id,intent.group_id,2 if congregation else 3,"publisher")
                and payload["enabled"] is True and _time(payload["issued_at"])<=datetime.now(timezone.utc)<_time(payload["expires_at"]))
    return True


def issue_renewed_opening_personal(workspace,accounts,journal,token,*,expected,publisher_id,gate,
                                  portal_pointer,deadline):
    """Compose the reviewed private exchanges for one confirmed personal issue."""
    import os
    from dataclasses import asdict
    from uuid import uuid4
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from distrikt.app.haos_reviewed_card_sender import _exchange_reviewed_card,_run_pending_exchange
    from haos_normal_desktop_issue import freeze_fictional_desktop_card
    from assignment_sync import _accept_committed_ack
    from portal.haos_card_startup import _RENEW_OPENING_REVIEW,_RENEW_OPENING_COMMIT,_RENEW_OPENING_CARD
    from portal.haos_peer_transport import _send_scope_frame

    require(os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1")
    operation_id=str(uuid4())
    settings=dict(workspace=workspace,accounts=accounts,journal=journal,token=token,
                  expected=expected,publisher_id=publisher_id,audience="personal",
                  gate=gate,portal_pointer=portal_pointer)
    def headers(link, tag, budget):
        require(monotonic()<budget)
        link.settimeout(budget-monotonic())
        link.sendall(tag)

    def review(link, *, witness_key, **wire):
        headers(link,_RENEW_OPENING_REVIEW,wire["deadline"])
        return exchange_opening_renewal_review(link,operation_id=operation_id,
                                               return_intent=True,**wire,**settings)

    review_receipt,intent=_run_pending_exchange(review,deadline=deadline)

    def renew(link, *, peers,credential_id,witness_key,deadline):
        headers(link,_RENEW_OPENING_COMMIT,deadline)
        with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,deadline=deadline) as cards:
            stage_verified_opening_renewal(cards,operation_id=operation_id,peer_receipt=review_receipt,
                                           deadline=deadline,**settings)
            _,_,_,authorize,compare,_=cards._haos_card_exchange
            _send_scope_frame(link,{"operation_id":operation_id,"intent":asdict(intent)},deadline,maximum=2048)
            return send_committed_opening_renewal(cards,peers=peers,connection=link,credential_id=credential_id,
                authorize=authorize,compare_versions=compare,witness_key=witness_key,deadline=deadline,
                operation_id=operation_id,intent=intent)

    require(_run_pending_exchange(renew,deadline=deadline)["contiguous_sequence"]==2)

    def send(link, *, peers,credential_id,witness_key,deadline):
        headers(link,_RENEW_OPENING_CARD,deadline)
        with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,deadline=deadline) as cards:
            freeze_fictional_desktop_card(cards,workspace,accounts,journal,token,expected=expected,
                publisher_id=publisher_id,paper_removed=True,gate=gate,portal_pointer=portal_pointer,
                deadline=deadline,opening_renewal=(operation_id,intent,review_receipt))
            _,_,_,authorize,compare,_=cards._haos_card_exchange
            attempt,response,proof,current=_exchange_reviewed_card(cards,peers=peers,connection=link,
                credential_id=credential_id,authorize=authorize,compare_versions=compare,
                witness_key=witness_key,deadline=deadline,renewed_personal=True)
            return _accept_committed_ack(attempt,response,proof,recheck=current)

    result=_run_pending_exchange(send,deadline=deadline)
    require(result["contiguous_sequence"]==5)
    return result


def review_replacement_common_sponsor(workspace,accounts,journal,token,*,expected,publisher_id,gate,
                                      portal_pointer,deadline):
    """Review one alternative without fencing paper or creating an account."""
    import os
    from uuid import uuid4
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from portal.haos_card_startup import _RENEW_OPENING_REVIEW

    require(os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1"
            and os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL")=="1")
    operation_id=str(uuid4())
    def review(link, *, witness_key, **wire):
        require(monotonic()<wire["deadline"])
        link.sendall(_RENEW_OPENING_REVIEW)
        return exchange_opening_renewal_review(link,operation_id=operation_id,workspace=workspace,
            accounts=accounts,journal=journal,token=token,expected=expected,publisher_id=publisher_id,
            audience="congregation",gate=gate,portal_pointer=portal_pointer,return_intent=True,**wire)
    receipt,intent=_run_pending_exchange(review,deadline=deadline)
    return operation_id,intent,receipt


def publish_with_replacement_common_sponsor(workspace,accounts,journal,token,*,expected,publisher_id,gate,
                                             portal_pointer,review,deadline):
    """Commit the newly checked sponsor before sending the same reviewed card."""
    import os
    from dataclasses import asdict
    from distrikt.app.haos_congregation_card_sender import send_committed_congregation
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from haos_normal_desktop_issue import freeze_fictional_desktop_card
    from portal.haos_card_startup import _RENEW_OPENING_COMMIT
    from portal.haos_peer_transport import _send_scope_frame

    require(os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1"
            and os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL")=="1"
            and type(review) is tuple and len(review)==3)
    operation_id,intent,receipt=review
    require(type(intent) is OpeningRenewalIntent and intent.audience=="congregation"
            and intent.card_id==str(UUID(expected.card_id)))
    def commit(link, *, peers,credential_id,witness_key,deadline):
        from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store

        require(monotonic()<deadline)
        link.sendall(_RENEW_OPENING_COMMIT)
        with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,deadline=deadline) as cards:
            stage_verified_opening_renewal(cards,workspace,accounts,journal,token,operation_id=operation_id,
                peer_receipt=receipt,expected=expected,publisher_id=publisher_id,audience=intent.audience,
                gate=gate,portal_pointer=portal_pointer,deadline=deadline)
            _,_,_,authorize,compare,_=cards._haos_card_exchange
            _send_scope_frame(link,{"operation_id":operation_id,"intent":asdict(intent)},deadline,maximum=2048)
            return send_committed_opening_renewal(cards,peers=peers,connection=link,credential_id=credential_id,
                authorize=authorize,compare_versions=compare,witness_key=witness_key,deadline=deadline,
                operation_id=operation_id,intent=intent)
    require(_run_pending_exchange(commit,deadline=deadline)["contiguous_sequence"]==2)
    def publish(link,**wire):
        return send_committed_congregation(link,renewed_sponsor=True,**wire,
            _prepare=lambda cards:freeze_fictional_desktop_card(cards,workspace,accounts,journal,token,
                publisher_id=publisher_id,expected=expected,paper_removed=True,gate=gate,portal_pointer=portal_pointer,
                deadline=wire["deadline"],congregation=True,direct_common=True,opening_renewal=review))
    result=_run_pending_exchange(publish,deadline=deadline)
    require(result["contiguous_sequence"]==5)
    return result
