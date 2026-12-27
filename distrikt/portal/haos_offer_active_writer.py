"""One explicitly provisioned retain at an exact isolated child checkpoint."""
from contextlib import contextmanager,closing
import json
import os
import sqlite3
from uuid import uuid4

from .access_policy import require,uuid
from .assignment_inbox import _mark,_read_guard
from .card_assignments import _pack
from .haos_offer_activation import _stage_owned_bytes
from .haos_offer_active_writer_support import guarded_action_identity
from .haos_offer_child_boot import checked_child_slot
from .haos_offer_child_reconnect import checked_reconnect
from .haos_offer_cutover import _bytes,_digest
from .haos_offer_reader_boot import _exchange
from .storage import _slot_lock
from scripts.ltm2_fictional_pair_marker import _pointer

_OPT_IN = "fictional-single-retain-v3"
_ACTIVE = ".catalog-active-writer-v3.json"
_PREPARED = ".catalog-active-writer-v3.prepared.json"
_USED = ".catalog-active-writer-v3.used.json"
_SEAL = object()


def _file(plan,name):
    suffix = plan["namespace"]
    return name if not suffix else name[:-5]+"-"+suffix+".json"


def _descriptor(root,scope,settled,action):
    slot,role_data,child = checked_child_slot(root,scope)
    reconnect = checked_reconnect(root,local=role_data,child=child,plan=settled)
    from .haos_offer_operator_scope import _OperatorSetup,checked_operator_setup

    successor = "parent" in child
    writer_scope = checked_operator_setup(root,role_data,child,action) if type(action) is _OperatorSetup else None
    expected = None if writer_scope is not None else guarded_action_identity(action)
    if expected is not None:
        require(expected["card_id"]==child["selected" if successor else "other"]
                and expected["operation"]==("loans.return" if successor else "loans.retain"))
    plan = dict(format=_OPT_IN,publication="disabled",writer="operator-one-action" if writer_scope else (
                    "one-return" if successor else "one-retain"),
                namespace=role_data["lineage"][:16] if successor else "",checkpoint=role_data["pointers"],
                lineage=role_data["lineage"],reconnect=_digest(_pack(reconnect)),action=expected,scope=writer_scope)
    return slot,role_data,plan


def install_active_writer(link,root,*,scope,settled,action,opt_in):
    """Both independently checked roles install exact immutable writer mode."""
    require(opt_in==_OPT_IN)
    folder = root/"card-journal"
    with scope["quiesce"](),_slot_lock(folder):
        slot,local,plan = _descriptor(root,scope,settled,action)
        role,deadline = local["role"],scope["deadline"]
        peer = "portal" if role=="desktop" else "desktop"
        require(not os.path.lexists(folder/_file(plan,_USED)))
        for filename,phase in ((_PREPARED,"prepared"),(_ACTIVE,"installed")):
            raw = _pack(dict(plan,phase=phase))
            if not os.path.lexists(folder/_file(plan,filename)):
                _stage_owned_bytes(folder,_file(plan,filename),raw)
            require(_bytes(folder/_file(plan,filename))==raw)
            packet = dict(plan,role=role,phase=phase)
            require(_exchange(link,packet,role=role,deadline=deadline)==dict(packet,role=peer)
                    and _descriptor(root,scope,settled,action)==(slot,local,plan))
        return _digest(_bytes(folder/_file(plan,_ACTIVE)))


