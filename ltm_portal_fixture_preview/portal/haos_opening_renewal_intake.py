"""Private, guarded acceptance of an opening account renewal; no card grant."""
from datetime import timedelta
from time import monotonic

from scripts.ltm2_fictional_sync_witness import CommittedSource
from .account_administration import AccountAdministration,AccountCommand
from .access_policy import emergency_stopped,require
from .assignment_inbox import _digest
from .card_assignments import _time
from .haos_card_account_intake import _BATCH_FIELDS,_SNAPSHOT_FIELDS,_exact_object
from .haos_card_journal import _negotiate_portal_card_journal
from .haos_card_provision import read_card_slot
from .haos_card_scope import CardAccountTarget
from .haos_opening_account_recovery import OpeningRenewalIntent,verify_portal_opening_checkpoint
from .haos_opening_renewal_receipt import OpeningReviewStore,_receipt
from .haos_targeted_intake import _CongregationIntake


class OpeningRenewalSource(CommittedSource):
    """Distinguish the fixed sequence-two renewal from a first enrollment."""


def _receive_opening_renewal(request, evidence, *, intent, operation_id, registry, binding,
                             credential_id,tls,connection,witness_key,deadline,scope):
    require(type(intent) is OpeningRenewalIntent and intent.checked()==intent)
    target=CardAccountTarget(*binding.identity()[:3],intent.account_id,intent.publisher_id,
                             intent.group_id).checked()
    snapshot=_exact_object(evidence)
    require(snapshot.keys()==_SNAPSHOT_FIELDS
            and snapshot["cards"]==snapshot["inbound"]==snapshot["ib_decisions"]==[]
            and snapshot["ib_updates"]=={} and type(snapshot["events"]) is list and len(snapshot["events"])==2)
    base,event=snapshot["events"]
    state=snapshot["state"]
    require(state["stream_sequence"]==2 and state["targeted_tail_sha256"]=="0"*64
            and state["stream_id"]==intent.prior.desktop_stream
            and (base["event_id"],_digest(base))==(intent.prior.event_id,intent.prior.event_digest)
            and {base["event_id"],event["event_id"]}==set(snapshot["directory_admin"])
            and base["event_type"]==event["event_type"]=="authorization.snapshot"
            and event["operation_id"]==operation_id and event["stream_sequence"]==2)
    fresh=event["payload"]
    identity=("account_id","publisher_id","group_id")
    alternate=any(base["payload"][k]!=fresh[k] for k in identity)
    if alternate:
        require(intent.audience=="congregation" and all(base["payload"][k]!=fresh[k] for k in identity[:2]))
    require((fresh["account_id"],fresh["publisher_id"],fresh["group_id"],fresh["auth_revision"],fresh["role"])
            ==(target.account_id,target.publisher_id,target.group_id,2 if alternate else 3,"publisher")
            and fresh["enabled"] is True)
    slot=read_card_slot(registry.path.parent,role="portal",binding=binding)
    initial=scope.current()
    target.match_current_scope(initial,card_pair=binding)
    require(initial.revision==intent.account_revision)
    batch={key:state[key] for key in _BATCH_FIELDS}
    batch.update(from_sequence=2,to_sequence=2,events=[event])
    message=_exact_object(request)
    require(message.get("body")=={"batch":batch,"max_events":1,
                    "receive_after":{"stream_id":slot["portal_stream"],"sequence":0}}
            and message["operation_id"]==operation_id)
    store=OpeningReviewStore(registry.path.parent.parent,role="portal")
    prior_review=_receipt(operation_id,intent,"portal-reviewed")
    require(store.confirmed_local_review(operation_id,intent,prior_review))
    issued,expiry=(_time(fresh[k]) for k in ("issued_at","expires_at"))
    started=registry.clock()
    require(issued.timestamp()<=started<expiry.timestamp() and timedelta(0)<expiry-issued<=timedelta(seconds=60))
    source=OpeningRenewalSource(snapshot,registry.deadlines.capture(started,int(started)+5),
        registry=registry,binding=binding,credential_id=credential_id,
        desktop_stream=slot["desktop_stream"],portal_stream=slot["portal_stream"],
        accounts=((intent.account_id,intent.publisher_id),),ib_enabled=False)

    def recheck():
        require(monotonic()<deadline and scope.current()==initial)
        cutoff=min(expiry,source.check())
        require(registry.clock()<cutoff.timestamp())
        return cutoff

    def before_apply(db):
        require(not emergency_stopped(db) and verify_portal_opening_checkpoint(db,intent.prior))
        cutoff=recheck()
        if alternate:
            from .card_assignments import _pack
            from .domain_guard import require_sync_domain

            require_sync_domain(db)
            require(db.execute("SELECT 1 FROM accounts WHERE account_id=? OR publisher_id=?",
                               (target.account_id,target.publisher_id)).fetchone() is None
                    and db.execute("SELECT 1 FROM publishers WHERE publisher_id=?",
                                   (target.publisher_id,)).fetchone() is None)
            expected=AccountCommand("snapshot",target.account_id,target.publisher_id,1,2,
                                    role="publisher",group_id=target.group_id,enabled=True)
            require(source.verify_account_event(_pack(event),expected,target.installation_id,target.epoch_id) is True)
            if db.execute("SELECT 1 FROM groups WHERE group_id=?",(target.group_id,)).fetchone() is None:
                db.execute("INSERT INTO groups VALUES (?,?)",(target.group_id,""))
            db.execute("INSERT INTO publishers VALUES (?,?,?)",(target.publisher_id,target.group_id,""))
            baseline=AccountCommand("create",target.account_id,target.publisher_id,0,1)
            pending=AccountAdministration(db,verify_desktop=lambda c,i,e:
                (c,i,e)==(baseline,target.installation_id,target.epoch_id)).apply(baseline)
            require(pending.state=="pending" and not pending.enabled)
        else:
            require(db.execute("SELECT publisher_id,auth_revision FROM accounts WHERE account_id=?",
                               (intent.account_id,)).fetchone()==(intent.publisher_id,2))
        require(recheck()==cutoff)
        return cutoff

    recheck()
    marker,_=_negotiate_portal_card_journal(connection,registry=registry,binding=binding,
                                          credential_id=credential_id,tls=tls,deadline=deadline)
    inbox=_CongregationIntake(registry=registry,binding=binding,credential_id=credential_id,
        slot=slot,tls=tls,witness_key=witness_key,marker=marker,trusted_recipient=lambda *_:None)
    with marker.desktop_offer(source.snapshot["state"]):
        return inbox.first_card_account(request,batch,connection=connection,source=source,
                                        seed=before_apply,recheck=recheck)


