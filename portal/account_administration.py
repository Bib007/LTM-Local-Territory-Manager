"""B10 internal account state machine, not a browser or transport endpoint.

All commands require a trusted server verifier of the EXACT command and current
installation/epoch. Never construct authority from browser role, session, JSON,
a boolean in an event or an unverified snapshot. No verifier is installed here.
Call inside the inbox/domain transaction; the caller owns commit and ACK.
"""
import sqlite3
from dataclasses import dataclass

from .access_policy import (
    AccessDenied, Authorization, Freshness, ROLES, positive, require, uuid,
)

MAX_REVISION = 2**63 - 1


@dataclass(frozen=True)
class AccountCommand:
    action: str
    account_id: str
    publisher_id: str
    expected_revision: int
    revision: int
    role: str | None = None
    group_id: str | None = None
    enabled: bool | None = None
    reason: str | None = None


@dataclass(frozen=True)
class AccountState:
    account_id: str
    publisher_id: str
    revision: int
    enabled: bool
    role: str | None
    group_id: str | None
    state: str
    local_deny: bool


class AccountAdministration:
    """Only account authority; compose with B09's other adapters later.

    verify_desktop(command, installation_id, epoch_id) must authenticate the
    Desktop administrative decision (including explicit reactivation), not
    simply assert a portal session has administrator role.
    verify_local has the separate local emergency-control authority.
    Both must be read-only and bound to the exact command, in this transaction.
    freshness_for(state, installation_id, epoch_id) must read current verified
    A04 challenge/watermark/clock/guard evidence bound to this exact account
    state. B10 cannot establish freshness; no callback means no authorization.
    """

    def __init__(self, connection, *, verify_desktop=None, verify_local=None,
                 freshness_for=None):
        self._db = connection
        self._verify_desktop = verify_desktop
        self._verify_local = verify_local
        self._freshness_for = freshness_for

    def _instance(self):
        require(self._db.in_transaction)
        rows = self._db.execute("SELECT installation_id,epoch_id,ib_enabled FROM instance").fetchall()
        require(len(rows) == 1 and rows[0][2] == 0)
        return uuid(rows[0][0]), uuid(rows[0][1])

    def state(self, account_id):
        """Current persisted state, not permission to authenticate."""
        self._instance()
        uuid(account_id)
        row = self._db.execute("""SELECT a.account_id,a.publisher_id,a.auth_revision,a.enabled,
            m.role,m.group_id,m.state,m.local_deny,p.group_id
            FROM accounts a JOIN account_authorization m ON m.account_id=a.account_id
            JOIN publishers p ON p.publisher_id=a.publisher_id
            WHERE a.account_id=?""", (account_id,)).fetchone()
        if row is None:
            return None
        # A separate group projection must never silently change account scope.
        require(row[5] is None or row[5] == row[8])
        require(bool(row[3]) == (row[6] == "active" and not row[7]))
        return AccountState(*row[:3], bool(row[3]), *row[4:7], bool(row[7]))

    def authorization(self, account_id):
        """B09 Authorization provider. No cached evidence or fabricated freshness."""
        installation, epoch = self._instance()
        current = self.state(account_id)
        if current is None or not current.enabled or current.local_deny:
            return None
        if not callable(self._freshness_for):
            return None
        proof = self._freshness_for(current, installation, epoch)
        if (type(proof) is not Freshness or proof.verified is not True
                or (proof.installation_id, proof.epoch_id) != (installation, epoch)):
            return None
        return Authorization(current.account_id, current.publisher_id, current.group_id,
                             current.role, current.revision, current.enabled,
                             current.local_deny, proof)

    def apply(self, command):
        """Apply one command atomically; failure rolls back only this operation.

        The outer transaction must not publish success before durable commit.
        Acquire the SQLite writer lock before checking authority or state. A
        busy/stale read transaction fails; the caller must retry the whole
        transaction, never reuse verified evidence from an old transaction.
        """
        require(self._db.in_transaction and type(command) is AccountCommand)
        require(self._db.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
        self._db.execute("SAVEPOINT b10_account")
        try:
            self._db.execute("UPDATE instance SET ib_enabled=ib_enabled")
            result = self._apply(command)
            self._db.execute("RELEASE b10_account")
            return result
        except BaseException as exc:
            self._db.execute("ROLLBACK TO b10_account")
            self._db.execute("RELEASE b10_account")
            if isinstance(exc, sqlite3.IntegrityError):
                raise AccessDenied() from None
            raise

    def _apply(self, c):
        installation, epoch = self._instance()
        require(type(c.action) is str and c.action in
                ("create", "snapshot", "disable", "revoke", "reactivate", "local_deny"))
        uuid(c.account_id)
        uuid(c.publisher_id)
        require(type(c.expected_revision) is int and 0 <= c.expected_revision <= MAX_REVISION)
        require(positive(c.revision) <= MAX_REVISION)
        verify = self._verify_local if c.action == "local_deny" else self._verify_desktop
        require(callable(verify) and verify(c, installation, epoch) is True)

        if c.action in ("snapshot", "reactivate"):
            require(type(c.role) is str and c.role in ROLES)
            uuid(c.group_id)
            require(type(c.enabled) is bool and c.reason is None)
        else:
            require(c.role is None and c.group_id is None and c.enabled is None)
            if c.action == "revoke":
                require(type(c.reason) is str and c.reason in
                        ("disabled", "emergency", "group_changed", "role_changed"))
            else:
                require(c.reason is None)

        current = self.state(c.account_id)
        if c.action == "create":
            require(current is None and c.expected_revision == 0)
            # Unique account and publisher IDs enforce stable one-to-one binding.
            # Existing unmanaged schema-2 accounts cannot be silently adopted.
            self._db.execute("INSERT INTO accounts VALUES (?,?,?,0)",
                             (c.account_id, c.publisher_id, c.revision))
            self._db.execute("""INSERT INTO account_authorization(account_id,state)
                VALUES (?,'pending')""", (c.account_id,))
            return self.state(c.account_id)

        require(current is not None and current.publisher_id == c.publisher_id
                and current.revision == c.expected_revision)
        if c.action == "local_deny":
            require(c.revision == current.revision)
            # Local deny is monotonic in B10. Desktop can never clear it.
            self._db.execute("UPDATE account_authorization SET local_deny=1 WHERE account_id=?",
                             (c.account_id,))
            self._db.execute("UPDATE accounts SET enabled=0 WHERE account_id=?", (c.account_id,))
            return self.state(c.account_id)

        # A05 invite and initial snapshot can describe the same account version.
        # The sole same-revision exception is a never-activated pending account.
        first_snapshot = (c.action == "snapshot" and current.state == "pending"
                          and current.role is None and c.revision == current.revision)
        require(c.revision > current.revision or first_snapshot)
        role, group, state = current.role, current.group_id, current.state
        if c.action == "disable" or (c.action == "revoke" and c.reason in ("disabled", "emergency")):
            state = "disabled"
        elif c.action == "revoke":
            # Never weaken a previous disable or turn a pending account active.
            if state in ("active", "pending"):
                state = "revoked"
        elif c.action == "snapshot":
            # A newer ordinary enabled snapshot cannot undo a disable.
            require(not c.enabled or state != "disabled")
            role, group = c.role, c.group_id
            state = "active" if c.enabled else "disabled"
        else:
            # Explicit, independently verified newer Desktop admin decision.
            require(state == "disabled" and c.enabled is True)
            role, group, state = c.role, c.group_id, "active"

        if c.action in ("snapshot", "reactivate"):
            self._db.execute("UPDATE publishers SET group_id=? WHERE publisher_id=?",
                             (group, c.publisher_id))
        self._db.execute("""UPDATE account_authorization SET role=?,group_id=?,state=?
            WHERE account_id=?""", (role, group, state, c.account_id))
        effective = int(state == "active" and not current.local_deny)
        changed = self._db.execute("""UPDATE accounts SET auth_revision=?,enabled=?
            WHERE account_id=? AND publisher_id=? AND auth_revision=?""",
            (c.revision, effective, c.account_id, c.publisher_id, c.expected_revision)).rowcount
        require(changed == 1)
        return self.state(c.account_id)
