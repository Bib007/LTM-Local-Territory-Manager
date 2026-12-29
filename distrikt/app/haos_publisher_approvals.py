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
from portal.access_policy import AccessDenied, require
from portal.haos_deployment import HAOSDeployment
from portal.haos_first_publisher import ENROLLMENT_SECONDS
from portal.haos_version_gate import HAOSVersionGate, VersionPointer
from portal.storage import _check_files, _create_file, _private, _safe_ancestors, _slot_lock

class CardRecipientApprovalUnavailable(AccessDenied):
    """The authorized Desktop operator selected a recipient without current approval."""


APPLICATION_ID = 0x4C544144
SCHEMA_VERSION = 1
APPROVAL_SECONDS = ENROLLMENT_SECONDS
_ACCESS = """CREATE TABLE portal_access (
    local_id TEXT PRIMARY KEY REFERENCES people(local_id),
    revision INTEGER NOT NULL CHECK(revision>0),
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    actor TEXT NOT NULL
) STRICT"""

_DEVICE_APPROVALS = """CREATE TABLE portal_device_approvals (
    sequence INTEGER PRIMARY KEY CHECK(sequence>0),
    local_id TEXT NOT NULL REFERENCES people(local_id),
    account_id TEXT NOT NULL, publisher_id TEXT NOT NULL,
    portal_id TEXT NOT NULL, epoch_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>0), purpose TEXT NOT NULL,
    group_id TEXT NOT NULL, role TEXT NOT NULL,
    actor TEXT NOT NULL, actor_revision INTEGER NOT NULL CHECK(actor_revision>0),
    issued INTEGER NOT NULL CHECK(issued>0), expires INTEGER NOT NULL CHECK(expires>issued)
) STRICT"""


def _device_approvals_table(db):
    row=db.execute("SELECT sql FROM sqlite_schema WHERE name='portal_device_approvals' AND type='table'").fetchone()
    require(row is None or row==(_DEVICE_APPROVALS,))
    return row is not None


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


_GROUP_INTENT = """CREATE TABLE portal_group_intent (
    local_id TEXT PRIMARY KEY REFERENCES people(local_id),
    account_id TEXT NOT NULL, publisher_id TEXT NOT NULL, old_group_id TEXT NOT NULL,
    old_group TEXT NOT NULL, target_group TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role='publisher'), access_revision INTEGER NOT NULL,
    approval_sequence INTEGER NOT NULL, desktop_revision INTEGER NOT NULL,
    workspace_revision TEXT NOT NULL,
    actor TEXT NOT NULL, actor_revision INTEGER NOT NULL
) STRICT"""


def _group_intent_table(db):
    schema = db.execute("SELECT sql FROM sqlite_master WHERE name='portal_group_intent' AND type='table'").fetchone()
    require(schema is None or schema == (_GROUP_INTENT,))
    return schema is not None


_GROUP_DRAIN_OBSERVATION = """CREATE TABLE portal_group_drain_observation (
    local_id TEXT PRIMARY KEY REFERENCES portal_group_intent(local_id),
    intent_revision INTEGER NOT NULL,
    directory_revision INTEGER NOT NULL, directory_digest TEXT NOT NULL,
    card_revision INTEGER NOT NULL, card_digest TEXT NOT NULL,
    portal_revision INTEGER NOT NULL, portal_digest TEXT NOT NULL
) STRICT"""


def _group_drain_table(db):
    schema = db.execute("SELECT sql FROM sqlite_master WHERE name='portal_group_drain_observation'").fetchone()
    require(schema is None or schema == (_GROUP_DRAIN_OBSERVATION,))
    return schema is not None


_GROUP_RETIREMENT = """CREATE TABLE portal_group_retirement (
    local_id TEXT PRIMARY KEY REFERENCES portal_group_drain_observation(local_id),
    access_revision INTEGER NOT NULL CHECK(access_revision>1),
    desktop_revision INTEGER NOT NULL CHECK(desktop_revision>1)
) STRICT"""


def _group_retirement_table(db):
    row=db.execute("SELECT sql FROM sqlite_schema WHERE name='portal_group_retirement'").fetchone()
    require(row is None or row == (_GROUP_RETIREMENT,))
    return row is not None


_GROUP_TARGET_REVIEW = """CREATE TABLE portal_group_target_review (
    local_id TEXT PRIMARY KEY REFERENCES portal_group_retirement(local_id),
    group_id TEXT NOT NULL, label TEXT NOT NULL,
    access_revision INTEGER NOT NULL, actor TEXT NOT NULL, actor_revision INTEGER NOT NULL
) STRICT"""


def _group_target_table(db):
    row=db.execute("SELECT sql FROM sqlite_schema WHERE name='portal_group_target_review'").fetchone()
    require(row is None or row == (_GROUP_TARGET_REVIEW,))
    return row is not None


