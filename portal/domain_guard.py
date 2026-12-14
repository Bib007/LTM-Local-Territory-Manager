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
        scope = getattr(_local,"scope",None)
        require(db.in_transaction and scope is not None and scope[0] is db)


@contextmanager
def _verified_scope(db, guard, pending, old, commit_id=None):
    """Private dispatcher seam; caller holds the shared slot writer lock.

    Revalidate the exact database and sidecars inside BEGIN IMMEDIATE.
    No token from a remote request can open this scope.
    """
    from .access_policy import require
    from .assignment_inbox import _mark, _read_guard
    main = next(row[2] for row in db.execute("PRAGMA database_list") if row[1] == "main")
    require(db.in_transaction and getattr(_local,"scope",None) is None
            and Path(main).parent == guard.parent == pending.parent
            and old.get("status") == "committed" and old == _mark(db))
    if commit_id is None:
        require(not os.path.lexists(pending) and _read_guard(guard) == old)
    else:
        require(_read_guard(pending) == {"status":"pending","next_commit_id":commit_id}
                and _read_guard(guard) == {"status":"pending","previous":old,"next_commit_id":commit_id})
    _local.scope = (db,commit_id)
    try:
        yield
    finally:
        _local.scope = None
