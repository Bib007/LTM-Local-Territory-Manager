"""One bounded addressed-card exchange over the private authenticated V2 link.

A receipt is not forwarded until both applications compare the new durable
versions. This adapter does not mount a browser, public or auto-retry route.
"""
import json
from time import monotonic

from .access_policy import require
from .card_assignments import _pack
from .card_delivery import MAX_SYNC
from .haos_deployment import _unique
from .haos_peer_transport import _read
from .haos_targeted_intake import receive_reviewed_card


def _frame(link, tag, maximum, deadline, data=None):
    if data is not None:
        require(type(data) is bytes and 0 < len(data) <= maximum and monotonic() < deadline)
        link.settimeout(deadline-monotonic())
        link.sendall(tag+len(data).to_bytes(4,"big")+data)
        return
    require(_read(link,1,deadline) == tag)
    length = int.from_bytes(_read(link,4,deadline),"big")
    require(0 < length <= maximum)
    return bytes(_read(link,length,deadline))


def send_reviewed_card_frames(link, *, offer, snapshot, request, compare_versions, authorize, deadline):
    """Send exactly one reviewed prefix and return receipt bytes for adoption."""
    require(callable(compare_versions) and callable(authorize) and monotonic() < deadline)
    authorize()
    _frame(link,b"T",MAX_SYNC,deadline,offer)
    _frame(link,b"O",MAX_SYNC,deadline,snapshot)
    _frame(link,b"Q",MAX_SYNC,deadline,request)
    require(_frame(link,b"A",1,deadline) == b"1")
    compare_versions()  # Portal's guarded admission is waiting on this check.
    response = _frame(link,b"E",MAX_SYNC,deadline)
    compare_versions()  # A lost or ambiguous state leaves the offer pending.
    receipt = _frame(link,b"R",16384,deadline)
    proof = json.loads(receipt,object_pairs_hook=_unique)
    require(type(proof) is dict and _pack(proof) == receipt and proof.keys() == {"proof","signature"})
    authorize()
    require(monotonic() < deadline)
    return response, proof


def receive_reviewed_card_frames(link, *, runtime, registry, binding, credential_id, tls, witness_key,
                                 deadline):
    """Use only the normal role-owned account runtime for a card receipt."""
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_scope import pin_reviewed_card_scope

    require(type(runtime) is HAOSAccountRuntime)
    return _receive_reviewed_card_frames(link,registry=registry,binding=binding,credential_id=credential_id,
        tls=tls,witness_key=witness_key,deadline=deadline,
        pin_scope=lambda target: pin_reviewed_card_scope(runtime,target,card_pair=binding,deadline=deadline))


def _receive_reviewed_card_frames(link, *, registry, binding, credential_id, tls, witness_key,
                                  deadline, pin_scope, terminal_return=False):
    """Read one addressed offer; release only its matching committed receipt."""
    from .haos_card_journal import _negotiate_portal_card_journal, read_card_account_revision
    from .haos_targeted_reservation import decode_targeted_offer

    require(callable(pin_scope) and type(terminal_return) is bool and monotonic() < deadline)
    require(registry.transport_binding(link,local_pin=tls.local_pin(link,binding=binding,
                credential_id=credential_id),binding=binding) == credential_id)
    offer = _frame(link,b"T",MAX_SYNC,deadline)
    snapshot = _frame(link,b"O",MAX_SYNC,deadline)
    request = _frame(link,b"Q",MAX_SYNC,deadline)
    target,_ = decode_targeted_offer(offer)

    with pin_scope(target) as scope:
        initial = scope.current()
        witnessed_card_revision = read_card_account_revision(link,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,scope=initial,expected_watermark=4 if terminal_return else 1)
        require(witnessed_card_revision == target.authorization_revision and scope.current() == initial)
        _frame(link,b"A",1,deadline,b"1")
        common = dict(registry=registry,binding=binding,credential_id=credential_id,tls=tls,
            connection=link,witness_key=witness_key,witnessed_card_revision=witnessed_card_revision,
            read_live_scope=scope.current,deadline=deadline)
        if terminal_return:
            from .haos_card_provision import read_card_slot
            from .haos_card_source import ReviewedCardSource
            from .haos_targeted_intake import poll_addressed_card_return

            slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
            source = ReviewedCardSource.from_offer(snapshot,offer,registry=registry,binding=binding,
                credential_id=credential_id,slot=slot,scope=initial,witnessed_revision=witnessed_card_revision)
            response, proof = poll_addressed_card_return(request,offer,source=source,
                desktop_state=source.snapshot["state"],delivered_account=source.snapshot["directory_delivery_commit"],
                **common)
        else:
            response, proof = receive_reviewed_card(request,offer,snapshot,**common)
        _frame(link,b"E",MAX_SYNC,deadline,response)
        _negotiate_portal_card_journal(link,registry=registry,binding=binding,credential_id=credential_id,
                                       tls=tls,deadline=deadline)
        # Re-read Desktop membership on its original V1 account channel,
        # outside both card journal locks, before releasing the V2 receipt.
        scope.before_receipt()
        require(scope.current() == initial and monotonic() < deadline)
        require(registry.transport_binding(link,local_pin=tls.local_pin(link,binding=binding,
                    credential_id=credential_id),binding=binding) == credential_id)
        _frame(link,b"R",16384,deadline,_pack(proof))


