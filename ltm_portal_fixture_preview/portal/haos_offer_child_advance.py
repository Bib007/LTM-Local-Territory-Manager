"""One independently settled mounted successor of the original child slot."""
import json
import os

from .access_policy import require
from .card_assignments import _pack
from .haos_offer_activation import _stage_owned_bytes
from .haos_offer_activation_floor import _local_floor
from .haos_offer_cutover import _bytes,_digest
from .haos_offer_forward_trial import _RECEIPT
from .haos_offer_paired_action_receipt import action_pair_receipt
from .haos_offer_reader_boot import _exchange
from .storage import _slot_lock

_ADVANCE = ".catalog-child-mounted-successor.json"


def observe_mounted_successor(root, parent, local):
    folder = root/"card-journal"
    path = folder/_ADVANCE
    if not os.path.lexists(path):
        return None
    raw = _bytes(path)
    next_ = json.loads(raw)
    require(_pack(next_)==raw and _digest(_bytes(folder/_RECEIPT))==next_["parent"]
            and next_["pointers"]==local["pointers"] and next_["transaction"]==parent["transaction"]
            and next_["selected"]==parent["other"] and next_["other"]==parent["selected"]
            and next_["sequence"]==parent["sequence"]+len(parent["events"])
            and len(next_["events"])==1)
    return next_


def install_mounted_successor(link,root,*,scope,plan,sequence,opt_in):
    """Publish a new receipt above the old child without removing old fences."""
    require(opt_in=="fictional-mounted-successor-v3" and plan.kind=="digital.retain")
    verify = {k:v for k,v in scope.items() if k!="quiesce"}
    folder = root/"card-journal"
    with scope["quiesce"](),_slot_lock(folder):
        local = _local_floor(root,**verify)
        role,deadline = local["role"],scope["deadline"]
        peer = "portal" if role=="desktop" else "desktop"
        parent_raw = _bytes(folder/_RECEIPT)
        parent = json.loads(parent_raw)
        settled_raw = _bytes(action_pair_receipt(root,plan))
        settled = json.loads(settled_raw)
        require(_pack(parent)==parent_raw and _pack(settled)==settled_raw and settled["pointers"]==local["pointers"]
                and settled["plan"]==_digest(_pack(plan.value())) and settled["sequence"]==sequence
                and all(local["pointers"][side]["revision"]>parent["pointers"][side]["revision"]
                        for side in ("desktop","portal"))
                and sequence==parent["sequence"]+len(parent["events"])+1 and plan.card_id==parent["other"])
        child = dict(format="fictional-mounted-successor-v3",transaction=parent["transaction"],
            parent=_digest(parent_raw),selected=parent["other"],other=parent["selected"],sequence=sequence-1,
            pointers=local["pointers"],events=[settled["event"]],settlement=_digest(settled_raw))
        phase = dict(child,role=role,phase="prepare")
        require(_exchange(link,phase,role=role,deadline=deadline)==dict(phase,role=peer)
                and _local_floor(root,**verify)==local and _bytes(action_pair_receipt(root,plan))==settled_raw)
        candidate = folder/_ADVANCE
        if not os.path.lexists(candidate):
            _stage_owned_bytes(folder,_ADVANCE,_pack(child))
        require(observe_mounted_successor(root,parent,local)==child)
        phase = dict(child,role=role,phase="installed")
        require(_exchange(link,phase,role=role,deadline=deadline)==dict(phase,role=peer)
                and _local_floor(root,**verify)==local and observe_mounted_successor(root,parent,local)==child)
        return _digest(_pack(child))
