"""One exact forward catalog receipt, never a normal startup/writer grant."""
from contextlib import closing
import json
import os
import sqlite3

from .access_policy import require,uuid
from .assignment_inbox import _mark,_read_guard
from .card_assignments import _pack
from .haos_offer_activation import _stage_owned_bytes
from .haos_offer_activation_floor import FLOOR,_MODE,_local_floor
from .haos_offer_cutover import _bytes,_digest
from .haos_offer_reader_boot import _exchange
from .storage import _slot_lock
from scripts.ltm2_fictional_pair_marker import _pointer

_INTENT = ".catalog-forward-v2.intent.json"
_RECEIPT = ".catalog-forward-v2.receipt.json"


def _local_proof(root, role, owner, *, selected, other, stream, start, end, pointer):
    """Read the exact role journal; never take event bytes from the caller."""
    require(role in ("desktop","portal") and selected!=other)
    uuid(selected)
    uuid(other)
    if role=="desktop":
        from desktop_outbox import DesktopOutbox
        outbox = owner._desktop_outbox
        require(type(outbox) is DesktopOutbox and owner.root==root/"card-journal"/"workspace")
        db = outbox.db
        state = outbox.verify()
        require(_pointer(role,state)==pointer)
        cursor = db.execute("SELECT COALESCE(MAX(sequence),0) FROM main.d23_inbox").fetchone()[0]
        events = db.execute("SELECT envelope FROM main.d23_inbox ORDER BY sequence").fetchall()

        def view(card):
            row = db.execute("SELECT * FROM main.d20_cards WHERE card_id=?",(card,)).fetchone()
            require(row is not None)
            local, = db.execute("SELECT local_id FROM main.d20_cards WHERE card_id=?",(card,)).fetchone()
            return [list(row),owner.require("cards",local),owner.active_loan(local)]

        result = _material(cursor,events,view,selected,other,stream,start,end)
        require(outbox.verify()==state)
        return result

    from .haos_shared_card_intake import SharedCardIntake
    require(type(owner) is SharedCardIntake and owner._fixture_followup
            and owner.path.parent==root/"card-journal" and owner.portal_stream==stream)
    with closing(sqlite3.connect(owner.path.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        before = _mark(db)
        require(before==_read_guard(owner.guard) and _pointer(role,before)==pointer and before["status"]=="committed"
                and not os.path.lexists(owner.pending))
        cursor = db.execute("SELECT COALESCE(MAX(stream_sequence),0) FROM events WHERE stream_id=?",
                            (stream,)).fetchone()[0]
        events = db.execute("""SELECT o.envelope FROM events e JOIN c64_outbox o ON o.event_id=e.event_id
                            WHERE e.stream_id=? ORDER BY e.stream_sequence""",
                            (stream,)).fetchall()

        def view(card):
            offers = db.execute("SELECT * FROM c64_reservations WHERE card_id=?",(card,)).fetchall()
            groups = db.execute("SELECT * FROM c64_shared_groups WHERE card_id=?",(card,)).fetchall()
            loans = db.execute("SELECT * FROM c64_loans WHERE card_id=? ORDER BY loan_id",(card,)).fetchall()
            assignments = db.execute("SELECT * FROM assignments WHERE card_id=? ORDER BY loan_id",(card,)).fetchall()
            projection = db.execute("SELECT * FROM c16_projections WHERE card_id=?",(card,)).fetchall()
            card_row = db.execute("SELECT * FROM cards WHERE card_id=?",(card,)).fetchall()
            require(len(offers)==len(groups)==len(projection)==len(card_row)==1)
            return [[[dict(blob_sha256=_digest(value)) if type(value) is bytes else value for value in row]
                     for row in rows] for rows in (card_row,projection,offers,groups,loans,assignments)]

        return _material(cursor,events,view,selected,other,stream,start,end)


def _material(cursor, events, view, selected,other,stream,start,end):
    require(cursor==end and len(events)==end)
    decoded = []
    for sequence,(raw,) in enumerate(events,1):
        event = json.loads(raw)
        require(_pack(event)==(raw.encode() if type(raw) is str else raw) and event["stream_sequence"]==sequence
                and event["stream_id"]==stream
                and (sequence<=start or event["payload"]["card_id"]==selected))
        decoded.append(event)
    return dict(other=_digest(_pack(view(other))),selected=_digest(_pack(view(selected))),
                prefix=_digest(_pack(decoded[:start])),events=decoded[start:])


def catalog_forward_receipt(link,root,*, owner, scope, transaction, selected, other, sequence, advance):
    """Pin one lifecycle, then reconcile the exact suffix on both observed roles.

    The append-only intent freezes both roles' other-card views before the
    action. An interrupted finish can retry only byte-identical receipts.
    """
    require(type(advance) is bool and type(sequence) is int and sequence>0)
    uuid(transaction)
    base = root/"card-journal"
    verify = {k:v for k,v in scope.items() if k!="quiesce"}
    with scope["quiesce"](),_slot_lock(base):
        now = _local_floor(root,**verify)
        role,deadline = now["role"],scope["deadline"]
        peer_role = "portal" if role=="desktop" else "desktop"
        stable = {k:v for k,v in now.items() if k not in ("role","pointers")}
        floor = _pack(dict(stable,transaction=transaction,phase="committed",
                           pointers=json.loads(_bytes(base/FLOOR))["pointers"]))
        require(_bytes(base/FLOOR)==floor)
        original = json.loads(floor)["pointers"]
        meta = dict(format=_MODE,transaction=transaction,floor=_digest(floor),selected=selected,
                    other=other,sequence=sequence)
        end = sequence+2 if advance else sequence
        def observed():
            return _local_proof(root,role,owner,selected=selected,other=other,
                stream=scope["expected"]["portal_stream"],start=sequence,end=end,pointer=now["pointers"][role])
        proof = observed()
        if not advance:
            require(now["pointers"]==original and not os.path.lexists(base/_RECEIPT))
            leaf = dict(other=proof["other"],selected=proof["selected"],prefix=proof["prefix"])
            packet = dict(meta,role=role,leaf=leaf)
            peer = _exchange(link,packet,role=role,deadline=deadline)
            require(peer==dict(packet,role=peer_role,leaf=peer["leaf"])
                    and peer["leaf"].keys()==leaf.keys() and peer["leaf"]["prefix"]==leaf["prefix"]
                    and all(type(v) is str and len(v)==64 for v in peer["leaf"].values()))
            intent = _pack(dict(meta,leaves={role:leaf,peer_role:peer["leaf"]}))
            if not os.path.lexists(base/_INTENT):
                _stage_owned_bytes(base,_INTENT,intent)
            require(_bytes(base/_INTENT)==intent and _local_floor(root,**verify)==now and observed()==proof)
            durable = dict(meta,role=role,intent=_digest(intent))
            require(_exchange(link,durable,role=role,deadline=deadline)==dict(durable,role=peer_role))
            return _digest(intent)
        intent = _bytes(base/_INTENT)
        frozen = json.loads(intent)
        require(_pack(frozen)==intent and frozen==dict(meta,leaves=frozen["leaves"])
                and frozen["leaves"].keys()=={"desktop","portal"}
                and frozen["leaves"][role]["other"]==proof["other"]
                and frozen["leaves"][role]["prefix"]==frozen["leaves"][peer_role]["prefix"]==proof["prefix"]
                and frozen["leaves"][role]["selected"]!=proof["selected"]
                and all(now["pointers"][side]["revision"]>original[side]["revision"] for side in ("desktop","portal")))
        retain,returned = proof["events"]
        a,b = (e["payload"] for e in (retain,returned))
        require((retain["event_type"],returned["event_type"])==("digital.retain","digital.return")
                and a["loan_id"]==b["loan_id"] and a["generation"]==b["generation"]
                and a["next_cycle_revision"]==a["expected_cycle_revision"]+1==b["expected_cycle_revision"]
                and a["expected_loan_revision"]+1==b["expected_loan_revision"])
        packet = dict(meta,role=role,intent=_digest(intent),pointers=now["pointers"],
                      events=[_digest(_pack(e)) for e in proof["events"]])
        peer = _exchange(link,packet,role=role,deadline=deadline)
        require(peer==dict(packet,role=peer_role) and _local_floor(root,**verify)==now and observed()==proof)
        receipt = _pack({k:v for k,v in packet.items() if k!="role"})
        if not os.path.lexists(base/_RECEIPT):
            _stage_owned_bytes(base,_RECEIPT,receipt)
        require(_bytes(base/_RECEIPT)==receipt)
        durable = dict(meta,role=role,receipt=_digest(receipt))
        require(_exchange(link,durable,role=role,deadline=deadline)==dict(durable,role=peer_role)
                and _local_floor(root,**verify)==now and observed()==proof)
        return _digest(receipt)
