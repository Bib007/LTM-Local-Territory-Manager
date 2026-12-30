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
                                  deadline, pin_scope, terminal_return=False, surrender_only=False, active_claim=False,
                                  renewed_personal=False):
    """Read one addressed offer; release only its matching committed receipt."""
    from .haos_card_journal import _negotiate_portal_card_journal, read_card_account_revision
    from .haos_targeted_reservation import decode_targeted_offer

    require(callable(pin_scope) and type(terminal_return) is bool and type(surrender_only) is bool
            and type(active_claim) is bool and not (surrender_only and active_claim)
            and (not (surrender_only or active_claim) or terminal_return) and monotonic()<deadline
            and type(renewed_personal) is bool and not (renewed_personal and active_claim))
    require(registry.transport_binding(link,local_pin=tls.local_pin(link,binding=binding,
                credential_id=credential_id),binding=binding) == credential_id)
    offer = _frame(link,b"T",MAX_SYNC,deadline)
    snapshot = _frame(link,b"O",MAX_SYNC,deadline)
    request = _frame(link,b"Q",MAX_SYNC,deadline)
    target,_ = decode_targeted_offer(offer)

    with pin_scope(target) as scope:
        initial = scope.current()
        witnessed_card_revision = read_card_account_revision(link,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,scope=initial,expected_watermark=((5 if terminal_return else 2) if renewed_personal
                                               else (4 if terminal_return else 1)),
            renewed_personal=renewed_personal)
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
                credential_id=credential_id,slot=slot,scope=initial,witnessed_revision=witnessed_card_revision,
                renewed_personal=renewed_personal)
            response, proof = poll_addressed_card_return(request,offer,source=source,
                desktop_state=source.snapshot["state"],delivered_account=source.snapshot["directory_delivery_commit"],
                _surrender_only=surrender_only,_active_claim=active_claim,renewed_personal=renewed_personal,**common)
        else:
            response, proof = receive_reviewed_card(request,offer,snapshot,renewed_personal=renewed_personal,**common)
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


def receive_reviewed_active_claim_frames(link, *, runtime, registry, binding, credential_id, tls, witness_key,
                                         deadline):
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_scope import pin_reviewed_card_scope

    require(type(runtime) is HAOSAccountRuntime)
    return _receive_reviewed_card_frames(link,registry=registry,binding=binding,credential_id=credential_id,
        tls=tls,witness_key=witness_key,deadline=deadline,terminal_return=True,active_claim=True,
        pin_scope=lambda target:pin_reviewed_card_scope(runtime,target,card_pair=binding,deadline=deadline))


def receive_reviewed_surrender_frames(link, *, runtime, registry, binding, credential_id, tls, witness_key,
                                      deadline):
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_scope import pin_reviewed_card_scope

    require(type(runtime) is HAOSAccountRuntime)
    return _receive_reviewed_card_frames(link,registry=registry,binding=binding,credential_id=credential_id,
        tls=tls,witness_key=witness_key,deadline=deadline,terminal_return=True,surrender_only=True,
        pin_scope=lambda target:pin_reviewed_card_scope(runtime,target,card_pair=binding,deadline=deadline))


def receive_reviewed_closing_ack_frames(link, *, runtime, registry, binding, credential_id, tls,
                                        witness_key, deadline, release=False, active_claim=False):
    """Private addressed claim/return ACK or exact release on the authenticated card link."""
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_scope import pin_reviewed_card_scope

    require(type(runtime) is HAOSAccountRuntime)
    return _receive_reviewed_ack_frames(link,registry=registry,binding=binding,credential_id=credential_id,tls=tls,
        witness_key=witness_key,deadline=deadline,release=release,active_claim=active_claim,
        pin_scope=lambda target:pin_reviewed_card_scope(runtime,target,card_pair=binding,deadline=deadline))


