"""Append-once two-role activation floor for the isolated catalog writer trial.

The floor is not a startup flag. The legacy slot remains unchanged and callers
still need an exact live role exchange before a scoped write can be attempted.
"""
from pathlib import Path
import os
from time import monotonic

from .access_policy import require,uuid
from .card_assignments import _pack
from .haos_offer_activation import _stage_owned_bytes
from .haos_offer_cutover import _bytes,_digest
from .haos_offer_reader_boot import _exchange
from .peer_pairing import Binding
from .storage import _slot_lock
from scripts.ltm2_fictional_pair_marker import PairMarker,_pointer

FLOOR = ".catalog-write-floor-v2.json"
_PREPARED = ".catalog-write-floor-v2.prepared.json"
_MODE = "fictional-catalog-floor-v2"


def _local_floor(root, *, marker, role, binding, account_binding, authorize, current, expected, deadline):
    from .haos_pair_setup import DESKTOP,PORTAL

    require(role in ("desktop","portal") and root=={"desktop":DESKTOP,"portal":PORTAL}[role]
            and type(marker) is PairMarker and marker._writer_role==role and marker._pair is not None
            and type(binding) is Binding and binding.checked().contract_version=="2.0.0"
            and callable(account_binding) and callable(authorize) and callable(current)
            and monotonic()<deadline and authorize()==binding)
    account = account_binding()
    require(type(account) is Binding and account.checked().identity()==(*binding.identity()[:3],"1.0.0")
            and (account.desktop_pin,account.portal_pin)==(binding.desktop_pin,binding.portal_pin))
    require(type(expected) is dict and expected.keys()=={"desktop_stream","portal_stream","watermark","catalog_sha256"}
            and uuid(expected["desktop_stream"])!=uuid(expected["portal_stream"])
            and type(expected["watermark"]) is int and 8<=expected["watermark"]<=26
            and type(expected["catalog_sha256"]) is str and len(expected["catalog_sha256"])==64
            and all(c in "0123456789abcdef" for c in expected["catalog_sha256"]))
    value = current()
    if role=="desktop":
        manifest = value["card_offer_catalog"]
        require((value["installation_id"],value["peer_id"],value["security_epoch_id"],value["contract_version"])
                == binding.identity() and value["stream_id"]==expected["desktop_stream"]
                and manifest == {"format":"haos-card-offer-catalog-fixture-v2",
                    "watermark":expected["watermark"],"sha256":expected["catalog_sha256"]}
                and value["stream_sequence"]==expected["watermark"])
    else:
        state = value["state"]
        require(value["status"]=="committed"
                and (state["desktop_id"],state["portal_id"],state["epoch_id"])==binding.identity()[:3]
                and all(state[k]==expected[k] for k in ("desktop_stream","portal_stream","watermark")))
    require(_pointer(role,value)==marker._pair[role] and marker.participant(role)("verify",None,value) is True
            and current()==value and account_binding()==account and authorize()==binding and monotonic()<deadline)
    return dict(format=_MODE,role=role,pair=list(binding.identity()),account_pair=list(account.identity()),
                pins=[binding.desktop_pin,binding.portal_pin],catalog=expected.copy(),
                pointers={side:marker._pair[side].copy() for side in ("desktop","portal")})


def record_catalog_activation_floor(link,root,*, transaction, scope, opt_in):
    """Both roles persist the same exact floor; interruption can only retry it."""
    require(isinstance(root,Path) and opt_in==_MODE)
    uuid(transaction)
    folder = root/"card-journal"
    verify = {k:v for k,v in scope.items() if k!="quiesce"}
    with scope["quiesce"](),_slot_lock(folder):
        local = _local_floor(root,**verify)
        role,deadline = local["role"],scope["deadline"]
        peer_role = "portal" if role=="desktop" else "desktop"
        common = {k:v for k,v in local.items() if k!="role"}
        identity = dict(common,transaction=transaction)
        prepared = _pack(dict(identity,phase="prepared"))
        for name,raw in ((_PREPARED,prepared),(FLOOR,_pack(dict(identity,phase="committed")))):
            path = folder/name
            if os.path.lexists(path):
                require(_bytes(path)==raw)
        if not os.path.lexists(folder/_PREPARED):
            _stage_owned_bytes(folder,_PREPARED,prepared)
        for phase in ("prepared","durable"):
            if phase=="durable" and not os.path.lexists(folder/FLOOR):
                _stage_owned_bytes(folder,FLOOR,_pack(dict(identity,phase="committed")))
            require(_local_floor(root,**verify)==local and _bytes(folder/_PREPARED)==prepared)
            packet = dict(identity,role=role,phase=phase)
            peer = _exchange(link,packet,role=role,deadline=deadline)
            require(peer == dict(packet,role=peer_role))
        require(_local_floor(root,**verify)==local and _bytes(folder/FLOOR)==_pack(dict(identity,phase="committed")))
        return _digest(_bytes(folder/FLOOR))


def verify_live_catalog_floor(link,root,*, transaction, scope, opt_in):
    """Prove both roles still stand at exactly the same committed floor.

    This narrow pre-write comparison cannot follow journal advancement or
    authorize the next operation by itself. A current journal on one role
    and a copied old floor on the other cannot satisfy it.
    """
    from uuid import uuid4

    require(isinstance(root,Path) and opt_in==_MODE)
    uuid(transaction)
    folder = root/"card-journal"
    verify = {k:v for k,v in scope.items() if k!="quiesce"}
    with scope["quiesce"](),_slot_lock(folder):
        local = _local_floor(root,**verify)
        role,deadline = local["role"],scope["deadline"]
        peer_role = "portal" if role=="desktop" else "desktop"
        common = {k:v for k,v in local.items() if k!="role"}
        identity = dict(common,transaction=transaction)
        committed = _pack(dict(identity,phase="committed"))
        prepared = _pack(dict(identity,phase="prepared"))

        def present():
            require(_local_floor(root,**verify)==local and _bytes(folder/FLOOR)==committed
                    and _bytes(folder/_PREPARED)==prepared)

        present()
        challenge = str(uuid4())
        exchange = dict(identity,role=role,phase="admit",challenge=challenge,floor_sha256=_digest(committed))
        peer = _exchange(link,exchange,role=role,deadline=deadline)
        other = uuid(peer.get("challenge"))
        require(other!=challenge and peer==dict(exchange,role=peer_role,challenge=other))
        present()
        echoed = _exchange(link,dict(exchange,phase="echo",challenge=other),role=role,deadline=deadline)
        require(echoed==dict(exchange,phase="echo",role=peer_role))
        present()
        return _digest(committed)
