"""Private multi-card capability and staged, fail-closed slot-format floor.

No normal HAOS dispatcher or launcher invokes this module. The staged
descriptor is not written to the installed slot and never enables a new hold.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
from time import monotonic
from uuid import uuid4

from .access_policy import require, uuid
from .beta_data_version import _pointer as valid_pointer
from .card_assignments import _pack
from .contract_version import V2
from .haos_card_delivery_transport import _frame
from .haos_card_provision import read_card_slot
from .peer_pairing import Binding
from .storage import _private, _safe_ancestors
from scripts.ltm2_fictional_pair_marker import PairMarker, _pointer


VERSION = "haos-catalog-slot-v1"
STAGED_FILE = ".card-catalog-slot-v1.pending.json"
PAPER_STAGED_FILE = ".paper-catalog-floor-v1.pending.json"
_LIMIT = 3072
_ROLES = ("desktop","portal")
_SEAL = object()


@dataclass(frozen=True, repr=False)
class _CatalogCapability:
    seal: object
    identity: tuple
    desktop_stream: str
    portal_stream: str
    peer_pin: tuple
    desktop: tuple
    portal: tuple


def _checkpoint(marker, *, role, slot, binding, authorize, current, deadline):
    require(type(marker) is PairMarker and role in _ROLES and marker._writer_role == role
            and type(binding) is Binding and binding.checked().contract_version == V2
            and callable(authorize) and callable(current) and monotonic() < deadline
            and authorize() == binding and marker._pair is not None)
    value = current()
    state = value if role == "desktop" else value["state"]
    require(slot["role"] == role and (slot["desktop_id"],slot["portal_id"],slot["epoch_id"]) == binding.identity()[:3]
            and uuid(slot["desktop_stream"]) != uuid(slot["portal_stream"]))
    if role == "desktop":
        require((state["installation_id"],state["peer_id"],state["security_epoch_id"],state["contract_version"])
                    == binding.identity()
                and state["stream_id"] == slot["desktop_stream"] and state["stream_sequence"] in (4,5))
    else:
        require(all(state[key] == slot[key] for key in ("desktop_id","portal_id","epoch_id",
                    "desktop_stream","portal_stream","witness_key_sha256"))
                and state["watermark"] in (4,5))
    observed = _pointer(role,value)
    require(observed == marker._pair[role] and marker.participant(role)("verify",None,value) is True
            and authorize() == binding and current() == value and monotonic() < deadline)
    pair = {side:marker._pair[side].copy() for side in _ROLES}
    require(all(valid_pointer(item) for item in pair.values()))
    return dict(format=VERSION,pair=list(binding.identity()),pins=[binding.desktop_pin,binding.portal_pin],
                streams=[slot["desktop_stream"],slot["portal_stream"]],checkpoint=pair)


def agree_readonly_catalog(link, *, role, slot, binding, marker, authorize, current, deadline):
    """Match both implementations on the same live authenticated card channel."""
    require(role in _ROLES)
    options = dict(role=role,slot=slot,binding=binding,authorize=authorize,current=current,deadline=deadline)
    expected = _checkpoint(marker,**options)
    if role == "desktop":
        challenge = str(uuid4())
        _frame(link,b"C",_LIMIT,deadline,_pack(dict(expected,challenge=challenge)))
        require(_frame(link,b"C",_LIMIT,deadline) == _pack(dict(expected,agreed=challenge)))
    else:
        raw = _frame(link,b"C",_LIMIT,deadline)
        request = json.loads(raw)
        require(type(request) is dict and _pack(request) == raw)
        challenge = uuid(request.pop("challenge",None))
        require(request == expected)
        _frame(link,b"C",_LIMIT,deadline,_pack(dict(expected,agreed=challenge)))
    require(_checkpoint(marker,**options) == expected)
    pair = expected["checkpoint"]
    return _CatalogCapability(_SEAL,binding.identity(),*expected["streams"],
        tuple(expected["pins"]),(pair["desktop"]["revision"],pair["desktop"]["digest"]),
        (pair["portal"]["revision"],pair["portal"]["digest"]))


def _verified_descriptor(folder, *, role, binding, capability, marker, authorize, current, deadline):
    require(type(capability) is _CatalogCapability and capability.seal is _SEAL
            and capability.identity == binding.identity()
            and capability.peer_pin == (binding.desktop_pin,binding.portal_pin))
    slot = read_card_slot(folder,role=role,binding=binding)
    expected = _checkpoint(marker,role=role,slot=slot,binding=binding,authorize=authorize,
                           current=current,deadline=deadline)
    require(tuple(expected["streams"]) == (capability.desktop_stream,capability.portal_stream))
    for side in _ROLES:
        revision,digest = getattr(capability,side)
        require(expected["checkpoint"][side] == {"revision":revision,"digest":digest})
    # Legacy code insists on an exact old set of slot fields. It cannot
    # interpret the new descriptor as approval for the old single-card path.
    return dict(slot,format=VERSION,checkpoint=expected["checkpoint"],publication="disabled")


def _stage_owned_bytes(folder, filename, raw):
    _safe_ancestors(folder)
    _private(folder,directory=True)
    fd = os.open(folder/filename,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as target:
        target.write(raw)
        target.flush()
        os.fsync(target.fileno())
    fd = os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def prepare_catalog_slot_floor(folder, **scope):
    """Stage only; never replace the installed legacy slot or issue a hold."""
    expected = _verified_descriptor(folder,**scope)
    _stage_owned_bytes(folder,STAGED_FILE,_pack(expected))
    return read_prepared_catalog_slot_floor(folder,**scope)


def read_prepared_catalog_slot_floor(folder, **scope):
    """Refuse a stale, partial, substituted or unverified candidate."""
    require(isinstance(folder,Path))
    expected = _verified_descriptor(folder,**scope)
    path = folder/STAGED_FILE
    _private(path)
    fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as source:
        raw = source.read(_LIMIT+1)
    require(0 < len(raw) <= _LIMIT and raw == _pack(expected))
    return expected


def _paper_floor_descriptor(root, scope):
    from haos_normal_desktop_issue import _card_hold_name, _read_card_sidecar, _PAPER_HOLDS_V1

    require(scope["role"] == "desktop")
    slot = read_prepared_catalog_slot_floor(root/"card-journal",**scope)
    keys = {"card_id","handoff_id"}
    old = _read_card_sidecar(root,"paper-handoff.json",keys)
    require(old is not None)
    copied = _read_card_sidecar(root/_PAPER_HOLDS_V1,_card_hold_name(old["card_id"]),keys)
    require(copied == old)
    # A previous Desktop refuses the new schema at its paper hold check,
    # including for a card not known in its restored working copy.
    return dict(format="haos-paper-hold-floor-v1",legacy_hold=old,checkpoint=slot["checkpoint"],
                paper_writes="disabled",publication="disabled")


def prepare_legacy_paper_floor(root, **desktop_scope):
    """Stage an old-reader discriminator using an exact retained fence copy."""
    expected = _paper_floor_descriptor(root,desktop_scope)
    _stage_owned_bytes(root,PAPER_STAGED_FILE,_pack(expected))
    return read_prepared_legacy_paper_floor(root,**desktop_scope)


def read_prepared_legacy_paper_floor(root, **desktop_scope):
    """The staged file itself never changes the ordinary paper hold."""
    expected = _paper_floor_descriptor(root,desktop_scope)
    path = root/PAPER_STAGED_FILE
    _private(path)
    fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as source:
        raw = source.read(_LIMIT+1)
    require(0 < len(raw) <= _LIMIT and raw == _pack(expected))
    return expected
