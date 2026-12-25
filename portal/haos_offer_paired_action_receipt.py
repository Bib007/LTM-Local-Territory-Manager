"""Family of exact per-action receipts after both real journals settle.

This is unmounted recovery code. A final receipt does not authorize another
operation or make the installed child slot writable.
"""
from contextlib import closing
import json
import os
import sqlite3

from .access_policy import require
from .assignment_inbox import _mark,_read_guard
from .card_assignments import _pack
from .haos_offer_action_successor import _ScopedSuccessor,verify_scoped_successor
from .haos_offer_activation import _stage_owned_bytes
from .haos_offer_activation_floor import _local_floor
from .haos_offer_cutover import _bytes,_digest
from .haos_offer_reader_boot import _exchange
from .storage import _slot_lock
from scripts.ltm2_fictional_pair_marker import _pointer


def action_pair_receipt(root,plan):
    require(type(plan) is _ScopedSuccessor)
    return root/"card-journal"/f".catalog-action-{plan.request_id}.paired.json"


def confirm_paired_action(link,root,*, scope, plan, sequence, desktop_store=None):
    """Both roles verify their own durable receipt, then pin one shared reply.

    Portal must already have recovered the exact C17 outcome. Desktop needs
    its independently verified imported D23 event, not the Portal's bytes.
    """
    require(type(plan) is _ScopedSuccessor and type(sequence) is int and sequence>0)
    folder = root/"card-journal"
    verify = {k:v for k,v in scope.items() if k!="quiesce"}
    with scope["quiesce"](),_slot_lock(folder):
        current = _local_floor(root,**verify)
        role,deadline = current["role"],scope["deadline"]
        other = "portal" if role=="desktop" else "desktop"
        require(plan.installation_id==current["pair"][1] and plan.epoch_id==current["pair"][2])
        plan_hash = _digest(_pack(plan.value()))
        intent_file = folder/f".catalog-action-{plan.request_id}.intent.json"
        outcome_file = folder/f".catalog-action-{plan.request_id}.outcome.json"

        def evidence():
            if role=="desktop":
                from desktop_outbox import DesktopOutbox

                require(desktop_store is not None and type(desktop_store._desktop_outbox) is DesktopOutbox
                        and desktop_store.root==folder/"workspace")
                outbox = desktop_store._desktop_outbox
                require(_pointer(role,outbox.verify())==current["pointers"][role])
                raw,event_id,record_hash = outbox.db.execute("""SELECT envelope,event_id,envelope_sha256
                    FROM main.d23_inbox WHERE sequence=?""",(sequence,)).fetchone()
                event = json.loads(raw)
                require(_pack(event).decode()==raw and _digest(_pack(event))==record_hash
                        and verify_scoped_successor(plan,event,stream=current["catalog"]["portal_stream"],
                                                   sequence=sequence)==event_id)
                return record_hash,None
            require(desktop_store is None)
            intent = _bytes(intent_file)
            reserved = json.loads(intent)
            require(_pack(reserved)==intent and reserved["action"]==plan.value())
            outcome = _bytes(outcome_file)
            result = json.loads(outcome)
            require(_pack(result)==outcome and result["intent"]==_digest(intent) and result["sequence"]==sequence
                    and result["portal"]["revision"]<=current["pointers"]["portal"]["revision"])
            from .storage import DB_NAME

            path = folder/DB_NAME
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                mark = _mark(db)
                require(mark["status"]=="committed" and mark==_read_guard(folder/".d21-guard.json")
                        and _pointer(role,mark)==current["pointers"][role]
                        and not os.path.lexists(folder/".d21-pending.json"))
                raw, = db.execute("""SELECT o.envelope FROM events e JOIN c64_outbox o ON o.event_id=e.event_id
                    WHERE e.stream_id=? AND e.stream_sequence=?""",
                    (current["catalog"]["portal_stream"],sequence)).fetchone()
                event = json.loads(raw)
                require(_pack(event)==(raw.encode() if type(raw) is str else raw)
                        and _digest(_pack(event))==result["event"])
                verify_scoped_successor(plan,event,stream=current["catalog"]["portal_stream"],sequence=sequence)
                table = {"digital.claim":"c64_receipts","digital.retain":"d22_action_receipts",
                         "digital.return":"c18_return_receipts"}[plan.kind]
                values = db.execute(f"""SELECT idempotency_key,payload_sha256,loan_id FROM {table}
                    WHERE account_id=? AND epoch_id=? AND request_id=? AND operation_id=?""",
                    (plan.account_id,plan.epoch_id,plan.request_id,plan.operation_id)).fetchone()
                require(values==(plan.idempotency_key,plan.request_sha256,event["payload"]["loan_id"]))
                db.rollback()
            return result["event"],_digest(outcome)

        event_hash,outcome_hash = evidence()
        packet = dict(format="catalog-action-pair-v2",phase="prepared",role=role,
            plan=plan_hash,event=event_hash,sequence=sequence,pointers=current["pointers"],outcome=outcome_hash)
        peer = _exchange(link,packet,role=role,deadline=deadline)
        shared = outcome_hash if role=="portal" else peer.get("outcome")
        require(type(shared) is str and len(shared)==64 and all(c in "0123456789abcdef" for c in shared)
                and peer==dict(packet,role=other,outcome=None if role=="portal" else shared)
                and _local_floor(root,**verify)==current and evidence()==(event_hash,outcome_hash))
        reply = _pack({**{k:v for k,v in packet.items() if k not in ("phase","role")},"outcome":shared})
        path = action_pair_receipt(root,plan)
        if not os.path.lexists(path):
            _stage_owned_bytes(folder,path.name,reply)
        require(_bytes(path)==reply)
        durable = dict(format="catalog-action-pair-v2",phase="durable",role=role,receipt=_digest(reply))
        require(_exchange(link,durable,role=role,deadline=deadline)==dict(durable,role=other)
                and _local_floor(root,**verify)==current and evidence()==(event_hash,outcome_hash))
        return _digest(reply)
