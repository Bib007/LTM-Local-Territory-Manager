"""Unmounted next-generation catalog append proof; no release or reoffer."""
from dataclasses import dataclass
from hashlib import sha256

from .access_policy import require,uuid
from .haos_offer_catalog import OfferEntry,catalog_digest,read_catalog_entry
from .haos_shared_reservation import SharedReservationBinding,encode_shared_reservation

_OPT = "isolated-catalog-expand-v3"


@dataclass(frozen=True)
class HeldCatalogEntry:
    """Role-local verified hold for one independently projected card."""
    local_card_id: str
    remote_card_id: str
    generation: int
    handoff_id: str


def checked_catalog_expansion(*, prior,prior_holds,pending_scope,pending_hold,scope,card_pair,
                              stream_id,acknowledged,prior_digest,observed_tail,opt_in):
    """Derive pending and potential successor pins without acknowledging it.

    Callers must preverify the physical hold bytes, old independent digest,
    and their paired transport. An old card ID cannot stand in for a new
    generation; this proof does not implement retirement or reshare.
    """
    require(opt_in==_OPT and type(prior) is tuple and 1<=len(prior)<20
            and type(prior_holds) is tuple and len(prior_holds)==len(prior)
            and type(pending_scope) is SharedReservationBinding and type(pending_hold) is HeldCatalogEntry
            and type(acknowledged) is int and observed_tail==acknowledged+3)
    require(catalog_digest(prior,stream_id=stream_id,watermark=acknowledged)==prior_digest)
    pending_scope.match_live_group(scope,card_pair=card_pair)
    require((pending_hold.remote_card_id,pending_hold.generation)==(pending_scope.card_id,pending_scope.generation))
    holds = (*prior_holds,pending_hold)
    require(all(type(item) is HeldCatalogEntry and type(item.local_card_id) is str
                and 0<len(item.local_card_id)<=64 and uuid(item.handoff_id)==item.handoff_id
                for item in holds))
    require(len({item.local_card_id for item in holds})==len(holds)
            and len({item.remote_card_id for item in holds})==len(holds)
            and len({item.handoff_id for item in holds})==len(holds))
    for hold,entry in zip(prior_holds,prior,strict=True):
        require((hold.remote_card_id,hold.generation)==(entry.card_id,entry.generation)
                and read_catalog_entry(prior,stream_id=stream_id,watermark=acknowledged,witnessed_digest=prior_digest,
                                       card_id=hold.remote_card_id,generation=hold.generation)==entry)
    candidate = OfferEntry(pending_scope.card_id,pending_scope.generation,acknowledged+1,observed_tail,
                           sha256(encode_shared_reservation(pending_scope)).hexdigest())
    # No receipt has advanced here. The successor digest is only a prediction
    # for the future exact acknowledged compare.
    predicted = catalog_digest((*prior,candidate),stream_id=stream_id,watermark=observed_tail)
    return prior,candidate,predicted


@dataclass(frozen=True, repr=False)
class PortalCatalogExpansionPredecessor:
    """Independently observed committed ACK8 history; not a receipt for 9–11."""
    checkpoint: tuple
    prior_commit_ids: tuple
    proposed_span: tuple
    prepared_index_sha256: str


