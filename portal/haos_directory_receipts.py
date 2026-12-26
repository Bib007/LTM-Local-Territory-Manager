"""Normal fictional Beta proposal receipts in the separate directory journal.

Never opened by the browser or by the card workspace. The installed peer
adapter must supply its live, authenticated V2 pair and current D66 scope.
The external marker receives only revision and hash, never proposal fields.
"""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import os
import sqlite3

from . import content_profile as p
from .access_policy import GROUP_ROLES, require
from .contract_version import V2
from .haos_deployment import isolated_owned_login_image
from .haos_version_gate import HAOSVersionGate, VersionPointer
from .peer_pairing import Binding
from .storage import _SIDE_GROUP_REMAP, side_group_remap_table, _check_files, _private, _safe_ancestors, _slot_lock

_APP = 0x4C544452
_SCHEMA = 1
_KEYS = (
    "epoch_id", "proposal_id", "request_id", "operation_id", "payload_sha256",
    "actor_account_id", "auth_revision", "group_id", "group_revision", "name", "reason",
)
_STATUSES = frozenset(("stored_in_desktop", "processed_in_desktop", "rejected_in_desktop"))


@dataclass(frozen=True)
class DirectoryIssuer:
    account_id: str
    authorization_revision: int
    group_id: str
    group_revision: int
    role: str


def _proposal(raw, binding, issuer):
    require(type(raw) is bytes and 0 < len(raw) <= 4096 and type(issuer) is DirectoryIssuer
            and issuer.role in GROUP_ROLES)
    data = p.loads(raw)
    require(type(data) is dict and data.keys() == set(_KEYS) and p.canonical(data) == raw)
    for field in ("proposal_id", "request_id", "operation_id"):
        p.uuid(data[field], random=True)
    for field in ("epoch_id", "actor_account_id", "group_id"):
        p.uuid(data[field])
    require(type(data["payload_sha256"]) is str and len(data["payload_sha256"]) == 64
            and set(data["payload_sha256"]) <= set("0123456789abcdef")
            and all(type(data[k]) is int and 0 < data[k] < 2**53
                    for k in ("auth_revision", "group_revision"))
            and (data["epoch_id"], data["actor_account_id"], data["auth_revision"],
                 data["group_id"], data["group_revision"]) ==
                (binding.epoch_id, issuer.account_id, issuer.authorization_revision,
                 issuer.group_id, issuer.group_revision))
    for field, cap in (("name", 100), ("reason", 240)):
        value = data[field]
        require(type(value) is str and 0 < len(value) <= cap
                and value.strip() == value and value.isprintable())
    require(data["name"].startswith("TEST-"))
    return data