class _ActiveWriterGrant:
    def __init__(self,seal,root,scope,slot,plan,connection):
        require(seal is _SEAL)
        self.root,self.scope,self.slot,self.plan,self.connection = root,scope.copy(),slot.copy(),plan,connection
        self.consumed = False
        self.action = None

    def _installed(self):
        path = self.root/"card-journal"
        require(_bytes(path/_file(self.plan,_ACTIVE))==_pack(dict(self.plan,phase="installed"))
                and _bytes(path/_file(self.plan,_PREPARED))==_pack(dict(self.plan,phase="prepared")))

    def verify_constructor(self, *, slot, binding, marker):
        require(self.scope["role"]=="portal" and self.scope["binding"]==binding
                and self.scope["marker"] is marker and self.slot==slot and not self.consumed)
        self._installed()

    def reserve(self,evidence,session,connection):
        from time import time

        selected = guarded_action_identity(evidence)
        require(self.scope["role"]=="portal" and connection is self.connection and not self.consumed
                and (session.account_id,session.publisher_id,session.auth_revision)==
                    tuple(selected[key] for key in ("account_id","publisher_id","auth_revision")))
        permitted = self.plan["scope"]
        if permitted is None:
            require(selected==self.plan["action"])
        else:
            require(permitted["issued"]<=int(time())<permitted["expires"]
                    and selected["operation"] in permitted["operations"]
                    and all(selected[key]==permitted[key] for key in ("account_id","publisher_id",
                                                                    "auth_revision","card_id","generation")))
        root = self.root/"card-journal"
        with _slot_lock(root):
            self._installed()
            slot,current,_ = checked_child_slot(self.root,self.scope)
            require(slot==self.slot and current["pointers"]==self.plan["checkpoint"])
            from .storage import DB_NAME

            with closing(sqlite3.connect((root/DB_NAME).as_uri()+"?mode=ro",uri=True)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                mark = _mark(db)
                require(mark==_read_guard(root/".d21-guard.json")
                        and _pointer("portal",mark)==current["pointers"]["portal"]
                        and db.execute("""SELECT 1 FROM c64_loans WHERE loan_id=? AND card_id=?
                            AND generation=? AND account_id=? AND publisher_id=? AND active=1
                            AND loan_revision=? AND cycle_revision=?""",tuple(selected[key] for key in
                            ("loan_id","card_id","generation","account_id","publisher_id","loan_revision",
                             "cycle_revision"))).fetchone()==(1,))
            _stage_owned_bytes(root,_file(self.plan,_USED),_pack(dict(self.plan,selected_action=selected)))
            self.action = selected
            self.consumed = True

    def reserve_poll(self,request,source):
        """One exact poll can be retried if the first response was interrupted."""
        root = self.root/"card-journal"
        path = root/_file(self.plan,".catalog-active-writer-v3.poll.json")
        raw = _pack(dict(format=_OPT_IN,action=self.action["request_id"],request=_digest(request)))
        with _slot_lock(root):
            if not os.path.lexists(path):
                self.check_reserved(source)
                _stage_owned_bytes(root,path.name,raw)
            require(_bytes(path)==raw)
            self.check_reserved(source,allow_poll=True)

    def check_reserved(self,source,*,allow_poll=False):
        """Check exact successor or exact original guard while standard D21 writes."""
        root = self.root/"card-journal"
        self._installed()
        require(self.consumed and _bytes(root/_file(self.plan,_USED))==_pack(dict(self.plan,selected_action=self.action)))
        require(_pointer("desktop",source.snapshot["state"])==self.plan["checkpoint"]["desktop"])
        mark = _read_guard(root/".d21-guard.json")
        old = self.plan["checkpoint"]["portal"]
        if mark["status"]=="pending":
            require(_pointer("portal",mark["previous"])==old)
            return
        if _pointer("portal",mark)==old:
            return
        from .storage import DB_NAME
        path = root/DB_NAME
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            action = self.action
            table,kind_check = (("d22_action_receipts","AND kind='digital.retain'") if
                action["operation"]=="loans.retain" else ("c18_return_receipts",""))
            require(mark==_mark(db) and mark["state"]["revision"] in ((old["revision"]+1,old["revision"]+2)
                                                       if allow_poll else (old["revision"]+1,))
                    and db.execute(f"""SELECT 1 FROM {table}
                        WHERE account_id=? AND request_id=? AND operation_id=? AND payload_sha256=?
                          AND loan_id=? {kind_check}""",
                        (action["account_id"],action["request_id"],action["operation_id"],
                         action["body_sha256"],action["loan_id"])).fetchone()==(1,))


@contextmanager
def open_active_writer(link,root,*,scope,settled,action,opt_in):
    require(opt_in==_OPT_IN)
    folder = root/"card-journal"
    with scope["quiesce"](),_slot_lock(folder):
        slot,local,plan = _descriptor(root,scope,settled,action)
        role,deadline = local["role"],scope["deadline"]
        peer = "portal" if role=="desktop" else "desktop"
        grant = _ActiveWriterGrant(_SEAL,root,scope,slot,plan,link)
        def verify():
            grant._installed()
            require(not os.path.lexists(folder/_file(plan,_USED)) and _descriptor(root,scope,settled,action)==(slot,local,plan))
        verify()
        challenge = str(uuid4())
        packet = dict(plan,role=role,phase="admit",challenge=challenge)
        response = _exchange(link,packet,role=role,deadline=deadline)
        other = uuid(response.get("challenge"))
        require(other!=challenge and response==dict(packet,role=peer,challenge=other))
        require(_exchange(link,dict(packet,phase="ack",challenge=other),role=role,deadline=deadline)
                ==dict(packet,role=peer,phase="ack"))
        verify()
        yield grant
