"""Role-owned Portal account commit coordination at the HAOS data boundary."""
from contextlib import nullcontext
import hmac
import json

from .access_policy import require
from .haos_account_store import HAOSAccountStore, APPLICATION_ID, SCHEMA_VERSION, _LAST_SIGN_IN, last_sign_in_table
from .storage import _slot_owned
from .haos_version_gate import HAOSVersionGate, VersionPointer

# Protected account state only. TEMP sessions and authentication rate counters
# are not authority. The digest never leaves a field value outside this app.
_TABLES = ("instance", "haos_installation", "groups", "publishers", "accounts",
           "account_authorization", "b12_credentials", "c13_invitations", "c18_emergency_stop")


def _digest(db, key):
    value = hmac.new(key, b"ltm-haos-account-version-v1\0", "sha256")
    for name in _TABLES + (("haos_last_sign_in",) if last_sign_in_table(db) else ()):
        value.update(name.encode("ascii") + b"\0")
        # Each protected table has a unique first-column key.
        for row in db.execute("SELECT * FROM " + name + " ORDER BY 1"):
            value.update(json.dumps(row, ensure_ascii=True, separators=(",", ":"),
                default=lambda data: {"sqlite_blob":bytes(data).hex()}).encode("ascii") + b"\n")
    return value.hexdigest()


def record_committed_sign_in(db, account_id, revision, stamp):
    """Called only inside the guarded auth success writer, not a browser route."""
    require(db.in_transaction and type(stamp) is int and 0 < stamp <= 253402300799)
    require(db.execute("SELECT auth_revision,enabled FROM accounts WHERE account_id=?",
                       (account_id,)).fetchone() == (revision,1))
    if not last_sign_in_table(db):
        db.execute(_LAST_SIGN_IN)
    db.execute("""INSERT INTO haos_last_sign_in VALUES(?,?,?)
        ON CONFLICT(account_id) DO UPDATE SET revision=excluded.revision,utc_stamp=excluded.utc_stamp
        WHERE excluded.revision>revision OR (excluded.revision=revision AND excluded.utc_stamp>=utc_stamp)""",
        (account_id,revision,stamp))


def forget_sign_in_on_reset(db, account_id):
    require(db.in_transaction)
    if last_sign_in_table(db):
        db.execute("DELETE FROM haos_last_sign_in WHERE account_id=?",(account_id,))


def read_current_sign_in(db, account_id, revision):
    if not last_sign_in_table(db):
        return None
    row = db.execute("SELECT utc_stamp FROM haos_last_sign_in WHERE account_id=? AND revision=?",
                     (account_id,revision)).fetchone()
    return row[0] if row is not None else None


def _pointer(db):
    row = db.execute("SELECT revision,digest_key FROM haos_account_version WHERE singleton=1").fetchone()
    require(row is not None and type(row[1]) is bytes and len(row[1]) == 32)
    value = VersionPointer("portal", row[0], _digest(db, row[1]))
    value.request_value()
    return value


def portal_account_pointer(store):
    require(type(store) is HAOSAccountStore)
    with store.open() as db:
        return _pointer(db)


def guarded_account_change(store, gate, *, read_desktop, action, deadline, preflight=None, _owned_db=None):
    """Serialize a single account change; no success before the external commit.

    read_desktop is the existing trusted peer-journal observation, not an
    account/browser value. action is a local service operation written to
    this exact transaction; it must not return a result before this returns.
    A crashed or ambiguous write leaves the independent marker held. There
    is deliberately no automatic release, repair, or retry.
    """
    require(type(store) is HAOSAccountStore and type(gate) is HAOSVersionGate
            and callable(read_desktop) and callable(action)
            and (preflight is None or callable(preflight)))
    gate.require_role("portal")

    def snapshot(db):
        peer = read_desktop()
        require(type(peer) is VersionPointer and peer.role == "desktop")
        return (peer, _pointer(db))

    if _owned_db is not None:
        # The account runtime already holds this exact slot on this thread.
        # Do not relax the interprocess lock or accept a secondary connection.
        require(_slot_owned(store.folder) and not _owned_db.in_transaction
                and _owned_db.execute("PRAGMA database_list").fetchone()[2] == str(store.path)
                and _owned_db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
                and _owned_db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION)
    with (store.open() if _owned_db is None else nullcontext(_owned_db)) as db:
        if preflight is not None:
            # Expected denials must not leave the independent marker held.
            # The action revalidates the same authority after acquiring it.
            db.execute("BEGIN IMMEDIATE")
            try:
                changes = db.total_changes
                preflight(db)
                require(db.in_transaction and db.total_changes == changes)
            finally:
                db.rollback()
        before = snapshot(db)
        gate.verify_current(lambda: snapshot(db), deadline=deadline)
        ticket = gate.begin_write(before, deadline=deadline)
        require(snapshot(db) == before)
        db.execute("BEGIN IMMEDIATE")
        try:
            require(_pointer(db) == before[1])
            result = action(db)
            require(db.in_transaction)
            db.execute("UPDATE haos_account_version SET revision=revision+1 WHERE singleton=1")
            committed = _pointer(db)
            require(committed.revision == before[1].revision+1)
            gate._live(deadline)
            db.commit()
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise
        after = snapshot(db)
        require(after == (before[0], committed))
        gate.finish_write(ticket, after, deadline=deadline)
        return result
