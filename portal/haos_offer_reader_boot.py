"""Private fictional catalog-reader boot trial. Never enables paper/card writes."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
from time import monotonic
from uuid import uuid4

from .access_policy import require, uuid
from .card_assignments import _pack
from .haos_card_delivery_transport import _frame
from .haos_card_provision import CATALOG_PAUSE_FILE
from .haos_offer_activation import _stage_owned_bytes
from .haos_offer_cutover import _bytes, _digest, _plan
from .storage import _slot_lock

_VERSION = "catalog-reader-boot-v1"
_LIMIT = 3072
_OPT_IN = "fictional-readonly-trial"


def _reader_checkpoint(root, *, transaction, scope, opt_in):
    """Use installed bytes plus current paired witnesses, never a request flag."""
    require(isinstance(root,Path) and type(opt_in) is str and opt_in==_OPT_IN)
    uuid(transaction)
    folder = root/"card-journal"
    require(os.path.lexists(folder/CATALOG_PAUSE_FILE)
            and not os.path.lexists(folder/f".catalog-{transaction}-rollback-receipt.json"))
    installed = folder/f".catalog-{transaction}-install-receipt.json"
    frozen = _bytes(installed)
    _,slot,plan,changes,rolled_back = _plan(root,transaction,scope,pause=True)
    require(not rolled_back and frozen==_pack(dict(plan,outcome="installed-readonly"))
            and all(_bytes(path)==candidate for path,_,candidate in changes))
    return slot, dict(format=_VERSION,transaction=transaction,scope=plan["scope"],
                      publication="disabled",mode="readonly",role=scope["role"],
                      installed_sha256=_digest(frozen))


def _journal(root, transaction):
    return root/"card-journal"/f".catalog-{transaction}-reader-boot.json"


def _exchange(link, value, *, role, deadline):
    packet = _pack(value)
    require(len(packet)<=_LIMIT)

    def recv():
        raw = _frame(link,b"J",_LIMIT,deadline)
        obj = json.loads(raw)
        require(type(obj) is dict and _pack(obj)==raw)
        return obj

    if role=="desktop":
        _frame(link,b"J",_LIMIT,deadline,packet)
        return recv()
    peer = recv()
    _frame(link,b"J",_LIMIT,deadline,packet)
    return peer


def _matching_install(local, other):
    common = set(local)-{"role","installed_sha256"}
    require(other.keys()==local.keys() and other["role"]==(
        "portal" if local["role"]=="desktop" else "desktop")
        and all(other[key]==local[key] for key in common)
        and type(other["installed_sha256"]) is str and len(other["installed_sha256"])==64
        and all(c in "0123456789abcdef" for c in other["installed_sha256"]))


def prepare_catalog_reader_boot(link, root, *, transaction, scope, opt_in):
    """Persist an exact joint install proof. Local disk state is not a boot grant."""
    with scope["quiesce"](), _slot_lock(root/"card-journal"):
        local = _reader_checkpoint(root,transaction=transaction,scope=scope,opt_in=opt_in)[1]
        other = _exchange(link,local,role=local["role"],deadline=scope["deadline"])
        _matching_install(local,other)
        require(_reader_checkpoint(root,transaction=transaction,scope=scope,opt_in=opt_in)[1]==local)
        values = {row["role"]:row["installed_sha256"] for row in (local,other)}
        record = dict({k:v for k,v in local.items() if k not in ("role","installed_sha256")},installed=values)
        journal = _journal(root,transaction)
        if not os.path.lexists(journal):
            _stage_owned_bytes(journal.parent,journal.name,_pack(record))
        require(_bytes(journal)==_pack(record))
        return record


@contextmanager
def open_catalog_readonly_slot(link, root, *, transaction, scope, opt_in):
    """Open exact V2 slot fields only while both live roles prove the same boot.

    Installed old/new bytes alone confer no permission. The old reader and
    paper writers remain paused, and this lease is never passed to a writer.
    """
    with scope["quiesce"](), _slot_lock(root/"card-journal"):
        slot,local = _reader_checkpoint(root,transaction=transaction,scope=scope,opt_in=opt_in)
        journal = _journal(root,transaction)
        raw = _bytes(journal)
        record = json.loads(raw)
        common = {k:v for k,v in local.items() if k not in ("role","installed_sha256")}
        require(type(record) is dict and _pack(record)==raw
                and record.keys()==(common.keys()|{"installed"})
                and all(record[k]==v for k,v in common.items())
                and type(record["installed"]) is dict and record["installed"].keys()=={"desktop","portal"}
                and record["installed"][local["role"]]==local["installed_sha256"])
        challenge = str(uuid4())
        # Bidirectional fresh challenge. No persisted receipt or delayed
        # packet can substitute for the matching peer's current boot.
        request = dict(local,operation="boot",challenge=challenge,journal_sha256=_digest(raw))
        other = _exchange(link,request,role=local["role"],deadline=scope["deadline"])
        require(other.get("operation")=="boot" and other.get("journal_sha256")==_digest(raw))
        other_challenge = uuid(other.get("challenge"))
        require(challenge!=other_challenge)
        peer = {k:v for k,v in other.items() if k not in ("operation","challenge","journal_sha256")}
        _matching_install(local,peer)
        require(record["installed"][peer["role"]]==peer["installed_sha256"])
        answer = dict(local,operation="ready",ack=other_challenge,journal_sha256=_digest(raw))
        echoed = _exchange(link,answer,role=local["role"],deadline=scope["deadline"])
        require(echoed==dict(peer,operation="ready",ack=challenge,journal_sha256=_digest(raw)))

        def recheck():
            require(monotonic()<scope["deadline"] and _bytes(journal)==raw
                    and _reader_checkpoint(root,transaction=transaction,scope=scope,opt_in=opt_in)==(slot,local))

        recheck()
        try:
            yield slot.copy(),recheck
        finally:
            recheck()
