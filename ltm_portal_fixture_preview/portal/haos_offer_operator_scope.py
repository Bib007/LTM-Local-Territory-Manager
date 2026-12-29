"""One bounded operator-approved browser action family on a verified child."""
from dataclasses import dataclass
from time import time
import os

from .access_policy import require,uuid
from .card_assignments import _pack
from .haos_offer_activation import _stage_owned_bytes
from .haos_offer_child_boot import checked_child_slot
from .haos_offer_cutover import _bytes
from .haos_offer_reader_boot import _exchange
from .storage import _slot_lock

_SEAL = object()
_FORMAT = "catalog-operator-scope-v3"


@dataclass(frozen=True, repr=False)
class _OperatorSetup:
    seal: object
    raw: bytes

    def value(self):
        import json
        require(self.seal is _SEAL)
        item = json.loads(self.raw)
        require(_pack(item)==self.raw)
        return item


def _check(value,local,child):
    require(type(value) is dict and value.keys()=={"format","lineage","pointers","account_id","publisher_id",
        "group_id","auth_revision","card_id","generation","operations","issued","expires"}
        and value["format"]==_FORMAT and value["lineage"]==local["lineage"] and value["pointers"]==local["pointers"]
        and all(uuid(value[key])==value[key] for key in ("account_id","publisher_id","group_id","card_id"))
        and type(value["auth_revision"]) is int and value["auth_revision"]>0
        and type(value["generation"]) is int and value["generation"]>0
        and value["card_id"]==child["selected" if "parent" in child else "other"]
        and type(value["operations"]) is list and value["operations"] in (["loans.retain"],["loans.return"],
                                                                         ["loans.retain","loans.return"])
        and type(value["issued"]) is int and type(value["expires"]) is int
        and value["issued"]<=int(time())<value["expires"]<=value["issued"]+90)


def approve_operator_writer_scope(root,*, card_store,profile,accounts,token,approvals,publisher_id,gate,
                                  portal_pointer,card_id,operations,scope,previous=None):
    """Existing Desktop operator permissions plus verified hold and V1 approval."""
    from desktop_outbox import DesktopOutbox
    from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_card_hold_name,_read_card_sidecar
    from haos_publisher_approvals import DesktopPublisherApprovals

    require(scope["role"]=="desktop" and type(approvals) is DesktopPublisherApprovals
            and approvals.root==root and type(card_store._desktop_outbox) is DesktopOutbox
            and card_store.root==root/"card-journal"/"workspace")
    with approvals.checked_live_card_target(profile,accounts,token,publisher_id=publisher_id,
            gate=gate,portal_pointer=portal_pointer,deadline=scope["deadline"]) as (access,verify):
        with scope["quiesce"](),_slot_lock(root/"card-journal"):
            _,local,child = checked_child_slot(root,scope)
            outbox = card_store._desktop_outbox
            outbox.verify()
            local_card,generation = outbox.db.execute("""SELECT c.local_id,t.generation FROM main.d20_cards c JOIN main.d20_targeted_recipients t USING(card_id)
                WHERE card_id=? AND ownership='reserved'""",(card_id,)).fetchone()
            fence = _read_card_sidecar(root/_PAPER_HOLDS_V1,_card_hold_name(local_card),{"card_id","handoff_id"})
            require(fence is not None and fence["card_id"]==local_card
                    and profile.require("cards",local_card).get("haos_portal_hold")==fence["handoff_id"])
            verify()
            issued = int(time())
            value = dict(format=_FORMAT,lineage=local["lineage"],pointers=local["pointers"],
                account_id=access.account_id,publisher_id=access.publisher_id,group_id=access.group_id,
                auth_revision=access.revision,card_id=card_id,generation=generation,operations=list(operations),
                issued=issued,expires=issued+90)
            if previous is not None:
                # The original operator's still-live authority is rechecked
                # above, not reapproved. Carry only the exact old scope and
                # expiry over its one real receipted successor.
                require(type(previous) is _OperatorSetup and "parent" in child)
                prior = previous.value()
                require(prior["lineage"]==child["parent"]
                        and _bytes(_path(root/"card-journal",prior["lineage"]))==previous.raw
                        and all(prior[k]==value[k] for k in ("account_id","publisher_id","group_id",
                            "auth_revision","card_id","generation","operations"))
                        and all(local["pointers"][role]["revision"]>prior["pointers"][role]["revision"]
                                for role in ("desktop","portal")))
                value.update(issued=prior["issued"],expires=prior["expires"])
            else:
                require("parent" not in child)
            _check(value,local,child)
            return _OperatorSetup(_SEAL,_pack(value))


def pair_operator_writer_scope(link,root,*,scope,approval=None):
    """Only the live paired Desktop may supply a prior operator approval."""
    from .haos_card_delivery_transport import _frame
    import json

    folder = root/"card-journal"
    with scope["quiesce"](),_slot_lock(folder):
        slot,local,child = checked_child_slot(root,scope)
        role,deadline = local["role"],scope["deadline"]
        peer = "portal" if role=="desktop" else "desktop"
        require((role=="desktop" and type(approval) is _OperatorSetup)
                or (role=="portal" and approval is None))
        if role=="desktop":
            raw = approval.raw
            _check(approval.value(),local,child)
            _frame(link,b"K",3072,deadline,raw)
        else:
            raw = _frame(link,b"K",3072,deadline)
            _check(json.loads(raw),local,child)
            require(_pack(json.loads(raw))==raw)
        path = _path(folder,local["lineage"])
        if not os.path.lexists(path):
            _stage_owned_bytes(folder,path.name,raw)
        require(_bytes(path)==raw and checked_child_slot(root,scope)==(slot,local,child))
        value = dict(format=_FORMAT,role=role,approved=json.loads(raw))
        require(_exchange(link,value,role=role,deadline=deadline)==dict(value,role=peer))
        return _OperatorSetup(_SEAL,raw)


def _path(folder,lineage):
    return folder/f".catalog-operator-{lineage[:16]}.json"


def checked_operator_setup(root,local,child,setup):
    require(type(setup) is _OperatorSetup and _bytes(_path(root/"card-journal",local["lineage"]))==setup.raw)
    value = setup.value()
    _check(value,local,child)
    return value