def _receive_reviewed_ack_frames(link, *, registry, binding, credential_id, tls, witness_key, deadline,
                                 pin_scope, release=False, active_claim=False, renewed_personal=False):
    from uuid import uuid4
    from .haos_card_journal import _negotiate_portal_card_journal, read_card_account_revision
    from .haos_card_provision import read_card_slot
    from .haos_card_source import ReviewedCardSource
    from .haos_targeted_reservation import decode_targeted_offer
    from .haos_targeted_intake import poll_addressed_card_return

    def authorize():
        require(monotonic()<deadline and registry.transport_binding(link,
            local_pin=tls.local_pin(link,binding=binding,credential_id=credential_id),binding=binding)==credential_id)

    require(callable(pin_scope) and type(release) is type(active_claim) is bool and not (release and active_claim)
            and type(renewed_personal) is bool and not (renewed_personal and active_claim))
    authorize()
    offer = _frame(link,b"T",MAX_SYNC,deadline)
    packed = _frame(link,b"O",MAX_SYNC,deadline)
    target,_ = decode_targeted_offer(offer)
    with pin_scope(target) as scope:
        initial = scope.current()
        revision = read_card_account_revision(link,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,scope=initial,expected_watermark=5 if renewed_personal else 4,
            renewed_personal=renewed_personal,renewed_release=renewed_personal and release)
        slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
        source = ReviewedCardSource.from_offer(packed,offer,registry=registry,binding=binding,
            credential_id=credential_id,slot=slot,scope=initial,witnessed_revision=revision,addressed_release=release,renewed_personal=renewed_personal)
        challenge = str(uuid4())
        authorize()
        _frame(link,b"H",36,deadline,challenge.encode("ascii"))
        wire = _frame(link,b"C",2048,deadline)
        request = _frame(link,b"Q",8192,deadline)
        result = poll_addressed_card_return(request,offer,source=source,desktop_state=source.snapshot["state"],
            delivered_account=source.snapshot["directory_delivery_commit"],registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,connection=link,witness_key=witness_key,read_live_scope=scope.current,
            witnessed_card_revision=revision,deadline=deadline,renewed_personal=renewed_personal,
            **({"_release":(wire,challenge)} if release else {"_closing":(wire,challenge),"_claim_ack":active_claim}))
        response, proof = result if release else (result,None)
        _negotiate_portal_card_journal(link,registry=registry,binding=binding,credential_id=credential_id,
                                       tls=tls,deadline=deadline)
        scope.before_receipt()
        require(scope.current()==initial)
        authorize()
        _frame(link,b"E",MAX_SYNC,deadline,response)
        if release:
            _frame(link,b"R",16384,deadline,_pack(proof))



def receive_reviewed_release_frames(link, *, runtime, registry, binding, credential_id, tls, witness_key, deadline):
    return receive_reviewed_closing_ack_frames(link,runtime=runtime,registry=registry,binding=binding,
        credential_id=credential_id,tls=tls,witness_key=witness_key,deadline=deadline,release=True)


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
                                  witness_key, deadline, pin_scope, congregation=False):
    """Import a separately authorized member into an already paired card journal."""
    from .haos_card_journal import _negotiate_portal_card_journal
    from .haos_shared_member_intake import accept_shared_member, member_evidence

    require(type(congregation) is bool)
    if congregation:
        from .haos_congregation_member import accept_congregation_member as accept_shared_member
        from .haos_congregation_member import congregation_member_evidence as member_evidence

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


