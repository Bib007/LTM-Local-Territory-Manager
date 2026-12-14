"""D20 local transaction participant. No pairing, transport or activation API.

Only synthetic fixtures currently provision this schema. A guarded database
must not be opened by the normal Store startup until the remaining D20/G41
integration is implemented.
"""
import hashlib
import json
import os
import sqlite3
import stat
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class OutboxQuarantined(RuntimeError):
    pass


def require(condition):
    if not condition:
        raise OutboxQuarantined("Desktop outbox quarantined")


def canonical(value):
    """RFC 8785 integer/string subset; reject floating-point payloads.

    All fields of projection.invalidate are in this subset. Do not silently
    extend this encoder to projections containing coordinates or other floats.
    """
    if value is None or type(value) is bool or type(value) is str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if type(value) is int:
        require(abs(value) <= 9007199254740991)
        return str(value).encode("ascii")
    if type(value) is list:
        return b"[" + b",".join(canonical(item) for item in value) + b"]"
    if type(value) is dict:
        require(all(type(key) is str for key in value))
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return b"{" + b",".join(canonical(key) + b":" + canonical(value[key]) for key in keys) + b"}"
    raise OutboxQuarantined("Unsupported canonical payload")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def new_uuid():
    return str(uuid.uuid4())


def checked_uuid(value):
    require(type(value) is str and str(uuid.UUID(value)) == value)
    return value


def guard_path(root):
    root = Path(root)
    return root.parent / ("." + root.name + ".d20-guard.json")