class DesktopDirectoryReceipts:
    """Opened only by an exact installed peer or by an explicit local operator."""

    def __init__(self, *, gate, binding, read_pair, recheck, deadline):
        from .haos_pair_setup import DESKTOP

        require(not isolated_owned_login_image() and type(gate) is HAOSVersionGate
                and gate._marker.channel == "directory" and type(binding) is Binding
                and binding.checked().contract_version == V2
                and binding.desktop_id == gate.settings.installation
                and callable(read_pair) and callable(recheck))
        gate.require_role("desktop")
        self.root = DESKTOP / "directory-journal"
        self.path = self.root / "proposals.sqlite3"
        self._gate, self._binding = gate, binding
        self._read_pair, self._recheck, self._deadline = read_pair, recheck, deadline

    def _live(self):
        self._gate._live(self._deadline)
        require(self._recheck() == self._binding)

    def _identity(self, db):
        require(db.execute("PRAGMA application_id").fetchone() == (_APP,)
                and db.execute("PRAGMA user_version").fetchone() == (_SCHEMA,)
                and db.execute("PRAGMA journal_mode").fetchone() == ("delete",)
                and db.execute("SELECT desktop,portal,epoch FROM state WHERE singleton=1").fetchall()
                    == [self._binding.identity()[:3]])

    def _pointer(self, db):
        self._identity(db)
        return _desktop_directory_pointer(db, self._binding)

    def _pair(self, db):
        self._live()
        other = self._read_pair()
        require(type(other) is VersionPointer and other.role == "portal")
        return self._pointer(db), other

    @contextmanager
    def _open(self):
        self._live()
        _safe_ancestors(self.root)
        _private(self.root, directory=True)
        with _slot_lock(self.root):
            _check_files(self.path, startup=True)
            with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw", uri=True, isolation_level=None)) as db:
                db.execute("PRAGMA synchronous=FULL")
                self._identity(db)
                observed = self._pair(db)
                self._gate.verify_current(lambda: self._pair(db), deadline=self._deadline)
                require(self._pair(db) == observed)
                yield db, observed
                self._live()

    def _append(self, db, observed, apply):
        ticket = self._gate.begin_write(observed, deadline=self._deadline)
        require(self._pair(db) == observed)
        db.execute("BEGIN IMMEDIATE")
        try:
            require(self._pair(db) == observed)
            value = apply()
            require(db.execute("UPDATE state SET revision=revision+1 WHERE singleton=1").rowcount == 1)
            committed = self._pointer(db)
            require(committed.revision == observed[0].revision+1)
            self._live()
            db.commit()
        except BaseException:
            if db.in_transaction:
                db.rollback()
            # Do not settle or retry a reserved write with an unknown outcome.
            raise
        advanced = (committed, observed[1])
        require(self._pair(db) == advanced)
        self._gate.finish_write(ticket, advanced, deadline=self._deadline)
        self._live()
        return value

    @staticmethod
    def _projection_revision(db, issuer):
        row = db.execute("SELECT revision FROM projections WHERE kind='group.status.project' AND scope=?",
                         (issuer.group_id,)).fetchone()
        require(row == (issuer.group_revision,))

    def publish_projection(self, kind, *, read_current_issuer, project, verify_disclosure=None):
        """Publish one exact Desktop-derived D66 view under the directory witness.

        project is the trusted installed Desktop producer and is called twice
        with the same revision. Statistics require explicit independent
        disclosure approval of the complete payload; publication is fixed to
        the whole congregation and never accepts a caller-selected filter.
        """
        require(kind in ("group.status.project","congregation.statistics.project")
                and callable(read_current_issuer) and callable(project))
        issuer = read_current_issuer()
        require(type(issuer) is DirectoryIssuer and issuer.role in GROUP_ROLES)
        grouped = kind == "group.status.project"
        require(callable(verify_disclosure) if not grouped else verify_disclosure is None)
        scope = p.uuid(issuer.group_id) if grouped else ""
        with self._open() as (db, observed):
            old = db.execute("SELECT revision FROM projections WHERE kind=? AND scope=?",(kind,scope)).fetchone()
            rev = 1 if old is None else old[0]+1

            def verified():
                require(read_current_issuer() == issuer and rev < 2**53)
                payload = project(rev)
                require(type(payload) is dict)
                if grouped:
                    from .congregation_view_routes import reviewed_roster_calendar_months
                    reviewed_roster_calendar_months(payload)
                    require((payload["group_id"],payload["group_revision"]) == (scope,rev)
                            and type(payload["members"]) is list and 0 < len(payload["members"]) <= 150)
                    for member in payload["members"]:
                        require(type(member) is dict and member.keys() == {
                            "publisher_id","display_name","physical_loans"}
                            and type(member["display_name"]) is str and member["display_name"].startswith("TEST-"))
                        p.uuid(member["publisher_id"])
                else:
                    require(payload.get("projection_version") == "1.0.0"
                            and payload.keys() == {"projection_version","statistics_revision","as_of",
                                                "periods","territory_totals"}
                            and payload["statistics_revision"] == rev
                            and verify_disclosure(payload) is True)
                envelope = p.canonical(payload)
                require(0 < len(envelope) <= 256 * 1024)
                return envelope.decode("utf-8")

            envelope = verified()

            def save():
                require(verified() == envelope)
                db.execute("INSERT INTO projections VALUES (?,?,?,?) ON CONFLICT(kind,scope) "
                           "DO UPDATE SET revision=excluded.revision,envelope=excluded.envelope",
                           (kind,scope,rev,envelope))

            self._append(db, observed, save)
            require(read_current_issuer() == issuer)
            return {"kind":kind,"revision":rev}

    def verify_group_digest(self, group_id, expected):
        """Compare internal evidence without returning the roster to a publisher."""
        p.uuid(group_id)
        with self._open() as (db,observed):
            row = db.execute("SELECT envelope FROM projections WHERE kind='group.status.project' AND scope=?",
                             (group_id,)).fetchone()
            return (row is not None and type(expected) is str
                    and sha256(row[0].encode("utf-8")).hexdigest() == expected
                    and self._pair(db) == observed)

    def current_group_revision(self, group_id):
        """Read only the exact current revision, not the group payload."""
        p.uuid(group_id)
        with self._open() as (db,observed):
            row = db.execute("SELECT revision FROM projections WHERE kind='group.status.project' AND scope=?",
                             (group_id,)).fetchone()
            require(self._pair(db) == observed)
            return 0 if row is None else row[0]

    def read_projection(self, kind, *, read_current_issuer):
        """Only the live staff member's own roster, or the one fixed aggregate."""
        require(kind in ("group.status.project","congregation.statistics.project")
                and callable(read_current_issuer))
        issuer = read_current_issuer()
        require(type(issuer) is DirectoryIssuer)
        grouped = kind == "group.status.project"
        require(not grouped or issuer.role in GROUP_ROLES)
        scope = p.uuid(issuer.group_id) if grouped else ""
        with self._open() as (db, observed):
            row = db.execute("SELECT revision,envelope FROM projections WHERE kind=? AND scope=?",
                             (kind,scope)).fetchone()
            require(row is not None and (not grouped or row[0] == issuer.group_revision)
                    and read_current_issuer() == issuer and self._pair(db) == observed)
            value = p.loads(row[1].encode("utf-8"))
            require(p.canonical(value) == row[1].encode("utf-8"))
            return value

    def receive(self, raw, *, read_current_issuer):
        """Store the exact request once; only acknowledge an independently witnessed commit."""
        require(callable(read_current_issuer))
        issuer = read_current_issuer()
        data = _proposal(raw, self._binding, issuer)
        digest = sha256(raw).hexdigest()
        key = data["epoch_id"], data["proposal_id"]
        with self._open() as (db, observed):
            self._projection_revision(db,issuer)
            rows = db.execute(
                "SELECT proposal_id,digest,envelope,status FROM proposals WHERE epoch_id=? "
                "AND (proposal_id=? OR request_id=? OR operation_id=?)",
                (*key, data["request_id"], data["operation_id"])).fetchall()
            require(read_current_issuer() == issuer)
            if rows:
                require(len(rows) == 1 and rows[0][:3] == (key[1], digest, raw.decode("utf-8"))
                        and rows[0][3] in _STATUSES)
                self._gate.verify_current(lambda: self._pair(db), deadline=self._deadline)
                status = rows[0][3]
            else:
                require(db.execute("SELECT count(*) FROM proposals").fetchone()[0] < 512)

                def store():
                    require(read_current_issuer() == issuer)
                    db.execute("INSERT INTO proposals VALUES (?,?,?,?,?,?,?,NULL)",
                        (*key, data["request_id"], data["operation_id"], digest,
                         raw.decode("utf-8"), "stored_in_desktop"))
                    return "stored_in_desktop"

                status = self._append(db, observed, store)
            require(read_current_issuer() == issuer)
            return {"proposal_id":key[1], "payload_sha256":data["payload_sha256"], "status":status}


    def read_reviewed_group_side_stage(self, plan, *, recheck):
        from .haos_peer_transport import CommittedGroupRemap,GroupSideReceipt

        require(type(plan) is CommittedGroupRemap and callable(recheck))
        value=plan.side_row(self._binding)
        with self._open() as (db,observed):
            require(recheck()==plan and side_group_remap_table(db))
            require(db.execute("SELECT * FROM transfer_group_side_stage WHERE account_id=?",
                               (value[0],)).fetchone()==value)
            require(self._pair(db)==observed and recheck()==plan)
            return GroupSideReceipt(plan,"directory","desktop",*observed).checked()

    def stage_reviewed_group_remap(self, plan, *, recheck):
        """Stage prospectively in this actual directory journal; do not import views."""
        from .haos_peer_transport import CommittedGroupRemap

        require(type(plan) is CommittedGroupRemap and callable(recheck))
        value=plan.side_row(self._binding)
        with self._open() as (db,observed):
            require(recheck()==plan)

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
                self._append(db,observed,record)
            return self._pair(db)[0]

    def observe_old_group_ib_drain(self, intent):
        """Exact witnessed Desktop counterpart to the Portal pilot IB queue."""
        from dataclasses import replace
        from .haos_ib_anchor import ib_case_slot,validate_ib_case
        from .haos_peer_transport import VerifiedGroupIntent

        require(type(intent) is VerifiedGroupIntent and intent.scope.enabled is True
                and intent.scope.role == "publisher"
                and replace(intent.scope.binding,contract_version=V2) == self._binding)
        scope = intent.scope
        with self._open() as (db,observed):
            found = False
            rows = db.execute("SELECT anchor,envelope FROM ib_cases WHERE status='pending_admin' LIMIT 129").fetchall()
            require(len(rows)<=128)
            for slot,envelope in rows:
                raw = envelope.encode("utf-8")
                parsed = p.loads(raw)
                require(type(parsed) is dict and type(parsed.get("anchor")) is dict)
                anchor = parsed["anchor"]
                case = validate_ib_case(raw,anchor)
                require(slot == ib_case_slot(anchor,case.get("kind","date")))
                if anchor["account_id"] == scope.account_id:
                    require((anchor["epoch_id"],anchor["publisher_id"]) == (scope.epoch_id,scope.publisher_id))
                    found = True
            require(self._pair(db)==observed)
            return (*observed,found)

    def receive_fictional_ib(self, raw, *, verify_active_anchor, decision=None):
        """Persist the exact normal fictional IB proposal, with an optional admin decision."""
        from .haos_ib_anchor import confirmed_ib_projection, ib_case_slot, validate_ib_case

        require(callable(verify_active_anchor) and type(raw) is bytes and 0 < len(raw) <= 4096)
        anchor = p.loads(raw)["anchor"]
        case = validate_ib_case(raw,anchor)
        require(verify_active_anchor(anchor) is True and anchor["epoch_id"] == self._binding.epoch_id)
        digest = sha256(raw).hexdigest()
        kind = case.get("kind","date")
        identity = ib_case_slot(anchor,kind)
        if kind in ("address","note"):
            from datetime import datetime
            from zoneinfo import ZoneInfo
            require(case["ib_date"] <= datetime.now(ZoneInfo("Europe/Copenhagen")).date().isoformat())
        if kind == "address":
            require(decision is None)
        if decision is not None:
            require(type(decision) is dict and decision.keys() == {"case_id","digest","status","actor"}
                    and (decision["case_id"],decision["digest"]) == (case["case_id"],digest)
                    and decision["status"] in ("approved","rejected")
                    and type(decision["actor"]) is str and 0 < len(decision["actor"]) <= 160)

        with self._open() as (db,observed):
            row = db.execute("SELECT envelope,status,decided_by FROM ib_cases WHERE anchor=?",(identity,)).fetchone()
            encoded = raw.decode("utf-8")
            require(row is None or row[0] == encoded)
            if decision is None:
                first = ("approved","verified-fictional-address") if kind == "address" else ("pending_admin",None)
                status,actor = first if row is None else row[1:]
            else:
                status,actor = decision["status"],decision["actor"]
                require(row is not None and (row[1:] == ("pending_admin",None) or row[1:] == (status,actor)))
            if row != (encoded,status,actor):
                def apply():
                    require(verify_active_anchor(anchor) is True)
                    db.execute("INSERT INTO ib_cases VALUES (?,?,?,?) ON CONFLICT(anchor) DO UPDATE SET "
                               "status=excluded.status,decided_by=excluded.decided_by",(identity,encoded,status,actor))

                self._append(db,observed,apply)
            require(verify_active_anchor(anchor) is True)
            result = {"case_id":case["case_id"],"digest":digest,"status":status}
            projection = confirmed_ib_projection(case,status)
            if projection is not None:
                result["projection"] = projection
            return result

    def observe(self, raw, *, read_current_issuer):
        """Read only the exact current owner's already received proposal."""
        require(callable(read_current_issuer))
        issuer = read_current_issuer()
        data = _proposal(raw, self._binding, issuer)
        digest = sha256(raw).hexdigest()
        with self._open() as (db, observed):
            self._projection_revision(db,issuer)
            row = db.execute("SELECT digest,envelope,status FROM proposals WHERE epoch_id=? AND proposal_id=?",
                             (data["epoch_id"],data["proposal_id"])).fetchone()
            require(read_current_issuer() == issuer and self._pair(db) == observed)
            if row is None:
                return None
            require(row[:2] == (digest,raw.decode("utf-8")) and row[2] in _STATUSES)
            return {"proposal_id":data["proposal_id"], "payload_sha256":data["payload_sha256"], "status":row[2]}

    def decide(self, store, accounts, token, *, proposal_id, expected_digest, outcome):
        """Commit a fictional admin's explicit review; never modify the roster."""
        from haos_normal_desktop_issue import _fictional_source
        from profile_accounts import ProfileAccounts
        from .haos_pair_setup import DESKTOP

        p.uuid(proposal_id, random=True)
        require(type(expected_digest) is str and len(expected_digest) == 64
                and set(expected_digest) <= set("0123456789abcdef")
                and outcome in ("processed_in_desktop", "rejected_in_desktop")
                and type(accounts) is ProfileAccounts and accounts.root.resolve() == store.root.resolve()
                and _fictional_source(store, DESKTOP))
        args = (self._binding.epoch_id, proposal_id)
        with accounts.authorized_session(token) as admin, self._open() as (db, observed):
            require(not admin["desk_only"] and {"users.manage", "roles.manage"} <= admin["permissions"])
            row = db.execute("SELECT digest,status,decided_by FROM proposals WHERE epoch_id=? AND proposal_id=?",
                             args).fetchone()
            require(row is not None and row[0] == expected_digest)
            if row[1] == "stored_in_desktop":
                require(row[2] is None)

                def apply():
                    require(db.execute("UPDATE proposals SET status=?,decided_by=? WHERE epoch_id=? "
                                       "AND proposal_id=? AND digest=? AND status='stored_in_desktop' "
                                       "AND decided_by IS NULL", (outcome, admin["id"], *args,
                                                                  expected_digest)).rowcount == 1)

                self._append(db, observed, apply)
            else:
                require(row[1:] == (outcome, admin["id"]))
                self._gate.verify_current(lambda: self._pair(db), deadline=self._deadline)
            return {"proposal_id":proposal_id,"status":outcome}