def verify_portal_catalog_expansion_predecessor(prepared, old_offers, pending_scope, *, authorization_event, registry, binding,
        credential_id, tls, connection, marker, read_live_scope, deadline, opt_in, desktop_successor=None):
    """Correlate one prepared Desktop plan against Portal's actual ACK8 transaction.

    The transport supplies a current independently negotiated role marker. A
    prepared index is not witnessed third-card events, and this check cannot
    be used as a write permit or evidence that Portal accepted that card.
    """
    import json
    from time import monotonic

    from .access_policy import emergency_stopped
    from .assignment_inbox import SyntheticInbox, _digest
    from .card_assignments import _pack
    from .haos_card_activation import _authorize_portal
    from .haos_card_journal import _open_portal_card_snapshot
    from .haos_shared_reservation import decode_shared_group_offer
    from scripts.ltm2_fictional_pair_marker import PairMarker, _pointer

    require(opt_in == _OPT and type(prepared) is bytes and 0<len(prepared)<=3072
            and type(old_offers) is tuple and len(old_offers)==2
            and type(pending_scope) is SharedReservationBinding and callable(read_live_scope)
            and type(marker) is PairMarker and marker._writer_role=="portal" and marker._pair is not None
            and monotonic()<deadline)
    plan = json.loads(prepared)
    require(type(plan) is dict and _pack(plan)==prepared and plan.keys()=={
        "format","pair","checkpoint","prior_entries","prior_holds","prior_receipts",
        "prepared_index","prepared_index_sha256","status"})
    index = plan["prepared_index"]
    require(plan["format"]=="haos-desktop-prepared-expansion-v3" and plan["status"]=="prepared-only"
            and plan["pair"]==list(binding.identity()) and type(index) is dict and index.keys()=={
                "format","stream","acknowledged","prior_digest","pending"}
            and index["format"]=="haos-desktop-ack8-pending-spans-v3"
            and type(index["acknowledged"]) is int and index["acknowledged"]==8
            and sha256(_pack(index)).hexdigest()==plan["prepared_index_sha256"])
    exact = tuple(decode_shared_group_offer(raw,card_pair=binding) for raw in old_offers)
    entries = tuple(OfferEntry(group.card_id,group.generation,batch["from_sequence"],batch["to_sequence"],
                               sha256(encode_shared_reservation(group)).hexdigest()).checked()
                    for group,batch in exact)
    require(tuple((e.first_sequence,e.last_sequence) for e in entries)==((2,4),(6,8))
            and len({e.card_id for e in entries})==2 and pending_scope.card_id not in {e.card_id for e in entries}
            and exact[0][0].group_id==exact[1][0].group_id==pending_scope.group_id
            and plan["prior_entries"]==[e.value() for e in entries]
            and catalog_digest(entries,stream_id=index["stream"],watermark=8)==index["prior_digest"])
    next_entry = OfferEntry(pending_scope.card_id,pending_scope.generation,9,11,
                            sha256(encode_shared_reservation(pending_scope)).hexdigest()).checked()
    require(index["pending"]==next_entry.value())
    scope = read_live_scope()
    pending_scope.match_live_group(scope,card_pair=binding)
    checkpoint = tuple((name,item["revision"],item["digest"]) for name,item in sorted(marker._pair.items()))
    if desktop_successor is None:
        require(plan["checkpoint"]==[list(item) for item in checkpoint])
    else:
        # Prior Portal remains unchanged; only the distinct, independently
        # witnessed Desktop commit may move its side of this exact pair.
        old = plan["checkpoint"]
        require(type(old) is list and len(old)==2 and all(type(row) is list and len(row)==3 for row in old)
                and old[0][0]=="desktop" and old[1]==list(checkpoint[1])
                and desktop_successor["guard_revision"]==old[0][1]+1
                and desktop_successor["stream_sequence"]==11
                and desktop_successor["stream_id"]==index["stream"]
                and desktop_successor["catalog_span_index_sha256"]==plan["prepared_index_sha256"]
                and desktop_successor["card_offer_catalog"]==dict(format="haos-card-offer-catalog-v3-pending",
                    watermark=8,sha256=index["prior_digest"])
                and _pointer("desktop",desktop_successor)==marker._pair["desktop"])

    with _open_portal_card_snapshot(registry,binding) as (db,current):
        observed = current()
        require(observed["status"]=="committed" and observed["state"]["watermark"]==8
                and observed["state"]["desktop_stream"]==index["stream"]
                and marker._pair["portal"]==_pointer("portal",observed) and not emergency_stopped(db))
        _authorize_portal(db,connection,tls=tls,registry=registry,binding=binding,credential_id=credential_id)
        rows = tuple(db.execute("""SELECT first_sequence,last_sequence,commit_id,batch_sha256,ack
            FROM d21_batches ORDER BY first_sequence LIMIT 5"""))
        require(tuple(row[:2] for row in rows)==((1,1),(2,4),(5,5),(6,8))
                and type(plan["prior_receipts"]) is list and len(plan["prior_receipts"])==len(rows))
        for stored,requested in zip(rows,plan["prior_receipts"],strict=True):
            first,last,commit_id,_,ack_raw = stored
            ack = json.loads(ack_raw)
            require(type(requested) is list and len(requested)==5 and requested[:3]==list(stored[:3])
                    and ack["commit_id"]==commit_id and ack["stream_id"]==index["stream"]
                    and ack["contiguous_sequence"]==ack["committed_watermark"]==last)
        # V1 browser authority and the witnessed V2 projection have separate
        # revision counters. Match the current actor to its exact stored V2
        # authorization receipt, never interchange the two revisions.
        require(type(authorization_event) is dict
                and authorization_event.get("event_type")=="authorization.snapshot"
                and authorization_event.get("stream_id")==index["stream"]
                and type(authorization_event.get("stream_sequence")) is int
                and authorization_event["stream_sequence"] in (1,5))
        seq = authorization_event["stream_sequence"]
        member = authorization_event["payload"]
        require((member["account_id"],member["publisher_id"],member["group_id"],member["role"],member["enabled"])
                ==(scope.account_id,scope.publisher_id,scope.group_id,"publisher",True)
                and SyntheticInbox._desktop_receipt(db,seq)==(authorization_event["event_id"],
                    _digest(authorization_event),rows[0 if seq==1 else 2][2]))
        require(db.execute("""SELECT a.publisher_id,a.auth_revision,a.enabled,m.role,m.group_id,
                 m.state,m.local_deny,p.group_id FROM accounts a JOIN account_authorization m USING(account_id)
                 JOIN publishers p ON p.publisher_id=a.publisher_id WHERE a.account_id=?""",
                (scope.account_id,)).fetchone()==(scope.publisher_id,member["auth_revision"],1,"publisher",
                                                scope.group_id,"active",0,scope.group_id))
        for (group,batch),raw,row_id in zip(exact,old_offers,(1,3),strict=True):
            _,_,commit_id,batch_digest,_ = rows[row_id]
            require(batch["stream_id"]==index["stream"] and batch_digest==_digest(batch)
                    and plan["prior_receipts"][row_id][3]==sha256(raw).hexdigest()
                    and db.execute("SELECT group_id FROM c64_shared_groups WHERE card_id=? AND generation=?",
                                   (group.card_id,group.generation)).fetchone()==(group.group_id,))
            for event in batch["events"]:
                require(SyntheticInbox._desktop_receipt(db,event["stream_sequence"])==
                        (event["event_id"],_digest(event),commit_id))
        require(db.execute("SELECT 1 FROM c64_shared_groups WHERE card_id=?",
                           (pending_scope.card_id,)).fetchone() is None)
        _authorize_portal(db,connection,tls=tls,registry=registry,binding=binding,credential_id=credential_id)
        require(current()==observed and read_live_scope()==scope and monotonic()<deadline
                and marker.participant("portal")("verify",None,observed) is True
                and checkpoint==tuple((name,item["revision"],item["digest"]) for name,item in sorted(marker._pair.items())))
        return PortalCatalogExpansionPredecessor(checkpoint,tuple(row[2] for row in rows),(9,11),
                                                   plan["prepared_index_sha256"])



def checked_isolated_loan_prefix(events, *, card_key, account_id, publisher_id=None):
    """First same-card claim/retain/return lane, never a filtered global stream."""
    require(type(events) in (list,tuple) and 1<=len(events)<=3)
    phases = ("digital.claim","digital.retain","digital.return")
    require(tuple(e["event_type"] for e in events)==phases[:len(events)])
    claim = events[0]["payload"]
    require(claim["account_id"]==account_id and (publisher_id is None or claim["publisher_id"]==publisher_id)
            and claim["loan_revision"]==claim["cycle_revision"]==1)
    require(all(event["stream_sequence"]==i and (p["card_id"],p["generation"])==card_key
                and p["loan_id"]==claim["loan_id"]
                for i,event in enumerate(events,1) for p in (event["payload"],)))
    if len(events)>1:
        retain = events[1]["payload"]
        require(retain["expected_loan_revision"]==retain["expected_cycle_revision"]==1
                and retain["next_cycle_revision"]==2)
    if len(events)>2:
        returned = events[2]["payload"]
        require(returned["expected_loan_revision"]==returned["expected_cycle_revision"]==2
                and "revoke_request_id" not in returned)
    return claim


@dataclass(frozen=True, repr=False)
class SharedCatalogWinner:
    """Exact witnessed audience and current winning actor, separate from issuer."""
    group_id: str
    card_id: str
    generation: int
    account_id: str
    publisher_id: str
    live_account_revision: int
    witnessed_authorization_revision: int
    loan_id: str


