"""Private paired receipt export for the two acknowledged member cards."""

from .access_policy import require,uuid
from .assignment_inbox import _read_guard
from .card_assignments import _pack
from .card_delivery import MAX_SYNC
from .haos_card_delivery_transport import _frame
from .haos_card_journal import _negotiate_portal_card_journal
from .haos_card_provision import read_card_slot
from .haos_shared_card_intake import SharedCardIntake
from scripts.ltm2_fictional_next_group import open_fictional_acknowledged_group
from scripts.ltm2_fictional_pair_marker import _pointer

ACK_CATALOG_PROGRESS = b"LTM-CARD-CATPROG--1"


def receive_ack_catalog_progress(link,*,scope_for,registry,binding,credential_id,tls,witness_key,authorize,deadline):
    require(callable(scope_for) and callable(authorize) and authorize()==binding)
    account = uuid(_frame(link,b"U",36,deadline).decode("ascii"))
    scope = scope_for(account,deadline=deadline)
    require(callable(scope) and scope().account_id==account)
    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
    initial,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
        credential_id=credential_id,tls=tls,deadline=deadline)
    first = _frame(link,b"T",MAX_SYNC,deadline)
    second = _frame(link,b"G",MAX_SYNC,deadline)
    snapshot = _frame(link,b"O",MAX_SYNC,deadline)
    request = _frame(link,b"Q",MAX_SYNC,deadline)
    inbox = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,
        slot=slot,tls=tls,witness_key=witness_key,marker=initial,fixture_followup=True)
    sources = tuple(open_fictional_acknowledged_group(snapshot,first,second,inbox=inbox,
        live_scope=scope,connection=link,deadline=deadline,second=member)._source for member in (False,True))
    response,receipt = inbox._poll_acknowledged_catalog(request,connection=link,sources=sources,recheck=sources[0].check)
    committed = _read_guard(inbox.guard)
    require(initial._pair["portal"]==_pointer("portal",committed)
            and committed["state"]["revision"]==receipt["proof"]["guard_revision"]
            and committed["db_sha256"]==receipt["proof"]["guard_db_sha256"]
            and authorize()==binding and scope().account_id==account)
    _frame(link,b"E",MAX_SYNC,deadline,response)
    _frame(link,b"P",16384,deadline,_pack(committed))
    _frame(link,b"R",16384,deadline,_pack(receipt))
    _negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                  credential_id=credential_id,tls=tls,deadline=deadline)
    require(authorize()==binding)
