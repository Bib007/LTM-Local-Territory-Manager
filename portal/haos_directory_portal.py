"""Portal side of the independent, private normal HAOS directory journal."""
from contextlib import closing, contextmanager
from hashlib import sha256
import os
from pathlib import Path
import sqlite3

import rfc8785

from . import content_profile as p
from .access_policy import GROUP_ROLES, require
from .contract_version import V2
from .haos_deployment import isolated_owned_login_image
from .haos_version_gate import HAOSVersionGate, VersionPointer
from .peer_pairing import Binding
from .storage import _SIDE_GROUP_REMAP, side_group_remap_table, _check_files, _create_file, _private, _safe_ancestors, _slot_lock

_APP = 0x4C544450
_SCHEMA = 1
_TABLES = ("views","proposals","ib_cases")
_IB_ADMISSION = """CREATE TABLE ib_group_admission_fence (
    account_id TEXT NOT NULL, publisher_id TEXT NOT NULL, epoch_id TEXT NOT NULL,
    auth_revision INTEGER NOT NULL CHECK(auth_revision>0), source_group_id TEXT NOT NULL,
    target_group TEXT NOT NULL, intent_revision INTEGER NOT NULL CHECK(intent_revision>1),
    PRIMARY KEY(account_id,epoch_id,auth_revision)
) STRICT"""


def _has_ib_admission_fence(db):
    row = db.execute("SELECT sql FROM sqlite_schema WHERE name='ib_group_admission_fence'").fetchone()
    require(row is None or row == (_IB_ADMISSION,))
    return row is not None


def _require_new_ib_open(db, anchor):
    if _has_ib_admission_fence(db):
        # An old generation is permanently fenced only in this journal.
        row = db.execute("""SELECT 1 FROM ib_group_admission_fence
            WHERE account_id=? AND epoch_id=? AND auth_revision=?""",
            (anchor["account_id"],anchor["epoch_id"],anchor["auth_revision"])).fetchone()
        require(row is None)



def _slot(root, binding):
    from .haos_pair_setup import PORTAL

    require(type(binding) is Binding and binding.checked().contract_version == V2
            and Path(root) == PORTAL/"directory-journal" and not isolated_owned_login_image())
    return Path(root)/"inbox.sqlite3"