def bind_shared_catalog_winner(events, *, audience, card_pair, actual_scope, reviewed_group, actor_event):
    """Bind the signed D23 event prefix to the independently current recipient.

    This validates evidence; it does not extend membership or choose a recipient.
    The caller must have authenticated the audience/actor event against D21 and
    the resulting loan against the current C64 transaction.
    """
    from .haos_shared_reservation import SharedReservationBinding

    require(type(audience) is SharedReservationBinding and audience.group_id==uuid(reviewed_group))
    audience.match_live_group(actual_scope,card_pair=card_pair)
    member = actor_event["payload"]
    require(actor_event["event_type"]=="authorization.snapshot" and member["enabled"] is True
            and member["role"]=="publisher"
            and (member["account_id"],member["publisher_id"],member["group_id"])
                ==(actual_scope.account_id,actual_scope.publisher_id,actual_scope.group_id)
            and type(member["auth_revision"]) is int and member["auth_revision"]>0)
    # V1 account review and V2 authorization events have separate revisions.
    # Callers validate each against its own current role-owned journal.
    claim = checked_isolated_loan_prefix(events,card_key=(audience.card_id,audience.generation),
                                       account_id=actual_scope.account_id,publisher_id=actual_scope.publisher_id)
    return SharedCatalogWinner(audience.group_id,audience.card_id,audience.generation,
                              actual_scope.account_id,actual_scope.publisher_id,actual_scope.revision,
                              member["auth_revision"],uuid(claim["loan_id"]))


V3_CATALOG_ISSUE = b"LTM-CARD-CATISS---3"
V3_CATALOG_PROBE = b"LTM-CARD-CATPROB--3"


def receive_isolated_catalog_issue(link, *, scope_for, registry, binding, credential_id, tls,
                                   witness_key, authorize, deadline, opt_in, probe=False, _owned_review=None, _shared_review=None):
    """One private V3 issue: ACK8 comparison, exact preissue, then one 9–11."""
    import json
    from time import monotonic
    from .access_policy import uuid
    from .assignment_inbox import _read_guard
    from .card_assignments import _pack
    from .card_delivery import MAX_SYNC
    from .haos_card_activation import _authorize_portal
    from .haos_card_delivery_transport import _frame
    from .haos_card_journal import _negotiate_portal_card_journal, _open_portal_card_snapshot
    from .haos_card_provision import read_card_slot
    from .haos_shared_card_intake import SharedCardIntake
    from .haos_shared_reservation import decode_shared_reservation
    from scripts.ltm2_fictional_pair_marker import _pointer, negotiate_isolated_catalog_v3_predecessor

    require(opt_in==_OPT and type(probe) is bool and authorize()==binding and monotonic()<deadline
            and (_shared_review is None or _owned_review is None and not probe))
    account = uuid(_frame(link,b"U",36,deadline).decode("ascii"))
    scope = scope_for(account,deadline=deadline)
    first = scope()
    require(first.account_id==account and first.enabled is True and first.invitation is None)
    inputs = dict(registry=registry,binding=binding,credential_id=credential_id,tls=tls)
    initial,_ = _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
    with _open_portal_card_snapshot(registry,binding) as (db,current):
        guard = current()
        require(guard["status"]=="committed" and guard["state"]["watermark"]==8
                and initial._pair["portal"]==_pointer("portal",guard)
                and db.execute("SELECT 1 FROM events WHERE stream_id=? LIMIT 1",
                               (guard["state"]["portal_stream"],)).fetchone() is None)
    require(scope()==first and authorize()==binding)
    _frame(link,b"P",16384,deadline,_pack(guard))
    if probe:
        require(_owned_review is None)
        return
    if _owned_review is not None:
        proposal = _frame(link,b"C",4096,deadline)
        _check_owned_issue_proposal(proposal,receipt_body=_owned_review,binding=binding,
                                   pair=initial._pair,actor=first)
    shared_digest = None
    if _shared_review is not None:
        draft,members,shared_digest = _shared_review
        require(_frame(link,b"C",4096,deadline)==_pack(draft)
                and _shared_group_review_members(draft)==members
                and draft["binding"]==vars(binding)
                and (draft["desktop_ack8"],draft["portal_ack8"])==(initial._pair["desktop"],initial._pair["portal"])
                and (first.account_id,first.publisher_id,first.revision) in members
                and first.group_id==draft["group_id"])
    prepared = _frame(link,b"D",3072,deadline)
    old = tuple(_frame(link,b"T",MAX_SYNC,deadline) for _ in range(2))
    pending = decode_shared_reservation(_frame(link,b"G",4096,deadline))
    if _owned_review is not None:
        require((pending.card_id,pending.handover_id)==owned_catalog_offer_ids(_owned_review["desktop_proposal_sha256"])
                and pending.group_id==first.group_id)
    if shared_digest is not None:
        require((pending.card_id,pending.handover_id)==owned_catalog_offer_ids(shared_digest)
                and pending.group_id==first.group_id)
    approval_raw = _frame(link,b"A",MAX_SYNC,deadline)
    approval = json.loads(approval_raw)
    require(_pack(approval)==approval_raw and scope()==first)
    prior = verify_portal_catalog_expansion_predecessor(prepared,old,pending,authorization_event=approval,
        connection=link,marker=initial,read_live_scope=scope,deadline=deadline,opt_in=opt_in,**inputs)
    # The outer callback checks both paired registries and itself opens
    # the Portal card slot. Bound it around this read-only comparison;
    # under the slot lock, revalidate on the existing authenticated DB.
    require(authorize()==binding and scope()==first)
    with _open_portal_card_snapshot(registry,binding) as (db,current):
        def live_pair():
            _authorize_portal(db,link,**inputs)
            require(scope()==first)
            return binding
        negotiate_isolated_catalog_v3_predecessor("portal",link,binding=binding,verified_floor=prior,
            prepared_index_sha256=prior.prepared_index_sha256,local_journal=current,authorize=live_pair,
            deadline=deadline,opt_in=opt_in)
    require(authorize()==binding and scope()==first)
    # The Desktop must not take paper just because the comparison returned;
    # wait for the outer pair/account proof after releasing the slot lock.
    _frame(link,b"A",1,deadline,b"1")
    # Staging the witnessed Desktop commit can take longer than a marker
    # exchange. Keep the existing outer deadline and start the shorter
    # reciprocal-marker window only after Desktop can participate.
    require(_frame(link,b"Y",1,deadline)==b"1" and scope()==first and authorize()==binding)
    successor,_ = _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
    require(successor._pair["portal"]==initial._pair["portal"] and scope()==first)
    offer = _frame(link,b"T",MAX_SYNC,deadline)
    snapshot = _frame(link,b"O",MAX_SYNC,deadline)
    request = _frame(link,b"Q",MAX_SYNC,deadline)
    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
    inbox = SharedCardIntake(**inputs,slot=slot,witness_key=witness_key,marker=successor,fixture_followup=True)
    response,receipt = inbox.receive_isolated_v3_pending(request,offer,snapshot,prepared,old,
        authorization_event=approval,desktop_successor=json.loads(snapshot)["state"],connection=link,
        read_live_scope=scope,deadline=deadline,opt_in=opt_in)
    after = _read_guard(inbox.guard)
    require(scope()==first and authorize()==binding and successor._pair["portal"]==_pointer("portal",after)
            and after["db_sha256"]==receipt["proof"]["guard_db_sha256"])
    _frame(link,b"E",MAX_SYNC,deadline,response)
    _frame(link,b"P",16384,deadline,_pack(after))
    _frame(link,b"R",16384,deadline,_pack(receipt))
    _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
    require(scope()==first and authorize()==binding)