def receive_opening_renewal_frames(link, *, intent, operation_id, registry, binding, credential_id,
                                   tls,witness_key,deadline,pin_scope):
    """Return a real D21 receipt after a second look at the same live account."""
    from .card_assignments import _pack
    from .haos_card_delivery_transport import _frame

    def authorize():
        require(monotonic()<deadline and registry.transport_binding(link,
            local_pin=tls.local_pin(link,binding=binding,credential_id=credential_id),
            binding=binding)==credential_id)

    authorize()
    evidence=_frame(link,b"O",8192,deadline)
    request=_frame(link,b"Q",8192,deadline)
    target=CardAccountTarget(*binding.identity()[:3],intent.account_id,intent.publisher_id,
                             intent.group_id).checked()
    with pin_scope(target) as scope:
        initial=scope.current()
        _frame(link,b"A",1,deadline,b"1")
        response, proof=_receive_opening_renewal(request,evidence,intent=intent,operation_id=operation_id,
            registry=registry,binding=binding,credential_id=credential_id,tls=tls,connection=link,
            witness_key=witness_key,deadline=deadline,scope=scope)
        _frame(link,b"E",8192,deadline,response)
        _negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                      credential_id=credential_id,tls=tls,deadline=deadline)
        scope.before_receipt()
        require(scope.current()==initial)
        authorize()
        _frame(link,b"R",8192,deadline,_pack(proof))