def receive_reviewed_return_frames(link, *, runtime, registry, binding, credential_id, tls, witness_key,
                                   deadline):
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_scope import pin_reviewed_card_scope

    require(type(runtime) is HAOSAccountRuntime)
    return _receive_reviewed_card_frames(link,registry=registry,binding=binding,credential_id=credential_id,
        tls=tls,witness_key=witness_key,deadline=deadline,terminal_return=True,
        pin_scope=lambda target:pin_reviewed_card_scope(runtime,target,card_pair=binding,deadline=deadline))


def send_first_account_frames(link, *, evidence, request, compare_versions, authorize, deadline,
                               header_sent=False):
    """Send only the bounded initial D66 event over the authenticated card port."""
    from .haos_card_account_intake import _MAX_EVIDENCE
    from .haos_card_startup import _ACCOUNT

    require(callable(compare_versions) and callable(authorize) and monotonic() < deadline)
    authorize()
    require(type(header_sent) is bool)
    if not header_sent:
        link.settimeout(deadline-monotonic())
        link.sendall(_ACCOUNT)
    _frame(link,b"O",_MAX_EVIDENCE,deadline,evidence)
    _frame(link,b"Q",_MAX_EVIDENCE,deadline,request)
    require(_frame(link,b"A",1,deadline) == b"1")
    compare_versions()
    response = _frame(link,b"E",_MAX_EVIDENCE,deadline)
    compare_versions()
    receipt = _frame(link,b"R",_MAX_EVIDENCE,deadline)
    proof = json.loads(receipt,object_pairs_hook=_unique)
    require(type(proof) is dict and _pack(proof) == receipt and proof.keys() == {"proof","signature"})
    authorize()
    require(monotonic() < deadline)
    return response,proof


def receive_first_account_frames(link, *, runtime, registry, binding, credential_id, tls, witness_key,
                                 deadline):
    """Use the installed account runtime and the existing paired card listener."""
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_scope import pin_card_account_scope

    require(type(runtime) is HAOSAccountRuntime)
    return _receive_first_account_frames(link,registry=registry,binding=binding,credential_id=credential_id,
        tls=tls,witness_key=witness_key,deadline=deadline,
        pin_scope=lambda target:pin_card_account_scope(runtime,target,card_pair=binding,deadline=deadline))