# An OS-local approval, deliberately not an offer or a settlement grant.
# No route or startup consumer accepts this format.
_ISSUE_REVIEW_KIND = "haos-portal-catalog-issuance-review-v1"
_ISSUE_REVIEW_FILE = "catalog-issuance-review-v1.json"


def _issuance_review_body(binding, *, account, publisher, group, proposal, account_revision,
                          card_guard):
    import re
    from .peer_pairing import Binding
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(binding) is Binding and binding.checked().contract_version=="2.0.0"
            and type(proposal) is str and re.fullmatch(r"[0-9a-f]{64}",proposal) is not None
            and type(account_revision) is int and account_revision>0
            and card_guard["status"]=="committed" and card_guard["state"]["watermark"]==8
            and (card_guard["state"]["desktop_id"],card_guard["state"]["portal_id"],
                 card_guard["state"]["epoch_id"])==binding.identity()[:3])
    return dict(kind=_ISSUE_REVIEW_KIND,role="portal",phase="local-review-only",
                binding=vars(binding),account_id=uuid(account),publisher_id=uuid(publisher),
                group_id=uuid(group),approval_revision=account_revision,
                desktop_proposal_sha256=proposal,portal_ack8=_pointer("portal",card_guard))


def _save_local_issuance_review(path, body, key, trust):
    import json
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    from .card_assignments import _pack
    from .haos_pair_setup import _save
    from .storage import _private

    require(isinstance(key,Ed25519PrivateKey) and isinstance(trust,Ed25519PublicKey)
            and key.public_key().public_bytes_raw()==trust.public_bytes_raw()
            and body.get("kind")==_ISSUE_REVIEW_KIND and body.get("role")=="portal"
            and body.get("phase")=="local-review-only")
    signed = _pack(body)
    proof = dict(body=body,signature=key.sign(signed).hex())
    raw = _pack(proof)
    _save(path,raw)
    _private(path)
    with path.open("rb") as source:
        saved = source.read(len(raw)+1)
    require(saved==raw)
    checked = json.loads(saved)
    trust.verify(bytes.fromhex(checked["signature"]),_pack(checked["body"]))
    return sha256(saved).hexdigest()


def review_local_catalog_issuance(runtime, *, requested_account, requested_group,
                                   desktop_proposal_sha256, confirm_local_review=False, owner=None):
    """One explicit Portal-side review, not a paired activation.

    Call only from a future authenticated OS-local setup controller. Neither
    HTTP nor peer input is allowed to call this function. The Desktop proposal
    digest is an operator-reviewed reference, not proof of Desktop agreement.
    """
    from time import monotonic
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_journal import _open_portal_card_snapshot
    from .haos_card_startup import _current_portal_binding, _open_portal_card_registry, _same_pair
    from .haos_pair_setup import PORTAL
    from .haos_peer_registry import HAOSPortalPeerRegistry
    from .haos_setup import _operator_key

    require(confirm_local_review is True and type(runtime) is HAOSAccountRuntime)
    account = uuid(requested_account)
    group = uuid(requested_group)
    peers = HAOSPortalPeerRegistry.from_owned_admin_key()
    cards = _open_portal_card_registry(PORTAL)
    account_pair = _current_portal_binding(peers)
    card_pair = _current_portal_binding(cards)
    _same_pair(account_pair[0],card_pair[0])
    require(account_pair[1]!=card_pair[1] and peers.admin.public_bytes_raw()!=cards.admin.public_bytes_raw())
    key = _operator_key(peers,PORTAL/"portal-peer"/"operator.pem")
    deadline = monotonic()+5
    live = runtime.normal_directory_subject(account,deadline=deadline,publisher_ib=True)
    subject = live()
    require(subject.account_id==account and subject.group_id==group
            and subject.binding==account_pair[0] and subject.invitation is None and subject.enabled is True)
    with _open_portal_card_snapshot(cards,card_pair[0]) as (db,current):
        guard = current()
        require(db.execute("SELECT DISTINCT group_id FROM c64_shared_groups").fetchall()==[(group,)]
                and db.execute("SELECT count(*) FROM c64_shared_groups").fetchone()==(2,))
        body = _issuance_review_body(card_pair[0],account=account,publisher=subject.publisher_id,
                    group=group,proposal=desktop_proposal_sha256,account_revision=subject.revision,card_guard=guard)
        require(current()==guard)
        if owner is not None:
            require(_owner_review_matches(owner,body,peers.admin.public_bytes_raw()))
    # Avoid acquiring the same slot lock recursively via these checks.
    require(live()==subject and _current_portal_binding(peers)==account_pair
            and _current_portal_binding(cards)==card_pair and monotonic()<deadline)
    return _save_local_issuance_review(PORTAL/_ISSUE_REVIEW_FILE,body,key,peers.admin)


CATALOG_REVIEW_PUBLIC_PIN = b"LTM-CARD-REVKEY---1"


def send_local_issuance_review_public_pin(link, *, registry, binding, credential_id, tls, deadline):
    """Read-only setup exchange on an already paired private card connection.

    The authenticated peer advertises its existing *public* V1 operator
    identity; it does not request a pairing change or grant.
    """
    from .card_assignments import _pack
    from .haos_card_delivery_transport import _frame
    from .haos_card_journal import _negotiate_portal_card_journal, _open_portal_card_snapshot
    from .haos_card_startup import _current_portal_binding, _same_pair
    from .haos_peer_registry import HAOSPortalPeerRegistry
    from scripts.ltm2_fictional_pair_marker import _pointer

    peers = HAOSPortalPeerRegistry.from_owned_admin_key()
    account = _current_portal_binding(peers)
    cards = _current_portal_binding(registry)
    _same_pair(account[0],cards[0])
    require(cards==(binding,credential_id) and account[1]!=credential_id
            and peers.admin.public_bytes_raw()!=registry.admin.public_bytes_raw())
    marker,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,credential_id=credential_id,
                                               tls=tls,deadline=deadline)
    with _open_portal_card_snapshot(registry,binding) as (_,current):
        guard = current()
        require(guard["status"]=="committed" and guard["state"]["watermark"]==8
                and _pointer("portal",guard)==marker._pair["portal"])
    require(_current_portal_binding(peers)==account and _current_portal_binding(registry)==cards)
    public = peers.admin.public_bytes_raw()
    _frame(link,b"J",1024,deadline,_pack(dict(kind="haos-catalog-review-public-pin-v1",
                binding=vars(binding),portal_ack8=marker._pair["portal"],
                admin_public=public.hex(),fingerprint=sha256(public).hexdigest())))
    return marker,peers


