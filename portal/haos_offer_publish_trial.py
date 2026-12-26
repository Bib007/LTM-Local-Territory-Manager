"""Explicit isolated second-offer dispatch on the ordinary private card socket."""
from dataclasses import dataclass
from time import monotonic

from .access_policy import require,uuid
from .assignment_inbox import _read_guard
from .card_assignments import _pack
from .card_delivery import MAX_SYNC
from .haos_card_delivery_transport import _frame
from .haos_card_journal import _negotiate_portal_card_journal
from .haos_card_provision import read_card_slot
from .haos_shared_card_intake import SharedCardIntake
from .haos_shared_card_source import SharedCardSource
from scripts.ltm2_fictional_pair_marker import _pointer


CATALOG_GROUP_PUBLISH = b"LTM-CARD-CATPUBL--1"

CATALOG_GROUP_PROBE = b"LTM-CARD-CATPROB--1"


def serve_catalog_publication_probe(link,trial,*,registry,binding,credential_id,tls,authorize,deadline):
    """Match exact first floor without making a hold; optionally continue once."""
    import os
    from .haos_offer_expand import _OPT

    mode = _frame(link,b"M",1,deadline)
    available = (mode==b"3" and os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
                 and (os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1"
                              or os.environ.get("LTM_CATALOG_UNCLAIMED_ACK5_FIXTURE")=="1"))
    require((mode in (b"0",b"1",b"2") or available) and authorize()==binding)
    observed,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
        credential_id=credential_id,tls=tls,deadline=deadline)
    mark = _read_guard(registry.path.parent/".d21-guard.json")
    require(mark["status"]=="committed" and mark["state"]["watermark"]==5
            and observed._pair["portal"]==_pointer("portal",mark)
            and authorize()==binding)
    _frame(link,b"P",16384,deadline,_pack(mark))
    if mode==b"0":
        return
    if mode==b"2":
        require(_frame(link,b"A",1,deadline)==b"1")
        _negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                      credential_id=credential_id,tls=tls,deadline=deadline)
        return
    if available:
        offer = _frame(link,b"T",MAX_SYNC,deadline)
        proof = receipt_isolated_available_ack5(offer,registry=registry,binding=binding,
            credential_id=credential_id,tls=tls,link=link,marker=observed,witness_key=trial.witness_key,
            deadline=deadline,opt_in=_OPT)
        _frame(link,b"F",4096,deadline,proof)
    from .haos_peer_transport import _read

    require(bytes(_read(link,len(CATALOG_GROUP_PUBLISH),deadline))==CATALOG_GROUP_PUBLISH)
    trial.serve(link,registry=registry,binding=binding,credential_id=credential_id,tls=tls,
                authorize=authorize,deadline=deadline)
    _negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                  credential_id=credential_id,tls=tls,deadline=deadline)



@dataclass(frozen=True, repr=False)
class FictionalCatalogPublishTrial:
    scope_for: object
    witness_key: bytes

    def serve(self,link,*,registry,binding,credential_id,tls,authorize,deadline):
        require(callable(self.scope_for) and type(self.witness_key) is bytes and len(self.witness_key)==32
                and monotonic()<deadline and authorize()==binding)
        slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
        account = uuid(_frame(link,b"U",36,deadline).decode("ascii"))
        with self.scope_for(account,deadline) as scope:
            require(callable(scope) and scope().account_id==account)
            marker,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
                credential_id=credential_id,tls=tls,deadline=deadline)
            old_offer = _frame(link,b"T",MAX_SYNC,deadline)
            next_offer = _frame(link,b"G",MAX_SYNC,deadline)
            snapshot = _frame(link,b"O",MAX_SYNC,deadline)
            request = _frame(link,b"Q",MAX_SYNC,deadline)
            source = SharedCardSource.from_fixture_followup(snapshot,old_offer,next_offer,
                registry=registry,binding=binding,credential_id=credential_id,slot=slot,
                scope=scope(),acknowledged_only=False)
            inbox = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,
                slot=slot,tls=tls,witness_key=self.witness_key,marker=marker,fixture_followup=True)
            response,receipt = inbox.receive_shared_group(request,next_offer,connection=link,
                source=source,read_live_scope=scope,deadline=deadline)
            committed = _read_guard(inbox.guard)
            require(marker._pair["portal"]==_pointer("portal",committed)
                    and committed["state"]["revision"]==receipt["proof"]["guard_revision"]
                    and committed["db_sha256"]==receipt["proof"]["guard_db_sha256"]
                    and authorize()==binding and scope().account_id==account)
            _frame(link,b"E",MAX_SYNC,deadline,response)
            _frame(link,b"P",16384,deadline,_pack(committed))
            _frame(link,b"R",16384,deadline,_pack(receipt))