def receive_congregation_member_frames(link, *, runtime, registry, binding, credential_id, tls,
                                       witness_key, deadline):
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_scope import pin_card_account_scope

    require(type(runtime) is HAOSAccountRuntime)
    return _receive_shared_member_frames(link,registry=registry,binding=binding,
        credential_id=credential_id,tls=tls,witness_key=witness_key,deadline=deadline,congregation=True,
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


class _TransferFenceSource:
    """Proof only for an old-scope fence/read; contains no offer or card data."""
    def __init__(self,*,inbox,intent,read_current,deadline):
        from dataclasses import replace
        from datetime import datetime,timezone
        from .assignment_inbox import SyntheticInbox
        from .haos_peer_transport import CommittedGroupRemap,VerifiedGroupIntent

        require(isinstance(inbox,SyntheticInbox) and type(intent) in (VerifiedGroupIntent,CommittedGroupRemap)
                and callable(read_current) and monotonic()<deadline
                and replace((intent.scope if type(intent) is VerifiedGroupIntent else intent.retired.scope).binding,
                            contract_version="2.0.0")==inbox.binding)
        start=inbox.registry.clock()
        self._registry=inbox.registry
        self._window=self._registry.deadlines.capture(start,int(start)+5)
        self._utc_until=datetime.fromtimestamp(min(int(start)+5,start+deadline-monotonic()),timezone.utc)
        self._read_current,self._intent,self._deadline=read_current,intent,deadline
        self._expected=intent.scope if type(intent) is VerifiedGroupIntent else intent
        self.binding,self.credential_id=inbox.binding,inbox.credential_id
        self.desktop_stream,self.portal_stream=inbox.desktop_stream,inbox.portal_stream

    def check(self):
        require(monotonic()<self._deadline and self._read_current()==self._expected)
        self._registry.deadlines.check(self._window,self._registry.clock())
        return self._utc_until


def _with_reviewed_card_action(inbox,connection,source,operation,apply):
    """Pin only the verified peer action, source and live connection."""
    from .haos_peer_transport import CommittedGroupRemap, VerifiedGroupIntent
    from .haos_targeted_intake import _CongregationIntake

    require(type(source) is _TransferFenceSource
            and ((operation in ("fence","read") and type(source._intent) is VerifiedGroupIntent)
                 or (operation in ("stage","read_stage","read_target") and type(source._intent) is CommittedGroupRemap))
            or (type(source) is _ExactTransferAppendSource and operation=="append_target"
                and type(source._intent) is CommittedGroupRemap))
    require(connection is not None and callable(apply))
    if type(inbox) is not _CongregationIntake:
        return apply()
    require(inbox._reviewed_card_action.get() is None)
    inbox._live_transport(connection)
    source.check()
    token=inbox._reviewed_card_action.set((operation,source,connection))
    try:
        return apply()
    finally:
        inbox._reviewed_card_action.reset(token)


def fence_and_read_reviewed_transfer_cards(inbox, *, connection,intent,read_current,deadline):
    """Guarded D21 old-epoch fence plus exact same-member obligation readback."""
    from .haos_version_gate import VersionPointer
    from scripts.ltm2_fictional_pair_marker import _pointer

    source=_TransferFenceSource(inbox=inbox,intent=intent,read_current=read_current,deadline=deadline)

    def recheck():
        source.check()
        return intent.scope

    inbox._live_transport(connection)
    _with_reviewed_card_action(inbox,connection,source,"fence",lambda:
        inbox._fence_transfer_admission(connection=connection,source=source,intent=intent,recheck=recheck))
    mark,pending=_with_reviewed_card_action(inbox,connection,source,"read",lambda:
        inbox._read_fenced_transfer_cards(connection=connection,source=source,intent=intent,recheck=recheck))
    inbox._live_transport(connection)
    recheck()
    return VersionPointer("portal",**_pointer("portal",mark)),pending


def receive_reviewed_transfer_card_fence(link, *, runtime,registry,binding,credential_id,tls,
                                          witness_key,authorize,deadline,_joined_read_only=False):
    """One fixed peer operation; never shares a card body or generic command."""
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_journal import _negotiate_portal_card_journal
    from .haos_card_provision import read_card_slot
    from .haos_peer_transport import ReviewedGroupWake,_read_scope_frame,_send_scope_frame
    from .haos_targeted_intake import _CongregationIntake

    require(type(runtime) is HAOSAccountRuntime and runtime._login._transfer_browser is True
            and authorize()==binding and type(_joined_read_only) is bool)
    from .haos_version_gate import VersionPointer

    request=_read_scope_frame(link,deadline)
    require(request.keys()=={"wake","desktop","portal"} and all(
        type(request[role]) is dict and request[role].keys()=={"revision","digest"} for role in ("desktop","portal")))
    wake=ReviewedGroupWake.parse(request["wake"])
    desktop,portal=(VersionPointer(role,**request[role]) for role in ("desktop","portal"))
    desktop.request_value();portal.request_value()
    work=runtime._schedule_group_intent_wake(wake,portal,desktop,deadline)
    _send_scope_frame(link,{"status":"reviewed_scope_requested"},deadline)
    # The other TLS stream, not these hints, supplies the independent
    # reviewed V1 proof. The card worker cannot manufacture this result.
    intent=work.result(timeout=max(0,deadline-monotonic()))
    require(intent.query==wake.query and intent.scope.account_id==wake.account
            and intent.committed_revision==wake.intent_revision and intent.portal_pointer==portal
            and intent.scope.desktop_pointer==desktop)
    marker,_=_negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                             credential_id=credential_id,tls=tls,deadline=deadline)
    slot=read_card_slot(registry.path.parent,role="portal",binding=binding)
    inbox=_CongregationIntake(registry=registry,binding=binding,credential_id=credential_id,
        slot=slot,tls=tls,witness_key=witness_key,marker=marker,trusted_recipient=lambda *_:None)

    def current():
        require(runtime.pointer()==intent.portal_pointer and monotonic()<deadline)
        return intent.scope

    if _joined_read_only:
        from .haos_peer_transport import WitnessedGroupDrain
        from scripts.ltm2_fictional_pair_marker import _pointer

        directory=runtime._read_current_transfer_directory(intent,deadline=deadline)
        source=_TransferFenceSource(inbox=inbox,intent=intent,read_current=current,deadline=deadline)
        mark,pending=_with_reviewed_card_action(inbox,link,source,"read",lambda:
            inbox._read_fenced_transfer_cards(connection=link,source=source,intent=intent,recheck=current))
        pointer=VersionPointer("portal",**_pointer("portal",mark))
        require(runtime._read_current_transfer_directory(intent,deadline=deadline)==directory
                and authorize()==binding and current()==intent.scope)
        report=WitnessedGroupDrain(intent,directory[0],pointer,directory[1] or pending["card_ib_pending"],
                                   pending["cards_pending"])
        _send_scope_frame(link,{"status":"portal_joined_drain_observed","report":report.body()},deadline)
        after,_=_negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                                credential_id=credential_id,tls=tls,deadline=deadline)
        require(after._pair["portal"]==pointer.request_value() and authorize()==binding)
        return

    pointer,pending=fence_and_read_reviewed_transfer_cards(inbox,connection=link,intent=intent,
                                                            read_current=current,deadline=deadline)
    require(authorize()==binding and current()==intent.scope)
    _send_scope_frame(link,{"status":"old_card_admissions_fenced","card_pointer":pointer.request_value(),
        "cards_pending":pending["cards_pending"],"card_ib_pending":pending["card_ib_pending"]},deadline)
    after,_=_negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                            credential_id=credential_id,tls=tls,deadline=deadline)
    require(after._pair["portal"]==pointer.request_value() and authorize()==binding and current()==intent.scope)


