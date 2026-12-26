"""B10 internal account state machine, not a browser or transport endpoint.

All commands require a trusted server verifier of the EXACT command and current
installation/epoch. Never construct authority from browser role, session, JSON,
a boolean in an event or an unverified snapshot. No verifier is installed here.
Call inside the inbox/domain transaction; the caller owns commit and ACK.
"""
import sqlite3
from dataclasses import dataclass

from .domain_guard import require_domain

from .access_policy import (
    AccessDenied, Authorization, Freshness, ROLES, emergency_stopped, positive, require, uuid,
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
    # C18 internal local-control binding. Never a browser-supplied actor.
    actor_account_id: str | None = None
    actor_auth_revision: int | None = None


@dataclass(frozen=True)
class EmergencyStopCommand:
    """Trusted local-control command, never a public browser operation."""
    command_id: str
    actor_account_id: str
    actor_auth_revision: int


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
    verify_local authenticates the local administrator and exact command
    including actor_account_id/actor_auth_revision without requiring Desktop.
    The persisted current admin binding is independently checked below.
    Both must be read-only and bound to the exact command, in this transaction.
    freshness_for(state, installation_id, epoch_id) must read current verified
    A04 challenge/watermark/clock/guard evidence bound to this exact account
    state. B10 cannot establish freshness; no callback means no authorization.
    """

    def __init__(self, connection, *, verify_desktop=None, verify_local=None,
                 freshness_for=None, verify_local_stop=None):
        self._db = connection
        self._verify_desktop = verify_desktop
        self._verify_local = verify_local
        self._verify_local_stop = verify_local_stop
        self._freshness_for = freshness_for

    def _instance(self):
        require_domain(self._db)
        require(self._db.in_transaction)
        rows = self._db.execute("SELECT installation_id,epoch_id,ib_enabled FROM instance").fetchall()
        require(len(rows) == 1 and rows[0][2] == 0)
        return uuid(rows[0][0]), uuid(rows[0][1])

    def _binding(self, account_id):
        """Read stable identity/revision without relying on mutable scope."""
        self._instance()
        uuid(account_id)
        row = self._db.execute("""SELECT a.account_id,a.publisher_id,a.auth_revision,a.enabled,
            m.role,m.group_id,m.state,m.local_deny,p.group_id
            FROM accounts a LEFT JOIN account_authorization m ON m.account_id=a.account_id
            JOIN publishers p ON p.publisher_id=a.publisher_id
            WHERE a.account_id=?""", (account_id,)).fetchone()
        if row is not None:
            require(row[0] == account_id and uuid(row[1]) == row[1])
            require(positive(row[2]) <= MAX_REVISION)
        return row

    @staticmethod
    def _state(row):
        return AccountState(*row[:3], bool(row[3]), *row[4:7], bool(row[7]))

    def state(self, account_id):
        """Strict current persisted state, not permission to authenticate."""
        row = self._binding(account_id)
        if row is None or row[6] in (None, "unmanaged"):
            return None
        # A separate group projection must never silently change account scope.
        require(row[5] is None or row[5] == row[8])
        require(bool(row[3]) == (row[6] == "active" and not row[7]))
        return self._state(row)

    def _restrict(self, c):
        """Deny-only path: verified binding/CAS, even with inconsistent scope.

        Never repair group or role here. An unmanaged legacy account can only
        acquire an unmanaged deny marker, never a managed authorization state.
        The returned disabled state is a mutation receipt, not access evidence.
        """
        row = self._binding(c.account_id)
        require(row is not None and row[1] == c.publisher_id
                and row[2] == c.expected_revision)
        local = c.action == "local_deny"
        require(c.revision == row[2] if local else c.revision > row[2])
        if row[6] is None:
            self._db.execute("""INSERT INTO account_authorization(account_id,state)
                VALUES (?,'unmanaged')""", (c.account_id,))
        if local:
            self._db.execute("UPDATE account_authorization SET local_deny=1 WHERE account_id=?",
                             (c.account_id,))
        else:
            self._db.execute("""UPDATE account_authorization SET state='disabled'
                WHERE account_id=? AND state <> 'unmanaged'""", (c.account_id,))
        changed = self._db.execute("""UPDATE accounts SET auth_revision=?,enabled=0
            WHERE account_id=? AND publisher_id=? AND auth_revision=?""",
            (c.revision, c.account_id, c.publisher_id, c.expected_revision)).rowcount
        require(changed == 1)
        result = self._binding(c.account_id)
        require(result is not None and result[3] == 0)
        return self._state(result)

    def authorization(self, account_id):
        """B09 Authorization provider. No cached evidence or fabricated freshness."""
        installation, epoch = self._instance()
        if emergency_stopped(self._db):
            return None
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

    def activate_emergency_stop(self, command):
        """Irreversible local deny latch until a separately approved recovery.

        The trusted local verifier authenticates the exact command and actor
        with separate local-control credentials. No D proof or public session
        is sufficient by itself. A current enabled domain admin is mandatory.
        Never mutate a loan, reservation, grant or synchronization watermark.
        """
        require_domain(self._db)
        require(self._db.in_transaction and type(command) is EmergencyStopCommand
                and self._db.execute("PRAGMA user_version").fetchone()[0] >= 16
                and self._db.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
        self._db.execute("SAVEPOINT c18_emergency_stop")
        try:
            self._db.execute("UPDATE instance SET ib_enabled=ib_enabled")
            installation, epoch = self._instance()
            uuid(command.command_id)
            uuid(command.actor_account_id)
            positive(command.actor_auth_revision)
            verify = self._verify_local_stop
            require(callable(verify) and verify(command, installation, epoch) is True)
            actor = self.state(command.actor_account_id)
            require(actor is not None and actor.enabled and not actor.local_deny
                    and actor.role == "administrator" and actor.revision == command.actor_auth_revision)
            existing = self._db.execute("SELECT command_id,actor_account_id,actor_auth_revision,installation_id,epoch_id "
                                        "FROM c18_emergency_stop WHERE singleton=1").fetchone()
            expected = (command.command_id,command.actor_account_id,command.actor_auth_revision,installation,epoch)
            if existing is None:
                self._db.execute("INSERT INTO c18_emergency_stop VALUES (1,?,?,?,?,?)", expected)
            else:
                require(existing == expected)
            self._db.execute("RELEASE c18_emergency_stop")
        except BaseException as exc:
            self._db.execute("ROLLBACK TO c18_emergency_stop")
            self._db.execute("RELEASE c18_emergency_stop")
            if isinstance(exc, sqlite3.IntegrityError):
                raise AccessDenied() from None
            raise

    def apply(self, command):
        """Apply one command atomically; failure rolls back only this operation.

        The outer transaction must not publish success before durable commit.
        Acquire the SQLite writer lock before checking authority or state. A
        busy/stale read transaction fails; the caller must retry the whole
        transaction, never reuse verified evidence from an old transaction.
        """
        require_domain(self._db)
        require(self._db.in_transaction and type(command) is AccountCommand)
        require(self._db.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
        self._db.execute("SAVEPOINT b10_account")
        try:
            self._db.execute("UPDATE instance SET ib_enabled=ib_enabled")
            result = self._apply(command)
            # B12 credentials are revision-bound. A stale snapshot cannot
            # resurrect a key, including after a later explicit reactivation.
            if self._db.execute("PRAGMA user_version").fetchone()[0] >= 5:
                self._db.execute("""UPDATE b12_credentials SET revoked=1
                    WHERE account_id=? AND (revision<>? OR ?=0)""",
                    (result.account_id, result.revision, int(result.enabled)))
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
        local = c.action == "local_deny"
        if local:
            actor_id = uuid(c.actor_account_id)
            actor_revision = positive(c.actor_auth_revision)
        else:
            require(c.actor_account_id is None and c.actor_auth_revision is None)
        verify = self._verify_local if local else self._verify_desktop
        require(callable(verify) and verify(c, installation, epoch) is True)
        if local:
            # This deny-only path needs no D freshness callback. A technical
            # operator or publisher cannot substitute for a current admin.
            actor = self.state(actor_id)
            require(actor is not None and actor.enabled and not actor.local_deny
                    and actor.role == "administrator" and actor.revision == actor_revision)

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

        if c.action in ("local_deny", "disable") or (
                c.action == "revoke" and c.reason in ("disabled", "emergency")):
            return self._restrict(c)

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
        # A05 invite and initial snapshot can describe the same account version.
        # The sole same-revision exception is a never-activated pending account.
        first_snapshot = (c.action == "snapshot" and current.state == "pending"
                          and current.role is None and c.revision == current.revision)
        require(c.revision > current.revision or first_snapshot)
        role, group, state = current.role, current.group_id, current.state
        if c.action == "revoke":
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
            from .haos_account_store import group_quarantine_table
            # A group-specific quarantine can only be retired by a future
            # reviewed target-recovery capability, not an ordinary command.
            require(not group_quarantine_table(self._db) or self._db.execute(
                "SELECT 1 FROM haos_group_quarantine WHERE account_id=?",(c.account_id,)).fetchone() is None)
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
