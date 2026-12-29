"""One exact common-pool claim receipt for the paired Desktop rehearsal."""
import json
from time import monotonic

from .access_policy import require, uuid
from .card_assignments import _pack
from .haos_card_activation import _authorize_portal
from .haos_card_journal import _open_portal_card_snapshot
from .haos_congregation_browser_read import _member_revision, _member_summary
from .haos_congregation_intake import CongregationCardSource
from .haos_targeted_intake import _CongregationIntake


def check_common_claim_events(events, *, audience, account_id, publisher_id, stream,sequence=1):
    """Export the exact next common claim, never a foreign or later event."""
    require(type(events) is list and len(events) == 1)
    event, = events
    require(type(event) is dict and event.get("event_type") == "digital.claim"
            and event.get("stream_id") == stream and type(event.get("stream_sequence")) is int
            and type(sequence) is int and sequence in (1,2) and event["stream_sequence"] == sequence)
    data = event.get("payload")
    require(type(data) is dict and (data.get("card_id"),data.get("generation"),
        data.get("account_id"),data.get("publisher_id")) ==
        (audience.card_id,audience.generation,account_id,publisher_id)
        and type(data.get("generation")) is int
        and all(type(data.get(k)) is int and data[k] == 1 for k in ("loan_revision","cycle_revision")))
    uuid(data["loan_id"])
    return event


def poll_congregation_claim(inbox, request, *, source, marker, connection, read_scope, deadline):
    """Admit one guarded D21 poll based on an exact active C64 loan."""
    require(type(inbox) is _CongregationIntake and type(source) is CongregationCardSource
            and source.acknowledged and source._registry is inbox.registry
            and (source.binding,source.credential_id) == (inbox.binding,inbox.credential_id)
            and callable(read_scope) and inbox._return_check.get() is None
            and type(request) is bytes and 0 < len(request) <= 8192)
    cursor = source.previous_outbound
    message = json.loads(request)
    require(_pack(message) == request and message["endpoint"] == "/v1/sync/exchange"
            and message["body"] == {"receive_after":{"stream_id":inbox.portal_stream,"sequence":cursor},"max_events":1})
    scope = source.scope

    def recheck():
        require(monotonic() < deadline and read_scope() == scope)
        source.audience_under_witness(marker)
        return source.check()

    with marker.desktop_offer(source.snapshot["state"]):
        recheck()
        with _open_portal_card_snapshot(inbox.registry,inbox.binding) as (db,current):
            observed = current()
            auth = dict(tls=inbox._tls,registry=inbox.registry,binding=inbox.binding,credential_id=inbox.credential_id)
            _authorize_portal(db,connection,**auth)
            require(observed["state"]["watermark"] == source.history_watermark
                    and marker.participant("portal")("verify",None,observed) is True)
            revision = _member_revision(db,scope)
            require(revision is not None
                    and _member_summary(db,source,scope,"cards.available") == {"cards":[]})
            rows = db.execute("""SELECT o.envelope FROM events e JOIN c64_outbox o ON e.event_id=o.event_id
                WHERE e.stream_id=? AND e.stream_sequence>? ORDER BY e.stream_sequence LIMIT 2""",
                (inbox.portal_stream,cursor)).fetchall()
            events = [json.loads(row[0]) for row in rows]
            claim = check_common_claim_events(events,audience=source.audience,account_id=scope.account_id,
                                             publisher_id=scope.publisher_id,stream=inbox.portal_stream,sequence=cursor+1)
            data = claim["payload"]
            require(db.execute("""SELECT card_id,generation,account_id,publisher_id,auth_revision,
                loan_revision,cycle_revision,active FROM c64_loans WHERE loan_id=?""",(data["loan_id"],)).fetchone()
                == (data["card_id"],data["generation"],scope.account_id,scope.publisher_id,revision,1,1,1))
            require(current() == observed)
            _authorize_portal(db,connection,**auth)
            recheck()

        token = inbox._return_check.set(recheck)
        try:
            response = inbox.receive(request,endpoint="/v1/sync/exchange",connection=connection,source=source)
            result = json.loads(response)["result"]
            require(result.get("more_available") is False and result["batch"]["events"] == events)
            receipt = inbox.committed_poll_receipt(request,response,connection=connection)
            recheck()
            return response,receipt
        finally:
            inbox._return_check.reset(token)


def receive_congregation_claim_poll(link, *, runtime, registry, binding, credential_id, tls, witness_key, deadline):
    from .card_delivery import MAX_SYNC
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_delivery_transport import _frame
    from .haos_card_journal import _negotiate_portal_card_journal
    from .haos_card_provision import read_card_slot
    from .haos_card_scope import CardAccountTarget,pin_card_account_scope

    require(type(runtime) is HAOSAccountRuntime)
    auth = dict(tls=tls,registry=registry,binding=binding,credential_id=credential_id)

    def authorize():
        require(monotonic() < deadline and registry.transport_binding(link,
            local_pin=tls.local_pin(link,binding=binding,credential_id=credential_id),
            binding=binding) == credential_id)

    authorize()
    target = CardAccountTarget(*binding.identity()[:3],
        *(uuid(_frame(link,b"U",36,deadline).decode("ascii")) for _ in range(3))).checked()
    offer,snapshot,request = (_frame(link,tag,MAX_SYNC,deadline) for tag in (b"G",b"O",b"Q"))
    with pin_card_account_scope(runtime,target,card_pair=binding,deadline=deadline) as scope:
        initial = scope.current()
        slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
        source = CongregationCardSource.from_offer(snapshot,offer,registry=registry,binding=binding,
                    credential_id=credential_id,slot=slot,scope=initial,acknowledged=True)
        _frame(link,b"A",1,deadline,b"1")
        marker,_ = _negotiate_portal_card_journal(link,deadline=deadline,**auth)
        inbox = _CongregationIntake(slot=slot,witness_key=witness_key,marker=marker,
                                   trusted_recipient=lambda *_:None,**auth)
        response,receipt = poll_congregation_claim(inbox,request,source=source,marker=marker,
                                                  connection=link,read_scope=scope.current,deadline=deadline)
        _frame(link,b"E",MAX_SYNC,deadline,response)
        after,_ = _negotiate_portal_card_journal(link,deadline=deadline,**auth)
        require(after._pair["portal"]["revision"] == receipt["proof"]["guard_revision"])
        scope.before_receipt()
        require(scope.current() == initial)
        authorize()
        _frame(link,b"R",16384,deadline,_pack(receipt))