def _receive_first_account_frames(link, *, registry, binding, credential_id, tls, witness_key,
                                   deadline, pin_scope):
    """Verify paired identity, and release a durable receipt only after recheck."""
    from .haos_card_account_intake import _MAX_EVIDENCE, _account_source, _receive_first_card_account
    from .haos_card_journal import _negotiate_portal_card_journal

    def authorize():
        require(monotonic() < deadline and registry.transport_binding(link,
            local_pin=tls.local_pin(link,binding=binding,credential_id=credential_id),
            binding=binding) == credential_id)

    authorize()
    raw = _frame(link,b"O",_MAX_EVIDENCE,deadline)
    request = _frame(link,b"Q",_MAX_EVIDENCE,deadline)
    snapshot,event,target = _account_source(raw,binding)
    with pin_scope(target) as scope:
        initial = scope.current()
        _frame(link,b"A",1,deadline,b"1")
        response, proof = _receive_first_card_account(request,snapshot,event,target,scope,registry=registry,
            binding=binding,credential_id=credential_id,tls=tls,connection=link,witness_key=witness_key,
            deadline=deadline)
        _frame(link,b"E",_MAX_EVIDENCE,deadline,response)
        _negotiate_portal_card_journal(link,registry=registry,binding=binding,credential_id=credential_id,
                                       tls=tls,deadline=deadline)
        scope.before_receipt()
        require(scope.current() == initial)
        authorize()
        _frame(link,b"R",_MAX_EVIDENCE,deadline,_pack(proof))


def send_shared_group_frames(link, *, offer, snapshot, authorize, deadline):
    """Send only the private group offer and snapshot, with no ACK implied."""
    require(callable(authorize) and monotonic() < deadline)
    authorize()
    _frame(link,b"G",MAX_SYNC,deadline,offer)
    _frame(link,b"O",MAX_SYNC,deadline,snapshot)
    authorize()


def read_shared_group_frames(link, *, registry, binding, credential_id, tls, slot, scope, deadline):
    """Read the scoped offer only on the already matched private V2 connection."""
    from .haos_shared_card_source import SharedCardSource

    def authorize():
        require(monotonic() < deadline and registry.transport_binding(link,
            local_pin=tls.local_pin(link,binding=binding,credential_id=credential_id),
            binding=binding) == credential_id)

    authorize()
    offer = _frame(link,b"G",MAX_SYNC,deadline)
    snapshot = _frame(link,b"O",MAX_SYNC,deadline)
    source = SharedCardSource.from_shared_offer(snapshot,offer,registry=registry,binding=binding,
                credential_id=credential_id,slot=slot,scope=scope)
    authorize()
    return source


def send_shared_group_reservation_frames(link, *, offer, snapshot, request,
                                         authorize, compare_versions, deadline):
    """Complete one framed group exchange and return the post-write marker."""
    require(callable(compare_versions))
    send_shared_group_frames(link,offer=offer,snapshot=snapshot,authorize=authorize,deadline=deadline)
    _frame(link,b"Q",MAX_SYNC,deadline,request)
    require(_frame(link,b"A",1,deadline) == b"1")
    before = compare_versions()
    response = _frame(link,b"E",MAX_SYNC,deadline)
    after = compare_versions()
    receipt_raw = _frame(link,b"R",16384,deadline)
    receipt = json.loads(receipt_raw,object_pairs_hook=_unique)
    require(type(receipt) is dict and _pack(receipt) == receipt_raw and receipt.keys() == {"proof","signature"}
            and type(receipt["proof"]) is dict and receipt["proof"].get("guard_revision") ==
                after._pair["portal"]["revision"]
            and after._pair["portal"]["revision"] in
                (before._pair["portal"]["revision"],before._pair["portal"]["revision"]+1))
    authorize()
    return response,receipt,after


