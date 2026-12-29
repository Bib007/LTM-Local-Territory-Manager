"""D21 transaction-local C-domain fence, not application authorization."""
from contextlib import contextmanager
from pathlib import Path
import os
import threading

_local = threading.local()


def marked(db):
    if db.execute("PRAGMA user_version").fetchone()[0] >= 19:
        if db.execute("SELECT 1 FROM d21_state LIMIT 1").fetchone() is not None:
            return True
    main = next((row[2] for row in db.execute("PRAGMA database_list") if row[1] == "main"),"")
    return bool(main and any(os.path.lexists(Path(main).with_name(name))
                            for name in (".d21-guard.json",".d21-pending.json")))


def require_domain(db):
    from .access_policy import require
    if marked(db):
        from .storage import _slot_owned
        scope = getattr(_local,"scope",None)
        require(db.in_transaction and scope is not None and scope[0] is db
                and _slot_owned(scope[1]))


def require_sync_domain(db):
    from .access_policy import require
    require(marked(db))
    require_domain(db)
    require(getattr(_local,"scope",None)[2] is True)


def _owned_reviewed_card_action(inbox, connection, source, commit_id):
    from .haos_card_delivery_transport import _ExactTransferAppendSource, _TransferFenceSource
    from .haos_peer_transport import CommittedGroupRemap, VerifiedGroupIntent

    pin = inbox._reviewed_card_action.get()
    if (connection is None or type(pin) is not tuple or len(pin) != 3
            or pin[1] is not source or pin[2] is not connection):
        return False
    if pin[0] == "append_target":
        if type(source) is not _ExactTransferAppendSource or commit_id is None:
            return False
        append = inbox._transfer_disabled_snapshot.get()
        return (type(source._intent) is CommittedGroupRemap and append is not None
                and append[0] is source._intent and append[1] is source.event)
    if type(source) is not _TransferFenceSource:
        return False
    if pin[0] in ("fence","read"):
        return type(source._intent) is VerifiedGroupIntent and (pin[0]=="fence" or commit_id is None)
    if pin[0] in ("stage","read_stage","read_target"):
        return type(source._intent) is CommittedGroupRemap and (pin[0]=="stage" or commit_id is None)
    return False


@contextmanager
def _verified_scope(db, inbox, connection, source, window, original, old, commit_id=None):
    """Private dispatcher seam; no caller-provided capability or callback.

    The exact database, writer lock, local guard, TLS binding and original
    witness must all agree inside BEGIN IMMEDIATE. No adapter/connection is
    exposed by the dispatcher. Trust boundary is the local Python process.
    """
    from .access_policy import require
    from .assignment_inbox import SyntheticInbox, _mark, _read_guard
    from .storage import _slot_owned
    if type(inbox) is not SyntheticInbox:
        from .haos_shared_card_intake import SharedCardIntake
        from .haos_shared_card_source import SharedCardSource

        from .haos_congregation_intake import CongregationCardIntake,CongregationCardSource
        from .haos_congregation_browser_read import _CongregationClaimInbox

        if type(inbox) is CongregationCardIntake:
            context = inbox._common.get()
            require(connection is not None and type(source) is CongregationCardSource
                    and not source.acknowledged and context is not None
                    and context[0] is source and context[1] is connection and commit_id is not None)
        elif type(inbox) is _CongregationClaimInbox:
            context = inbox._member.get()
            require(connection is not None and type(source) is CongregationCardSource
                    and source.acknowledged and context is not None
                    and context[0] is source and context[3] is connection
                    and context[4] == ("mine" if commit_id is None else "claim"))
        elif type(inbox) is SharedCardIntake:
            context = inbox._shared_context.get()
            action = inbox._normal_card_action.get()
            require(connection is not None and type(source) is SharedCardSource
                    and context is not None and context[0] is source and inbox._incoming_offer.get() is None
                    and ((commit_id is None and action in ("available","mine"))
                         or (commit_id is not None and (action in (None,"claim")
                             or (action in ("return","retain") and inbox._allow_browser_return)))))
        else:
            from .haos_targeted_intake import _CongregationIntake

            # The normal app may use this transaction only for its private,
            # recipient-bound operations or the exact terminal return poll.
            # No general local domain or offline path.
            require(type(inbox) is _CongregationIntake and connection is not None
                    and (inbox._incoming_offer.get() is not None
                         or inbox._normal_card_action.get() in ("available", "mine", "claim", "detail", "s12", "return", "retain")
                         # Only closed normal congregation actions may enter.
                         # The dedicated trusted adapter pins the source after
                         # verifying the live V1 request and signed V2 pair.
                         or ((view := inbox._normal_congregation_view.get()) is not None
                             and view[1] is source
                             and ((commit_id is None and view[0] in (
                                 "group_mine", "congregation_statistics", "publisher_proposal_read"))
                                  or (commit_id is not None and view[0] == "publisher_proposal_write")))
                         or _owned_reviewed_card_action(inbox,connection,source,commit_id)
                         or (commit_id is not None and (inbox._return_check.get() is not None
                             or inbox._first_account.get() is not None))))
    main = next(row[2] for row in db.execute("PRAGMA database_list") if row[1] == "main")
    guard,pending = inbox.guard,inbox.pending
    require(db.in_transaction and getattr(_local,"scope",None) is None
            and Path(main) == inbox.path and _slot_owned(inbox.path.parent)
            and old.get("status") == "committed" and old == _mark(db))
    def guard_check():
        require(db.in_transaction and _slot_owned(inbox.path.parent))
        if commit_id is None:
            require(not os.path.lexists(pending) and _read_guard(guard) == old)
        else:
            require(_read_guard(pending) == {"status":"pending","next_commit_id":commit_id}
                    and _read_guard(guard) == {"status":"pending","previous":old,"next_commit_id":commit_id})
    guard_check()
    inbox._domain_transport(db,connection,source)
    inbox._proof(source,window)
    require(inbox.clock() < original and old == _mark(db))
    _local.scope = (db,inbox.path.parent,connection is not None)
    try:
        yield
        guard_check()
    finally:
        _local.scope = None


def _catalog_query_only(db):
    """True only for a verified OS-read-only catalog worker's own connection."""
    return getattr(_local,"catalog_reader",None) is db


@contextmanager
def _verified_catalog_reader(db, worker):
    """Isolated read-only scope; never supplies sync or write authority."""
    from .access_policy import require
    from .haos_offer_own_read import _CatalogOwnRead
    from .storage import _slot_owned

    require(type(worker) is _CatalogOwnRead and _slot_owned(worker.path.parent)
            and db.in_transaction and db.execute("PRAGMA query_only").fetchone()==(1,)
            and getattr(_local,"scope",None) is None)
    attached = {name:filename for _,name,filename in db.execute("PRAGMA database_list")}
    require(attached=={"main":str(worker.path)})
    old = worker._checked_db(db)
    _local.scope = (db,worker.path.parent,False)
    _local.catalog_reader = db
    try:
        yield
        require(worker._checked_db(db)==old)
    finally:
        _local.catalog_reader = None
        _local.scope = None
