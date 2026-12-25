"""Private Desktop journal of explicit HAOS publisher approvals, not a Portal grant."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from time import monotonic
from uuid import uuid4

from haos_publisher_selection import PublisherSelection, reviewed_portal_role, verified_selection
from portal.access_policy import require
from portal.haos_deployment import HAOSDeployment
from portal.haos_first_publisher import ENROLLMENT_SECONDS
from portal.haos_version_gate import HAOSVersionGate, VersionPointer
from portal.storage import _check_files, _create_file, _private, _safe_ancestors, _slot_lock

APPLICATION_ID = 0x4C544144
SCHEMA_VERSION = 1
APPROVAL_SECONDS = ENROLLMENT_SECONDS
_ACCESS = """CREATE TABLE portal_access (
    local_id TEXT PRIMARY KEY REFERENCES people(local_id),
    revision INTEGER NOT NULL CHECK(revision>0),
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    actor TEXT NOT NULL
) STRICT"""

_RESET_APPROVAL = """CREATE TABLE portal_reset_approval (
    sequence INTEGER PRIMARY KEY REFERENCES approvals(sequence),
    revision INTEGER NOT NULL CHECK(revision>1)
) STRICT"""


def _reset_table(db):
    schema = db.execute("SELECT sql FROM sqlite_master WHERE name='portal_reset_approval' AND type='table'").fetchone()
    require(schema is None or schema == (_RESET_APPROVAL,))
    return schema is not None


_STAFF_APPROVAL = """CREATE TABLE portal_staff_approval (
    sequence INTEGER PRIMARY KEY REFERENCES approvals(sequence),
    role TEXT NOT NULL CHECK(role IN ('group_assistant','group_overseer'))
) STRICT"""


def _staff_approval_table(db):
    schema = db.execute("SELECT sql FROM sqlite_master WHERE name='portal_staff_approval' AND type='table'").fetchone()
    require(schema is None or schema == (_STAFF_APPROVAL,))
    return schema is not None


def _approved_role(db, sequence):
    if _staff_approval_table(db):
        row = db.execute("SELECT role FROM portal_staff_approval WHERE sequence=?", (sequence,)).fetchone()
        if row is not None:
            return row[0]
    return "publisher"


@dataclass(frozen=True)
class PublisherAccess:
    """A committed Desktop decision, not a Portal freshness proof."""
    account_id: str
    publisher_id: str
    group_id: str
    revision: int
    enabled: bool
    role: str = "publisher"



@dataclass(frozen=True)
class Approval:
    account_id: str
    publisher_id: str
    group_id: str
    sequence: int
    issued: int
    expires: int
    role: str = "publisher"
    reset_revision: int = 0


class DesktopPublisherApprovals:
    """One local journal, attached only to the same Desktop beta deployment."""

    def __init__(self, deployment_root, *, clock=time.time):
        settings = HAOSDeployment.load(deployment_root, role="desktop")
        require(settings is not None)
        self.root, self.settings, self.clock = deployment_root, settings, clock
        self.folder = deployment_root / "desktop-approvals"
        self.path = self.folder / "approvals.sqlite3"

    def initialize(self):
        require(HAOSDeployment.load(self.root, role="desktop") == self.settings)
        self.folder.mkdir(mode=0o700)
        with _slot_lock(self.folder):
            _create_file(self.path)
            with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
                db.execute("PRAGMA journal_mode=DELETE")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE state (singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
                           "installation TEXT NOT NULL, digest_key BLOB NOT NULL CHECK(length(digest_key)=32),"
                           "sequence INTEGER NOT NULL, version INTEGER NOT NULL, high_water INTEGER NOT NULL) STRICT")
                db.execute("CREATE TABLE people (local_id TEXT PRIMARY KEY NOT NULL, "
                           "account_id TEXT NOT NULL UNIQUE, publisher_id TEXT NOT NULL UNIQUE,"
                           "group_name TEXT NOT NULL, group_id TEXT NOT NULL) STRICT")
                db.execute("CREATE TABLE approvals (sequence INTEGER PRIMARY KEY, "
                           "local_id TEXT NOT NULL REFERENCES people(local_id), actor TEXT NOT NULL, "
                           "actor_revision INTEGER NOT NULL, issued INTEGER NOT NULL, expires INTEGER NOT NULL, "
                           "guarded INTEGER NOT NULL CHECK(guarded IN (0,1))) STRICT")
                db.execute("INSERT INTO state VALUES(1,?,?,0,1,?)",
                           (self.settings.installation, secrets.token_bytes(32), int(self.clock())))
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                db.commit()
            for folder in (self.folder, self.folder.parent):
                fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)

    @contextmanager
    def _open(self):
        require(HAOSDeployment.load(self.root, role="desktop") == self.settings)
        _safe_ancestors(self.folder)
        _private(self.folder, directory=True)
        with _slot_lock(self.folder):
            _check_files(self.path, startup=True)
            with self.path.open("rb") as source:
                header = source.read(100)
            require(len(header) == 100 and header[:16] == b"SQLite format 3\x00"
                    and int.from_bytes(header[68:72], "big") == APPLICATION_ID
                    and int.from_bytes(header[60:64], "big") == SCHEMA_VERSION)
            with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw", uri=True, isolation_level=None)) as db:
                require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA synchronous=FULL")
                require(db.execute("SELECT installation FROM state WHERE singleton=1").fetchall()
                        == [(self.settings.installation,)])
                yield db

    def _plan(self, db, actual, *, guarded, reset=False):
        now = int(self.clock())
        previous_seq, high = db.execute(
            "SELECT sequence,high_water FROM state WHERE singleton=1").fetchone()
        require(now >= high)
        last = db.execute("SELECT expires FROM approvals WHERE local_id=? "
                          "AND guarded=? ORDER BY sequence DESC LIMIT 1", (actual.publisher_id, int(guarded))).fetchone()
        require(reset or last is None or now >= last[0])
        ids = db.execute("SELECT account_id,publisher_id,group_name,group_id FROM people "
                         "WHERE local_id=?", (actual.publisher_id,)).fetchone()
        if ids is not None:
            require(ids[2] == actual.group)
        if reset:
            from portal.account_administration import MAX_REVISION
            require(guarded and actual.reset_mail_eligible and ids is not None and self._access_table(db))
            last_approval = db.execute("""SELECT sequence FROM approvals WHERE local_id=? AND guarded=1
                ORDER BY sequence DESC LIMIT 1""",(actual.publisher_id,)).fetchone()
            access = db.execute("SELECT revision FROM portal_access WHERE local_id=?",
                                (actual.publisher_id,)).fetchone()
            require(last_approval is not None and _approved_role(db,last_approval[0]) == actual.portal_role
                    and access is not None and 0 < access[0] < MAX_REVISION)
        return now, previous_seq, ids

    def _append(self, db, actual, *, plan, guarded, for_mail=False, reset=False):
        now, previous_seq, ids = self._plan(db, actual, guarded=guarded, reset=reset)
        require((previous_seq, ids) == plan[1:])
        if ids is None:
            group = db.execute("SELECT DISTINCT group_id FROM people WHERE group_name=?",
                               (actual.group,)).fetchall()
            require(len(group) <= 1)
            ids = (str(uuid4()), str(uuid4()), actual.group, group[0][0] if group else str(uuid4()))
            db.execute("INSERT INTO people VALUES(?,?,?,?,?)", (actual.publisher_id, *ids))
        from portal.invitations import TTL
        require(type(for_mail) is bool and (not for_mail or (guarded and (
            actual.reset_mail_eligible if reset else actual.mail_eligible))))
        reset_revision = 0
        if reset:
            from portal.account_administration import MAX_REVISION
            require(guarded and for_mail and actual.reset_mail_eligible and self._access_table(db))
            access = db.execute("SELECT revision FROM portal_access WHERE local_id=?",
                                (actual.publisher_id,)).fetchone()
            require(access is not None and 0 < access[0] < MAX_REVISION)
            reset_revision = access[0] + 1
            require(db.execute("""UPDATE portal_access SET revision=?,enabled=1,actor=?
                WHERE local_id=? AND revision=?""",(reset_revision,actual.actor,actual.publisher_id,
                                                    access[0])).rowcount == 1)
        if for_mail and self._access_table(db):
            access = db.execute("SELECT enabled FROM portal_access WHERE local_id=?",
                                (actual.publisher_id,)).fetchone()
            require(access is None or access == (1,))
        seq, expires = previous_seq + 1, now + (TTL if for_mail else APPROVAL_SECONDS)
        db.execute("INSERT INTO approvals VALUES(?,?,?,?,?,?,?)",
                   (seq, actual.publisher_id, actual.actor, actual.actor_revision, now, expires, int(guarded)))
        if reset:
            if not _reset_table(db):
                db.execute(_RESET_APPROVAL)
            db.execute("INSERT INTO portal_reset_approval VALUES (?,?)",(seq,reset_revision))
        role = actual.portal_role if guarded else "publisher"
        if role != "publisher":
            require(role in ("group_assistant", "group_overseer"))
            if not _staff_approval_table(db):
                db.execute(_STAFF_APPROVAL)
            db.execute("INSERT INTO portal_staff_approval VALUES (?,?)", (seq, role))
        require(_approved_role(db, seq) == role)
        db.execute("UPDATE state SET sequence=?,high_water=?,version=version+? WHERE singleton=1",
                   (seq, now, int(guarded)))
        return Approval(ids[0], ids[1], ids[3], seq, now, expires, role, reset_revision)

    def approve(self, store, accounts, token, *, expected):
        """Save a local draft approval, never issue or export it to Portal."""
        require(type(expected) is PublisherSelection)
        with verified_selection(store, accounts, token, self.settings,
                                {"publisher_id":expected.publisher_id}) as actual:
            require(actual == expected)
            with self._open() as db:
                db.execute("BEGIN IMMEDIATE")
                result = self._append(db, actual, plan=self._plan(db, actual, guarded=False), guarded=False)
                db.commit()
                return result

    def approve_guarded(self, store, accounts, token, *, expected, gate, read_portal, deadline, for_mail=False, reset=False):
        """Commit a fresh approval only with both independent version pointers.

        The trusted peer service must supply the Portal pointer. There is no
        HTTP/browser input for it, no auto-retry, and no authority granted by
        this method to a Portal user. A failed finish suppresses all output.
        """
        require(type(expected) is PublisherSelection and type(gate) is HAOSVersionGate
                and callable(read_portal))
        gate.require_role("desktop")
        with verified_selection(store, accounts, token, self.settings,
                                {"publisher_id":expected.publisher_id}) as actual:
            require(actual == expected)
            with self._open() as db:
                # A normally expired/invalid selection must not hold the marker.
                plan = self._plan(db, actual, guarded=True, reset=reset)
                def snapshot():
                    portal = read_portal()
                    require(type(portal) is VersionPointer and portal.role == "portal")
                    return self._pointer(db), portal

                before = snapshot()
                gate.verify_current(snapshot, deadline=deadline)
                ticket = gate.begin_write(before, deadline=deadline)
                require(snapshot() == before)
                db.execute("BEGIN IMMEDIATE")
                try:
                    require(self._pointer(db) == before[0])
                    result = self._append(db, actual, plan=plan, guarded=True, for_mail=for_mail, reset=reset)
                    committed = self._pointer(db)
                    require(committed.revision == before[0].revision+1)
                    gate._live(deadline)
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
                after = snapshot()
                require(after == (committed, before[1]))
                gate.finish_write(ticket, after, deadline=deadline)
                require(int(self.clock()) < result.expires)
                return result

    @staticmethod
    def _access_table(db):
        schema = db.execute("SELECT sql FROM sqlite_master WHERE name='portal_access' AND type='table'").fetchone()
        require(schema is None or schema == (_ACCESS,))
        return schema is not None

    def _guarded_access_change(self, db, gate, read_portal, deadline, apply):
        require(type(gate) is HAOSVersionGate and callable(read_portal))
        gate.require_role("desktop")

        def snapshot():
            portal = read_portal()
            require(type(portal) is VersionPointer and portal.role == "portal")
            return self._pointer(db),portal

        before = snapshot()
        gate.verify_current(snapshot,deadline=deadline)
        ticket = gate.begin_write(before,deadline=deadline)
        require(snapshot() == before)
        db.execute("BEGIN IMMEDIATE")
        try:
            require(self._pointer(db) == before[0])
            result = apply()
            db.execute("UPDATE state SET version=version+1,high_water=? WHERE singleton=1",(int(self.clock()),))
            committed = self._pointer(db)
            require(committed.revision == before[0].revision+1)
            gate._live(deadline)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        after = snapshot()
        require(after == (committed,before[1]))
        gate.finish_write(ticket,after,deadline=deadline)
        return result

    def local_access_summary(self, store, accounts, token, *, expected):
        """Show recorded Desktop decisions, not remote sign-in activity."""
        require(type(expected) is PublisherSelection)
        with verified_selection(store,accounts,token,self.settings,
                                {"publisher_id":expected.publisher_id}) as actual:
            require(actual == expected)
            with self._open() as db:
                last = db.execute("""SELECT a.issued FROM people p JOIN approvals a USING(local_id)
                    WHERE p.local_id=? AND p.group_name=? AND a.guarded=1
                    ORDER BY a.sequence DESC LIMIT 1""",(actual.publisher_id,actual.group)).fetchone()
                last_approval = last[0] if last is not None else None
                if self._access_table(db):
                    row = db.execute("SELECT enabled FROM portal_access WHERE local_id=?",
                                     (actual.publisher_id,)).fetchone()
                    if row is not None:
                        return ("enabled" if row == (1,) else "disabled"),last_approval
                return ("ready" if last is not None else "unapproved"),last_approval

    def local_access_stage(self, store, accounts, token, *, expected):
        return self.local_access_summary(store,accounts,token,expected=expected)[0]

    def admin_activity_target(self, store, accounts, token, *, expected):
        """One reviewed fictional publisher selection, not a bulk account read."""
        require(type(expected) is PublisherSelection and expected.fictional_workspace is True)
        with verified_selection(store,accounts,token,self.settings,
                                {"publisher_id":expected.publisher_id}) as actual:
            require(actual == expected)
            with self._open() as db:
                if not self._access_table(db):
                    return None
                row = db.execute("""SELECT p.account_id,p.publisher_id,p.group_id,a.revision,a.enabled,
                    (SELECT sequence FROM approvals WHERE local_id=p.local_id AND guarded=1
                     ORDER BY sequence DESC LIMIT 1)
                    FROM people p JOIN portal_access a USING(local_id)
                    WHERE p.local_id=? AND p.group_name=?""",(actual.publisher_id,actual.group)).fetchone()
                if row is None or row[4] != 1 or row[5] is None or _approved_role(db,row[5]) != actual.portal_role:
                    return None
                return PublisherAccess(*row[:4],True,actual.portal_role)

    def record_portal_access(self, store, accounts, token, *, expected, enable, gate, read_portal, deadline):
        """One reviewed membership decision, separate from a short invitation.

        Denials are irreversible in this step; reactivation requires a distinct
        recovery operation. This is not a browser or transport endpoint.
        """
        require(type(expected) is PublisherSelection and type(enable) is bool)
        with verified_selection(store,accounts,token,self.settings,
                                {"publisher_id":expected.publisher_id}) as actual:
            require(actual == expected)
            with self._open() as db:
                mapping = db.execute("""SELECT p.account_id,p.publisher_id,p.group_id,p.group_name
                    FROM people p WHERE p.local_id=? AND EXISTS(
                        SELECT 1 FROM approvals a WHERE a.local_id=p.local_id AND a.guarded=1)
                    """,(actual.publisher_id,)).fetchone()
                require(mapping is not None and (not enable or mapping[3] == actual.group))
                exists = self._access_table(db)
                old = (db.execute("SELECT revision,enabled FROM portal_access WHERE local_id=?",
                                  (actual.publisher_id,)).fetchone() if exists else None)
                require(old is None if enable else old is not None and old[1] == 1)
                revision = 1 if old is None else old[0]+1

                def apply():
                    if not exists:
                        db.execute(_ACCESS)
                    if enable:
                        db.execute("INSERT INTO portal_access VALUES(?,?,1,?)",
                                   (actual.publisher_id,revision,actual.actor))
                    else:
                        require(db.execute("""UPDATE portal_access SET revision=?,enabled=0,actor=?
                            WHERE local_id=? AND revision=? AND enabled=1""",
                            (revision,actual.actor,actual.publisher_id,old[0])).rowcount == 1)
                    return PublisherAccess(*mapping[:3],revision,enable)

                return self._guarded_access_change(db,gate,read_portal,deadline,apply)

    def read_portal_access(self, store, *, account_id, gate, read_portal, deadline, invitation=None):
        """Read witnessed membership and, when requested, the exact original invitation."""
        from portal.access_policy import uuid
        from portal.invitations import Decision, PURPOSE

        require(invitation is None or (type(invitation) is Decision and invitation.account_id == account_id))
        require(uuid(account_id) == account_id and type(gate) is HAOSVersionGate and callable(read_portal))
        gate.require_role("desktop")
        with store.lock,self._open() as db:
            if not self._access_table(db):
                return None
            row = db.execute("""SELECT p.local_id,p.publisher_id,p.group_id,p.group_name,a.revision,a.enabled
                FROM people p JOIN portal_access a USING(local_id) WHERE p.account_id=?""",(account_id,)).fetchone()
            if row is None:
                return None
            local_id,publisher,group,group_name,revision,enabled = row
            person = store.get("publishers",local_id)
            config = store.get("settings","config") or {}
            last = db.execute("SELECT sequence FROM approvals WHERE local_id=? AND guarded=1 "
                              "ORDER BY sequence DESC LIMIT 1", (local_id,)).fetchone()
            role = _approved_role(db, last[0]) if last is not None else "publisher"
            current = (last is not None and reviewed_portal_role(store, person) == role and enabled == 1 and person is not None and bool(person.get("name"))
                       and person.get("group") == group_name
                       and config.get("portal_opt_in") is True
                       and config.get("portal_browser_origin") == self.settings.browser_origin)

            def snapshot():
                portal = read_portal()
                require(type(portal) is VersionPointer and portal.role == "portal")
                return self._pointer(db),portal

            gate.verify_current(snapshot,deadline=deadline)
            if invitation is not None:
                original = db.execute("""SELECT sequence,issued,expires
                    FROM approvals WHERE local_id=? AND guarded=1 ORDER BY sequence DESC LIMIT 1
                    """,(local_id,)).fetchone()
                if not (current and invitation.purpose == PURPOSE
                        and (invitation.publisher_id,invitation.revision) == (publisher,revision)
                        and original == (invitation.sequence,invitation.issued,invitation.expires)
                        and invitation.issued <= self.clock() < invitation.expires):
                    return None
            return PublisherAccess(account_id,publisher,group,revision,current,role)

    def approve_peer(self, store, accounts, token, *, expected, for_mail=False, reset=False):
        """Require the guarded invitation receiver before making a local approval."""
        from portal.haos_peer_transport import read_verified_enrollment_pointer

        require(type(expected) is PublisherSelection)
        gate = HAOSVersionGate.load(self.root, role="desktop")
        # No journal or user-store lock during the socket call. The write
        # subsequently reserves this checked pair at the independent marker.
        remote = read_verified_enrollment_pointer()
        require(type(remote) is VersionPointer and remote.role == "portal")
        return self.approve_guarded(store, accounts, token, expected=expected,
            gate=gate, read_portal=lambda: remote, deadline=monotonic()+6, for_mail=for_mail, reset=reset)

    def deliver_peer(self, store, accounts, token, *, expected, approval, mail_handoff=False):
        """Send that exact approval once over the checked private connection."""
        from portal.haos_peer_transport import transfer_publisher_enrollment

        require(type(expected) is PublisherSelection and type(approval) is Approval)
        gate = HAOSVersionGate.load(self.root, role="desktop")

        def export(portal_identity, portal_pointer, deadline):
            return self.enrollment_payload(store, accounts, token, expected=expected, approval=approval,
                portal_identity=portal_identity, gate=gate, read_portal=lambda: portal_pointer,
                deadline=deadline, for_mail=mail_handoff)

        def revalidate(desktop_pointer, deadline):
            return self.recheck_inflight(store, accounts, token, expected=expected, approval=approval,
                desktop_pointer=desktop_pointer, deadline=deadline)

        return transfer_publisher_enrollment(export, revalidate=revalidate, mail_handoff=mail_handoff)

    @contextmanager
    def _checked_card_target(self, store, accounts, token, publisher_id, *, selection=False):
        """Hold profile, person, and approval journal stable until the caller exits."""
        from portal.access_policy import uuid

        with verified_selection(store, accounts, token, self.settings,
                                {"publisher_id": publisher_id},
                                extra_rights=frozenset(("cards.view", "loans.view", "loans.issue"))) as actual:
            with self._open() as db:
                row = db.execute("""SELECT p.account_id,p.publisher_id,p.group_id,p.group_name
                    FROM people p WHERE p.local_id=? AND EXISTS (
                        SELECT 1 FROM approvals a WHERE a.local_id=p.local_id AND a.guarded=1)
                    """, (actual.publisher_id,)).fetchone()
                require(row is not None and row[3] == actual.group)
                ids = tuple(map(uuid,row[:3]))
                yield (ids,db,actual) if selection else (ids,db)

    @contextmanager
    def checked_card_target(self, store, accounts, token, *, publisher_id):
        """Inspect existing private IDs without granting access or reserving a card."""
        with self._checked_card_target(store,accounts,token,publisher_id) as (target,_):
            yield target

    @contextmanager
    def checked_live_card_target(self, store, accounts, token, *, publisher_id,
                                 gate, portal_pointer, deadline):
        """Keep an exact reviewed recipient and separately approved membership bound.

        The trusted peer service obtains the Portal pointer before taking locks.
        No assertion from browser input, and no use of the invitation as access.
        """
        with self._checked_live_card_selection(store,accounts,token,publisher_id=publisher_id,
                gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (recipient,recheck,_):
            yield recipient,recheck

    @contextmanager
    def _checked_live_card_selection(self, store, accounts, token, *, publisher_id,
                                     gate, portal_pointer, deadline):
        require(type(gate) is HAOSVersionGate and type(portal_pointer) is VersionPointer
                and portal_pointer.role == "portal")
        gate.require_role("desktop")
        with self._checked_card_target(store,accounts,token,publisher_id,selection=True) as (target,db,selection):
            require(self._access_table(db))
            row = db.execute("""SELECT revision,enabled FROM portal_access a
                JOIN people p USING(local_id) WHERE p.local_id=? AND p.account_id=?""",
                (publisher_id,target[0])).fetchone()
            require(row is not None and row[1] == 1 and type(row[0]) is int and row[0] > 0)
            bound = self._pointer(db)

            def recheck():
                gate.verify_current(lambda:(self._pointer(db),portal_pointer),deadline=deadline)
                require(self._pointer(db) == bound)

            recheck()
            yield PublisherAccess(*target,row[0],True),recheck,selection

    def current_for_delivery(self, store, accounts, token, *, expected, approval,
                             gate, read_portal, deadline):
        """Return only the current independently witnessed approval, for the peer.

        This local query is not an endpoint. The caller still needs the exact
        authenticated Portal connection and a receiver that validates before
        any account write. A local draft or a stale person cannot be sent.
        """
        require(type(gate) is HAOSVersionGate and callable(read_portal))
        gate.require_role("desktop")
        with self._approved_for_peer(store, accounts, token, expected, approval) as db:
            def snapshot():
                portal = read_portal()
                require(type(portal) is VersionPointer and portal.role == "portal")
                require(approval.issued <= int(self.clock()) < min(approval.expires, approval.issued + APPROVAL_SECONDS))
                return self._pointer(db), portal

            gate.verify_current(snapshot, deadline=deadline)
            require(approval.issued <= int(self.clock()) < min(approval.expires, approval.issued + APPROVAL_SECONDS))
            return approval

    def recheck_inflight(self, store, accounts, token, *, expected, approval, desktop_pointer, deadline):
        """Recheck the live local authority while Portal holds its separate marker."""
        require(type(desktop_pointer) is VersionPointer and desktop_pointer.role == "desktop")
        require(monotonic() < deadline)
        with self._approved_for_peer(store, accounts, token, expected, approval) as db:
            require(self._pointer(db) == desktop_pointer and monotonic() < deadline)
            require(approval.issued <= int(self.clock()) < min(approval.expires, approval.issued + APPROVAL_SECONDS))
        return True

    @contextmanager
    def _approved_for_peer(self, store, accounts, token, expected, approval):
        require(type(expected) is PublisherSelection and type(approval) is Approval)
        with verified_selection(store, accounts, token, self.settings,
                                {"publisher_id": expected.publisher_id}) as actual:
            require(actual == expected)
            with self._open() as db:
                row = db.execute("""SELECT p.account_id,p.publisher_id,p.group_id,p.group_name,
                    a.actor,a.actor_revision,a.sequence,a.issued,a.expires
                    FROM approvals a JOIN people p USING (local_id)
                    WHERE a.local_id=? AND a.guarded=1
                    ORDER BY a.sequence DESC LIMIT 1""", (actual.publisher_id,)).fetchone()
                require(row is not None
                        and row[:3] == (approval.account_id, approval.publisher_id, approval.group_id)
                        and row[3:6] == (actual.group, actual.actor, actual.actor_revision)
                        and row[6:] == (approval.sequence, approval.issued, approval.expires)
                        and _approved_role(db, approval.sequence) == approval.role == actual.portal_role
                        and approval.issued <= int(self.clock()) < min(approval.expires, approval.issued + APPROVAL_SECONDS))

                logged_reset = (db.execute("SELECT revision FROM portal_reset_approval WHERE sequence=?",
                                           (approval.sequence,)).fetchone() if _reset_table(db) else None)
                require(logged_reset == ((approval.reset_revision,) if approval.reset_revision else None))
                if self._access_table(db):
                    access = db.execute("SELECT enabled,revision FROM portal_access WHERE local_id=?",
                                        (actual.publisher_id,)).fetchone()
                    require(access is None or access[0] == 1)
                    if approval.reset_revision:
                        require(access == (1,approval.reset_revision))
                yield db

    def enrollment_payload(self, store, accounts, token, *, expected, approval,
                           portal_identity, gate, read_portal, deadline, for_mail=False):
        """Export a checked approval for the already authenticated peer identity.

        Callers must supply the identity from the actual paired credential,
        never from browser data. The receiver still verifies the live receipt.
        """
        from portal.haos_first_publisher import PublisherEnrollment, encode_publisher_enrollment
        from portal.invitations import Decision, PURPOSE

        require(type(portal_identity) is tuple and len(portal_identity) == 2)
        current = self.current_for_delivery(store, accounts, token, expected=expected,
            approval=approval, gate=gate, read_portal=read_portal, deadline=deadline)
        portal_id, epoch_id = portal_identity
        return encode_publisher_enrollment(PublisherEnrollment(
            self.settings.installation, current.group_id,
            Decision(current.account_id, current.publisher_id, portal_id, epoch_id, current.reset_revision or 1, PURPOSE,
                     current.sequence, current.issued, current.expires),
            role=current.role, for_mail=for_mail, reset=bool(current.reset_revision),
        ))

    def _pointer(self, db):
        version, key, high = db.execute("SELECT version,digest_key,high_water FROM state WHERE singleton=1").fetchone()
        require(int(self.clock()) >= high)
        check = hmac.new(key, b"ltm-haos-desktop-approval-v1\0", hashlib.sha256)
        check.update(json.dumps([self.settings.installation, version], separators=(",", ":")).encode())
        for query in ("SELECT * FROM people p WHERE EXISTS (SELECT 1 FROM approvals a "
                      "WHERE a.local_id=p.local_id AND a.guarded=1) ORDER BY local_id",
                      "SELECT * FROM approvals WHERE guarded=1 ORDER BY sequence"):
            for row in db.execute(query):
                check.update(json.dumps(row, ensure_ascii=True, separators=(",", ":")).encode()+b"\n")
        if self._access_table(db):
            check.update(b"portal-access-1\0")
            for row in db.execute("SELECT local_id,revision,enabled,actor FROM portal_access ORDER BY local_id"):
                check.update(json.dumps(row,ensure_ascii=True,separators=(",", ":")).encode()+b"\n")
        if _staff_approval_table(db):
            check.update(b"portal-staff-approval-1\0")
            for row in db.execute("SELECT sequence,role FROM portal_staff_approval ORDER BY sequence"):
                check.update(json.dumps(row,ensure_ascii=True,separators=(",", ":")).encode()+b"\n")
        if _reset_table(db):
            check.update(b"portal-reset-approval-1\0")
            for row in db.execute("SELECT sequence,revision FROM portal_reset_approval ORDER BY sequence"):
                check.update(json.dumps(row,separators=(",", ":")).encode()+b"\n")
        return VersionPointer("desktop", version, check.hexdigest())

    def pointer(self):
        with self._open() as db:
            return self._pointer(db)
