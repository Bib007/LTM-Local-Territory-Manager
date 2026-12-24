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
    compare_versions()  # Portal's guarded admission is waiting on this check.
    response = _frame(link,b"E",MAX_SYNC,deadline)
    compare_versions()  # A lost or ambiguous state leaves the offer pending.
    receipt = _frame(link,b"R",16384,deadline)
    proof = json.loads(receipt,object_pairs_hook=_unique)
    require(type(proof) is dict and _pack(proof) == receipt and proof.keys() == {"proof","signature"})
    authorize()
    require(monotonic() < deadline)
    return response, proof


def receive_reviewed_card_frames(link, *, registry, binding, credential_id, tls, witness_key,
                                 witnessed_card_revision, lookup_live_scope, deadline):
    """Read one offer, perform the guarded product intake, then publish proof."""
    from .haos_card_journal import _negotiate_portal_card_journal
    from .haos_targeted_reservation import decode_targeted_offer

    require(callable(lookup_live_scope) and monotonic() < deadline)
    require(registry.transport_binding(link,local_pin=tls.local_pin(link,binding=binding,
                credential_id=credential_id),binding=binding) == credential_id)
    offer = _frame(link,b"T",MAX_SYNC,deadline)
    snapshot = _frame(link,b"O",MAX_SYNC,deadline)
    request = _frame(link,b"Q",MAX_SYNC,deadline)
    target,_ = decode_targeted_offer(offer)

    # This resolver is application-owned. It must recheck the original live
    # authority locally, without network I/O under the journal writer lock.
    # An account ID supplied by the opposite app confers no authority.
    def current():
        return lookup_live_scope(target.account_id)

    initial = current()
    response, proof = receive_reviewed_card(request,offer,snapshot,registry=registry,binding=binding,
        credential_id=credential_id,tls=tls,connection=link,witness_key=witness_key,
        witnessed_card_revision=witnessed_card_revision,read_live_scope=current,deadline=deadline)
    _frame(link,b"E",MAX_SYNC,deadline,response)
    _negotiate_portal_card_journal(link,registry=registry,binding=binding,credential_id=credential_id,
                                   tls=tls,deadline=deadline)
    require(current() == initial and monotonic() < deadline)
    require(registry.transport_binding(link,local_pin=tls.local_pin(link,binding=binding,
                credential_id=credential_id),binding=binding) == credential_id)
    _frame(link,b"R",16384,deadline,_pack(proof))
