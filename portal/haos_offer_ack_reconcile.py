"""Private paired receipt export for the two acknowledged member cards."""

from .access_policy import require,uuid
from .assignment_inbox import _read_guard
from .card_assignments import _pack
from .card_delivery import MAX_SYNC
from .haos_card_delivery_transport import _frame
from .haos_card_journal import _negotiate_portal_card_journal
from .haos_card_provision import read_card_slot
from .haos_shared_card_intake import SharedCardIntake
from scripts.ltm2_fictional_next_group import open_fictional_acknowledged_group
from scripts.ltm2_fictional_pair_marker import _pointer

ACK_CATALOG_PROGRESS = b"LTM-CARD-CATPROG--1"


def receive_ack_catalog_progress(link,*,scope_for,registry,binding,credential_id,tls,witness_key,authorize,deadline):
    require(callable(scope_for) and callable(authorize) and authorize()==binding)
    account = uuid(_frame(link,b"U",36,deadline).decode("ascii"))
    scope = scope_for(account,deadline=deadline)
    require(callable(scope) and scope().account_id==account)
    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
    initial,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
        credential_id=credential_id,tls=tls,deadline=deadline)
    first = _frame(link,b"T",MAX_SYNC,deadline)
    second = _frame(link,b"G",MAX_SYNC,deadline)
    snapshot = _frame(link,b"O",MAX_SYNC,deadline)
    request = _frame(link,b"Q",MAX_SYNC,deadline)
    inbox = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,
        slot=slot,tls=tls,witness_key=witness_key,marker=initial,fixture_followup=True)
    sources = tuple(open_fictional_acknowledged_group(snapshot,first,second,inbox=inbox,
        live_scope=scope,connection=link,deadline=deadline,second=member)._source for member in (False,True))
    response,receipt = inbox._poll_acknowledged_catalog(request,connection=link,sources=sources,recheck=sources[0].check)
    committed = _read_guard(inbox.guard)
    require(initial._pair["portal"]==_pointer("portal",committed)
            and committed["state"]["revision"]==receipt["proof"]["guard_revision"]
            and committed["db_sha256"]==receipt["proof"]["guard_db_sha256"]
            and authorize()==binding and scope().account_id==account)
    _frame(link,b"E",MAX_SYNC,deadline,response)
    _frame(link,b"P",16384,deadline,_pack(committed))
    _frame(link,b"R",16384,deadline,_pack(receipt))
    _negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                  credential_id=credential_id,tls=tls,deadline=deadline)
    require(authorize()==binding)


V3_CATALOG_PROGRESS = b"LTM-CARD-CATPROG--3"


SHARED_CATALOG_CLAIM_RECEIPT = b"LTM-CARD-SHAREDREC1"


SHARED_CATALOG_WINNER_STATUS = b"LTM-CARD-SHAREWIN-1"


def send_shared_catalog_winner_status(link, *, registry,binding,credential_id,tls,authorize,deadline):
    """Recover a private installation-level hint, not a D23 receipt or write."""
    import json

    from .haos_card_activation import _authorize_portal
    from .haos_card_journal import _open_portal_card_snapshot
    from .haos_card_startup import _read_shared_portal_catalog_review
    from .haos_offer_expand import checked_isolated_loan_prefix,owned_catalog_offer_ids

    require(authorize()==binding)
    _,_,draft,members,digest = _read_shared_portal_catalog_review(binding,credential_id)
    card,_ = owned_catalog_offer_ids(digest)
    marker,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                             credential_id=credential_id,tls=tls,deadline=deadline)
    with _open_portal_card_snapshot(registry,binding) as (db,current):
        guard = current()
        require(guard["status"]=="committed" and guard["state"]["watermark"]==11
                and _pointer("portal",guard)==marker._pair["portal"])
        _authorize_portal(db,link,tls=tls,registry=registry,binding=binding,credential_id=credential_id)
        generation,group, = db.execute("SELECT generation,group_id FROM c64_shared_groups WHERE card_id=?",
                                        (card,)).fetchone() or (None,None)
        require(type(generation) is int and generation>0 and group==draft["group_id"])
        events = [json.loads(row[0]) for row in db.execute("""SELECT o.envelope FROM events e
            JOIN c64_outbox o ON o.event_id=e.event_id WHERE e.stream_id=? ORDER BY e.stream_sequence LIMIT 4""",
            (guard["state"]["portal_stream"],))]
        if not events:
            info = b"0"
        else:
            claim = events[0]["payload"]
            candidate = (claim["account_id"],claim["publisher_id"])
            require(candidate in {member[:2] for member in members})
            checked_isolated_loan_prefix(events,card_key=(card,generation),
                                         account_id=candidate[0],publisher_id=candidate[1])
            disposition = ((1,1,1),(2,2,1),(3,2,0))[len(events)-1]
            row = db.execute("""SELECT account_id,publisher_id,loan_revision,cycle_revision,active
                FROM c64_loans WHERE loan_id=? AND card_id=? AND generation=?""",
                (claim["loan_id"],card,generation)).fetchone()
            require(row is not None and tuple(row)==(*candidate,*disposition))
            info = _pack(dict(account_id=candidate[0],step=len(events)))
    require(authorize()==binding)
    _frame(link,b"W",1024,deadline,info)