def _desktop_directory_pointer(db, binding):
    import rfc8785

    rev, = db.execute("SELECT revision FROM state WHERE singleton=1").fetchone()
    require(type(rev) is int and 1 <= rev < 2**53)
    contents = [list(row) for row in db.execute(
        "SELECT epoch_id,proposal_id,request_id,operation_id,digest,envelope,status,decided_by "
        "FROM proposals ORDER BY epoch_id,proposal_id")]
    views = [list(row) for row in db.execute(
        "SELECT kind,scope,revision,envelope FROM projections ORDER BY kind,scope")]
    schema = [list(row) for row in db.execute(
        "SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL ORDER BY name")]
    # B62's request size cap does not apply to a private persisted inventory.
    # Only the resulting digest/revision pair crosses the witness connection.
    ib = [list(row) for row in db.execute(
        "SELECT anchor,envelope,status,decided_by FROM ib_cases ORDER BY anchor")]
    parts = ["haos-beta-directory-receipts/1", list(binding.fields()),rev,schema,contents,views,ib]
    if side_group_remap_table(db):
        parts.append([list(row) for row in db.execute("SELECT * FROM transfer_group_side_stage ORDER BY account_id")])
    raw = rfc8785.dumps(parts)
    return VersionPointer("desktop", rev, sha256(raw).hexdigest())