def _resolve_reviewed_target(db, store, label):
    from portal.access_policy import uuid
    from portal.haos_peer_transport import _group_transfer_label

    require(_group_transfer_label(label))
    candidates=db.execute("SELECT local_id,group_id FROM people WHERE group_name=? ORDER BY local_id",
                          (label,)).fetchall()
    require(len({entry[1] for entry in candidates}) == 1)
    group_id = candidates[0][1]
    require(uuid(group_id)==group_id)
    # A stale mapping alone does not define an eligible destination.
    for local_id,_ in candidates:
        row = store.get("publishers",local_id)
        if row is not None and row.get("group") == label and row.get("name"):
            if db.execute("""SELECT 1 FROM portal_access x WHERE x.local_id=? AND x.enabled=1
                AND EXISTS(SELECT 1 FROM approvals WHERE local_id=x.local_id AND guarded=1)""",
                (local_id,)).fetchone():
                return group_id
    require(False)


_GROUP_PENDING_REMAP = """CREATE TABLE portal_group_pending_remap (
    local_id TEXT PRIMARY KEY REFERENCES portal_group_target_review(local_id),
    target_group_id TEXT NOT NULL, credential_digest TEXT NOT NULL CHECK(length(credential_digest)=64),
    retired_access_revision INTEGER NOT NULL CHECK(retired_access_revision>1)
) STRICT"""


def _group_pending_remap_table(db):
    row=db.execute("SELECT sql FROM sqlite_schema WHERE name='portal_group_pending_remap'").fetchone()
    require(row is None or row==(_GROUP_PENDING_REMAP,))
    return row is not None