CATALOG_REVIEW_RECEIPT = b"LTM-CARD-REVREC---1"
CATALOG_ADOPT_REVIEW = b"LTM-CARD-REVADP---1"


def send_confirmed_catalog_review(link, *, runtime, registry, binding, credential_id, tls, deadline, owner):
    """Return only a previously, locally approved receipt. Never sign here."""
    import json
    import os
    import re
    from cryptography.exceptions import InvalidSignature
    from .card_assignments import _pack
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_delivery_transport import _frame
    from .haos_card_journal import _open_portal_card_snapshot
    from .haos_card_startup import _current_portal_binding
    from .haos_deployment import _unique
    from .haos_pair_setup import PORTAL
    from .storage import _private
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(runtime) is HAOSAccountRuntime)
    marker,peers = send_local_issuance_review_public_pin(link,registry=registry,binding=binding,
                              credential_id=credential_id,tls=tls,deadline=deadline)
    requested = _frame(link,b"D",64,deadline)
    require(re.fullmatch(rb"[0-9a-f]{64}",requested) is not None)
    path = PORTAL/_ISSUE_REVIEW_FILE
    if owner is None or not os.path.lexists(path):
        _frame(link,b"R",4096,deadline,b"0")
        return
    _private(path)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW),"rb") as source:
        raw = source.read(4097)
    require(0<len(raw)<=4096)
    receipt = json.loads(raw,object_pairs_hook=_unique)
    require(type(receipt) is dict and set(receipt)=={"body","signature"} and _pack(receipt)==raw
            and type(receipt["signature"]) is str and len(receipt["signature"])==128)
    body = receipt["body"]
    require(_owner_review_matches(owner,body,peers.admin.public_bytes_raw())
            and body.get("desktop_proposal_sha256")==requested.decode("ascii"))
    try:
        peers.admin.verify(bytes.fromhex(receipt["signature"]),_pack(body))
    except (InvalidSignature,ValueError):
        require(False)
    live = runtime.normal_directory_subject(uuid(body.get("account_id")),deadline=deadline,publisher_ib=True)
    subject = live()
    v1 = _current_portal_binding(peers)
    require(subject.binding==v1[0] and v1[1]!=credential_id)
    with _open_portal_card_snapshot(registry,binding) as (_,current):
        guard = current()
        require(_pointer("portal",guard)==marker._pair["portal"]
                and _pack(body)==_pack(_issuance_review_body(binding,
                    account=subject.account_id,publisher=subject.publisher_id,group=subject.group_id,
                    proposal=requested.decode("ascii"),account_revision=subject.revision,card_guard=guard)))
    require(live()==subject and _current_portal_binding(peers)==v1 and
            _current_portal_binding(registry)==(binding,credential_id))
    _frame(link,b"R",4096,deadline,raw)
    return body


@dataclass(frozen=True, repr=False)
class SupervisorCatalogOwnerReview:
    account_id: str
    group_id: str
    proposal_sha256: str
    portal_admin_sha256: str
    portal_ack8_digest: str
    portal_ack8_revision: int


def supervisor_catalog_owner_review(options):
    """Parse one explicitly approved scope; omitted/blank means off."""
    import json
    import re
    from .haos_deployment import _unique

    require(type(options) is dict)
    raw = options.get("catalog_issuance_owner_review","")
    require(type(raw) is str and len(raw)<=1024)
    if not raw:
        return None
    item = json.loads(raw,object_pairs_hook=_unique)
    require(type(item) is dict and set(item)=={"account_id","group_id","proposal_sha256",
            "portal_admin_sha256","portal_ack8_digest","portal_ack8_revision","confirm_review_only"}
            and item["confirm_review_only"] is True and type(item["portal_ack8_revision"]) is int
            and 1<=item["portal_ack8_revision"]<=2**53-1
            and all(type(item[k]) is str and re.fullmatch(r"[0-9a-f]{64}",item[k]) is not None
                    for k in ("proposal_sha256","portal_admin_sha256","portal_ack8_digest")))
    return SupervisorCatalogOwnerReview(uuid(item["account_id"]),uuid(item["group_id"]),
                     item["proposal_sha256"],item["portal_admin_sha256"],item["portal_ack8_digest"],item["portal_ack8_revision"])


def _owner_review_matches(owner, body, public):
    return (type(owner) is SupervisorCatalogOwnerReview and type(body) is dict
            and body.get("kind")==_ISSUE_REVIEW_KIND and body.get("role")=="portal"
            and body.get("phase")=="local-review-only"
            and body.get("account_id")==owner.account_id and body.get("group_id")==owner.group_id
            and body.get("desktop_proposal_sha256")==owner.proposal_sha256
            and body.get("portal_ack8")==dict(digest=owner.portal_ack8_digest,revision=owner.portal_ack8_revision)
            and sha256(public).hexdigest()==owner.portal_admin_sha256)


def apply_supervisor_catalog_owner_review(runtime, owner):
    """Consume Supervisor-local authorization only; never called by a peer."""
    import json
    import os
    from .card_assignments import _pack
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_deployment import _unique
    from .haos_pair_setup import PORTAL
    from .haos_peer_registry import HAOSPortalPeerRegistry
    from .storage import _private

    if owner is None:
        return "disabled"
    require(type(owner) is SupervisorCatalogOwnerReview and type(runtime) is HAOSAccountRuntime)
    peers = HAOSPortalPeerRegistry.from_owned_admin_key()
    public = peers.admin.public_bytes_raw()
    require(sha256(public).hexdigest()==owner.portal_admin_sha256)
    path = PORTAL/_ISSUE_REVIEW_FILE
    if os.path.lexists(path):
        _private(path)
        with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW),"rb") as source:
            raw = source.read(4097)
        require(0<len(raw)<=4096)
        receipt = json.loads(raw,object_pairs_hook=_unique)
        require(type(receipt) is dict and set(receipt)=={"body","signature"} and _pack(receipt)==raw
                and _owner_review_matches(owner,receipt["body"],public))
        from cryptography.exceptions import InvalidSignature
        try:
            peers.admin.verify(bytes.fromhex(receipt["signature"]),_pack(receipt["body"]))
        except (InvalidSignature,ValueError,TypeError):
            require(False)
        return "already_recorded"
    review_local_catalog_issuance(runtime,requested_account=owner.account_id,requested_group=owner.group_id,
        desktop_proposal_sha256=owner.proposal_sha256,confirm_local_review=True,owner=owner)
    return "recorded"