def current_desktop_directory_pointer(directory,binding,*,authorize):
    """Observe the private slot for the live directory marker handshake only."""
    from .haos_pair_setup import DESKTOP

    require(Path(directory) == DESKTOP/"directory-journal" and type(binding) is Binding
            and binding.checked().contract_version == V2 and not isolated_owned_login_image()
            and callable(authorize) and authorize() == binding)
    path = Path(directory)/"proposals.sqlite3"
    _safe_ancestors(path.parent)
    _private(path.parent,directory=True)
    with _slot_lock(path.parent):
        _check_files(path,startup=True)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            require(db.execute("PRAGMA application_id").fetchone() == (_APP,)
                    and db.execute("PRAGMA user_version").fetchone() == (_SCHEMA,)
                    and db.execute("SELECT desktop,portal,epoch FROM state WHERE singleton=1").fetchall()
                        == [binding.identity()[:3]])
            observed = _desktop_directory_pointer(db,binding)
            require(authorize() == binding)
            return observed.request_value()


def initial_desktop_directory_pointer(directory, binding):
    """Report only an existing empty baseline; no new state is derived."""
    from .haos_pair_setup import DESKTOP

    require(Path(directory) == DESKTOP/"directory-journal" and type(binding) is Binding
            and binding.checked().contract_version == V2 and not isolated_owned_login_image())
    path = Path(directory)/"proposals.sqlite3"
    _safe_ancestors(path.parent)
    _private(path.parent,directory=True)
    with _slot_lock(path.parent):
        _check_files(path,startup=True)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            require(db.execute("PRAGMA application_id").fetchone() == (_APP,)
                    and db.execute("PRAGMA user_version").fetchone() == (_SCHEMA,)
                    and db.execute("SELECT revision,desktop,portal,epoch FROM state WHERE singleton=1").fetchall()
                        == [(1,*binding.identity()[:3])]
                    and all(db.execute("SELECT 1 FROM "+table+" LIMIT 1").fetchone() is None
                            for table in ("proposals","projections","ib_cases")))
            return _desktop_directory_pointer(db,binding)


