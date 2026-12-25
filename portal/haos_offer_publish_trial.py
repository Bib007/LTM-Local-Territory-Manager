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
    mode = _frame(link,b"M",1,deadline)
    require(mode in (b"0",b"1",b"2") and authorize()==binding)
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