def owned_catalog_offer_ids(proposal_sha256):
    """Stable distinct wire IDs bind the sole allowed offer to its approval."""
    import re
    from uuid import NAMESPACE_URL,uuid5

    require(type(proposal_sha256) is str and re.fullmatch(r"[0-9a-f]{64}",proposal_sha256) is not None)
    tag = "urn:ltm:owned-catalog-issue-v1:"
    return tuple(str(uuid5(NAMESPACE_URL,tag+kind+":"+proposal_sha256)) for kind in ("card","handover"))


def _check_owned_issue_proposal(raw, *, receipt_body, binding, pair, actor):
    import json
    from .card_assignments import _pack
    from .haos_deployment import _unique

    require(sha256(raw).hexdigest()==receipt_body["desktop_proposal_sha256"])
    draft = json.loads(raw,object_pairs_hook=_unique)
    c = draft["candidate"]
    require(_pack(draft)==raw and draft["kind"]=="haos-desktop-catalog-issuance-proposal-v1"
            and draft["binding"]==receipt_body["binding"]==vars(binding)
            and draft["desktop_ack8"]==pair["desktop"] and draft["portal_ack8"]==pair["portal"]
            and receipt_body["portal_ack8"]==pair["portal"]
            and (c["account_id"],c["publisher_id"],c["group_id"],draft["approval_revision"])==
                (actor.account_id,actor.publisher_id,actor.group_id,actor.revision)
            and (receipt_body["account_id"],receipt_body["publisher_id"],receipt_body["group_id"],
                 receipt_body["approval_revision"])==(actor.account_id,actor.publisher_id,actor.group_id,actor.revision))
    from uuid import UUID

    local = UUID(c["card_id"])
    require(c["card_id"] in (local.hex,str(local)))


OWNED_CATALOG_ISSUE = b"LTM-CARD-OWNISS---1"
OWNED_CATALOG_PREVIEW = b"LTM-CARD-OWNPRV---1"
SHARED_CATALOG_ISSUE = b"LTM-CARD-SHAREISS-1"
SHARED_CATALOG_PREVIEW = b"LTM-CARD-SHAREPRV-1"


@dataclass(frozen=True, repr=False)
class ReviewedCatalogIssueListener:
    """Role-local, explicitly mounted worker; no stock launcher enables it yet."""
    runtime: object
    registry: object

    def serve(self, link, *, runtime, registry, binding, credential_id, tls, authorize, deadline, preview=False, shared=False):
        from .haos_account_runtime import HAOSAccountRuntime
        from .haos_card_startup import _current_portal_binding
        from .peer_tls import private_key_path

        require(type(runtime) is HAOSAccountRuntime and runtime is self.runtime
                and registry is self.registry
                and _current_portal_binding(registry)==(binding,credential_id)
                and authorize()==binding)
        with open(private_key_path(registry.path.parent.parent/"card-startup-receipt.key"),"rb") as source:
            witness_key = source.read(33)
        require(len(witness_key)==32 and type(preview) is bool and type(shared) is bool)
        if shared:
            return serve_paired_shared_reviewed_issue(link,runtime=runtime,registry=registry,binding=binding,
                credential_id=credential_id,tls=tls,witness_key=witness_key,authorize=authorize,
                deadline=deadline,preview=preview)
        if preview:
            owner = current_paired_desktop_catalog_owner()
            require(type(owner) is SupervisorCatalogOwnerReview)
            return send_confirmed_catalog_review(link,runtime=runtime,registry=registry,binding=binding,
                           credential_id=credential_id,tls=tls,deadline=deadline,owner=owner)
        return serve_owned_reviewed_catalog_issue(link,runtime=runtime,
            owner_current=current_paired_desktop_catalog_owner,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,witness_key=witness_key,authorize=authorize,deadline=deadline)


def serve_owned_reviewed_catalog_issue(link, *, runtime, owner_current, registry, binding, credential_id, tls,
                                       witness_key, authorize, deadline):
    """Normal paired writer backend; keep unmounted until ordinary member serving is ready."""
    from time import monotonic
    from .haos_account_runtime import HAOSAccountRuntime

    require(type(runtime) is HAOSAccountRuntime and callable(owner_current) and authorize()==binding)
    owner = owner_current()
    require(type(owner) is SupervisorCatalogOwnerReview)
    approved = send_confirmed_catalog_review(link,runtime=runtime,registry=registry,binding=binding,
                        credential_id=credential_id,tls=tls,deadline=deadline,owner=owner)
    require(type(approved) is dict and owner_current()==owner and authorize()==binding)

    def live_authorize():
        require(owner_current()==owner and monotonic()<deadline)
        return authorize()

    return receive_isolated_catalog_issue(link,
        scope_for=lambda account,deadline:runtime.normal_directory_subject(account,deadline=deadline,publisher_ib=True),
        registry=registry,binding=binding,credential_id=credential_id,tls=tls,witness_key=witness_key,
        authorize=live_authorize,deadline=deadline,opt_in=_OPT,_owned_review=approved)


def serve_paired_shared_reviewed_issue(link, *, runtime, registry, binding, credential_id,tls,
                                       witness_key,authorize,deadline,preview=False):
    """Separate strict shared review transport; preview never writes."""
    from time import monotonic
    from .account_administration import AccountAdministration
    from .access_policy import emergency_stopped
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_delivery_transport import _frame
    from .haos_card_journal import _negotiate_portal_card_journal
    from .haos_card_startup import _read_shared_portal_catalog_review

    require(type(runtime) is HAOSAccountRuntime and not runtime._login._fictional_session
            and authorize()==binding)
    receipt,_,draft,members,digest = _read_shared_portal_catalog_review(binding,credential_id)

    def current_members():
        db = runtime._login._db
        require(not db.in_transaction and monotonic()<deadline)
        db.execute("BEGIN")
        try:
            require(not emergency_stopped(db))
            for account,publisher,revision in members:
                actor = AccountAdministration(db).state(account)
                require(actor is not None and actor.enabled is True and actor.local_deny is False
                        and (actor.publisher_id,actor.group_id,actor.revision,actor.role)==
                            (publisher,draft["group_id"],revision,"publisher"))
        finally:
            db.rollback()

    def recheck():
        require(authorize()==binding and monotonic()<deadline)
        runtime._invoke(current_members)
        return binding

    recheck()
    observed,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
                              credential_id=credential_id,tls=tls,deadline=deadline)
    require((draft["desktop_ack8"],draft["portal_ack8"])==(observed._pair["desktop"],observed._pair["portal"]))
    _frame(link,b"H",8192,deadline,_pack_shared_review(receipt))
    require(type(preview) is bool and recheck()==binding)
    if preview:
        return
    return receive_isolated_catalog_issue(link,scope_for=lambda account,deadline:
        runtime.normal_directory_subject(account,deadline=deadline,publisher_ib=True),
        registry=registry,binding=binding,credential_id=credential_id,tls=tls,witness_key=witness_key,
        authorize=recheck,deadline=deadline,opt_in=_OPT,_shared_review=(draft,members,digest))