def prepare_desktop_directory_receipts(*, directory, binding, approve_fictional):
    """Create an empty unregistered slot. Creates neither a marker nor authority."""
    from .haos_pair_setup import DESKTOP
    from .storage import _create_file

    require(approve_fictional is True and not isolated_owned_login_image()
            and type(binding) is Binding and binding.checked().contract_version == V2
            and Path(directory) == DESKTOP / "directory-journal")
    directory = Path(directory)
    # The slot must not exist yet; validate its parent before creating it.
    _safe_ancestors(directory.parent)
    directory.mkdir(mode=0o700, exist_ok=False)
    _safe_ancestors(directory)
    _private(directory, directory=True)
    path = Path(directory) / "proposals.sqlite3"
    _create_file(path)
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True)) as db, db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute(f"PRAGMA application_id={_APP}")
        db.execute(f"PRAGMA user_version={_SCHEMA}")
        db.execute("CREATE TABLE state (singleton INTEGER PRIMARY KEY CHECK(singleton=1), "
                   "revision INTEGER NOT NULL CHECK(revision>=1), desktop TEXT NOT NULL, "
                   "portal TEXT NOT NULL, epoch TEXT NOT NULL) STRICT")
        db.execute("INSERT INTO state VALUES (1,1,?,?,?)", binding.identity()[:3])
        db.execute("CREATE TABLE ib_cases (anchor TEXT PRIMARY KEY,envelope TEXT NOT NULL, "
                   "status TEXT NOT NULL CHECK(status IN ('pending_admin','approved','rejected')), "
                   "decided_by TEXT) STRICT")
        db.execute("CREATE TABLE projections (kind TEXT NOT NULL CHECK(kind IN "
                   "('group.status.project','congregation.statistics.project')), scope TEXT NOT NULL, "
                   "revision INTEGER NOT NULL CHECK(revision>=1), envelope TEXT NOT NULL, "
                   "PRIMARY KEY(kind,scope)) STRICT")
        db.execute("CREATE TABLE proposals (epoch_id TEXT NOT NULL, proposal_id TEXT NOT NULL, "
                   "request_id TEXT NOT NULL, operation_id TEXT NOT NULL, digest TEXT NOT NULL, "
                   "envelope TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN "
                   "('stored_in_desktop','processed_in_desktop','rejected_in_desktop')), decided_by TEXT, "
                   "PRIMARY KEY(epoch_id,proposal_id), UNIQUE(epoch_id,request_id), "
                   "UNIQUE(epoch_id,operation_id)) STRICT")
    # Keep the new database and directory entry durable before any operator
    # is allowed to configure its independent initial marker.
    for item in (path, Path(directory), Path(directory).parent):
        fd = os.open(item, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


_FRAME = b"LTMD66P\x01"
_MAX_FRAME = 5000
_OPERATIONS = frozenset(("deliver", "observe"))


def _send_frame(link, value, *, check, remaining):
    raw = p.canonical(value)
    require(0 < len(raw) <= _MAX_FRAME)
    check()
    link.settimeout(remaining())
    link.sendall(_FRAME + len(raw).to_bytes(2, "big") + raw)
    check()


def _receive_frame(link, *, check, remaining):
    def exact(size):
        raw = bytearray()
        while len(raw) < size:
            check()
            link.settimeout(remaining())
            chunk = link.recv(size-len(raw))
            require(chunk)
            raw.extend(chunk)
        return bytes(raw)

    require(exact(len(_FRAME)) == _FRAME)
    size = int.from_bytes(exact(2), "big")
    require(0 < size <= _MAX_FRAME)
    raw = exact(size)
    value = p.loads(raw)
    require(type(value) is dict and p.canonical(value) == raw)
    check()
    return value


def serve_desktop_proposal(link, journal, *, read_current_issuer):
    """Serve one request after the exact directory-channel V2 handshake."""
    require(type(journal) is DesktopDirectoryReceipts and callable(read_current_issuer))

    def remaining():
        return journal._deadline - journal._gate._live(journal._deadline)

    question = _receive_frame(link, check=journal._live, remaining=remaining)
    require(question.keys() == {"operation","proposal"} and question["operation"] in _OPERATIONS
            and type(question["proposal"]) is dict)
    raw = p.canonical(question["proposal"])
    operation = journal.receive if question["operation"] == "deliver" else journal.observe
    receipt = operation(raw, read_current_issuer=read_current_issuer)
    _send_frame(link, {"proposal_sha256":sha256(raw).hexdigest(),"receipt":receipt},
                check=journal._live, remaining=remaining)


def request_desktop_proposal(link, *, operation, raw, binding, read_current_issuer,
                             verify_proposal, authorize, deadline):
    """Send only a still-current committed Portal record; never retry implicitly."""
    from time import monotonic

    require(operation in _OPERATIONS and type(binding) is Binding and binding.checked().contract_version == V2
            and callable(verify_proposal) and callable(authorize) and callable(read_current_issuer)
            and type(deadline) in (float,int) and monotonic() < deadline)
    issuer = read_current_issuer()
    data = _proposal(raw, binding, issuer)

    def remaining():
        value = deadline-monotonic()
        require(value > 0)
        return value

    def check():
        remaining()
        require(authorize() == binding and read_current_issuer() == issuer and verify_proposal(raw) is True)

    _send_frame(link, {"operation":operation,"proposal":data}, check=check, remaining=remaining)
    reply = _receive_frame(link, check=check, remaining=remaining)
    require(reply.keys() == {"proposal_sha256","receipt"} and reply["proposal_sha256"] == sha256(raw).hexdigest())
    receipt = reply["receipt"]
    if receipt is None:
        require(operation == "observe")
    else:
        require(type(receipt) is dict and receipt.keys() == {"proposal_id","payload_sha256","status"}
                and receipt["proposal_id"] == data["proposal_id"]
                and receipt["payload_sha256"] == data["payload_sha256"] and receipt["status"] in _STATUSES)
    check()
    return receipt