def receive_isolated_v3_catalog_progress(link,*,scope_for,registry,binding,credential_id,tls,
                                           witness_key,authorize,deadline,opt_in,owned_claim=False,shared_claim=False):
    """Send committed evidence for one exact authorized 9–11 lane, never an ACK."""
    from .haos_offer_expand import _OPT

    require(opt_in==_OPT and authorize()==binding and (not shared_claim or owned_claim))
    account = uuid(_frame(link,b"U",36,deadline).decode("ascii"))
    step = None
    if owned_claim:
        wanted = _frame(link,b"N",1,deadline)
        require(wanted in (b"1",b"2",b"3"))
        step = int(wanted)
    scope = scope_for(account,deadline=deadline)
    initial = scope()
    require(initial.account_id==account and initial.enabled is True and initial.invitation is None)
    if owned_claim:
        from .haos_card_startup import _read_owned_portal_catalog_review
        from .haos_offer_expand import owned_catalog_offer_ids

        if shared_claim:
            from .haos_card_startup import _read_shared_portal_catalog_review

            _,_,draft,members,digest = _read_shared_portal_catalog_review(binding,credential_id)
            require((initial.account_id,initial.publisher_id,initial.revision) in members
                    and initial.group_id==draft["group_id"] and initial.role=="publisher")
        else:
            review = _read_owned_portal_catalog_review(binding,credential_id)
            require((initial.account_id,initial.publisher_id,initial.group_id)==
                    (review["account_id"],review["publisher_id"],review["group_id"]))
            digest = review["desktop_proposal_sha256"]
        _frame(link,b"Y",1,deadline,b"1")
    inputs = dict(registry=registry,binding=binding,credential_id=credential_id,tls=tls)
    marker,_ = _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
    if owned_claim:
        from .haos_card_journal import _open_portal_card_snapshot

        with _open_portal_card_snapshot(registry,binding) as (_,current):
            before = current()
            require(before["status"]=="committed" and before["state"]["watermark"]==11
                    and _pointer("portal",before)==marker._pair["portal"])
        _frame(link,b"P",16384,deadline,_pack(before))
    card_id = uuid(_frame(link,b"C",36,deadline).decode("ascii"))
    # The span has a single newly issued generation; bind it in the same
    # private request instead of taking a browser field or inferring it.
    generation_raw = _frame(link,b"G",8,deadline)
    require(len(generation_raw)==8)
    generation = int.from_bytes(generation_raw,"big")
    require(generation>0)
    if owned_claim:
        require(card_id==owned_catalog_offer_ids(digest)[0])
    snapshot = _frame(link,b"O",MAX_SYNC,deadline)
    request = _frame(link,b"Q",MAX_SYNC,deadline)
    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
    inbox = SharedCardIntake(**inputs,slot=slot,witness_key=witness_key,marker=marker,fixture_followup=True)
    response,receipt = inbox.poll_isolated_adopted_v3_progress(request,snapshot,card_key=(card_id,generation),
        connection=link,read_live_scope=scope,deadline=deadline,opt_in=_OPT)
    guard = _read_guard(inbox.guard)
    if owned_claim:
        import json

        events = json.loads(response)["result"]["batch"]["events"]
        require(tuple(item["event_type"] for item in events)==("digital.claim","digital.retain","digital.return")[:step]
                and events[0]["payload"]["account_id"]==account and owned_claim_poll_guard(before,guard))
    require(scope()==initial and authorize()==binding and guard["state"]["watermark"]==11
            and marker._pair["portal"]==_pointer("portal",guard)
            and guard["db_sha256"]==receipt["proof"]["guard_db_sha256"])
    _frame(link,b"E",MAX_SYNC,deadline,response)
    _frame(link,b"P",16384,deadline,_pack(guard))
    _frame(link,b"R",16384,deadline,_pack(receipt))
    _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
    require(scope()==initial and authorize()==binding)


OWNED_CATALOG_CLAIM_RECEIPT = b"LTM-CARD-OWNCLM---1"


def owned_claim_poll_guard(before,after):
    """One durable poll-request receipt advances only the guard generation."""
    old,new = before["state"],after["state"]
    return (before["status"]==after["status"]=="committed" and new["revision"]==old["revision"]+1
            and new["commit_id"]!=old["commit_id"]
            and {k:v for k,v in old.items() if k not in ("revision","commit_id")}==
                {k:v for k,v in new.items() if k not in ("revision","commit_id")})
