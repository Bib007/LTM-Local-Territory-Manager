"""Append-once reconnect checkpoint at the exact settled child action.

This installs the first gate for a future writable launcher. It deliberately
cannot turn a publication-disabled slot into a writer.
"""
import json
import os

from .access_policy import require
from .card_assignments import _pack
from .haos_offer_action_successor import _ScopedSuccessor
from .haos_offer_activation import _stage_owned_bytes
from .haos_offer_cutover import _bytes,_digest
from .haos_offer_paired_action_receipt import action_pair_receipt
from .haos_offer_reader_boot import _exchange
from .storage import _slot_lock

_OPTION = "fictional-child-reconnect-v2"
_RECONNECT = ".catalog-child-reconnect.json"


def _name(local,child):
    return _RECONNECT if "parent" not in child else f".catalog-child-reconnect-{local['lineage'][:16]}.json"


def checked_reconnect(root, *, local, child, plan, installed=True):
    """Match exact last settled action, not merely a higher journal version."""
    require(type(plan) is _ScopedSuccessor and type(installed) is bool
            and plan.kind==("digital.retain" if "parent" in child else "digital.return")
            and plan.card_id==child["selected"])
    raw = _bytes(action_pair_receipt(root,plan))
    prior = json.loads(raw)
    require(_pack(prior)==raw and prior==dict(format="catalog-action-pair-v2",
                plan=_digest(_pack(plan.value())),event=child["events"][-1],sequence=child["sequence"]+len(child["events"]),
                pointers=local["pointers"],outcome=prior["outcome"])
            and type(prior["outcome"]) is str and len(prior["outcome"])==64
            and all(c in "0123456789abcdef" for c in prior["outcome"])
            and child["pointers"]==local["pointers"])
    exact = dict(format=_OPTION,lineage=local["lineage"],pointers=local["pointers"],
                 receipt=_digest(raw),publication="disabled")
    name = root/"card-journal"/_name(local,child)
    if installed:
        require(_bytes(name)==_pack(exact))
    return exact


def install_child_reconnect(link,root,*, scope, plan, opt_in):
    """Match both roles on the last independently settled action; only then persist."""
    from .haos_offer_child_boot import checked_child_slot

    require(opt_in==_OPTION)
    folder = root/"card-journal"
    with scope["quiesce"](),_slot_lock(folder):
        slot,local,child = checked_child_slot(root,scope)
        role,deadline = local["role"],scope["deadline"]
        peer_role = "portal" if role=="desktop" else "desktop"
        expected = checked_reconnect(root,local=local,child=child,plan=plan,installed=False)
        path = folder/_name(local,child)
        if os.path.lexists(path):
            require(_bytes(path)==_pack(expected))
        proposal = dict(expected,phase="prepare",role=role)
        require(_exchange(link,proposal,role=role,deadline=deadline)==dict(proposal,role=peer_role)
                and checked_child_slot(root,scope)==(slot,local,child)
                and checked_reconnect(root,local=local,child=child,plan=plan,installed=False)==expected)
        if not os.path.lexists(path):
            _stage_owned_bytes(folder,path.name,_pack(expected))
        require(checked_reconnect(root,local=local,child=child,plan=plan)==expected)
        affirmed = dict(expected,phase="installed",role=role)
        require(_exchange(link,affirmed,role=role,deadline=deadline)==dict(affirmed,role=peer_role)
                and checked_child_slot(root,scope)==(slot,local,child)
                and checked_reconnect(root,local=local,child=child,plan=plan)==expected)
        return _digest(_pack(expected))