def durable_replace(path, value):
    """File fsync, atomic same-directory replace, then directory fsync."""
    path = Path(path)
    require(not path.is_symlink())
    fd, name = tempfile.mkstemp(prefix=".d20-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def read_guard(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink())
    raw = path.read_bytes()
    value = json.loads(raw)
    require(canonical(value) == raw)
    return value


def local_mount(path):
    """Conservative Linux-only candidate check, not G41 physical proof."""
    resolved = str(Path(path).resolve())
    matches = []
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        before, after = line.split(" - ", 1)
        fields = before.split()
        mount = fields[4].replace(r"\040", " ").replace(r"\011", "\t").replace(r"\134", "\\")
        if resolved == mount or resolved.startswith(mount.rstrip("/") + "/"):
            matches.append((len(mount), fields[0], after.split()[0]))
    require(bool(matches))
    _, ident, kind = max(matches)
    require(kind in {"ext4", "xfs", "btrfs", "f2fs", "zfs", "overlay"})
    return ident


def verify_sqlite(db, root):
    require(not db.in_transaction)
    root = Path(root).resolve()
    devices = set()
    mounts = set()
    seen = set()
    for _, alias, filename in db.execute("PRAGMA database_list"):
        if alias == "temp":
            continue
        require(bool(filename) and alias.isidentifier())
        path = Path(filename)
        require(not path.is_symlink() and path.resolve().parent == root)
        info = path.stat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        require((info.st_dev, info.st_ino) not in seen)
        seen.add((info.st_dev, info.st_ino))
        devices.add(info.st_dev)
        mounts.add(local_mount(path))
        require(db.execute("PRAGMA " + alias + ".journal_mode").fetchone()[0].lower() == "delete")
        require(db.execute("PRAGMA " + alias + ".synchronous").fetchone()[0] == 2)
        if alias == "main":
            require(path.name == "indstillinger.sqlite3")
    require(len(devices) == len(mounts) == 1 and len(seen) >= 2)


# No automatic migration or bootstrap. The normal Store refuses this marker.
SCHEMA = """
CREATE TABLE main.d20_state (singleton INTEGER PRIMARY KEY CHECK(singleton=1), body TEXT NOT NULL);
CREATE TABLE main.d20_events (sequence INTEGER PRIMARY KEY CHECK(sequence>0),
    event_id TEXT NOT NULL UNIQUE, body TEXT NOT NULL);
CREATE TABLE main.d20_cards (
    local_id TEXT PRIMARY KEY, card_id TEXT NOT NULL UNIQUE,
    ownership TEXT NOT NULL CHECK(ownership IN ('desktop','reserved','unresolved')),
    card_revision INTEGER NOT NULL CHECK(card_revision>0),
    projection_revision INTEGER NOT NULL CHECK(projection_revision>=0),
    projected_loan_id TEXT, projected_account_id TEXT,
    CHECK((projected_loan_id IS NULL)=(projected_account_id IS NULL)));
CREATE TABLE main.d20_objects (
    module TEXT NOT NULL, local_id TEXT NOT NULL, object_id TEXT NOT NULL UNIQUE,
    revision INTEGER NOT NULL CHECK(revision>0), cycle_revision INTEGER NOT NULL CHECK(cycle_revision>=0),
    PRIMARY KEY(module,local_id));
"""


def registry_hash(db):
    return digest([list(map(list, db.execute("SELECT * FROM main.d20_cards ORDER BY local_id"))),
                   list(map(list, db.execute("SELECT * FROM main.d20_objects ORDER BY module,local_id")))])


def state(db):
    rows = db.execute("SELECT body FROM main.d20_state WHERE singleton=1").fetchall()
    require(len(rows) == 1)
    result = json.loads(rows[0][0])
    require(canonical(result).decode() == rows[0][0])
    return result


def initial_state(db, installation_id, peer_id, security_epoch_id, stream_id):
    return dict(contract_version="1.0.0", installation_id=checked_uuid(installation_id),
                peer_id=checked_uuid(peer_id), security_epoch_id=checked_uuid(security_epoch_id),
                stream_id=checked_uuid(stream_id), guard_revision=1, commit_watermark=0,
                commit_id=new_uuid(), stream_sequence=0, journal_head_sha256="0"*64,
                registry_sha256=registry_hash(db))


def journal_head(db, current):
    head = "0"*64
    sequence = 0
    for number, ident, raw in db.execute("SELECT sequence,event_id,body FROM main.d20_events ORDER BY sequence"):
        event = json.loads(raw)
        sequence += 1
        require(number == sequence == event["stream_sequence"] and ident == event["event_id"])
        require(canonical(event).decode() == raw and event["payload_sha256"] == digest(event["payload"]))
        for key in ("contract_version", "installation_id", "peer_id", "security_epoch_id", "stream_id"):
            require(event[key] == current[key])
        head = digest([head, event])
    require(sequence == current["stream_sequence"])
    return head


class DesktopOutbox:
    """Participant in Store.transaction; caller must use the existing Store lock.

    No send/read-for-send function is provided. D19 remains unconditionally
    quarantined. No ownership transition or recovery operation is provided.
    """
    def __init__(self, store):
        self.db = store.db
        self.lock = store.lock
        self.root = Path(store.root)
        self.path = guard_path(self.root)
        self.active = None
        self.poisoned = False
        # These TEMP triggers also catch direct SQL and undo of these tables.
        # Full cross-module and restore coverage remains a separate blocker.
        self.db.create_function("d20_record_write", 3, self._record_write)
        for module in ("cards", "loans", "completions"):
            for operation, old, new in (("INSERT", "NULL", "NEW.payload"),
                                        ("UPDATE", "OLD.payload", "NEW.payload"),
                                        ("DELETE", "OLD.payload", "NULL")):
                self.db.execute(
                    "CREATE TEMP TRIGGER d20_" + module + "_" + operation.lower() +
                    " BEFORE " + operation + " ON " + module + ".records BEGIN SELECT "
                    "d20_record_write('" + module + "'," + old + "," + new + "); END")

    def verify(self):
        require(not self.poisoned and not self.db.in_transaction)
        verify_sqlite(self.db, self.root)
        current = state(self.db)
        require(read_guard(self.path) == {"status": "committed", "state": current})
        require(current["registry_sha256"] == registry_hash(self.db))
        require(current["journal_head_sha256"] == journal_head(self.db, current))
        return current

    @contextmanager
    def writer(self):
        import fcntl  # unsupported platforms fail before a guarded mutation
        with self.lock:
            require(self.active is None and not self.poisoned)
            fd = os.open(str(self.path) + ".lock",
                         os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                previous = self.verify()
                ticket = _Ticket(self, previous)
                durable_replace(self.path, {"status": "pending", "state": previous,
                                            "next_commit_id": ticket.commit_id})
                self.active = ticket
                try:
                    yield ticket
                    require(ticket.finished)
                finally:
                    self.active = None
                    if not ticket.finished:
                        if not ticket.attempted and not self.db.in_transaction and state(self.db) == previous:
                            # Known in-process rollback only; never clear pending on startup.
                            require(registry_hash(self.db) == previous["registry_sha256"])
                            require(journal_head(self.db, previous) == previous["journal_head_sha256"])
                            durable_replace(self.path, {"status": "committed", "state": previous})
                        else:
                            self.poisoned = True
            except BaseException:
                # A guard I/O error or unknown outcome cannot be retried on this object.
                if self.active is None:
                    try:
                        if read_guard(self.path).get("status") != "committed":
                            self.poisoned = True
                    except BaseException:
                        self.poisoned = True
                raise
            finally:
                os.close(fd)

    def _record_write(self, module, old, new):
        ticket = self.active
        try:
            require(ticket is not None and not ticket.attempted and self.db.in_transaction)
            before = json.loads(old) if old is not None else None
            after = json.loads(new) if new is not None else None
            for record in (before, after):
                if record is None:
                    continue
                ident = record["id"] if module == "cards" else record["card_id"]
                require(ticket.ownership.get(ident) == "desktop")
                ticket.cards.add(ident)
            if module != "cards":
                ident = (after or before)["id"]
                key = (module, ident)
                cycle = module == "loans" and (before is None or after is None
                    or before.get("cycle_start") != after.get("cycle_start"))
                ticket.objects[key] = ticket.objects.get(key, False) or cycle
            return 1
        except BaseException:
            if ticket is not None:
                ticket.denied = True
            raise


class _Ticket:
    def __init__(self, owner, previous):
        self.owner = owner
        self.db = owner.db
        self.previous = previous
        self.commit_id = new_uuid()
        self.operation_id = new_uuid()
        self.request_id = new_uuid()
        self.ownership = dict(self.db.execute("SELECT local_id,ownership FROM main.d20_cards"))
        self.cards = set()
        self.objects = {}
        self.denied = self.attempted = self.finished = False

    def before_commit(self):
        require(self.db.in_transaction and not self.denied and not self.attempted)
        current = dict(self.previous)
        for (module, ident), cycle in sorted(self.objects.items()):
            self.db.execute("""INSERT INTO main.d20_objects VALUES(?,?,?,?,?)
                ON CONFLICT(module,local_id) DO UPDATE SET revision=revision+1,
                cycle_revision=cycle_revision+?""",
                (module, ident, new_uuid(), 1, int(module == "loans"), int(cycle)))
        for local_id in sorted(self.cards):
            row = self.db.execute("""SELECT card_id,card_revision,projection_revision,
                projected_loan_id,projected_account_id FROM main.d20_cards WHERE local_id=?""",
                (local_id,)).fetchone()
            require(row is not None)
            card, revision, projection, loan, account = row
            self.db.execute("UPDATE main.d20_cards SET card_revision=? WHERE local_id=?",
                            (revision+1, local_id))
            if loan is None:
                continue
            require(projection > 0)
            payload = dict(projection_version="1.0.0", card_id=checked_uuid(card),
                           previous_projection_revision=projection, projection_revision=projection+1,
                           scope="own_physical_loan", loan_id=checked_uuid(loan),
                           account_id=checked_uuid(account), reason="card_changed")
            self._append_invalidation(current, payload)
            self.db.execute("""UPDATE main.d20_cards SET projection_revision=?,
                projected_loan_id=NULL,projected_account_id=NULL WHERE local_id=?""",
                (projection+1, local_id))
        current.update(guard_revision=current["guard_revision"]+1,
                       commit_watermark=current["commit_watermark"]+1,
                       commit_id=self.commit_id, registry_sha256=registry_hash(self.db))
        self.db.execute("UPDATE main.d20_state SET body=? WHERE singleton=1",
                        (canonical(current).decode(),))
        self.next = current
        # From here on even a commit exception is an unknown outcome.
        self.attempted = True

    def _append_invalidation(self, current, payload):
        sequence = current["stream_sequence"] + 1
        event = {key: current[key] for key in ("contract_version", "installation_id",
                 "peer_id", "security_epoch_id", "stream_id")}
        event.update(operation_id=self.operation_id, request_id=self.request_id,
                     occurred_at=datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
                     event_id=new_uuid(), stream_sequence=sequence,
                     event_type="projection.invalidate", payload=payload, payload_sha256=digest(payload))
        self.db.execute("INSERT INTO main.d20_events VALUES(?,?,?)",
                        (sequence, event["event_id"], canonical(event).decode()))
        current["stream_sequence"] = sequence
        current["journal_head_sha256"] = digest([current["journal_head_sha256"], event])

    def after_commit(self):
        require(self.attempted and not self.db.in_transaction and state(self.db) == self.next)
        require(registry_hash(self.db) == self.next["registry_sha256"])
        require(journal_head(self.db, self.next) == self.next["journal_head_sha256"])
        durable_replace(self.owner.path, {"status": "committed", "state": self.next})
        self.finished = True