def stage_reviewed_transfer_portal_side(inbox,directory,*,connection,plan,recheck,deadline):
    """Stage the actual D21 and D66 sides; never change active account scope."""
    from .haos_directory_portal import PortalDirectoryProjectionJournal
    from .haos_peer_transport import CommittedGroupRemap

    require(type(directory) is PortalDirectoryProjectionJournal and type(plan) is CommittedGroupRemap
            and callable(recheck) and recheck()==plan and monotonic()<deadline)
    source=_TransferFenceSource(inbox=inbox,intent=plan,read_current=recheck,deadline=deadline)
    portal_directory=directory.stage_reviewed_group_remap(plan,recheck=recheck)
    _with_reviewed_card_action(inbox,connection,source,"stage",lambda:
        inbox._stage_pending_group_remap(connection=connection,source=source,plan=plan,recheck=recheck))
    require(recheck()==plan)
    return portal_directory


def receive_reviewed_transfer_side_stage(link,*,runtime,registry,binding,credential_id,tls,witness_key,authorize,deadline,
                                         _disabled_append=False,_active_append=False,_terminal=False):
    """One V2 exchange for prospective rows; requires independently agreed V1 key plan."""
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_journal import _negotiate_portal_card_journal
    from .haos_card_provision import read_card_slot
    from .haos_directory_portal import PortalDirectoryProjectionJournal
    from .haos_peer_transport import CommittedGroupRemap,ReviewedGroupWake,_read_scope_frame,_send_scope_frame
    from .haos_targeted_intake import _CongregationIntake
    from .haos_version_gate import HAOSVersionGate,VersionPointer

    require(type(runtime) is HAOSAccountRuntime and runtime._login._transfer_browser is True
            and authorize()==binding and type(_disabled_append) is type(_active_append) is bool
            and type(_terminal) is bool and (not _terminal or _active_append)
            and not (_disabled_append and _active_append))
    request=_read_scope_frame(link,deadline)
    require(request.keys()=={"wake","desktop","portal","directory"})
    for field in ("desktop","portal","directory"):
        require(type(request[field]) is dict and request[field].keys()=={"revision","digest"})
    wake=ReviewedGroupWake.parse(request["wake"])
    desktop=VersionPointer("desktop",**request["desktop"])
    portal=VersionPointer("portal",**request["portal"])
    directory_desktop=VersionPointer("desktop",**request["directory"])
    for pointer in (desktop,portal,directory_desktop):
        pointer.request_value()
    task=runtime._schedule_post_retirement(wake,portal,desktop,deadline,stage="side_plan")
    _send_scope_frame(link,{"status":"reviewed_plan_requested"},deadline)
    plan=task.result(timeout=max(0,deadline-monotonic()))
    require(type(plan) is CommittedGroupRemap and plan.retired.scope.account_id==wake.account
            and plan.retired.scope.desktop_pointer==desktop and plan.retired.portal_pointer==portal)
    marker,_=_negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                             credential_id=credential_id,tls=tls,deadline=deadline)
    slot=read_card_slot(registry.path.parent,role="portal",binding=binding)
    inbox=_CongregationIntake(registry=registry,binding=binding,credential_id=credential_id,slot=slot,tls=tls,
                            witness_key=witness_key,marker=marker,trusted_recipient=lambda *_:None)
    directory_gate=HAOSVersionGate.load(registry.path.parent.parent,role="portal",channel="directory")
    directory=PortalDirectoryProjectionJournal(gate=directory_gate,binding=binding,read_desktop=lambda:directory_desktop,
                                                authorize=authorize,deadline=deadline)

    def current():
        require(runtime.pointer()==portal and monotonic()<deadline)
        return plan

    if _active_append:
        def compare():
            require(current()==plan)
            result,_=_negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                                      credential_id=credential_id,tls=tls,deadline=deadline)
            return result

        def inbox_for(next_marker):
            return _CongregationIntake(registry=registry,binding=binding,credential_id=credential_id,slot=slot,tls=tls,
                witness_key=witness_key,marker=next_marker,trusted_recipient=lambda *_:None)

        activated=receive_owned_active_target_frames(link,inbox_for_marker=inbox_for,plan=plan,prior_marker=marker,
            directory=directory,recheck=current,authorize=authorize,compare_versions=compare,deadline=deadline)
        if _terminal:
            finish_owned_target_account(link,runtime=runtime,inbox_for_marker=inbox_for,plan=plan,
                activated=activated,directory=directory,authorize=authorize,compare_versions=compare,deadline=deadline)
        return

    portal_directory=stage_reviewed_transfer_portal_side(inbox,directory,connection=link,plan=plan,
                                                         recheck=current,deadline=deadline)
    _send_scope_frame(link,{"status":"portal_side_prepared","directory":portal_directory.request_value()},deadline)
    remote=_read_scope_frame(link,deadline)
    require(remote.keys()=={"directory"} and type(remote["directory"]) is dict
            and remote["directory"].keys()=={"revision","digest"})
    directory_desktop=VersionPointer("desktop",**remote["directory"])
    directory_receipt=directory.read_reviewed_group_side_stage(plan,recheck=current)
    _negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                   credential_id=credential_id,tls=tls,deadline=deadline)
    require(_read_scope_frame(link,deadline)=={"status":"desktop_side_prepared"})
    marker,_=_negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                             credential_id=credential_id,tls=tls,deadline=deadline)
    # Refresh the card inbox marker after the other role committed its side.
    inbox=_CongregationIntake(registry=registry,binding=binding,credential_id=credential_id,slot=slot,tls=tls,
                            witness_key=witness_key,marker=marker,trusted_recipient=lambda *_:None)
    source=_TransferFenceSource(inbox=inbox,intent=plan,read_current=current,deadline=deadline)
    card=_with_reviewed_card_action(inbox,link,source,"read_stage",lambda:
        inbox._read_reviewed_group_card_side_stage(connection=link,source=source,plan=plan,recheck=current,marker=marker))
    require(directory_receipt.desktop==directory_desktop and directory_receipt.portal==portal_directory)
    _send_scope_frame(link,{"status":"portal_sides_witnessed","old_card_revision":card.old_card_revision,
        "cards": [card.desktop.request_value(),card.portal.request_value()],
        "directory":[directory_receipt.desktop.request_value(),directory_receipt.portal.request_value()]},deadline)

    if _disabled_append:
        def compare():
            require(current()==plan)
            result,_=_negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                                      credential_id=credential_id,tls=tls,deadline=deadline)
            return result

        def inbox_for(next_marker):
            return _CongregationIntake(registry=registry,binding=binding,credential_id=credential_id,slot=slot,tls=tls,
                witness_key=witness_key,marker=next_marker,trusted_recipient=lambda *_:None)

        receive_owned_disabled_target_frames(link,inbox_for_marker=inbox_for,plan=plan,prior_marker=marker,
            recheck=current,authorize=authorize,compare_versions=compare,deadline=deadline)



