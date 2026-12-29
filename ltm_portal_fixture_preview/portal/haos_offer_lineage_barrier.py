"""Install legacy-incompatible read-only slot descriptors at a proven child floor.

No writer launcher uses this module. The forward floor is not authority to
remove the pause, restore an old slot or issue a new card.
"""
import json
import os

from .access_policy import require
from .card_assignments import _pack
from .haos_card_provision import CATALOG_PAUSE_FILE,SLOT_FILE,_decode_legacy_slot
from .haos_offer_activation import _stage_owned_bytes
from .haos_offer_activation_floor import _local_floor
from .haos_offer_cutover import _bytes,_digest,_replace_exact
from .haos_offer_forward_trial import _RECEIPT
from .haos_offer_reader_boot import _exchange
from .storage import _slot_lock
from scripts.ltm2_fictional_pair_marker import _pointer

_ARCHIVE = ".catalog-child-legacy-slot.json"
_INSTALLED = ".catalog-child-slot-install.json"
_FORMAT = "haos-catalog-child-readonly-v2"


def install_catalog_lineage_barrier(link,root,*, scope, opt_in, desktop_store=None):
    """Keep both roles paused during every interrupted installation phase."""
    require(opt_in=="fictional-catalog-child-barrier")
    folder = root/"card-journal"
    verify = {k:v for k,v in scope.items() if k!="quiesce"}
    with scope["quiesce"](),_slot_lock(folder):
        local = _local_floor(root,**verify)
        role,deadline = local["role"],scope["deadline"]
        peer_role = "portal" if role=="desktop" else "desktop"
        forward = _bytes(folder/_RECEIPT)
        receipt = json.loads(forward)
        require(_pack(receipt)==forward and receipt["pointers"]==local["pointers"]
                and type(receipt["events"]) is list and len(receipt["events"])==2)
        archive = folder/_ARCHIVE
        active = folder/SLOT_FILE
        pause = folder/CATALOG_PAUSE_FILE
        if not os.path.lexists(archive):
            require(not os.path.lexists(pause))
            legacy_raw = _bytes(active)
            _decode_legacy_slot(legacy_raw,role=role,binding=scope["binding"])
            _stage_owned_bytes(folder,_ARCHIVE,legacy_raw)
        old = _bytes(archive)
        slot = _decode_legacy_slot(old,role=role,binding=scope["binding"])
        require(all(slot[k]==local["catalog"][k] for k in ("desktop_stream","portal_stream")))
        child = _digest(forward)
        candidate = _pack(dict(slot,format=_FORMAT,lineage=child,publication="disabled"))
        barrier = _pack(dict(format=_FORMAT,lineage=child,role=role,publication="disabled"))
        paper = None
        if role=="desktop":
            from desktop_outbox import DesktopOutbox
            from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_card_hold_name,_read_card_sidecar

            require(desktop_store is not None and type(desktop_store._desktop_outbox) is DesktopOutbox
                    and desktop_store.root==folder/"workspace")
            outbox = desktop_store._desktop_outbox
            require(_pointer("desktop",outbox.verify())==local["pointers"]["desktop"])
            expected_cards = {v[0] for v in outbox.db.execute("""SELECT local_id FROM main.d20_cards
                WHERE card_id IN (?,?) AND ownership='reserved'""",(receipt["selected"],receipt["other"]))}
            require(len(expected_cards)==2)
            paper_path,paper_archive = root/"paper-handoff.json",root/".catalog-child-legacy-paper.json"
            if not os.path.lexists(paper_archive):
                require(not os.path.lexists(pause))
                _stage_owned_bytes(root,paper_archive.name,_bytes(paper_path))
            paper_old = _bytes(paper_archive)
            previous = json.loads(paper_old)
            require(type(previous) is dict and previous.keys()=={"card_id","handoff_id"} and _pack(previous)==paper_old)
            hold_folder = root/_PAPER_HOLDS_V1
            hold_names = sorted(path.name for path in hold_folder.glob("*.json"))
            require(len(hold_names)==2)
            holds = []
            for name in hold_names:
                hold = _read_card_sidecar(hold_folder,name,{"card_id","handoff_id"})
                require(hold is not None and _card_hold_name(hold["card_id"])==name)
                holds.append(hold)
            require(previous in holds and {hold["card_id"] for hold in holds}==expected_cards)
            paper_candidate = _pack(dict(format=_FORMAT,lineage=child,holds=holds,paper_writes="disabled"))
            paper = paper_path,paper_archive,paper_old,paper_candidate
        else:
            require(desktop_store is None)
        if not os.path.lexists(pause):
            require(_bytes(active)==old)
            _stage_owned_bytes(folder,CATALOG_PAUSE_FILE,barrier)
        def check():
            require(_local_floor(root,**verify)==local and _bytes(folder/_RECEIPT)==forward
                    and _bytes(pause)==barrier and _bytes(archive)==old and _bytes(active) in (old,candidate))
            if paper is not None:
                path,backup,previous,new = paper
                require(_bytes(backup)==previous and _bytes(path) in (previous,new)
                        and all(_read_card_sidecar(hold_folder,_card_hold_name(hold["card_id"]),
                                                   {"card_id","handoff_id"})==hold for hold in holds))
        def compare(phase):
            check()
            packet = dict(format=_FORMAT,role=role,lineage=child,phase=phase,pointers=local["pointers"])
            require(_exchange(link,packet,role=role,deadline=deadline)==dict(packet,role=peer_role))
            check()

        compare("both-paused")
        if paper is not None:
            _replace_exact(paper[0],before=_bytes(paper[0]),after=paper[3])
        _replace_exact(active,before=_bytes(active),after=candidate)
        compare("legacy-incompatible")
        installed = _pack(dict(format=_FORMAT,lineage=child,role=role,slot_sha256=_digest(candidate),
                               publication="disabled"))
        if not os.path.lexists(folder/_INSTALLED):
            _stage_owned_bytes(folder,_INSTALLED,installed)
        require(_bytes(folder/_INSTALLED)==installed and _bytes(active)==candidate
                and (paper is None or _bytes(paper[0])==paper[3]))
        compare("durable")
        return _digest(installed)