def _receive_shared_group_reservation_frames(link, *, registry, binding, credential_id, tls,
                                             witness_key, pin_scope, deadline):
    """Keep admission, live account proof and the durable ACK on the bonded link."""
    from .haos_card_journal import _negotiate_portal_card_journal
    from .haos_card_provision import read_card_slot
    from .haos_card_scope import CardAccountTarget
    from .haos_shared_card_intake import SharedCardIntake
    from .haos_shared_card_source import SharedCardSource
    from .haos_shared_reservation import decode_shared_group_offer

    def authorize():
        require(monotonic() < deadline and registry.transport_binding(link,
            local_pin=tls.local_pin(link,binding=binding,credential_id=credential_id),
            binding=binding) == credential_id)

    require(callable(pin_scope))
    authorize()
    offer = _frame(link,b"G",MAX_SYNC,deadline)
    wire = _frame(link,b"O",MAX_SYNC,deadline)
    request = _frame(link,b"Q",MAX_SYNC,deadline)
    group,_ = decode_shared_group_offer(offer,card_pair=binding)
    obj = json.loads(wire,object_pairs_hook=_unique)
    require(type(obj) is dict and _pack(obj) == wire and type(obj.get("events")) is list
            and len(obj["events"]) == 4 and type(obj["events"][0]) is dict
            and obj["events"][0].get("event_type") == "authorization.snapshot")
    seed = obj["events"][0].get("payload")
    require(type(seed) is dict and seed.get("group_id") == group.group_id)
    # This untrusted identity only selects an existing account to check.
    # SharedCardIntake separately verifies its already committed D66 event.
    target = CardAccountTarget(*binding.identity()[:3],seed.get("account_id"),
                               seed.get("publisher_id"),group.group_id).checked()
    with pin_scope(target) as scope:
        initial = scope.current()
        slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
        source = SharedCardSource.from_shared_offer(wire,offer,registry=registry,binding=binding,
                    credential_id=credential_id,slot=slot,scope=initial)
        _frame(link,b"A",1,deadline,b"1")
        marker,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,deadline=deadline)
        intake = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,
                   slot=slot,tls=tls,witness_key=witness_key,marker=marker)
        response,receipt = intake.receive_shared_group(request,offer,connection=link,source=source,
                    read_live_scope=scope.current,deadline=deadline)
        _frame(link,b"E",MAX_SYNC,deadline,response)
        after,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,deadline=deadline)
        require(after._pair["portal"]["revision"] == receipt["proof"]["guard_revision"])
        scope.before_receipt()
        require(scope.current() == initial)
        authorize()
        _frame(link,b"R",16384,deadline,_pack(receipt))


def receive_shared_group_reservation_frames(link, *, runtime, registry, binding, credential_id, tls,
                                             witness_key, deadline):
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_scope import pin_card_account_scope

    require(type(runtime) is HAOSAccountRuntime)
    return _receive_shared_group_reservation_frames(link,registry=registry,binding=binding,
        credential_id=credential_id,tls=tls,witness_key=witness_key,deadline=deadline,
        pin_scope=lambda target:pin_card_account_scope(runtime,target,card_pair=binding,deadline=deadline))


def _receive_shared_member_frames(link, *, registry, binding, credential_id, tls,
                                  witness_key, deadline, pin_scope):
    """Import a separately authorized member into an already paired card journal."""
    from .haos_card_journal import _negotiate_portal_card_journal
    from .haos_shared_member_intake import accept_shared_member, member_evidence

    def authorize():
        require(monotonic() < deadline and registry.transport_binding(link,
            local_pin=tls.local_pin(link,binding=binding,credential_id=credential_id),
            binding=binding) == credential_id)

    require(callable(pin_scope))
    authorize()
    offer = _frame(link,b"G",MAX_SYNC,deadline)
    wire = _frame(link,b"O",MAX_SYNC,deadline)
    request = _frame(link,b"Q",MAX_SYNC,deadline)
    _,_,_,target = member_evidence(offer,wire,binding=binding)
    with pin_scope(target) as scope:
        initial = scope.current()
        _frame(link,b"A",1,deadline,b"1")
        marker,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,deadline=deadline)
        response,receipt = accept_shared_member(request,offer,wire,marker=marker,scope=scope,
            registry=registry,binding=binding,credential_id=credential_id,tls=tls,connection=link,
            witness_key=witness_key,deadline=deadline)
        _frame(link,b"E",MAX_SYNC,deadline,response)
        after,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,deadline=deadline)
        require(after._pair["portal"]["revision"] == receipt["proof"]["guard_revision"])
        scope.before_receipt()
        require(scope.current() == initial)
        authorize()
        _frame(link,b"R",16384,deadline,_pack(receipt))