class _PinnedTransferAppend:
    def __init__(self,*,connection,marker,before):
        from copy import deepcopy
        from scripts.ltm2_fictional_pair_marker import PairMarker,_pointer

        require(connection is not None and type(marker) is PairMarker
                and marker.participant("desktop")("verify",None,before) is True
                and marker._pair["desktop"]==_pointer("desktop",before))
        self.connection=connection
        self.before=deepcopy(before)
        self.portal=marker._pair["portal"].copy()


class _ExactTransferAppendSource(_TransferFenceSource):
    """Closed proof of one reviewed append; never exports another account's history."""
    def __init__(self,*,inbox,plan,event,pinned,after,after_marker,recheck,deadline):
        from datetime import datetime,timezone
        from .access_policy import Freshness
        from .card_assignments import _time
        from .content_profile import digest
        from scripts.ltm2_fictional_pair_marker import PairMarker,_pointer

        super().__init__(inbox=inbox,intent=plan,read_current=recheck,deadline=deadline)
        require(type(pinned) is _PinnedTransferAppend and type(after_marker) is PairMarker
                and after_marker.participant("portal") is inbox._fixture_marker
                and pinned.portal==after_marker._pair["portal"]
                and after_marker._pair["desktop"]==_pointer("desktop",after)
                and after_marker.participant("desktop")("verify",None,after) is True)
        # The receiver captured before on this exchange. The canonical rolling
        # head then proves exact inclusion at the independently witnessed tail
        # without disclosing a prefix containing unrelated records.
        before=pinned.before
        value=plan.side_row(inbox.binding)
        data=event["payload"]
        identity=("installation_id","peer_id","security_epoch_id","stream_id","contract_version")
        require(event["event_type"]=="authorization.snapshot"
                and (data["account_id"],data["publisher_id"],data["group_id"],data["role"])
                    ==(value[0],value[1],value[4],"publisher")
                and tuple(event[key] for key in identity)==tuple(after[key] for key in identity)
                    ==tuple(before[key] for key in identity)
                and event["payload_sha256"]==digest(data)
                and before["stream_sequence"]+1==after["stream_sequence"]==event["stream_sequence"]
                and before["guard_revision"]+1==after["guard_revision"]
                and after["journal_head_sha256"]==digest([before["journal_head_sha256"],event]))
        issue=_time(data["issued_at"])
        cutoff=min(self._utc_until,_time(data["expires_at"]))
        require(issue<=inbox.clock()<cutoff and issue.tzinfo is timezone.utc and type(data["enabled"]) is bool)
        self.freshness=Freshness(inbox.binding.portal_id,inbox.binding.epoch_id,issue,cutoff,True,0)
        self.event,self.raw=event,_pack(event)
        self._utc_until=cutoff

    def verify_desktop(self,raw):
        from .card_assignments import DesktopEvidence

        self.check()
        return DesktopEvidence(self.freshness) if raw==self.raw else None

    def verify_account_event(self,raw,command,installation,epoch):
        self.check()
        data=self.event["payload"]
        return (raw==self.raw and (installation,epoch)==self.binding.identity()[1:3]
                and (command.action,command.account_id,command.publisher_id,command.group_id,
                     command.role,command.revision,command.enabled)
                    ==("reactivate" if data["enabled"] else "snapshot",data["account_id"],data["publisher_id"],
                       data["group_id"],data["role"],data["auth_revision"],data["enabled"]))

    def account_freshness(self,state,installation,epoch):
        # This source can ingest the one event, not establish a user session.
        return None