def _pointer(db, binding):
    require(db.execute("PRAGMA application_id").fetchone() == (_APP,)
            and db.execute("PRAGMA user_version").fetchone() == (_SCHEMA,)
            and db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
    row = db.execute("SELECT revision,desktop,portal,epoch FROM state WHERE singleton=1").fetchone()
    require(row is not None and row[1:] == binding.identity()[:3]
            and type(row[0]) is int and 1 <= row[0] < 2**53)
    schema = [list(item) for item in db.execute(
        "SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL ORDER BY name")]
    tables = _TABLES + (("ib_group_admission_fence",) if _has_ib_admission_fence(db) else ())
    if side_group_remap_table(db):
        tables += ("transfer_group_side_stage",)
    data = [[table,[list(item) for item in db.execute("SELECT * FROM "+table+(" ORDER BY 1,3,4" if table == "ib_group_admission_fence" else " ORDER BY 1,2"))]]
            for table in tables]
    payload = rfc8785.dumps(["haos-beta-directory-portal/1",list(binding.fields()),row[0],schema,data])
    return VersionPointer("portal",row[0],sha256(payload).hexdigest())


def prepare_portal_directory(root, binding, *, approve_fictional):
    """Create only an unused fictional slot. No Cloudflare or browser changes."""
    require(approve_fictional is True)
    path = _slot(root,binding)
    _safe_ancestors(path.parent.parent)
    path.parent.mkdir(mode=0o700,exist_ok=False)
    _private(path.parent,directory=True)
    _create_file(path)
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True)) as db, db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(f"PRAGMA application_id={_APP}")
        db.execute(f"PRAGMA user_version={_SCHEMA}")
        db.execute("CREATE TABLE state (singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
                   "revision INTEGER NOT NULL CHECK(revision>=1), desktop TEXT NOT NULL, "
                   "portal TEXT NOT NULL, epoch TEXT NOT NULL) STRICT")
        db.execute("INSERT INTO state VALUES (1,1,?,?,?)",binding.identity()[:3])
        db.execute("CREATE TABLE views (kind TEXT NOT NULL CHECK(kind IN "
                   "('group.status.project','congregation.statistics.project')), scope TEXT NOT NULL, "
                   "revision INTEGER NOT NULL CHECK(revision>=1), envelope TEXT NOT NULL, "
                   "desktop_commit TEXT NOT NULL, desktop_revision INTEGER NOT NULL CHECK(desktop_revision>=1), "
                   "PRIMARY KEY(kind,scope)) STRICT")
        db.execute("CREATE TABLE proposals (epoch_id TEXT NOT NULL, proposal_id TEXT NOT NULL, "
                   "envelope TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN "
                   "('pending_desktop','stored_in_desktop','processed_in_desktop','rejected_in_desktop')), "
                   "PRIMARY KEY(epoch_id,proposal_id)) STRICT")
        db.execute("CREATE TABLE ib_cases (anchor TEXT PRIMARY KEY, envelope TEXT NOT NULL, "
                   "status TEXT NOT NULL CHECK(status IN ('pending_admin','approved','rejected'))) STRICT")
    for item in (path,path.parent,path.parent.parent):
        fd = os.open(item,os.O_RDONLY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def initial_portal_directory_pointer(root, binding):
    """Return only the empty pointer, leaving all state unchanged."""
    path = _slot(root,binding)
    _safe_ancestors(path.parent)
    _private(path.parent,directory=True)
    with _slot_lock(path.parent):
        _check_files(path,startup=True)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            pointer = _pointer(db,binding)
            require(pointer.revision == 1 and all(db.execute(
                "SELECT 1 FROM "+table+" LIMIT 1").fetchone() is None for table in _TABLES))
            return pointer


class PortalDirectoryProjectionJournal:
    """An authenticated peer can import exact views but cannot create grants.

    The caller owns a single current V2 link and verified Desktop pointer.
    Account authorization remains a current independent V1 scope, and display
    still requires the separate D66 authority and disclosure policy.
    """

    def __init__(self, *, gate, binding, read_desktop, authorize, deadline):
        from .haos_pair_setup import PORTAL

        require(type(gate) is HAOSVersionGate and gate._marker.channel == "directory"
                and type(binding) is Binding and binding.checked().contract_version == V2
                and binding.desktop_id == gate.settings.installation
                and callable(read_desktop) and callable(authorize))
        gate.require_role("portal")
        self.path = _slot(PORTAL/"directory-journal",binding)
        self._binding,self._gate,self._deadline = binding,gate,deadline
        self._read_desktop,self._authorize = read_desktop,authorize

    def _live(self):
        self._gate._live(self._deadline)
        require(self._authorize() == self._binding)

    def _pair(self, db):
        self._live()
        other = self._read_desktop()
        require(type(other) is VersionPointer and other.role == "desktop")
        return other,_pointer(db,self._binding)

    @contextmanager
    def _open(self):
        self._live()
        _safe_ancestors(self.path.parent)
        _private(self.path.parent,directory=True)
        with _slot_lock(self.path.parent):
            _check_files(self.path,startup=True)
            with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,isolation_level=None)) as db:
                db.execute("PRAGMA synchronous=FULL")
                observed = self._pair(db)
                self._gate.verify_current(lambda:self._pair(db),deadline=self._deadline)
                require(self._pair(db) == observed)
                yield db,observed
                self._live()

    def _write(self, db, observed, apply):
        ticket = self._gate.begin_write(observed,deadline=self._deadline)
        require(self._pair(db) == observed)
        db.execute("BEGIN IMMEDIATE")
        try:
            require(self._pair(db) == observed)
            value = apply()
            require(db.execute("UPDATE state SET revision=revision+1 WHERE singleton=1").rowcount == 1)
            committed = _pointer(db,self._binding)
            require(committed.revision == observed[1].revision+1)
            self._live()
            db.commit()
        except BaseException:
            if db.in_transaction:
                db.rollback()
            # The independent held ticket is deliberately unresolved after an
            # uncertain write. This pair does not silently recover or retry.
            raise
        advanced = observed[0],committed
        require(self._pair(db) == advanced)
        self._gate.finish_write(ticket,advanced,deadline=self._deadline)
        self._live()
        return value

    def _view(self, kind, scope):
        from .haos_peer_transport import VerifiedDesktopScope

        require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.invitation is None
                and type(scope.binding) is Binding and scope.binding.checked().contract_version == "1.0.0"
                and scope.binding.identity()[:3] == self._binding.identity()[:3]
                and (scope.binding.desktop_pin,scope.binding.portal_pin)
                    == (self._binding.desktop_pin,self._binding.portal_pin))
        require(kind in ("group.status.project","congregation.statistics.project"))
        grouped = kind == "group.status.project"
        require(not grouped or scope.role in GROUP_ROLES)
        return p.uuid(scope.group_id) if grouped else "", "group_revision" if grouped else "statistics_revision"

    def import_view(self, kind, raw, *, read_current_scope, verify_desktop_record, verify_disclosure=None):
        """Apply one increasing Desktop revision; reject conflicting replay or obsolete access."""
        require(callable(read_current_scope) and callable(verify_desktop_record)
                and type(raw) is bytes and 0 < len(raw) <= p.PAYLOAD_LIMIT)
        scope = read_current_scope()
        key,revision_field = self._view(kind,scope)
        value = p.loads(raw)
        require(type(value) is dict and p.canonical(value) == raw)
        revision = value.get(revision_field)
        require(type(revision) is int and 0 < revision < 2**53)
        if key:
            from .congregation_view_routes import reviewed_roster_calendar_months
            reviewed_roster_calendar_months(value)
            require(value["group_id"] == key)
        else:
            require(value.get("projection_version") == "1.0.0"
                    and value.keys() == {"projection_version","statistics_revision","as_of","periods","territory_totals"}
                    and callable(verify_disclosure) and verify_disclosure(raw) is True)

        with self._open() as (db,observed):
            desktop = observed[0]

            def verified():
                self._live()
                require(read_current_scope() == scope and self._view(kind,scope) == (key,revision_field)
                        and self._pair(db)[0] == desktop
                        and verify_desktop_record(kind,key,revision,raw,desktop) is True
                        and (key or verify_disclosure(raw) is True))

            verified()
            record = (revision,raw.decode("utf-8"),desktop.digest,desktop.revision)
            old = db.execute("SELECT revision,envelope,desktop_commit,desktop_revision FROM views WHERE kind=? AND scope=?",
                             (kind,key)).fetchone()
            if old is not None and old[0] == revision:
                # The Desktop may have advanced for an unrelated receipt.
                # Do not silently adopt new bytes under the same revision.
                require(old[:2] == record[:2] and old[3] <= record[3])
            else:
                require(old is None or old[0] < revision)
            if old != record:
                def apply():
                    verified()
                    db.execute("INSERT INTO views VALUES (?,?,?,?,?,?) ON CONFLICT(kind,scope) DO UPDATE SET "
                               "revision=excluded.revision,envelope=excluded.envelope,"
                               "desktop_commit=excluded.desktop_commit,desktop_revision=excluded.desktop_revision",
                               (kind,key,*record))

                self._write(db,observed,apply)
            verified()
            return {"kind":kind,"revision":revision,"digest":sha256(raw).hexdigest()}

    def commit_proposal(self, raw, *, read_current_scope, verify_committed_intent):
        """Persist the authorized B62 submission before any work on Desktop starts."""
        from .haos_directory_receipts import DirectoryIssuer, _proposal

        require(callable(read_current_scope) and callable(verify_committed_intent))
        scope = read_current_scope()
        key,_ = self._view("group.status.project",scope)
        with self._open() as (db,observed):
            group = db.execute("SELECT revision,desktop_commit,desktop_revision FROM views WHERE kind=? AND scope=?",
                               ("group.status.project",key)).fetchone()
            require(group is not None and (group[1],group[2]) == (observed[0].digest,observed[0].revision))
            issuer = DirectoryIssuer(scope.account_id,scope.revision,scope.group_id,group[0],scope.role)
            submission = _proposal(raw,self._binding,issuer)
            identity = (submission["epoch_id"],submission["proposal_id"])
            encoded = raw.decode("utf-8")

            def verified():
                require(read_current_scope() == scope and self._view("group.status.project",scope)[0] == key
                        and db.execute("SELECT revision,desktop_commit,desktop_revision FROM views "
                                       "WHERE kind=? AND scope=?",("group.status.project",key)).fetchone() == group
                        and verify_committed_intent(raw) is True)

            verified()
            matches = db.execute("""SELECT proposal_id,envelope,status FROM proposals WHERE epoch_id=?
                AND (proposal_id=? OR json_extract(envelope,'$.request_id')=?
                    OR json_extract(envelope,'$.operation_id')=?)""",
                (*identity,submission["request_id"],submission["operation_id"])).fetchall()
            if matches:
                require(len(matches) == 1 and matches[0][:2] == (identity[1],encoded))
                status = matches[0][2]
            else:
                require(db.execute("SELECT count(*) FROM proposals").fetchone()[0] < 512)
                status = "pending_desktop"

                def record():
                    verified()
                    db.execute("INSERT INTO proposals VALUES (?,?,?,?)",(*identity,encoded,status))

                self._write(db,observed,record)
            verified()
            return {"proposal_id":identity[1],"status":status}

    def fence_fictional_ib_admission(self, observed_intent, *, recheck):
        """Close only new pilot IB slots for one still-current old membership."""
        from dataclasses import replace
        from .haos_peer_transport import GroupIntentQuery,VerifiedDesktopScope,VerifiedGroupIntent

        require(type(observed_intent) is VerifiedGroupIntent and callable(recheck))
        scope,query = observed_intent.scope,observed_intent.query
        require(type(scope) is VerifiedDesktopScope and scope.role == "publisher" and scope.enabled is True
                and type(query) is GroupIntentQuery and query.checked() == query
                and (scope.publisher_id,scope.group_id,scope.revision)
                    == (query.publisher_id,query.old_group_id,query.access_revision)
                and replace(scope.binding,contract_version=V2) == self._binding
                and 1 < observed_intent.committed_revision <= scope.desktop_pointer.revision)
        value = (scope.account_id,scope.publisher_id,scope.epoch_id,scope.revision,
                 scope.group_id,query.target_group,observed_intent.committed_revision)
        with self._open() as (db,observed):
            require(recheck() == scope)
            existing = db.execute("""SELECT * FROM ib_group_admission_fence
                WHERE account_id=? AND epoch_id=? AND auth_revision=?""",
                (scope.account_id,scope.epoch_id,scope.revision)).fetchone() if _has_ib_admission_fence(db) else None
            if existing is not None:
                require(existing == value and self._pair(db) == observed and recheck() == scope)
            else:
                def record():
                    require(recheck() == scope)
                    if not _has_ib_admission_fence(db):
                        db.execute(_IB_ADMISSION)
                    db.execute("INSERT INTO ib_group_admission_fence VALUES (?,?,?,?,?,?,?)",value)
                self._write(db,observed,record)
            # No flags about other IB ingress, other journals or membership.
            return {"status":"pilot_ib_admission_fenced", "directory_pointer":self._pair(db)[1]}

    def preflight_fictional_ib_admission(self, anchor, *, guard, submission):
        """Reject new fenced cases before their V1 admission; retain exact replay."""
        from .haos_ib_anchor import ib_case_slot,validate_ib_case
        case = validate_ib_case(submission,anchor)
        with self._open() as (db,observed):
            require(guard() == anchor)
            row = db.execute("SELECT envelope FROM ib_cases WHERE anchor=?",
                             (ib_case_slot(anchor,case.get("kind","date")),)).fetchone()
            if row is None:
                _require_new_ib_open(db,anchor)
            else:
                require(row[0].encode("utf-8") == submission)
            require(guard() == anchor and self._pair(db) == observed)

    def fictional_ib_case(self, anchor, *, guard, submission=None, prove_commit=None, kind="date"):
        """Exact synthetic date-change or deletion case; no real IB table is accessed."""
        from .haos_ib_anchor import ib_case_slot, validate_ib_case

        require(callable(guard) and (submission is None or callable(prove_commit)))
        case = validate_ib_case(submission,anchor) if submission is not None else None
        if case is not None:
            kind = case.get("kind","date")
        identity = ib_case_slot(anchor,kind)

        def verify():
            self._live()
            require(guard() == anchor)

        with self._open() as (db,observed):
            verify()
            old = db.execute("SELECT envelope,status FROM ib_cases WHERE anchor=?",(identity,)).fetchone()
            if submission is not None:
                require(prove_commit(submission) is True)
                encoded = submission.decode("utf-8")
                if old is None:
                    _require_new_ib_open(db,anchor)
                    if kind in ("date","delete"):
                        other = db.execute("SELECT status FROM ib_cases WHERE anchor=?",
                            (ib_case_slot(anchor,"delete" if kind == "date" else "date"),)).fetchone()
                        require(other is None or (other[0] != "pending_admin"
                                and not (kind == "date" and other[0] == "approved")))
                    require(db.execute("SELECT count(*) FROM ib_cases").fetchone()[0] < 128)

                    def apply():
                        verify()
                        _require_new_ib_open(db,anchor)
                        require(prove_commit(submission) is True)
                        db.execute("INSERT INTO ib_cases VALUES (?,?,'pending_admin')",(identity,encoded))

                    self._write(db,observed,apply)
                    old = encoded,"pending_admin"
                else:
                    require(old[0] == encoded)
            verify()
            if old is None:
                return None
            value = validate_ib_case(old[0].encode("utf-8"),anchor)
            require(old[1] in ("pending_admin","approved","rejected"))
            return {**value,"status":old[1]}

    def read_reviewed_group_side_stage(self, plan, *, recheck):
        from .haos_peer_transport import CommittedGroupRemap,GroupSideReceipt

        require(type(plan) is CommittedGroupRemap and callable(recheck))
        value=plan.side_row(self._binding)
        with self._open() as (db,observed):
            require(recheck()==plan and side_group_remap_table(db))
            require(db.execute("SELECT * FROM transfer_group_side_stage WHERE account_id=?",
                               (value[0],)).fetchone()==value)
            require(self._pair(db)==observed and recheck()==plan)
            return GroupSideReceipt(plan,"directory","portal",*observed).checked()

    def stage_reviewed_group_remap(self, plan, *, recheck):
        """Stage prospectively in this actual directory journal; do not import views."""
        from .haos_peer_transport import CommittedGroupRemap

        require(type(plan) is CommittedGroupRemap and callable(recheck))
        value=plan.side_row(self._binding)
        with self._open() as (db,observed):
            require(recheck()==plan)
            require(_has_ib_admission_fence(db) and db.execute("""SELECT publisher_id,source_group_id,target_group
                FROM ib_group_admission_fence WHERE account_id=? AND epoch_id=? AND auth_revision=?""",
                (value[0],value[2],value[6]-1)).fetchone()==(value[1],value[3],value[5]))
            # History and existing pending rows are never edited by this step.
            pending=db.execute("""SELECT 1 FROM ib_cases WHERE status='pending_admin'
                AND json_extract(envelope,'$.anchor.account_id')=? LIMIT 1""",(value[0],)).fetchone()
            require(pending is None)
            seen=db.execute("SELECT * FROM transfer_group_side_stage WHERE account_id=?",(value[0],)).fetchone()                  if side_group_remap_table(db) else None
            if seen is not None:
                require(seen==value and self._pair(db)==observed)
            else:
                def record():
                    require(recheck()==plan)
                    if not side_group_remap_table(db):
                        db.execute(_SIDE_GROUP_REMAP)
                    db.execute("INSERT INTO transfer_group_side_stage VALUES (?,?,?,?,?,?,?,?)",value)
                self._write(db,observed,record)
            return self._pair(db)[1]

    def staged_group_ib_obligations(self, scope, *, recheck, intent=None):
        """Read real pending private IB cases of this old account, without disclosure."""
        from dataclasses import replace
        from .haos_ib_anchor import ib_case_slot,validate_ib_case
        from .haos_peer_transport import VerifiedDesktopScope,VerifiedGroupIntent

        require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.role == "publisher"
                and type(scope.binding) is Binding and callable(recheck)
                and replace(scope.binding,contract_version=V2) == self._binding)
        with self._open() as (db,observed):
            require(recheck() == scope)
            if intent is not None:
                require(type(intent) is VerifiedGroupIntent and intent.scope == scope and _has_ib_admission_fence(db))
                row = db.execute("SELECT * FROM ib_group_admission_fence WHERE account_id=? AND epoch_id=? AND auth_revision=?",
                                 (scope.account_id,scope.epoch_id,scope.revision)).fetchone()
                require(row == (scope.account_id,scope.publisher_id,scope.epoch_id,scope.revision,
                                scope.group_id,intent.query.target_group,intent.committed_revision))
            rows = db.execute("SELECT anchor,envelope FROM ib_cases WHERE status='pending_admin' LIMIT 129").fetchall()
            require(len(rows) <= 128)
            unresolved = False
            for slot,envelope in rows:
                raw = envelope.encode("utf-8")
                case = p.loads(raw)
                require(type(case) is dict and type(case.get("anchor")) is dict)
                anchor = case["anchor"]
                validate_ib_case(raw,anchor)
                require(slot == ib_case_slot(anchor,case.get("kind","date")))
                if anchor["account_id"] == scope.account_id:
                    require((anchor["epoch_id"],anchor["publisher_id"]) == (scope.epoch_id,scope.publisher_id))
                    # An older generation's still-pending case is also an obligation.
                    unresolved = True
            require(self._pair(db) == observed and recheck() == scope)
            return observed[1], unresolved

    def fictional_ib_snapshot(self, anchor, *, guard):
        """One witnessed read of all pilot slots for the same live loan."""
        from .haos_ib_anchor import IB_CASE_KINDS, ib_case_slot, validate_ib_case

        require(callable(guard))
        identities = {ib_case_slot(anchor,kind):kind for kind in IB_CASE_KINDS}
        result = dict.fromkeys(IB_CASE_KINDS)
        with self._open() as (db,observed):
            require(guard() == anchor)
            keys = ",".join("?" for _ in identities)
            for identity,envelope,status in db.execute(
                    "SELECT anchor,envelope,status FROM ib_cases WHERE anchor IN ("+keys+")",tuple(identities)):
                kind = identities[identity]
                case = validate_ib_case(envelope.encode("utf-8"),anchor)
                require(case.get("kind","date") == kind and status in ("pending_admin","approved","rejected"))
                result[kind] = {**case,"status":status}
            require(guard() == anchor and self._pair(db) == observed)
        return result

    def export_fictional_ib_case(self, scope, *, verify_active_anchor):
        """Send an exact pending case only for that current publisher."""
        from .haos_ib_anchor import validate_ib_case

        require(callable(verify_active_anchor) and scope.role == "publisher")
        with self._open() as (db,observed):
            row = db.execute("""SELECT envelope FROM ib_cases WHERE status='pending_admin'
                AND json_extract(envelope,'$.anchor.epoch_id')=? AND json_extract(envelope,'$.anchor.account_id')=?
                AND json_extract(envelope,'$.anchor.auth_revision')=? ORDER BY rowid LIMIT 1""",
                (scope.epoch_id,scope.account_id,scope.revision)).fetchone()
            if row is None:
                return None
            raw=row[0].encode("utf-8")
            anchor=p.loads(raw)["anchor"]
            validate_ib_case(raw,anchor)
            group = db.execute("SELECT envelope FROM views WHERE kind='group.status.project' AND scope=?",
                               (scope.group_id,)).fetchone()
            require(group is not None and verify_active_anchor(anchor) is True and self._pair(db) == observed)
            return raw,sha256(group[0].encode("utf-8")).hexdigest()

    def adopt_fictional_ib_result(self, raw, receipt, scope, *, reviewed_group_sha256, verify_active_anchor):
        """Apply exactly the independently witnessed Desktop decision to the pilot row."""
        from .haos_ib_anchor import confirmed_ib_projection, ib_case_slot, validate_ib_case

        anchor=p.loads(raw)["anchor"]
        case=validate_ib_case(raw,anchor)
        expected = {"case_id","digest","status"}
        projection = confirmed_ib_projection(case,receipt["status"]) if type(receipt) is dict and "status" in receipt else None
        require(type(receipt) is dict and receipt.keys() == (expected if projection is None else expected|{"projection"})
                and (projection is None or receipt["projection"] == projection)
                and (receipt["case_id"],receipt["digest"]) == (case["case_id"],sha256(raw).hexdigest())
                and receipt["status"] in ("pending_admin","approved","rejected") and scope.role == "publisher")
        identity=ib_case_slot(anchor, case.get("kind","date"))
        with self._open() as (db,observed):
            group = db.execute("SELECT revision,envelope,desktop_commit,desktop_revision FROM views "
                               "WHERE kind='group.status.project' AND scope=?",(scope.group_id,)).fetchone()
            row = db.execute("SELECT envelope,status FROM ib_cases WHERE anchor=?",(identity,)).fetchone()
            require(group is not None and sha256(group[1].encode("utf-8")).hexdigest() == reviewed_group_sha256
                    and row is not None and row[0].encode("utf-8") == raw
                    and (row[1] == "pending_admin" or row[1] == receipt["status"])
                    and verify_active_anchor(anchor) is True)
            if row[1] != receipt["status"] or (group[2],group[3]) != (observed[0].digest,observed[0].revision):
                def apply():
                    require(verify_active_anchor(anchor) is True)
                    require(db.execute("UPDATE ib_cases SET status=? WHERE anchor=? AND status=?",
                                       (receipt["status"],identity,row[1])).rowcount == 1)
                    require(db.execute("UPDATE views SET desktop_commit=?,desktop_revision=? "
                                       "WHERE kind='group.status.project' AND scope=? AND revision=?",
                                       (observed[0].digest,observed[0].revision,scope.group_id,group[0])).rowcount == 1)

                self._write(db,observed,apply)
            require(verify_active_anchor(anchor) is True)
            return {"case_id":case["case_id"],"status":receipt["status"]}

    def export_for_desktop(self, *, read_current_scope, proposal_id=None):
        """Read one pending proposal or recheck one already known to Desktop."""
        scope = read_current_scope()
        key,_ = self._view("group.status.project",scope)
        if proposal_id is not None:
            p.uuid(proposal_id,random=True)
        with self._open() as (db,observed):
            group = db.execute("SELECT revision,envelope,desktop_commit,desktop_revision FROM views "
                               "WHERE kind='group.status.project' AND scope=?",(key,)).fetchone()
            require(group is not None and (group[3] < observed[0].revision or
                    (group[2],group[3]) == (observed[0].digest,observed[0].revision)))
            # A Desktop decision may advance its revision. No status is
            # published until that peer re-proves the exact same group hash
            # and the new receipt is independently committed on Portal.
            query = """SELECT envelope FROM proposals WHERE epoch_id=?
                AND json_extract(envelope,'$.actor_account_id')=?
                AND json_extract(envelope,'$.group_id')=?
                AND json_extract(envelope,'$.auth_revision')=?
                AND json_extract(envelope,'$.group_revision')=?"""
            args=(scope.epoch_id,scope.account_id,key,scope.revision,group[0])
            if proposal_id is None:
                query += " AND status IN ('pending_desktop','stored_in_desktop')"
            else:
                query += " AND proposal_id=?"
                args += (proposal_id,)
            row = db.execute(query+" ORDER BY rowid LIMIT 1",args).fetchone()
            require(read_current_scope() == scope and self._pair(db) == observed)
            return None if row is None else (row[0].encode("utf-8"),sha256(group[1].encode("utf-8")).hexdigest())

    def adopt_desktop_receipt(self, raw, receipt, *, reviewed_group_sha256, read_current_scope):
        """Advance only the same durable proposal and unchanged roster after Desktop commits."""
        from .haos_directory_receipts import DirectoryIssuer, _proposal, _STATUSES

        scope = read_current_scope()
        key,_ = self._view("group.status.project",scope)
        with self._open() as (db,observed):
            group = db.execute("SELECT revision,envelope,desktop_commit,desktop_revision FROM views "
                               "WHERE kind='group.status.project' AND scope=?",(key,)).fetchone()
            require(group is not None and sha256(group[1].encode("utf-8")).hexdigest() == reviewed_group_sha256
                    and group[3] <= observed[0].revision)
            data = _proposal(raw,self._binding,DirectoryIssuer(scope.account_id,scope.revision,key,group[0],scope.role))
            require(type(receipt) is dict and receipt.keys() == {"proposal_id","payload_sha256","status"}
                    and (receipt["proposal_id"],receipt["payload_sha256"]) ==
                        (data["proposal_id"],data["payload_sha256"]) and receipt["status"] in _STATUSES)
            identity=(scope.epoch_id,data["proposal_id"])
            row = db.execute("SELECT envelope,status FROM proposals WHERE epoch_id=? AND proposal_id=?",identity).fetchone()
            require(row is not None and row[0].encode("utf-8") == raw)
            before,after = row[1],receipt["status"]
            require(before == after or before == "pending_desktop" or
                    (before == "stored_in_desktop" and after in ("processed_in_desktop","rejected_in_desktop")))
            if before != after or (group[2],group[3]) != (observed[0].digest,observed[0].revision):
                def advance():
                    require(read_current_scope() == scope)
                    require(db.execute("UPDATE proposals SET status=? WHERE epoch_id=? AND proposal_id=? AND status=?",
                                       (after,*identity,before)).rowcount == 1)
                    require(db.execute("UPDATE views SET desktop_commit=?,desktop_revision=? "
                                       "WHERE kind='group.status.project' AND scope=? AND revision=?",
                                       (observed[0].digest,observed[0].revision,key,group[0])).rowcount == 1)

                self._write(db,observed,advance)
            require(read_current_scope() == scope)
            return {"proposal_id":data["proposal_id"],"status":after}

    def observe_proposal(self, proposal_id, *, read_current_scope):
        """Return status only for the same current account/group authorization."""
        from .haos_directory_receipts import _STATUSES

        if proposal_id is not None:
            p.uuid(proposal_id,random=True)
        scope = read_current_scope()
        key,_ = self._view("group.status.project",scope)
        with self._open() as (db,observed):
            query = """SELECT envelope,status FROM proposals WHERE epoch_id=?
                AND json_extract(envelope,'$.actor_account_id')=?
                AND json_extract(envelope,'$.group_id')=?
                AND json_extract(envelope,'$.auth_revision')=?"""
            args = (self._binding.epoch_id,scope.account_id,key,scope.revision)
            if proposal_id is not None:
                query += " AND proposal_id=?"
                args += (proposal_id,)
            row = db.execute(query+" ORDER BY rowid DESC LIMIT 1",args).fetchone()
            if row is None:
                require(proposal_id is None and read_current_scope() == scope and self._pair(db) == observed)
                return {"proposal_id":None,"status":"no_proposal"}
            require(row[1] in (_STATUSES | {"pending_desktop"}))
            value = p.loads(row[0].encode("utf-8"))
            require((value["actor_account_id"],value["auth_revision"],value["group_id"])
                        == (scope.account_id,scope.revision,key)
                    and read_current_scope() == scope and self._pair(db) == observed)
            return {"proposal_id":value["proposal_id"],"status":row[1]}

    def read_view(self, kind, *, read_current_scope, verify_desktop_record, verify_disclosure=None):
        """Read a current, independently witnessed projection, never just a cached copy."""
        require(callable(read_current_scope) and callable(verify_desktop_record))
        scope = read_current_scope()
        key,_ = self._view(kind,scope)
        with self._open() as (db,observed):
            row = db.execute("SELECT revision,envelope FROM views WHERE kind=? AND scope=?",(kind,key)).fetchone()
            require(row is not None)
            revision,text = row
            raw = text.encode("utf-8")
            value = p.loads(raw)
            require(p.canonical(value) == raw and verify_desktop_record(kind,key,revision,raw,observed[0]) is True
                    and (key or callable(verify_disclosure) and verify_disclosure(raw) is True)
                    and read_current_scope() == scope and self._pair(db) == observed)
            return value


