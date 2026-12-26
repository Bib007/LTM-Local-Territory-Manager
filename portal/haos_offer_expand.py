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


V3_CATALOG_ISSUE = b"LTM-CARD-CATISS---3"
V3_CATALOG_PROBE = b"LTM-CARD-CATPROB--3"


def receive_isolated_catalog_issue(link, *, scope_for, registry, binding, credential_id, tls,
                                   witness_key, authorize, deadline, opt_in, probe=False):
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

    require(opt_in==_OPT and type(probe) is bool and authorize()==binding and monotonic()<deadline)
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
        return
    prepared = _frame(link,b"D",3072,deadline)
    old = tuple(_frame(link,b"T",MAX_SYNC,deadline) for _ in range(2))
    pending = decode_shared_reservation(_frame(link,b"G",4096,deadline))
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