def receive_exact_reviewed_transfer_append(request,*,inbox,connection,plan,event,pinned,after,
                                           after_marker,recheck,deadline,activation=None):
    """Only the staged disabled move or its reviewed, exactly acknowledged successor."""
    require(type(pinned) is _PinnedTransferAppend and pinned.connection is connection)
    source=_ExactTransferAppendSource(inbox=inbox,plan=plan,event=event,pinned=pinned,after=after,
                                      after_marker=after_marker,recheck=recheck,deadline=deadline)
    if activation is None:
        response=_with_reviewed_card_action(inbox,connection,source,"append_target",lambda:
            inbox.receive_disabled_target_snapshot(request,connection=connection,source=source,
                                                    plan=plan,event=event,recheck=recheck))
    else:
        require(type(activation) is tuple and len(activation)==4)
        desktop,portal,directory,read_directory=activation
        response=_with_reviewed_card_action(inbox,connection,source,"append_target",lambda:
            inbox.receive_reviewed_target_activation(request,connection=connection,source=source,
                plan=plan,event=event,desktop_ack=desktop,portal_ack=portal,directory=directory,
                read_directory=read_directory,recheck=recheck,marker=after_marker))
    return response,inbox._committed_receipt(request,response,connection=connection)


def send_exact_reviewed_transfer_frames(link,*,request,after,authorize,compare_versions,deadline):
    """Send only one snapshot append and return the correlated Portal commit proof."""
    require(callable(authorize) and callable(compare_versions) and monotonic()<deadline)
    authorize()
    _frame(link,b"O",8192,deadline,_pack(after))
    _frame(link,b"Q",MAX_SYNC,deadline,request)
    compare_versions()
    reply=_frame(link,b"E",MAX_SYNC,deadline)
    compare_versions()
    receipt=_frame(link,b"R",16384,deadline)
    value=json.loads(receipt,object_pairs_hook=_unique)
    require(type(value) is dict and value.keys()=={"proof","signature"} and _pack(value)==receipt)
    authorize()
    return reply,value


