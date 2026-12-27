"""Private two-card query admission at the installed forward checkpoint."""
from contextlib import contextmanager
import json
from uuid import uuid4

from .access_policy import require,uuid
from .card_assignments import _pack
from .haos_card_provision import CATALOG_PAUSE_FILE,SLOT_FILE,_decode_legacy_slot
from .haos_offer_activation_floor import _local_floor
from .haos_offer_cutover import _bytes,_digest
from .haos_offer_forward_trial import _RECEIPT
from .haos_offer_lineage_barrier import _ARCHIVE,_FORMAT,_INSTALLED
from .haos_offer_reader_boot import _exchange
from .storage import _slot_lock

_OPTION = "fictional-child-query-v2"


def checked_child_slot(root, scope):
    """Match installed bytes to this role's current independent checkpoint."""
    verify = {k:v for k,v in scope.items() if k!="quiesce"}
    current = _local_floor(root,**verify)
    role = current["role"]
    folder = root/"card-journal"
    raw = _bytes(folder/_RECEIPT)
    child = json.loads(raw)
    from .haos_offer_child_advance import observe_mounted_successor

    require(_pack(child)==raw)
    successor = observe_mounted_successor(root,child,current)
    require(successor is not None or child["pointers"]==current["pointers"])
    slot = _decode_legacy_slot(_bytes(folder/_ARCHIVE),role=role,binding=scope["binding"])
    require(all(slot[k]==current["catalog"][k] for k in ("desktop_stream","portal_stream")))
    lineage = _digest(raw)
    candidate = _pack(dict(slot,format=_FORMAT,lineage=lineage,publication="disabled"))
    require(_bytes(folder/SLOT_FILE)==candidate)
    require(_bytes(folder/CATALOG_PAUSE_FILE)==_pack(dict(format=_FORMAT,lineage=lineage,role=role,
                                                       publication="disabled")))
    installed = _pack(dict(format=_FORMAT,lineage=lineage,role=role,slot_sha256=_digest(candidate),
                           publication="disabled"))
    require(_bytes(folder/_INSTALLED)==installed)
    if role=="desktop":
        from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_card_hold_name,_read_card_sidecar

        paper = _bytes(root/"paper-handoff.json")
        descriptor = json.loads(paper)
        require(_pack(descriptor)==paper and descriptor==dict(format=_FORMAT,lineage=lineage,
                holds=descriptor["holds"],paper_writes="disabled")
                and type(descriptor["holds"]) is list and len(descriptor["holds"])==2
                and all(_read_card_sidecar(root/_PAPER_HOLDS_V1,_card_hold_name(h["card_id"]),
                                          {"card_id","handoff_id"})==h for h in descriptor["holds"]))
        require(descriptor["holds"][0]["card_id"]!=descriptor["holds"][1]["card_id"])
    if successor is not None:
        lineage,child = _digest(_pack(successor)),successor
    return slot,dict(current,lineage=lineage,install=_digest(installed),mode="query-only"),child


@contextmanager
def open_child_query_slot(link,root,*, scope, opt_in, reconnect_plan=None):
    """Both exact installed roles must freshly agree before a query handoff."""
    require(opt_in==_OPTION)
    with scope["quiesce"](),_slot_lock(root/"card-journal"):
        slot,local,child = checked_child_slot(root,scope)
        role,deadline = local["role"],scope["deadline"]
        peer_role = "portal" if role=="desktop" else "desktop"
        from .haos_offer_child_reconnect import checked_reconnect

        def reconnect_checkpoint():
            if reconnect_plan is None:
                return None
            return _digest(_pack(checked_reconnect(root,local=local,child=child,plan=reconnect_plan)))

        resumed = reconnect_checkpoint()
        common = dict({k:v for k,v in local.items() if k not in ("role","install")},reconnect=resumed)
        challenge = str(uuid4())
        query = dict(local,operation="child-query",challenge=challenge,reconnect=resumed)
        peer = _exchange(link,query,role=role,deadline=deadline)
        other = uuid(peer.get("challenge"))
        digest = peer.get("install")
        require(other!=challenge and type(digest) is str and len(digest)==64
                and all(c in "0123456789abcdef" for c in digest)
                and peer==dict(common,role=peer_role,install=digest,operation="child-query",challenge=other))
        pair = {role:local["install"],peer_role:digest}
        ready = dict(common,role=role,operation="child-ready",installs=pair,ack=other)
        require(_exchange(link,ready,role=role,deadline=deadline)==dict(ready,role=peer_role,ack=challenge))

        def recheck():
            require(checked_child_slot(root,scope)==(slot,local,child) and reconnect_checkpoint()==resumed)

        recheck()
        try:
            yield slot.copy(),local.copy(),child.copy(),recheck
        finally:
            recheck()