def approved_fictional_disclosure(root, binding, raw):
    """Use only the one explicitly reviewed aggregate for this fictional pair.

    The private operator file is a release-time approval, not a way for a
    peer, browser, or version witness to certify itself. Re-read it at every
    publication. A different digest or expired review stays unavailable.
    """
    from datetime import datetime, timezone
    import stat

    from .access_policy import day
    from .haos_pair_setup import DESKTOP, PORTAL

    require(Path(root) in (DESKTOP,PORTAL) and type(binding) is Binding and binding.checked().contract_version == V2
            and not isolated_owned_login_image() and type(raw) is bytes and 0 < len(raw) <= p.PAYLOAD_LIMIT)
    _safe_ancestors(root)
    path = Path(root)/"directory-statistics-review.json"
    try:
        fd = os.open(path,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return False
    with os.fdopen(fd,"rb") as file:
        info = os.fstat(file.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_nlink == 1 and not info.st_mode & 0o077)
        approval_raw = file.read(1025)
    require(0 < len(approval_raw) <= 1024)
    approval = p.loads(approval_raw)
    require(type(approval) is dict and p.canonical(approval) == approval_raw
            and approval.keys() == {"fictional_only","desktop","portal","epoch","revision","as_of","sha256",
                                    "valid_until","reviews"})
    value = p.loads(raw)
    require(type(value) is dict and p.canonical(value) == raw and value.keys() ==
                {"projection_version","statistics_revision","as_of","periods","territory_totals"})
    now = datetime.now(timezone.utc)
    expiry = datetime.fromisoformat(approval["valid_until"])
    return (approval["fictional_only"] is True and value["projection_version"] == "1.0.0"
            and expiry.tzinfo is timezone.utc and now < expiry
            and expiry.timestamp()-now.timestamp() <= 86400
            and (approval["desktop"],approval["portal"],approval["epoch"]) == binding.identity()[:3]
            and (approval["revision"],day(approval["as_of"])) == (value["statistics_revision"],day(value["as_of"]))
            and approval["sha256"] == sha256(raw).hexdigest()
            and approval["reviews"] == ["small_cells","complements","prior_releases","visible_group_and_loans"])


def current_portal_directory_pointer(root,binding,*,authorize):
    """Observe the private slot for the live directory marker handshake only."""
    require(callable(authorize) and authorize() == binding)
    path = _slot(root,binding)
    _safe_ancestors(path.parent)
    _private(path.parent,directory=True)
    with _slot_lock(path.parent):
        _check_files(path,startup=True)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            pointer = _pointer(db,binding)
            require(authorize() == binding)
            return pointer.request_value()


def read_witnessed_fictional_statistics(scope, *, recheck, deadline):
    return _read_witnessed_view("congregation.statistics.project","",scope,recheck=recheck,deadline=deadline)


def read_witnessed_fictional_group(scope, *, recheck, deadline):
    from .haos_peer_transport import VerifiedDesktopScope

    require(type(scope) is VerifiedDesktopScope and scope.role in GROUP_ROLES)
    return _read_witnessed_view("group.status.project",p.uuid(scope.group_id),scope,
                                recheck=recheck,deadline=deadline)


def _read_witnessed_view(kind,key,scope,*,recheck,deadline,_with_desktop=False):
    """Release only the current imported singleton and currently approved counts.

    The stored Desktop pointer was obtained on mTLS during durable import.
    Its full revision/digest is checked with the independent marker alongside
    the Portal inventory on every read. A changed Desktop pointer (including
    another directory write) makes this read unavailable until re-confirmed.
    """
    from dataclasses import replace
    from time import monotonic

    from .haos_pair_setup import PORTAL
    from .haos_peer_transport import VerifiedDesktopScope

    require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.invitation is None
            and type(scope.binding) is Binding and scope.binding.checked().contract_version == "1.0.0"
            and callable(recheck) and monotonic() < deadline)
    binding = replace(scope.binding,contract_version=V2).checked()
    require((scope.installation_id,scope.epoch_id) == binding.identity()[1:3])
    gate = HAOSVersionGate.load(PORTAL,role="portal",channel="directory")
    path = _slot(PORTAL/"directory-journal",binding)
    _safe_ancestors(path.parent)
    _private(path.parent,directory=True)
    with _slot_lock(path.parent):
        _check_files(path,startup=True)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,isolation_level=None)) as db:
            def observe():
                require(monotonic() < deadline and recheck() == scope)
                row = db.execute("SELECT revision,envelope,desktop_commit,desktop_revision FROM views "
                                 "WHERE kind=? AND scope=?",(kind,key)).fetchone()
                require(row is not None)
                desktop = VersionPointer("desktop",row[3],row[2])
                return (desktop,_pointer(db,binding)),row

            before,row = observe()
            gate.verify_current(lambda:observe()[0],deadline=deadline)
            raw = row[1].encode("utf-8")
            value = p.loads(raw)
            require(p.canonical(value) == raw and observe() == (before,row))
            if key:
                require((value["group_id"],value["group_revision"]) == (key,row[0]))
            else:
                require(value["statistics_revision"] == row[0]
                        and approved_fictional_disclosure(PORTAL,binding,raw) is True)
            require(observe() == (before,row))
            return (value,before[0]) if _with_desktop else value