def receive_exact_reviewed_transfer_frames(link,*,inbox_for_marker,plan,pinned,recheck,authorize,
                                            compare_versions,deadline,activation=None):
    """Receiver accepts only one event bound to this original pinned transport."""
    require(type(pinned) is _PinnedTransferAppend and pinned.connection is link
            and callable(inbox_for_marker) and callable(authorize) and callable(compare_versions))
    authorize()
    state=_frame(link,b"O",8192,deadline)
    after=json.loads(state,object_pairs_hook=_unique)
    require(type(after) is dict and _pack(after)==state)
    request=_frame(link,b"Q",MAX_SYNC,deadline)
    wire=json.loads(request,object_pairs_hook=_unique)
    require(type(wire) is dict and _pack(wire)==request)
    batch=wire["body"]["batch"]
    require(type(batch["events"]) is list and len(batch["events"])==1
            and batch["from_sequence"]==batch["to_sequence"])
    event,=batch["events"]
    marker=compare_versions()
    inbox=inbox_for_marker(marker)
    reply,receipt=receive_exact_reviewed_transfer_append(request,inbox=inbox,connection=link,plan=plan,event=event,
        pinned=pinned,after=after,after_marker=marker,recheck=recheck,deadline=deadline,activation=activation)
    _frame(link,b"E",MAX_SYNC,deadline,reply)
    committed=compare_versions()
    require(committed._pair["portal"]["revision"]==receipt["proof"]["guard_revision"])
    authorize()
    _frame(link,b"R",16384,deadline,_pack(receipt))
    return event


def receive_owned_disabled_target_frames(link,*,inbox_for_marker,plan,prior_marker,recheck,
                                         authorize,compare_versions,deadline):
    """Pin the original independent Desktop marker before receiving any append."""
    authorize()
    prior_raw=_frame(link,b"P",8192,deadline)
    before=json.loads(prior_raw,object_pairs_hook=_unique)
    require(type(before) is dict and _pack(before)==prior_raw)
    pinned=_PinnedTransferAppend(connection=link,marker=prior_marker,before=before)
    _frame(link,b"A",1,deadline,b"1")
    # No enabled event is admitted by this receiver.
    receive_exact_reviewed_transfer_frames(link,inbox_for_marker=inbox_for_marker,plan=plan,pinned=pinned,
        recheck=recheck,authorize=authorize,compare_versions=compare_versions,deadline=deadline)