def _pack_shared_review(receipt):
    from .card_assignments import _pack
    return _pack(receipt)


_PAIRED_CATALOG_OWNER_FILE = "catalog-paired-desktop-owner-v1.json"


_SHARED_GROUP_REVIEW_FILE = "catalog-paired-shared-group-review-v1.json"


def _shared_group_review_members(draft):
    """Closed review-only schema; the private issuance schema cannot satisfy it."""
    from .beta_data_version import _pointer

    require(type(draft) is dict and set(draft)=={"kind","phase","card_id","group_id","workspace_revision",
            "checked_members","binding","desktop_ack8","portal_ack8","portal_admin_sha256"}
            and draft["kind"]=="haos-desktop-shared-catalog-review-v1" and draft["phase"]=="review-only"
            and type(draft["checked_members"]) is list and len(draft["checked_members"])==2
            and _pointer(draft["desktop_ack8"]) and _pointer(draft["portal_ack8"]))
    group = uuid(draft["group_id"])
    require(type(draft["card_id"]) is str and 0<len(draft["card_id"])<=64
            and type(draft["workspace_revision"]) is str and 0<len(draft["workspace_revision"])<=64)
    members = []
    for row in draft["checked_members"]:
        require(type(row) is dict and set(row)=={"candidate","approval_revision"}
                and type(row["approval_revision"]) is int and row["approval_revision"]>0)
        candidate = row["candidate"]
        require(type(candidate) is dict and set(candidate)=={"card_id","group_id","workspace_revision",
                "account_id","publisher_id"} and (candidate["card_id"],candidate["group_id"],
                candidate["workspace_revision"])==(draft["card_id"],group,draft["workspace_revision"]))
        members.append((uuid(candidate["account_id"]),uuid(candidate["publisher_id"]),row["approval_revision"]))
    require(members[0][0]<members[1][0] and members[0][1]!=members[1][1])
    return tuple(members)


def verify_shared_group_review_receipt(receipt, *, portal_admin, binding):
    """Read the separately signed, closed group review without granting access."""
    import re
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from .card_assignments import _pack

    require(isinstance(portal_admin,Ed25519PublicKey) and type(receipt) is dict
            and set(receipt)=={"body","signature"} and type(receipt["signature"]) is str
            and re.fullmatch("[0-9a-f]{128}",receipt["signature"]) is not None)
    body = receipt["body"]
    require(type(body) is dict and set(body)=={"kind","role","phase","desktop_proposal_sha256","proposal"}
            and (body["kind"],body["role"],body["phase"])==
                ("haos-portal-shared-catalog-review-v1","portal","review-only"))
    draft = body["proposal"]
    members = _shared_group_review_members(draft)
    digest = sha256(_pack(draft)).hexdigest()
    require(draft["binding"]==vars(binding) and body["desktop_proposal_sha256"]==digest
            and draft["portal_admin_sha256"]==sha256(portal_admin.public_bytes_raw()).hexdigest())
    try:
        portal_admin.verify(bytes.fromhex(receipt["signature"]),_pack(body))
    except InvalidSignature:
        require(False)
    return draft,members,digest


def check_shared_group_publication_scope(receipt, *, portal_admin, binding, audience, actual_scope):
    """Bind an already witnessed exact group offer to one of its reviewed members.

    Never infer that an otherwise valid private offer is shared, and never
    take the recipient, group or card from a member's request payload.
    Caller must independently witness the actual offer in the adopted journal.
    """
    from .haos_shared_reservation import SharedReservationBinding

    draft,members,digest = verify_shared_group_review_receipt(receipt,portal_admin=portal_admin,binding=binding)
    require(type(audience) is SharedReservationBinding and draft["group_id"]==audience.group_id
            and (audience.card_id,audience.handover_id)==owned_catalog_offer_ids(digest))
    audience.match_live_group(actual_scope,card_pair=binding)
    require((actual_scope.account_id,actual_scope.publisher_id,actual_scope.revision) in members)
    return audience


def record_shared_group_review_from_paired_admin(runtime, *, draft, recheck, account_pointer, deadline):
    """Adopt a distinct shared audience review. This cannot authorize issuance."""
    from time import monotonic
    from .account_administration import AccountAdministration
    from .access_policy import emergency_stopped
    from .card_assignments import _pack
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_account_version import _pointer as account_version
    from .haos_card_journal import _open_portal_card_snapshot
    from .haos_card_startup import _current_portal_binding,_open_portal_card_registry,_same_pair
    from .haos_pair_setup import PORTAL,_save
    from .haos_peer_registry import HAOSPortalPeerRegistry
    from .haos_setup import _operator_key
    from .storage import _private
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(runtime) is HAOSAccountRuntime and not runtime._login._fictional_session and callable(recheck))
    members = _shared_group_review_members(draft)
    group = draft["group_id"]
    peers = HAOSPortalPeerRegistry.from_owned_admin_key()
    cards = _open_portal_card_registry(PORTAL)
    v1,v2 = _current_portal_binding(peers),_current_portal_binding(cards)
    _same_pair(v1[0],v2[0])
    require(v1[1]!=v2[1] and draft["binding"]==vars(v2[0])
            and sha256(peers.admin.public_bytes_raw()).hexdigest()==draft["portal_admin_sha256"])

    def check_members():
        db = runtime._login._db
        require(not db.in_transaction and monotonic()<deadline)
        db.execute("BEGIN")
        try:
            require(account_version(db)==account_pointer and not emergency_stopped(db))
            for account,publisher,revision in members:
                observed = AccountAdministration(db).state(account)
                require(observed is not None and observed.enabled is True and observed.local_deny is False
                        and (observed.publisher_id,observed.group_id,observed.revision,observed.role)
                            ==(publisher,group,revision,"publisher"))
        finally:
            db.rollback()

    def check_floor():
        with _open_portal_card_snapshot(cards,v2[0]) as (db,current):
            guard = current()
            require(guard["status"]=="committed" and guard["state"]["watermark"]==8
                    and _pointer("portal",guard)==draft["portal_ack8"]
                    and db.execute("SELECT group_id FROM c64_shared_groups").fetchall()==[(group,),(group,)])
            return guard

    runtime._invoke(check_members)
    floor = check_floor()
    require(recheck() is True)
    runtime._invoke(check_members)
    require(check_floor()==floor and _current_portal_binding(peers)==v1
            and _current_portal_binding(cards)==v2 and monotonic()<deadline)
    digest = sha256(_pack(draft)).hexdigest()
    key = _operator_key(peers,PORTAL/"portal-peer"/"operator.pem")
    require(key.public_key().public_bytes_raw()==peers.admin.public_bytes_raw())
    body = dict(kind="haos-portal-shared-catalog-review-v1",role="portal",phase="review-only",
                desktop_proposal_sha256=digest,proposal=draft)
    signature = key.sign(_pack(body))
    peers.admin.verify(signature,_pack(body))
    raw = _pack(dict(body=body,signature=signature.hex()))
    path = PORTAL/_SHARED_GROUP_REVIEW_FILE
    _save(path,raw)
    _private(path)
    with path.open("rb") as source:
        require(source.read(len(raw)+1)==raw)
    return dict(status="recorded",proposal_sha256=digest,shared_review_receipt=dict(
                body=body,signature=signature.hex()),portal_admin_public=peers.admin.public_bytes_raw().hex())


