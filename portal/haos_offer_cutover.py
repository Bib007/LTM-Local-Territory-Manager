"""Private, explicitly paused catalog-format cutover for one role per call.

Both roles must already have independently verified staged legacy checkpoint
descriptors. There is no dispatcher, automatic boot activation, data rewrite,
or permission to publish a second card. Recovery never guesses an outcome.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import mkstemp

from .access_policy import require, uuid
from .card_assignments import _pack
from .haos_card_delivery_transport import _frame
from .haos_card_provision import CATALOG_PAUSE_FILE, SLOT_FILE, _decode_legacy_slot
from .haos_offer_activation import (
    PAPER_STAGED_FILE, STAGED_FILE, _checkpoint, _stage_owned_bytes,
    read_prepared_catalog_slot_floor, read_prepared_legacy_paper_floor,
)
from .storage import _private, _safe_ancestors, _slot_lock

_LIMIT = 3072
_PAPER = "paper-handoff.json"
_VERSION = "catalog-cutover-paused-v1"


def _bytes(path):
    _private(path)
    fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as source:
        raw = source.read(_LIMIT+1)
    require(0 < len(raw) <= _LIMIT)
    return raw


def _digest(raw):
    return sha256(raw).hexdigest()


def _sync_directory(path):
    fd = os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _replace_exact(path, *, before, after):
    require(_bytes(path) == before)
    if before == after:
        return
    fd,temporary = mkstemp(prefix=".catalog-cutover-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as target:
            target.write(after)
            target.flush()
            os.fsync(target.fileno())
        require(_bytes(path)==before)
        os.replace(temporary,path)
        _sync_directory(path.parent)
        require(_bytes(path)==after)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def _archive_names(transaction, *, role):
    names = [(SLOT_FILE,STAGED_FILE,f".catalog-{transaction}-legacy-slot.json")]
    if role == "desktop":
        names.insert(0,(_PAPER,PAPER_STAGED_FILE,f".catalog-{transaction}-legacy-paper.json"))
    return names


def _archive(folder, original, backup):
    before = _bytes(folder/original)
    if not os.path.lexists(folder/backup):
        _stage_owned_bytes(folder,backup,before)
    require(_bytes(folder/backup)==before)
    return before


def _checked_scope(scope, legacy):
    options = {key:scope[key] for key in ("role","binding","authorize","current","deadline")}
    observed = _checkpoint(scope["marker"],slot=legacy,**options)
    capability = scope["capability"]
    require(capability.identity == scope["binding"].identity()
            and capability.peer_pin == tuple(observed["pins"])
            and (capability.desktop_stream,capability.portal_stream) == tuple(observed["streams"]))
    from .contract_version import V1
    from .peer_pairing import Binding

    read_account = scope["account_binding"]
    require(callable(read_account))
    account = read_account()
    card = scope["binding"]
    require(type(account) is Binding and account.checked().contract_version == V1
            and account.identity()[:3] == card.identity()[:3]
            and (account.desktop_pin,account.portal_pin) == (card.desktop_pin,card.portal_pin))
    observed["account_pair"] = list(account.identity())
    for role,checkpoint in observed["checkpoint"].items():
        require(getattr(capability,role) == (checkpoint["revision"],checkpoint["digest"]))
    return observed


def _plan(root, transaction, scope, *, pause):
    require(type(pause) is bool)
    uuid(transaction)
    _safe_ancestors(root)
    _private(root,directory=True)
    folder = root/"card-journal"
    _safe_ancestors(folder)
    _private(folder,directory=True)
    from .haos_pair_setup import DESKTOP, PORTAL

    role = scope["role"]
    require(role in ("desktop","portal") and root=={"desktop":DESKTOP,"portal":PORTAL}[role])
    marker_file = folder/CATALOG_PAUSE_FILE
    retired = folder/f".catalog-{transaction}-rollback-receipt.json"
    # A completed rollback retires this cutover. Retrying only the final
    # rollback acknowledgement remains possible on the exact same checkpoint.
    require(not pause or not os.path.lexists(retired))
    unpaused = not os.path.lexists(marker_file)
    rolled_back = unpaused and not pause
    if rolled_back:
        # The peer may have lost its final unlink after our acknowledgement.
        # Rejoin only from an already persisted exact local rollback receipt.
        require(os.path.lexists(folder/f".catalog-{transaction}-rollback-receipt.json"))
    legacy_fresh = unpaused and not rolled_back
    if legacy_fresh:
        prepared_scope = {key:value for key,value in scope.items() if key not in ("account_binding","quiesce")}
        read_prepared_catalog_slot_floor(folder,**prepared_scope)
        if role=="desktop":
            read_prepared_legacy_paper_floor(root,**prepared_scope)
    names = _archive_names(transaction,role=role)
    legacy_slot = (folder/SLOT_FILE if legacy_fresh else folder/names[-1][2])
    legacy = _decode_legacy_slot(_bytes(legacy_slot),role=role,binding=scope["binding"])
    observed = _checked_scope(scope,legacy)
    expected_slot = _pack(dict(legacy,format=observed["format"],checkpoint=observed["checkpoint"],
                               publication="disabled"))
    require(_bytes(folder/STAGED_FILE)==expected_slot)
    changes = []
    for original,staged,backup in names:
        local = folder if original==SLOT_FILE else root
        candidate = _bytes(local/staged)
        before = _archive(local,original,backup) if legacy_fresh else _bytes(local/backup)
        if original == _PAPER:
            from haos_normal_desktop_issue import _PAPER_HOLDS_V1, _card_hold_name

            hold = json.loads(before)
            require(type(hold) is dict and hold.keys()=={"card_id","handoff_id"} and _pack(hold)==before)
            uuid(hold["handoff_id"])
            require(_bytes(root/_PAPER_HOLDS_V1/_card_hold_name(hold["card_id"]))==before)
            require(candidate==_pack(dict(format="haos-paper-hold-floor-v1",legacy_hold=hold,
                       checkpoint=observed["checkpoint"],paper_writes="disabled",publication="disabled")))
        path = local/original
        require(_bytes(path) in ((before,) if rolled_back else (before,candidate)))
        changes.append((path,before,candidate))
    envelope = dict(format=_VERSION,transaction=transaction,role=role,publication="disabled",
        scope=observed,legacy=[_digest(previous) for _,previous,_ in changes],
        candidates=[_digest(next_) for _,_,next_ in changes])
    if rolled_back:
        rolled_back_receipt = json.loads(_bytes(folder/f".catalog-{transaction}-rollback-receipt.json"))
        require(rolled_back_receipt == dict(envelope,outcome="legacy-restored"))
    else:
        if legacy_fresh:
            _stage_owned_bytes(folder,CATALOG_PAUSE_FILE,_pack(envelope))
        require(_bytes(marker_file)==_pack(envelope))
    require(_checked_scope(scope,legacy)==observed)
    return marker_file,legacy,envelope,changes,rolled_back


def _read_receipt(link, receipt, *, other, deadline):
    raw = _frame(link,b"K",_LIMIT,deadline)
    parsed = json.loads(raw)
    require(type(parsed) is dict and raw == _pack(parsed) and parsed == dict(receipt,role=other))


def catalog_cutover(link, root, *, transaction, action, scope):
    """Coordinate actual installed bytes; require a fresh exact peer on recovery.

    Completion installs only a paused, read-only descriptor on both roles.
    Rollback is possible only before any new publication or journal advance.
    No callable returns permission to issue cards or to bypass normal startup.
    """
    require(type(action) is str and action in ("install","rollback") and isinstance(root,Path))
    deadline = scope["deadline"]
    role = scope["role"]
    other = "portal" if role=="desktop" else "desktop"
    from .haos_pair_setup import DESKTOP, PORTAL

    require(role in ("desktop","portal") and root=={"desktop":DESKTOP,"portal":PORTAL}[role])
    quiesce = scope["quiesce"]
    require(callable(quiesce))
    # The Desktop caller must pin its current Store/transport worker for the
    # whole phase. Portal retains its normal guarded journalling slot lock.
    with quiesce(), _slot_lock(root/"card-journal"):
        marker_file,legacy,plan,changes,rolled_back = _plan(root,transaction,scope,pause=action=="install")
        scope_value = plan["scope"]

        def check():
            if rolled_back:
                receipt_path = marker_file.parent/f".catalog-{transaction}-rollback-receipt.json"
                require(not os.path.lexists(marker_file)
                        and _bytes(receipt_path)==_pack(dict(plan,outcome="legacy-restored")))
            else:
                require(_bytes(marker_file)==_pack(plan))
            require(_checked_scope(scope,legacy)==scope_value)
            for path,before,candidate in changes:
                require(_bytes(path) in ((before,) if rolled_back else (before,candidate)))

        def exchange(phase):
            check()
            packet = dict(format=_VERSION,transaction=transaction,action=action,phase=phase,scope=scope_value)
            if role == "desktop":
                _frame(link,b"K",_LIMIT,deadline,_pack(dict(packet,role=role)))
                _read_receipt(link,packet,other=other,deadline=deadline)
            else:
                _read_receipt(link,packet,other=other,deadline=deadline)
                _frame(link,b"K",_LIMIT,deadline,_pack(dict(packet,role=role)))
            check()

        exchange("both-paused")
        # Paper floor comes first when installing, and is the last file
        # restored on rollback. Normal card and paper routes remain paused.
        order = changes if action == "install" else tuple(reversed(changes))
        for path,before,candidate in order:
            check()
            _replace_exact(path,before=_bytes(path),after=candidate if action == "install" else before)
        exchange("installed-readonly" if action=="install" else "legacy-restored")
        require(all(_bytes(path)==(candidate if action=="install" else before)
                    for path,before,candidate in changes))
        # Persist only a proven outcome; a lost receipt keeps startup blocked.
        result = dict(plan,outcome="installed-readonly" if action=="install" else "legacy-restored")
        record = f".catalog-{transaction}-{action}-receipt.json"
        if not os.path.lexists(marker_file.parent/record):
            _stage_owned_bytes(marker_file.parent,record,_pack(result))
        require(_bytes(marker_file.parent/record)==_pack(result))
        if action=="rollback" and not rolled_back:
            marker_file.unlink()
            _sync_directory(marker_file.parent)
        return result