def receive_owned_active_target_frames(link,*,inbox_for_marker,plan,prior_marker,directory,recheck,
                                       authorize,compare_versions,deadline):
    """Witness the original disabled ACK before allowing its exact enabled successor."""
    from .haos_peer_transport import (AcknowledgedDisabledTarget,GroupSideReceipt,checked_group_side_agreement,
                                      _read_scope_frame,_send_scope_frame)
    from .haos_version_gate import VersionPointer

    authorize()
    input_frame=_read_scope_frame(link,deadline)
    require(input_frame.keys()=={"disabled_sequence","disabled_event_id","disabled_event_sha256","disabled_commit_id"})
    disabled_raw=_frame(link,b"D",8192,deadline)
    disabled_event=json.loads(disabled_raw,object_pairs_hook=_unique)
    require(type(disabled_event) is dict and _pack(disabled_event)==disabled_raw)
    prior_raw=_frame(link,b"P",8192,deadline)
    before=json.loads(prior_raw,object_pairs_hook=_unique)
    require(type(before) is dict and _pack(before)==prior_raw)
    pinned=_PinnedTransferAppend(connection=link,marker=prior_marker,before=before)
    inbox=inbox_for_marker(prior_marker)
    source=_TransferFenceSource(inbox=inbox,intent=plan,read_current=recheck,deadline=deadline)
    portal=_with_reviewed_card_action(inbox,link,source,"read_target",lambda:
        inbox._read_acknowledged_disabled_target(connection=link,source=source,plan=plan,event=disabled_event,
            recheck=recheck,marker=prior_marker))
    require(input_frame=={"disabled_sequence":portal.sequence,"disabled_event_id":portal.event_id,
                          "disabled_event_sha256":portal.event_sha256,"disabled_commit_id":portal.commit_id})
    desktop=AcknowledgedDisabledTarget(GroupSideReceipt(plan,"cards","desktop",portal.side.desktop,portal.side.portal),
        portal.sequence,portal.event_id,portal.event_sha256,portal.commit_id)

    def read_directory():
        remote=directory.read_reviewed_group_side_stage(plan,recheck=recheck)
        return (GroupSideReceipt(plan,"directory","desktop",remote.desktop,remote.portal),remote)

    receipts=read_directory()
    checked_group_side_agreement(plan,(desktop.side,portal.side,*receipts))
    _send_scope_frame(link,{"status":"disabled_target_witnessed","prior":input_frame,
        "directory":[receipts[0].desktop.request_value(),receipts[0].portal.request_value()]},deadline)
    active=receive_exact_reviewed_transfer_frames(link,inbox_for_marker=inbox_for_marker,plan=plan,pinned=pinned,
        recheck=recheck,authorize=authorize,compare_versions=compare_versions,deadline=deadline,
        activation=(desktop,portal,receipts,read_directory))
    return active,desktop,portal


def finish_owned_target_account(link,*,runtime,inbox_for_marker,plan,activated,directory,authorize,
                                compare_versions,deadline):
    """Require current paired active card proof before the separate V1 role grant."""
    from .haos_peer_transport import (AcknowledgedActiveTarget,GroupSideReceipt,_read_scope_frame,_send_scope_frame,
                                      checked_active_target_agreement)

    event,desktop_predecessor,portal_predecessor=activated
    imported=_read_scope_frame(link,deadline)
    require(imported.keys()=={"sequence","commit"} and imported["sequence"]==event["stream_sequence"])
    marker=compare_versions()
    inbox=inbox_for_marker(marker)

    def current():
        # Account owner V1 publication verifies its separate current state and
        # fresh target broker itself. This closure is solely for the two V2
        # roles and can execute inside that account-owner transaction.
        require(monotonic()<deadline)
        return plan

    def active_receipts():
        require(authorize()==inbox.binding)
        source=_TransferFenceSource(inbox=inbox,intent=plan,read_current=current,deadline=deadline)
        portal=_with_reviewed_card_action(inbox,link,source,"read_target",lambda:
            inbox._read_acknowledged_active_target(connection=link,source=source,plan=plan,event=event,
                recheck=current,marker=marker,predecessor=portal_predecessor))
        require((portal.sequence,portal.commit_id)==(imported["sequence"],imported["commit"]))
        desktop=AcknowledgedActiveTarget(GroupSideReceipt(plan,"cards","desktop",portal.side.desktop,portal.side.portal),
            portal.sequence,portal.event_id,portal.event_sha256,portal.commit_id,desktop_predecessor,portal.card_revision)
        pdir=directory.read_reviewed_group_side_stage(plan,recheck=current)
        require(authorize()==inbox.binding)
        return (desktop,portal,(GroupSideReceipt(plan,"directory","desktop",pdir.desktop,pdir.portal),pdir))

    left,right,side=active_receipts()
    checked_active_target_agreement(plan,left,right,side,read_current=active_receipts)
    _send_scope_frame(link,{"status":"active_ack_witnessed","commit":right.commit_id,"revision":right.card_revision,
        "directory":[side[0].desktop.request_value(),side[0].portal.request_value()]},deadline)
    require(_read_scope_frame(link,deadline)=={"status":"desktop_target_published"} and active_receipts()==(left,right,side))
    work=runtime._wake_owner.submit(runtime._publish_reviewed_transfer,plan.retired.scope.account_id,
        query=plan.retired.query,deadline=deadline,plan=plan,active_receipts=(left,right,side),read_active=active_receipts)
    runtime._scope_broker.await_target_publication(plan.retired.scope.account_id,plan.retired.portal_pointer,deadline=deadline)
    _send_scope_frame(link,{"status":"target_scope_requested"},deadline)
    published=work.result(timeout=max(0,deadline-monotonic()))
    require(published=={"status":"reviewed_target_credential_published"} and monotonic()<deadline)
    authorize()
    _send_scope_frame(link,published,deadline)