def record_catalog_review_from_paired_admin(runtime, *, body, recheck, account_pointer, deadline):
    """Accept one exact reviewed proposal on the independently current V1 admin purpose."""
    from time import monotonic
    from .account_administration import AccountAdministration
    from .access_policy import emergency_stopped
    from .card_assignments import _pack
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_account_version import _pointer as account_version
    from .haos_card_journal import _open_portal_card_snapshot
    from .haos_card_startup import _current_portal_binding,_open_portal_card_registry,_same_pair
    from .haos_pair_setup import PORTAL,_save
    from .haos_peer_registry import HAOSPortalPeerRegistry
    from .haos_setup import _operator_key
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(runtime) is HAOSAccountRuntime and not runtime._login._fictional_session
            and type(body) is dict and set(body)=={"proposal"} and callable(recheck))
    draft = body["proposal"]
    if type(draft) is dict and draft.get("kind")=="haos-desktop-shared-catalog-review-v1":
        return record_shared_group_review_from_paired_admin(runtime,draft=draft,recheck=recheck,
                 account_pointer=account_pointer,deadline=deadline)
    require(type(draft) is dict and set(draft)=={"kind","binding","candidate","approval_revision",
                                                  "desktop_ack8","portal_ack8","portal_admin_sha256"}
            and draft["kind"]=="haos-desktop-catalog-issuance-proposal-v1")
    selected = draft["candidate"]
    require(type(selected) is dict and set(selected)=={"card_id","account_id","publisher_id","group_id","workspace_revision"}
            and all(type(selected[k]) is str and 0<len(selected[k])<=64 for k in ("card_id","workspace_revision"))
            and type(draft["approval_revision"]) is int and draft["approval_revision"]>0)
    account,publisher,group = (uuid(selected[k]) for k in ("account_id","publisher_id","group_id"))
    peers = HAOSPortalPeerRegistry.from_owned_admin_key()
    cards = _open_portal_card_registry(PORTAL)
    v1,v2 = _current_portal_binding(peers),_current_portal_binding(cards)
    _same_pair(v1[0],v2[0])
    require(v1[1]!=v2[1] and draft["binding"]==vars(v2[0])
            and sha256(peers.admin.public_bytes_raw()).hexdigest()==draft["portal_admin_sha256"])

    def account_is_current():
        db = runtime._login._db
        require(not db.in_transaction and monotonic()<deadline)
        db.execute("BEGIN")
        try:
            observed = AccountAdministration(db).state(account)
            require(account_version(db)==account_pointer and observed is not None
                    and observed.enabled is True and observed.local_deny is False and not emergency_stopped(db)
                    and (observed.publisher_id,observed.group_id,observed.revision,observed.role)==
                            (publisher,group,draft["approval_revision"],"publisher"))
        finally:
            db.rollback()

    runtime._invoke(account_is_current)
    digest = sha256(_pack(draft)).hexdigest()
    def portal_review():
        with _open_portal_card_snapshot(cards,v2[0]) as (db,current):
            guard = current()
            require(_pointer("portal",guard)==draft["portal_ack8"]
                    and db.execute("SELECT DISTINCT group_id FROM c64_shared_groups").fetchall()==[(group,)]
                    and db.execute("SELECT count(*) FROM c64_shared_groups").fetchone()==(2,))
            return _issuance_review_body(v2[0],account=account,publisher=publisher,group=group,
                            proposal=digest,account_revision=draft["approval_revision"],card_guard=guard)

    planned = portal_review()
    require(recheck() is True)
    runtime._invoke(account_is_current)
    require(portal_review()==planned and _current_portal_binding(peers)==v1
            and _current_portal_binding(cards)==v2 and monotonic()<deadline)
    key = _operator_key(peers,PORTAL/"portal-peer"/"operator.pem")
    signed_digest = _save_local_issuance_review(PORTAL/_ISSUE_REVIEW_FILE,planned,key,peers.admin)
    _save(PORTAL/_PAIRED_CATALOG_OWNER_FILE,_pack(dict(kind="paired-desktop-catalog-owner-v1",
                                                      signed_receipt_sha256=signed_digest)))
    return dict(status="recorded",proposal_sha256=digest)


def current_paired_desktop_catalog_owner():
    """Only the installed paired-admin receipt, never the synthetic HA option."""
    import json
    import os
    from .card_assignments import _pack
    from .haos_deployment import _unique
    from .haos_pair_setup import PORTAL
    from .haos_peer_registry import HAOSPortalPeerRegistry
    from .storage import _private

    active = PORTAL/_PAIRED_CATALOG_OWNER_FILE
    if not os.path.lexists(active):
        return None
    def read(path,limit):
        _private(path)
        with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as source:
            raw = source.read(limit+1)
        require(0<len(raw)<=limit)
        item = json.loads(raw,object_pairs_hook=_unique)
        require(type(item) is dict and _pack(item)==raw)
        return item,raw

    marker,_ = read(active,512)
    receipt,raw = read(PORTAL/_ISSUE_REVIEW_FILE,4096)
    require(marker==dict(kind="paired-desktop-catalog-owner-v1",signed_receipt_sha256=sha256(raw).hexdigest()))
    body = receipt["body"]
    public = HAOSPortalPeerRegistry.from_owned_admin_key().admin.public_bytes_raw()
    owner = SupervisorCatalogOwnerReview(body["account_id"],body["group_id"],body["desktop_proposal_sha256"],
        sha256(public).hexdigest(),body["portal_ack8"]["digest"],body["portal_ack8"]["revision"])
    require(_owner_review_matches(owner,body,public))
    # Readback verifies the actual receipt signature and the presently matched
    # card/account roles before sending even when this marker exists.
    return owner