def receive_shared_member_frames(link, *, runtime, registry, binding, credential_id, tls,
                                  witness_key, deadline):
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_scope import pin_card_account_scope

    require(type(runtime) is HAOSAccountRuntime)
    return _receive_shared_member_frames(link,registry=registry,binding=binding,credential_id=credential_id,
        tls=tls,witness_key=witness_key,deadline=deadline,
        pin_scope=lambda target:pin_card_account_scope(runtime,target,card_pair=binding,deadline=deadline))


def _receive_shared_group_return_frames(link, *, registry, binding, credential_id, tls,
                                        witness_key, pin_scope, deadline):
    from .access_policy import uuid
    from .haos_card_journal import _negotiate_portal_card_journal
    from .haos_card_provision import read_card_slot
    from .haos_card_scope import CardAccountTarget
    from .haos_shared_card_intake import SharedCardIntake
    from .haos_shared_card_source import SharedCardSource
    from .haos_shared_reservation import decode_shared_group_offer

    def authorize():
        require(monotonic() < deadline and registry.transport_binding(link,
            local_pin=tls.local_pin(link,binding=binding,credential_id=credential_id),
            binding=binding) == credential_id)

    require(callable(pin_scope))
    authorize()
    account = uuid(_frame(link,b"U",36,deadline).decode("ascii"))
    offer = _frame(link,b"G",MAX_SYNC,deadline)
    wire = _frame(link,b"O",MAX_SYNC,deadline)
    request = _frame(link,b"Q",MAX_SYNC,deadline)
    group,_ = decode_shared_group_offer(offer,card_pair=binding)
    obj = json.loads(wire,object_pairs_hook=_unique)
    require(type(obj) is dict and _pack(obj) == wire and type(obj.get("events")) is list
            and len(obj["events"]) in (4,5))
    members = [event["payload"] for event in obj["events"] if type(event) is dict
               and event.get("event_type") == "authorization.snapshot" and type(event.get("payload")) is dict
               and event["payload"].get("account_id") == account]
    require(len(members) == 1 and members[0]["group_id"] == group.group_id)
    # This hint selects a current approval to verify, never the existing
    # loan's actor. The guarded terminal poll verifies that independently.
    target = CardAccountTarget(*binding.identity()[:3],account,members[0]["publisher_id"],group.group_id).checked()
    with pin_scope(target) as scope:
        initial = scope.current()
        slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
        source = SharedCardSource.from_shared_offer(wire,offer,registry=registry,binding=binding,
                credential_id=credential_id,slot=slot,scope=initial,acknowledged=True)
        _frame(link,b"A",1,deadline,b"1")
        marker,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,deadline=deadline)
        inbox = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,
                   slot=slot,tls=tls,witness_key=witness_key,marker=marker)
        inbox.bind_shared_history(source,connection=link,read_live_scope=scope.current,deadline=deadline)

        def recheck():
            require(scope.current() == initial and monotonic() < deadline)
            return source.check()

        response,receipt = inbox.poll_shared_return(request,connection=link,source=source,
                                                    scope=initial,recheck=recheck)
        _frame(link,b"E",MAX_SYNC,deadline,response)
        after,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,deadline=deadline)
        require(after._pair["portal"]["revision"] == receipt["proof"]["guard_revision"])
        scope.before_receipt()
        recheck()
        authorize()
        _frame(link,b"R",16384,deadline,_pack(receipt))


def receive_shared_group_return_frames(link, *, runtime, registry, binding, credential_id, tls,
                                       witness_key, deadline):
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_scope import pin_card_account_scope

    require(type(runtime) is HAOSAccountRuntime)
    return _receive_shared_group_return_frames(link,registry=registry,binding=binding,credential_id=credential_id,
        tls=tls,witness_key=witness_key,deadline=deadline,
        pin_scope=lambda target:pin_card_account_scope(runtime,target,card_pair=binding,deadline=deadline))
