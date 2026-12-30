"""One private round trip for an explicitly congregation-wide offer."""
from hashlib import sha256
import json
from time import monotonic

from .access_policy import require
from .card_assignments import _pack
from .card_delivery import MAX_SYNC
from .haos_card_delivery_transport import _frame
from .haos_congregation_reservation import decode_congregation_offer
from .haos_deployment import _unique

CONGREGATION_CARD = b"LTM-CARD-COMMON---1"
CONGREGATION_CAPABILITY = b"LTM-CARD-CCHECK---1"
CONGREGATION_APPEND_CAPABILITY = b"LTM-CARD-CAPPEND--1"


def send_congregation_frames(link, *, offer, snapshot, request, authorize, compare_versions, deadline):
    require(callable(authorize) and callable(compare_versions) and monotonic() < deadline)
    decode_congregation_offer(offer)
    authorize()
    _frame(link,b"C",MAX_SYNC,deadline,offer)
    _frame(link,b"O",MAX_SYNC,deadline,snapshot)
    _frame(link,b"Q",MAX_SYNC,deadline,request)
    require(_frame(link,b"A",1,deadline) == b"1")
    before = compare_versions()
    response = _frame(link,b"E",MAX_SYNC,deadline)
    after = compare_versions()
    receipt_raw = _frame(link,b"R",16384,deadline)
    receipt = json.loads(receipt_raw,object_pairs_hook=_unique)
    require(type(receipt) is dict and _pack(receipt) == receipt_raw and receipt.keys() == {"proof","signature"}
            and type(receipt["proof"]) is dict
            and receipt["proof"].get("congregation_offer_sha256") == sha256(offer).hexdigest()
            and receipt["proof"].get("guard_revision") == after._pair["portal"]["revision"]
            and after._pair["portal"]["revision"] in
                (before._pair["portal"]["revision"],before._pair["portal"]["revision"]+1))
    authorize()
    require(monotonic() < deadline)
    return response,receipt,after


def _receive_congregation_frames(link, *, registry, binding, credential_id, tls, witness_key,
                                 pin_scope, deadline,renewed_sponsor=False):
    from .haos_card_journal import _negotiate_portal_card_journal
    from .haos_card_provision import read_card_slot
    from .haos_card_scope import CardAccountTarget
    from .haos_congregation_intake import CongregationCardIntake, CongregationCardSource

    def authorize():
        require(monotonic() < deadline and registry.transport_binding(link,
            local_pin=tls.local_pin(link,binding=binding,credential_id=credential_id),
            binding=binding) == credential_id)

    require(callable(pin_scope) and type(renewed_sponsor) is bool)
    authorize()
    offer = _frame(link,b"C",MAX_SYNC,deadline)
    audience,batch = decode_congregation_offer(offer)
    require(renewed_sponsor==(batch["from_sequence"]==3))
    require((audience.desktop_id,audience.installation_id,audience.epoch_id) == binding.identity()[:3])
    wire = _frame(link,b"O",MAX_SYNC,deadline)
    request = _frame(link,b"Q",MAX_SYNC,deadline)
    obj = json.loads(wire,object_pairs_hook=_unique)
    sponsor=1 if batch["from_sequence"]==3 else 0
    require(type(obj) is dict and _pack(obj) == wire and type(obj.get("events")) is list
            and len(obj["events"]) == batch["to_sequence"] and len(obj["events"]) in (4,5,7)
            and type(obj["events"][sponsor]) is dict
            and obj["events"][sponsor].get("event_type") == "authorization.snapshot")
    seed = obj["events"][sponsor].get("payload")
    require(type(seed) is dict)
    # This untrusted identity only selects the exact existing sponsor to verify.
    # It never establishes list membership or addresses the card to that group.
    target = CardAccountTarget(*binding.identity()[:3],seed.get("account_id"),
                               seed.get("publisher_id"),seed.get("group_id")).checked()
    with pin_scope(target) as scope:
        initial = scope.current()
        slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
        source = CongregationCardSource.from_offer(wire,offer,registry=registry,binding=binding,
                    credential_id=credential_id,slot=slot,scope=initial)
        _frame(link,b"A",1,deadline,b"1")
        marker,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,deadline=deadline)
        intake = CongregationCardIntake(registry=registry,binding=binding,credential_id=credential_id,
                   slot=slot,tls=tls,witness_key=witness_key,marker=marker)
        response,receipt = intake.receive_congregation(request,offer,connection=link,source=source,
                    read_live_scope=scope.current,deadline=deadline)
        _frame(link,b"E",MAX_SYNC,deadline,response)
        after,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,deadline=deadline)
        require(after._pair["portal"]["revision"] == receipt["proof"]["guard_revision"])
        scope.before_receipt()
        require(scope.current() == initial)
        authorize()
        _frame(link,b"R",16384,deadline,_pack(receipt))


def receive_congregation_frames(link, *, runtime, registry, binding, credential_id, tls, witness_key, deadline):
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_scope import pin_card_account_scope

    require(type(runtime) is HAOSAccountRuntime)
    return _receive_congregation_frames(link,registry=registry,binding=binding,
        credential_id=credential_id,tls=tls,witness_key=witness_key,deadline=deadline,
        pin_scope=lambda target:pin_card_account_scope(runtime,target,card_pair=binding,deadline=deadline))