@dataclass(frozen=True)
class PublisherGroupIntent:
    local_id: str
    account_id: str
    publisher_id: str
    old_group_id: str
    old_group: str
    target_group: str
    role: str
    access_revision: int
    approval_sequence: int
    desktop_revision: int
    workspace_revision: str
    actor: str
    actor_revision: int

    def owner_receipt(self):
        return {"publisher_id": self.local_id, "source_group": self.old_group,
                "target_group": self.target_group, "role": self.role,
                "desktop_revision": self.desktop_revision, "workspace_revision": self.workspace_revision}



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
            require(not _group_retirement_table(db) or db.execute(
                "SELECT 1 FROM portal_group_retirement WHERE local_id=?",(actual.publisher_id,)).fetchone() is None)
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

    def _plan_device_invitation(self,db,actual):
        from portal.invitations import MAX_DEVICE_INVITATIONS

        require(actual.fictional_workspace is True and actual.mail_eligible and self._access_table(db))
        now=int(self.clock())
        seq,high=db.execute("SELECT sequence,high_water FROM state WHERE singleton=1").fetchone()
        require(now>=high)
        account=db.execute("""SELECT p.account_id,p.publisher_id,p.group_id,x.revision,
            (SELECT sequence FROM approvals WHERE local_id=p.local_id AND guarded=1 ORDER BY sequence DESC LIMIT 1)
            FROM people p JOIN portal_access x USING(local_id)
            WHERE p.local_id=? AND p.group_name=? AND x.enabled=1""",(actual.publisher_id,actual.group)).fetchone()
        require(account is not None and account[4] is not None and _approved_role(db,account[4])==actual.portal_role)
        require(not _group_intent_table(db) or db.execute(
            "SELECT 1 FROM portal_group_intent WHERE local_id=?",(actual.publisher_id,)).fetchone() is None)
        if _device_approvals_table(db):
            count,=db.execute("""SELECT count(*) FROM portal_device_approvals
                WHERE local_id=? AND revision=? AND expires>?""",(actual.publisher_id,account[3],now)).fetchone()
            require(count<MAX_DEVICE_INVITATIONS)
        return now,seq,account[:4]

    def approve_device_invitation(self,store,accounts,token,*,expected,portal_identity,gate,read_portal,deadline):
        """One reviewed Desktop decision; separate from initial invite and reset."""
        from portal.access_policy import uuid
        from portal.invitations import DEVICE_INVITATION,Decision,TTL

        require(type(expected) is PublisherSelection and type(portal_identity) is tuple and len(portal_identity)==2)
        portal_id,epoch_id=map(uuid,portal_identity)
        with verified_selection(store,accounts,token,self.settings,{"publisher_id":expected.publisher_id}) as actual:
            require(actual==expected)
            with self._open() as db:
                _,seq,account=self._plan_device_invitation(db,actual)

                def append():
                    now,current,current_account=self._plan_device_invitation(db,actual)
                    require((current,current_account)==(seq,account))
                    ident,publisher,group,revision=account
                    decision=Decision(ident,publisher,portal_id,epoch_id,revision,DEVICE_INVITATION,seq+1,now,now+TTL)
                    if not _device_approvals_table(db):
                        db.execute(_DEVICE_APPROVALS)
                    db.execute("""INSERT INTO portal_device_approvals VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (decision.sequence,actual.publisher_id,ident,publisher,portal_id,epoch_id,revision,
                         decision.purpose,group,actual.portal_role,actual.actor,actual.actor_revision,now,decision.expires))
                    db.execute("UPDATE state SET sequence=? WHERE singleton=1",(decision.sequence,))
                    db.execute("DELETE FROM portal_device_approvals WHERE local_id=? AND expires<=?",
                               (actual.publisher_id,now))
                    return decision

                decision=self._guarded_access_change(db,gate,read_portal,deadline,append)
                require(int(self.clock())<decision.expires)
                return decision

    def _device_invitation_receipt(self,db,store,decision):
        """Same exact receipt, current member, role and generation; no email or code."""
        from portal.invitations import DEVICE_INVITATION, Decision

        require(type(decision) is Decision and decision.purpose==DEVICE_INVITATION
                and _device_approvals_table(db) and self._access_table(db)
                and decision.issued<=int(self.clock())<decision.expires)
        config=store.require("settings","config")
        require(config.get("portal_opt_in") is True
                and config.get("portal_browser_origin")==self.settings.browser_origin)
        row=db.execute("""SELECT d.local_id,d.group_id,d.role,p.group_name
            FROM portal_device_approvals d JOIN people p USING(local_id) JOIN portal_access x USING(local_id)
            WHERE d.sequence=? AND d.account_id=? AND d.publisher_id=? AND d.portal_id=?
              AND d.epoch_id=? AND d.revision=? AND d.purpose=? AND d.issued=? AND d.expires=?
              AND d.account_id=p.account_id AND d.publisher_id=p.publisher_id AND d.group_id=p.group_id
              AND x.enabled=1 AND x.revision=d.revision""",
            (decision.sequence,decision.account_id,decision.publisher_id,decision.installation_id,
             decision.epoch_id,decision.revision,decision.purpose,decision.issued,decision.expires)).fetchone()
        require(row is not None)
        local=store.get("publishers",row[0])
        require(local is not None and local.get("group")==row[3] and reviewed_portal_role(store,local)==row[2]
                and (not _group_intent_table(db) or db.execute(
                   "SELECT 1 FROM portal_group_intent WHERE local_id=?",(row[0],)).fetchone() is None))
        return row

    def verify_device_invitation(self,store,decision,*,portal_identity,gate,read_portal,deadline):
        from portal.invitations import DEVICE_INVITATION, Decision

        require(type(decision) is Decision and decision.purpose==DEVICE_INVITATION
                and portal_identity==(decision.installation_id,decision.epoch_id))
        access=self.read_portal_access(store,account_id=decision.account_id,gate=gate,
                                       read_portal=read_portal,deadline=deadline,invitation=decision)
        require(access is not None and access.enabled is True)
        return True

    def device_enrollment_payload(self,store,decision,*,portal_identity,gate,read_portal,deadline):
        from portal.haos_first_publisher import DeviceEnrollment, encode_device_enrollment

        with store.lock:
            self.verify_device_invitation(store,decision,portal_identity=portal_identity,gate=gate,
                                          read_portal=read_portal,deadline=deadline)
            with self._open() as db:
                _,group,role,_=self._device_invitation_receipt(db,store,decision)
                enrollment=DeviceEnrollment(self.settings.installation,group,role,decision).checked()
                require(enrollment.transport_current(self.clock()))
                return encode_device_enrollment(enrollment)

    def deliver_device_invitation(self,store,accounts,token,*,expected,decision):
        """One paired handoff, with no automatic resend on an ambiguous reply."""
        from portal.haos_peer_transport import transfer_device_enrollment
        from portal.invitations import DEVICE_INVITATION,Decision

        require(type(expected) is PublisherSelection and type(decision) is Decision
                and decision.purpose==DEVICE_INVITATION)
        gate=HAOSVersionGate.load(self.root,role="desktop")

        def confirm(near,deadline):
            with verified_selection(store,accounts,token,self.settings,{"publisher_id":expected.publisher_id}) as actual:
                require(actual==expected and near.role=="desktop" and monotonic()<deadline)
                with self._open() as db:
                    row=self._device_invitation_receipt(db,store,decision)
                    require(row[0]==actual.publisher_id and self._pointer(db)==near)
            return True

        def export(identity,far,deadline):
            with verified_selection(store,accounts,token,self.settings,{"publisher_id":expected.publisher_id}) as actual:
                require(actual==expected)
                return self.device_enrollment_payload(store,decision,portal_identity=identity,gate=gate,
                                                      read_portal=lambda:far,deadline=deadline)
        return transfer_device_enrollment(export,revalidate=confirm)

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

    def publisher_group_intent(self, store, accounts, token, *, local_id, target_group,
                               gate, read_portal, deadline, review=None):
        """Review or record one fictional move intent; never change any access."""
        from portal.haos_peer_transport import _group_transfer_label

        require(_group_transfer_label(target_group) and type(gate) is HAOSVersionGate and callable(read_portal))
        gate.require_role("desktop")
        with verified_selection(store,accounts,token,self.settings,{"publisher_id":local_id},
                                extra_rights=frozenset(("publishers.manage",))) as actual:
            require(actual.fictional_workspace is True and actual.portal_role == "publisher"
                    and actual.group != target_group
                    and any(row.get("group") == target_group and row.get("name")
                            for row in store.all("publishers")))
            with self._open() as db:
                require(self._access_table(db))
                old = db.execute("""SELECT p.account_id,p.publisher_id,p.group_id,p.group_name,a.revision,
                    (SELECT MAX(sequence) FROM approvals WHERE local_id=p.local_id AND guarded=1)
                    FROM people p JOIN portal_access a USING(local_id)
                    WHERE p.local_id=? AND a.enabled=1""",(local_id,)).fetchone()
                require(old is not None and old[3] == actual.group and old[5] is not None
                        and _approved_role(db,old[5]) == actual.portal_role)
                if _group_intent_table(db):
                    require(db.execute("SELECT 1 FROM portal_group_intent WHERE local_id=?",(local_id,)).fetchone() is None)
                current = self._pointer(db)
                intent = PublisherGroupIntent(local_id,*old[:4],target_group,actual.portal_role,
                                              old[4],old[5],current.revision,store.revision,actual.actor,actual.actor_revision)
                receipt = intent.owner_receipt()
                if review is None:
                    gate.verify_current(lambda:(self._pointer(db),read_portal()),deadline=deadline)
                    return {"status":"review_only",**receipt}
                require(type(review) is dict and type(review.get("desktop_revision")) is int and review == receipt)

                def record():
                    if not _group_intent_table(db):
                        db.execute(_GROUP_INTENT)
                    db.execute("INSERT INTO portal_group_intent VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               tuple(getattr(intent, field) for field in intent.__dataclass_fields__))
                    return {"status":"intent_recorded",**receipt}

                return self._guarded_access_change(db,gate,read_portal,deadline,record)

    def pending_group_intent_label(self, store, accounts, token, *, local_id):
        """Show only the local target of an unfinished, currently enabled move."""
        with verified_selection(store, accounts, token, self.settings, {"publisher_id": local_id},
                                extra_rights=frozenset(("publishers.manage",))) as selected:
            require(selected.fictional_workspace is True and selected.portal_role == "publisher")
            with self._open() as db:
                if not (self._access_table(db) and _group_intent_table(db)):
                    return None
                row = db.execute("""SELECT i.target_group FROM portal_group_intent i
                    JOIN people p USING(local_id) JOIN portal_access a USING(local_id)
                    WHERE i.local_id=? AND i.old_group=? AND p.group_name=i.old_group
                        AND p.account_id=i.account_id AND p.publisher_id=i.publisher_id
                        AND p.group_id=i.old_group_id AND a.enabled=1 AND a.revision=i.access_revision""",
                                 (local_id, selected.group)).fetchone()
                return row[0] if row is not None else None

    def read_publisher_group_intent(self, *, local_id, gate, read_portal, deadline):
        """Role-local typed evidence only; no installed adopter uses it yet."""
        require(type(gate) is HAOSVersionGate and callable(read_portal))
        gate.require_role("desktop")
        with self._open() as db:
            gate.verify_current(lambda:(self._pointer(db),read_portal()),deadline=deadline)
            if not _group_intent_table(db):
                return None
            row = db.execute("SELECT * FROM portal_group_intent WHERE local_id=?",(local_id,)).fetchone()
            return PublisherGroupIntent(*row) if row is not None else None

    def verified_group_intent_revision(self, store, *, account, query, member, current):
        """Exact private-peer evidence; absence, drift or denial yields no result."""
        from portal.haos_peer_transport import GroupIntentQuery
        require(type(query) is GroupIntentQuery and query.checked() == query
                and type(member) is PublisherAccess and member.enabled is True and member.role == "publisher"
                and (member.account_id,member.publisher_id,member.group_id,member.revision)
                    == (account,query.publisher_id,query.old_group_id,query.access_revision))
        with store.lock,self._open() as db:
            require(self._pointer(db) == current and _group_intent_table(db))
            row = db.execute("SELECT * FROM portal_group_intent WHERE account_id=?",(account,)).fetchone()
            require(row is not None)
            saved = PublisherGroupIntent(*row)
            live = store.get("publishers",saved.local_id)
            require(live is not None and live.get("group") == saved.old_group
                    and reviewed_portal_role(store,live) == "publisher"
                    and any(row.get("group") == saved.target_group and row.get("name")
                            for row in store.all("publishers"))
                    and (saved.publisher_id,saved.old_group_id,saved.access_revision,saved.target_group)
                        == (query.publisher_id,query.old_group_id,query.access_revision,query.target_group)
                    and saved.desktop_revision < current.revision)
            return saved.desktop_revision+1

    def record_portal_group_drain_observation(self, store, *, observation, gate, read_portal, deadline, authorize):
        """Save empty Portal evidence only. No Desktop/Portal authority changes."""
        from portal.haos_peer_transport import WitnessedGroupDrain

        require(type(observation) is WitnessedGroupDrain and type(gate) is HAOSVersionGate
                and callable(read_portal) and callable(authorize) and not observation.ib_pending
                and not observation.cards_pending)
        observation.body()
        intent = observation.intent
        scope,query = intent.scope,intent.query
        require(read_portal() == intent.portal_pointer)
        authorize()
        member = self.read_portal_access(store,account_id=scope.account_id,gate=gate,
                                         read_portal=read_portal,deadline=deadline)
        require(self.verified_group_intent_revision(store,account=scope.account_id,query=query,
                    member=member,current=scope.desktop_pointer) == intent.committed_revision)
        with store.lock,self._open() as db:
            require(self._pointer(db) == scope.desktop_pointer and read_portal() == intent.portal_pointer)
            row = db.execute("SELECT local_id FROM portal_group_intent WHERE account_id=?",(scope.account_id,)).fetchone()
            require(row is not None)
            row = (*row,intent.committed_revision,observation.directory_pointer.revision,observation.directory_pointer.digest,
                   observation.card_pointer.revision,observation.card_pointer.digest,intent.portal_pointer.revision,intent.portal_pointer.digest)
            if _group_drain_table(db):
                prior = db.execute("SELECT * FROM portal_group_drain_observation WHERE local_id=?",
                                   (row[0],)).fetchone()
                if prior is not None:
                    require(prior == row)
                    authorize()
                    return {"status":"portal_readiness_recorded"}

            def save():
                authorize()
                if not _group_drain_table(db):
                    db.execute(_GROUP_DRAIN_OBSERVATION)
                db.execute("INSERT INTO portal_group_drain_observation VALUES (?,?,?,?,?,?,?,?)",row)
                return {"status":"portal_readiness_recorded"}

            return self._guarded_access_change(db,gate,read_portal,deadline,save)

    def require_current_group_drain_receipt(self, *, local_id, observation):
        """Match the stored observation against a fresh private worker exchange."""
        from portal.haos_peer_transport import WitnessedGroupDrain
        require(type(observation) is WitnessedGroupDrain and not observation.ib_pending
                and not observation.cards_pending)
        observation.body()
        intent = observation.intent
        with self._open() as db:
            require(self._pointer(db) == intent.scope.desktop_pointer and _group_drain_table(db))
            approved = db.execute("SELECT account_id,publisher_id,old_group_id,target_group FROM portal_group_intent "
                                  "WHERE local_id=?",(local_id,)).fetchone()
            require(approved == (intent.scope.account_id,intent.scope.publisher_id,intent.scope.group_id,
                                 intent.query.target_group))
            row = db.execute("SELECT * FROM portal_group_drain_observation WHERE local_id=?",(local_id,)).fetchone()
            require(row == (local_id,intent.committed_revision,observation.directory_pointer.revision,
                observation.directory_pointer.digest,observation.card_pointer.revision,observation.card_pointer.digest,
                intent.portal_pointer.revision,intent.portal_pointer.digest))

    def verified_group_retirement(self, *, account, query, member, current):
        from portal.haos_peer_transport import GroupIntentQuery
        require(type(query) is GroupIntentQuery and query.checked() == query and type(member) is PublisherAccess
                and member.enabled is False and member.role == "publisher"
                and (member.account_id,member.publisher_id,member.group_id,member.revision)
                    == (account,query.publisher_id,query.old_group_id,query.access_revision+1))
        with self._open() as db:
            require(self._pointer(db)==current and _group_retirement_table(db) and _group_drain_table(db))
            row=db.execute("""SELECT p.publisher_id,p.old_group_id,p.access_revision,p.target_group,
                r.access_revision,r.desktop_revision FROM portal_group_intent p
                JOIN portal_group_retirement r USING(local_id) WHERE p.account_id=?""",(account,)).fetchone()
            require(row is not None and row[:5] == (query.publisher_id,query.old_group_id,
                    query.access_revision,query.target_group,member.revision) and row[5] <= current.revision)
            return row[5]

    def quarantined_target_review_label(self,store,accounts,token,*,local_id):
        """Advertise only the locally recorded retired case; grants no authority."""
        with verified_selection(store,accounts,token,self.settings,{"publisher_id":local_id},
                                extra_rights=frozenset(("publishers.manage",))) as selected:
            require(selected.fictional_workspace is True and selected.portal_role=="publisher")
            with self._open() as db:
                if not (_group_retirement_table(db) and self._access_table(db)):
                    return None
                row=db.execute("""SELECT i.old_group,i.target_group FROM portal_group_intent i
                    JOIN portal_group_retirement r USING(local_id) JOIN portal_access a USING(local_id)
                    WHERE local_id=? AND a.enabled=0 AND a.revision=r.access_revision""",(local_id,)).fetchone()
                if row is None or row[0]!=selected.group:
                    return None
                if _group_target_table(db) and db.execute("SELECT 1 FROM portal_group_target_review WHERE local_id=?",
                                                          (local_id,)).fetchone() is not None:
                    return None
                return row[1]

    def reviewed_target_resume_label(self,store,accounts,token,*,local_id):
        """Show the already reviewed local case after reload, without granting access."""
        with verified_selection(store,accounts,token,self.settings,{"publisher_id":local_id},
                                extra_rights=frozenset(("publishers.manage",))) as selected:
            require(selected.fictional_workspace is True and selected.portal_role=="publisher")
            with self._open() as db:
                if not (_group_retirement_table(db) and self._access_table(db) and _group_target_table(db)):
                    return None
                row=db.execute("""SELECT i.old_group,i.old_group_id,i.target_group,t.group_id,t.label
                    FROM portal_group_intent i JOIN portal_group_retirement r USING(local_id)
                    JOIN portal_access a USING(local_id) JOIN portal_group_target_review t USING(local_id)
                    WHERE local_id=? AND a.enabled=0 AND a.revision=r.access_revision
                        AND t.access_revision=r.access_revision AND t.label=i.target_group""",(local_id,)).fetchone()
                if row is None or row[0]!=selected.group:
                    return None
                require(row[3]!=row[1] and row[3]==_resolve_reviewed_target(db,store,row[4]))
                return row[2]

    def review_quarantined_group_target(self, store, accounts, token, *, local_id, gate, read_portal, deadline, review=None):
        """Resolve and explicitly record a target, without changing either group."""
        require(type(gate) is HAOSVersionGate and callable(read_portal))
        gate.require_role("desktop")
        with verified_selection(store,accounts,token,self.settings,{"publisher_id":local_id},
                                extra_rights=frozenset(("publishers.manage",))) as actual:
            require(actual.fictional_workspace is True and actual.portal_role=="publisher")
            with self._open() as db:
                require(_group_retirement_table(db) and self._access_table(db))
                row=db.execute("""SELECT i.old_group,i.old_group_id,i.target_group,r.access_revision
                    FROM portal_group_intent i JOIN portal_group_retirement r USING(local_id)
                    JOIN portal_access a USING(local_id) WHERE i.local_id=? AND a.enabled=0 AND a.revision=r.access_revision""",
                    (local_id,)).fetchone()
                require(row is not None and actual.group==row[0])
                group_id=_resolve_reviewed_target(db,store,row[2])
                require(group_id!=row[1])
                desktop=self._pointer(db)
                portal=read_portal()
                gate.verify_current(lambda:(self._pointer(db),read_portal()),deadline=deadline)
                receipt={"publisher_id":local_id,"target_group":row[2],"target_group_id":group_id,
                         "desktop_revision":desktop.revision,"workspace_revision":store.revision}
                if review is None:
                    return {"status":"target_review_only",**receipt}
                require(type(review) is dict and type(review.get("desktop_revision")) is int and review==receipt
                        and read_portal()==portal)
                if _group_target_table(db):
                    require(db.execute("SELECT 1 FROM portal_group_target_review WHERE local_id=?",(local_id,)).fetchone() is None)
                def record():
                    if not _group_target_table(db):
                        db.execute(_GROUP_TARGET_REVIEW)
                    db.execute("INSERT INTO portal_group_target_review VALUES (?,?,?,?,?,?)",
                         (local_id,group_id,row[2],row[3],actual.actor,actual.actor_revision))
                    return {"status":"target_review_recorded",**receipt}
                return self._guarded_access_change(db,gate,read_portal,deadline,record)

    def verified_reviewed_group_target(self, store, *, account, query, member, current):
        self.verified_group_retirement(account=account,query=query,member=member,current=current)
        with store.lock,self._open() as db:
            require(self._pointer(db)==current and _group_target_table(db))
            row=db.execute("""SELECT t.group_id,t.label,t.access_revision FROM portal_group_target_review t
                JOIN portal_group_intent i USING(local_id) WHERE i.account_id=?""",(account,)).fetchone()
            require(row is not None and row[1:]==(query.target_group,member.revision)
                    and row[0]==_resolve_reviewed_target(db,store,row[1]))
            return row[0]

    def verified_pending_group_remap(self, *, account, target, revision, current):
        with self._open() as db:
            require(self._pointer(db)==current and _group_pending_remap_table(db))
            row=db.execute("""SELECT r.target_group_id,r.credential_digest,r.retired_access_revision
                FROM portal_group_pending_remap r JOIN people p USING(local_id)
                WHERE p.account_id=?""",(account,)).fetchone()
            require(row is not None and (row[0],row[2])==(target,revision))
            return row[1]

    def record_pending_group_remap(self, store, *, staged, gate, read_portal, deadline, authorize):
        """Bind exact staged key evidence to the pending UUID; never open target scope."""
        from portal.haos_peer_transport import StagedTargetCredential

        require(type(staged) is StagedTargetCredential and staged.checked()==staged and callable(authorize))
        retired=staged.retirement
        scope=retired.scope
        authorize()
        require(read_portal()==retired.portal_pointer)
        with store.lock:
            member=self.read_portal_access(store,account_id=scope.account_id,gate=gate,
                                           read_portal=read_portal,deadline=deadline)
            require(self.verified_reviewed_group_target(store,account=scope.account_id,query=retired.query,
                member=member,current=scope.desktop_pointer)==retired.target_group_id)
            with self._open() as db:
                require(self._pointer(db)==scope.desktop_pointer and read_portal()==retired.portal_pointer)
                local,=db.execute("SELECT local_id FROM people WHERE account_id=?",(scope.account_id,)).fetchone()
                value=(local,retired.target_group_id,staged.digest,scope.revision)
                existing=db.execute("SELECT * FROM portal_group_pending_remap WHERE local_id=?",
                                     (local,)).fetchone() if _group_pending_remap_table(db) else None
                result={"status":"pending_remap_recorded"}
                if existing is not None:
                    require(existing==value)
                    authorize()
                    return result

                def record():
                    authorize()
                    if not _group_pending_remap_table(db):
                        db.execute(_GROUP_PENDING_REMAP)
                    db.execute("INSERT INTO portal_group_pending_remap VALUES (?,?,?,?)",value)
                    return result
                return self._guarded_access_change(db,gate,read_portal,deadline,record)

    def publish_reviewed_transfer_access(self, store, accounts, token, *, local_id, plan,
                                         active_receipts, read_active, gate, read_portal, deadline):
        """Publish only the reviewed Desktop target generation, after real card delivery.

        This does not publish Portal V1 or a credential. A partial ordinary
        projection stays closed because read_portal_access requires the
        ordinary and witnessed mappings to agree and be enabled.
        """
        from portal.haos_peer_transport import CommittedGroupRemap, checked_active_target_agreement

        require(type(plan) is CommittedGroupRemap and type(active_receipts) is tuple and len(active_receipts)==3
                and callable(read_active) and callable(read_portal))
        scope=plan.retired.scope
        target=plan.retired.target_group_id
        label=plan.retired.query.target_group

        def verify_cards():
            require(monotonic()<deadline and read_portal()==plan.retired.portal_pointer)
            return checked_active_target_agreement(plan,*active_receipts,read_current=read_active)

        verify_cards()
        with verified_selection(store,accounts,token,self.settings,{"publisher_id":local_id},
                                extra_rights=frozenset(("publishers.manage",))) as selected:
            require(selected.fictional_workspace is True and selected.portal_role=="publisher")
            # This callback rechecks the old selection and reads this journal.
            # Do it under owner/Store locks, before taking its non-reentrant
            # slot lock or changing the ordinary projection.
            verify_cards()
            with self._open() as db:
                person=store.get("publishers",local_id)
                mapping=db.execute("SELECT account_id,publisher_id,group_id,group_name FROM people WHERE local_id=?",
                                   (local_id,)).fetchone()
                access=db.execute("SELECT revision,enabled FROM portal_access WHERE local_id=?",(local_id,)).fetchone()
                require(mapping is not None and mapping[:2]==(scope.account_id,scope.publisher_id)
                        and _group_pending_remap_table(db)
                        and db.execute("SELECT * FROM portal_group_pending_remap WHERE local_id=?",(local_id,)).fetchone()
                            ==(local_id,target,plan.credential_digest,scope.revision)
                        and db.execute("SELECT DISTINCT group_id FROM people WHERE group_name=?",(label,)).fetchall()==[(target,)]
                        and person is not None)
                if mapping[2:]==(target,label) and access==(scope.revision+1,1):
                    require(person["group"]==selected.group==label)
                    gate.verify_current(lambda:(self._pointer(db),read_portal()),deadline=deadline)
                    return PublisherAccess(scope.account_id,scope.publisher_id,target,scope.revision+1,True)
                require(self._pointer(db)==scope.desktop_pointer and mapping[2]==scope.group_id
                        and mapping[3]!=label and access==(scope.revision,0)
                        and person["group"]==selected.group and selected.group in (mapping[3],label))

                def publish():
                    require(monotonic()<deadline and read_portal()==plan.retired.portal_pointer
                            and store.get("publishers",local_id)==person)
                    updated=dict(person,group=label)
                    if person!=updated:
                        with store.transaction():
                            store.put("publishers",updated)
                    require(store.get("publishers",local_id)==updated and monotonic()<deadline
                            and read_portal()==plan.retired.portal_pointer)
                    require(db.execute("""UPDATE people SET group_id=?,group_name=? WHERE
                        local_id=? AND account_id=? AND publisher_id=? AND group_id=? AND group_name=?""",
                        (target,label,local_id,*mapping)).rowcount==1)
                    require(db.execute("""UPDATE portal_access SET revision=?,enabled=1,actor=?
                        WHERE local_id=? AND revision=? AND enabled=0""",
                        (scope.revision+1,selected.actor,local_id,scope.revision)).rowcount==1)
                    return PublisherAccess(scope.account_id,scope.publisher_id,target,scope.revision+1,True)

                return self._guarded_access_change(db,gate,read_portal,deadline,publish)

    def record_portal_access(self, store, accounts, token, *, expected, enable, gate, read_portal, deadline, retirement=None):
        """One reviewed membership decision, separate from a short invitation.

        Denials are irreversible in this step; reactivation requires a distinct
        recovery operation. This is not a browser or transport endpoint.
        """
        from portal.haos_peer_transport import WitnessedGroupDrain
        require(type(expected) is PublisherSelection and type(enable) is bool)
        if retirement is not None:
            require(type(retirement) is WitnessedGroupDrain and enable is False)
            self.require_current_group_drain_receipt(local_id=expected.publisher_id,observation=retirement)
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

                if retirement is not None:
                    scope=retirement.intent.scope
                    require(actual.fictional_workspace is True and actual.portal_role == "publisher"
                            and self._pointer(db)==scope.desktop_pointer and mapping[3]==actual.group
                            and mapping[:3] == (scope.account_id,scope.publisher_id,scope.group_id)
                            and revision == scope.revision+1 and read_portal()==retirement.intent.portal_pointer)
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
                    if retirement is not None:
                        if not _group_retirement_table(db):
                            db.execute(_GROUP_RETIREMENT)
                        db.execute("INSERT INTO portal_group_retirement VALUES (?,?,?)",
                                   (actual.publisher_id,revision,scope.desktop_pointer.revision+1))
                    return PublisherAccess(*mapping[:3],revision,enable)

                return self._guarded_access_change(db,gate,read_portal,deadline,apply)

    def local_withdrawal_evidence(self, store, accounts, token, *, expected):
        """An explicit persisted deny, never merely an inactive or moved person."""
        require(type(expected) is PublisherSelection)
        with verified_selection(store,accounts,token,self.settings,
                                {"publisher_id":expected.publisher_id}) as actual:
            require(actual==expected)
            with self._open() as db:
                if not self._access_table(db):
                    return None
                return db.execute("""SELECT p.account_id,p.publisher_id,p.group_id,a.revision
                    FROM people p JOIN portal_access a USING(local_id)
                    WHERE p.local_id=? AND a.enabled=0 AND EXISTS(
                     SELECT 1 FROM approvals WHERE local_id=p.local_id AND guarded=1)
                    """,(actual.publisher_id,)).fetchone()

    def read_portal_access(self, store, *, account_id, gate, read_portal, deadline, invitation=None):
        """Read witnessed membership and, when requested, the exact original invitation."""
        from portal.access_policy import AccessDenied, uuid
        from portal.invitations import DEVICE_INVITATION, Decision, PURPOSE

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
            if invitation is not None and invitation.purpose == DEVICE_INVITATION:
                if not current or (invitation.publisher_id,invitation.revision) != (publisher,revision):
                    return None
                try:
                    _,approved_group,approved_role,_=self._device_invitation_receipt(db,store,invitation)
                except AccessDenied:
                    return None
                if (approved_group,approved_role)!=(group,role):
                    return None
            elif invitation is not None:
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

    def approved_common_card_members(self, store, accounts, token):
        """Return local IDs only; each actual enrollment must recheck the live pair."""
        from haos_publisher_selection import RIGHTS
        from profile_accounts import ProfileAccounts
        from portal.haos_deployment import BETA_ORIGIN

        require(type(accounts) is ProfileAccounts and accounts.root.resolve() == store.root.resolve())
        with accounts.authorized_session(token) as actor, store.lock, self._open() as db:
            rights = RIGHTS | {"cards.view","loans.view","loans.issue"}
            config = store.require("settings","config")
            require(not actor["desk_only"] and rights <= actor["permissions"]
                    and config.get("portal_opt_in") is True
                    and config.get("portal_browser_origin") == BETA_ORIGIN
                    and self._access_table(db))
            candidates = db.execute("""SELECT p.local_id,p.group_name
                FROM people p JOIN portal_access a USING(local_id)
                WHERE a.enabled=1 AND EXISTS (
                    SELECT 1 FROM approvals r WHERE r.local_id=p.local_id AND r.guarded=1)
                ORDER BY p.local_id""").fetchall()
            result = []
            for local_id,group in candidates:
                row = store.get("publishers",local_id)
                if (row is not None and row.get("name") and row.get("group") == group
                        and row.get("group_role") not in ("assistant","overseer")):
                    result.append(local_id)
            return tuple(result)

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
                if row is None or row[3] != actual.group:
                    raise CardRecipientApprovalUnavailable()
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
        if _group_intent_table(db):
            check.update(b"portal-group-intent-1\0")
            for row in db.execute("SELECT * FROM portal_group_intent ORDER BY local_id"):
                check.update(json.dumps(row,ensure_ascii=True,separators=(",", ":")).encode()+b"\n")
        if _group_drain_table(db):
            check.update(b"portal-group-drain-observation-1\0")
            for row in db.execute("SELECT * FROM portal_group_drain_observation ORDER BY local_id"):
                check.update(json.dumps(row,separators=(",", ":")).encode()+b"\n")
        if _group_retirement_table(db):
            check.update(b"portal-group-retirement-1\0")
            for row in db.execute("SELECT * FROM portal_group_retirement ORDER BY local_id"):
                check.update(json.dumps(row,separators=(",", ":")).encode()+b"\n")
        if _group_target_table(db):
            check.update(b"portal-group-target-review-1\0")
            for row in db.execute("SELECT * FROM portal_group_target_review ORDER BY local_id"):
                check.update(json.dumps(row,separators=(",", ":")).encode()+b"\n")
        if _group_pending_remap_table(db):
            check.update(b"portal-group-pending-remap-1\0")
            for row in db.execute("SELECT * FROM portal_group_pending_remap ORDER BY local_id"):
                check.update(json.dumps(row,separators=(",", ":")).encode()+b"\n")
        if _device_approvals_table(db):
            check.update(b"portal-device-approval-1\0")
            for row in db.execute("SELECT * FROM portal_device_approvals ORDER BY sequence"):
                check.update(json.dumps(row,separators=(",", ":")).encode()+b"\n")
        return VersionPointer("desktop", version, check.hexdigest())

    def pointer(self):
        with self._open() as db:
            return self._pointer(db)