def receipt_isolated_available_ack5(offer, *, registry,binding,credential_id,tls,link,marker,
                                    witness_key,deadline,opt_in):
    """Observe the actual previously committed available reservation, not a guess from no loan."""
    import hmac
    from hashlib import sha256
    from .access_policy import emergency_stopped
    from .assignment_inbox import SyntheticInbox,_digest
    from .haos_card_activation import _authorize_portal
    from .haos_card_journal import _open_portal_card_snapshot
    from .haos_offer_expand import _OPT
    from .haos_shared_reservation import decode_shared_group_offer
    from scripts.ltm2_fictional_pair_marker import PairMarker

    require(opt_in==_OPT and type(marker) is PairMarker and marker._writer_role=="portal"
            and marker._pair is not None and type(witness_key) is bytes and len(witness_key)==32
            and monotonic()<deadline)
    group,batch = decode_shared_group_offer(offer,card_pair=binding)
    require((batch["from_sequence"],batch["to_sequence"])==(2,4))
    with _open_portal_card_snapshot(registry,binding) as (db,current):
        guard = current()
        state = guard["state"]
        require(guard["status"]=="committed" and state["watermark"]==5
                and state["desktop_stream"]==batch["stream_id"]
                and state["witness_key_sha256"]==sha256(witness_key).hexdigest()
                and marker._pair["portal"]==_pointer("portal",guard) and not emergency_stopped(db))
        _authorize_portal(db,link,tls=tls,registry=registry,binding=binding,credential_id=credential_id)
        receipts = tuple(db.execute("SELECT first_sequence,last_sequence,commit_id,batch_sha256 FROM d21_batches ORDER BY first_sequence"))
        require(tuple(r[:2] for r in receipts)==((1,1),(2,4),(5,5)) and receipts[1][3]==_digest(batch))
        for event in batch["events"]:
            require(SyntheticInbox._desktop_receipt(db,event["stream_sequence"])==
                    (event["event_id"],_digest(event),receipts[1][2]))
        require(db.execute("SELECT group_id FROM c64_shared_groups WHERE card_id=? AND generation=?",
                           (group.card_id,group.generation)).fetchone()==(group.group_id,)
                and db.execute("""SELECT handover_id,card_revision,projection_revision,state FROM c64_reservations
                    WHERE card_id=? AND generation=?""",(group.card_id,group.generation)).fetchone()==
                    (group.handover_id,group.card_revision,group.projection_revision,"digital_ready")
                and db.execute("""SELECT projection_revision,scope,active,generation_high_water FROM c16_projections
                    WHERE card_id=?""",(group.card_id,)).fetchone()==
                    (group.projection_revision,"digital_reservation",1,group.generation)
                and db.execute("SELECT 1 FROM c64_loans WHERE card_id=? AND active=1",(group.card_id,)).fetchone() is None)
        require(current()==guard and marker.participant("portal")("verify",None,guard) is True and monotonic()<deadline)
        value = dict(format="haos-ack5-available-predecessor-v1",pair=list(binding.identity()),
                     credential=credential_id,offer_sha256=sha256(offer).hexdigest(),pair_state=marker._pair,
                     commit_ids=[row[2] for row in receipts],disposition="digital_ready")
        return _pack(dict(proof=value,signature=hmac.digest(witness_key,_pack(value),"sha256").hex()))
