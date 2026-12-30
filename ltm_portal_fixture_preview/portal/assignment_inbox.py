"""D21 bounded synthetic D->P receiver.

Not mounted by the browser or D19 listener. Only a separately provisioned,
private B08 development fixture may open this adapter. Its out-of-band
Desktop witness is a test seam, not independent G41 evidence. No recovery,
production activation, release, P->D application or arbitrary mutation API.
"""
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timezone
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Lock
from uuid import uuid4

import rfc8785

from .access_policy import AccessDenied, require, uuid, emergency_stopped
from .account_administration import AccountAdministration
from .assignment_sync import parse_request, portal_outbox_high, read_portal_prefix
from .card_assignments import DesktopEvidence, _pack, _load
from .peer_listener import _validator
from .peer_pairing import Binding, PairingRegistry
from .reservations import Reservations, ClosingAckEvidence
from .card_delivery import ProtectedCardDelivery
from .targeted_sync import TargetedInboxMixin
from .haos_targeted_reservation import decode_targeted_offer
from .ib import IBChanges, OPS as IB_OPERATIONS
from .access_policy import AccessPolicy
from .card_diagnostics import emit_card_event
from .domain_guard import _verified_scope, marked, require_domain
from .peer_tls import BoundPortalTLS
from .storage import DB_NAME, _check_files, _existing_header, _private, _slot_lock, _validate, _scripts, SCHEMA_VERSION
from .sync_identity import journal_peer
from . import sync_directory
from .contract_version import directory, fixture_contract, V2

HAOS_PAIRED_FICTIONAL_SLOT = Path("/data/ltm2-private-home/paired-fictional-beta")
_ZERO = "0"*64
_STATE = ("desktop_id","portal_id","epoch_id","desktop_stream","portal_stream",
          "watermark","revision","commit_id","journal_head","witness_key_sha256")
_IB_REQUESTS = frozenset(kind for kind, _ in IB_OPERATIONS.values())
_DESKTOP_RECEIPTS = """
    SELECT sequence,event_id,envelope_sha256,commit_id FROM d21_inbox
    UNION ALL
    SELECT e.stream_sequence,e.event_id,r.envelope_sha256,b.commit_id FROM c65_inbound_receipts r
    JOIN c65_events e ON e.event_id=r.event_id AND e.event_type='ib.case.result'
    JOIN d21_batches b ON e.stream_sequence BETWEEN b.first_sequence AND b.last_sequence
"""


def _digest(obj):
    return hashlib.sha256(rfc8785.dumps(obj)).hexdigest()


def _cell(value):
    if type(value) is bytes:
        return ["blob",len(value),hashlib.sha256(value).hexdigest()]
    if type(value) is int:
        return ["int",str(value)]
    if type(value) is float:
        return ["real",value.hex()]
    return value


def _db_hash(db):
    # Include every domain/journal/identity table and its schema. D19's
    # independently updated clock high-water is checked by D19, not frozen
    # by this sidecar. This is deliberately small-fixture-only hashing.
    schema = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").fetchall()
    data = []
    for kind,name,_,_ in schema:
        if kind == "table" and not name.startswith("sqlite_") and name != "d19_clock":
            quoted = '"' + name.replace('"','""') + '"'
            rows = [[_cell(v) for v in row] for row in db.execute("SELECT * FROM "+quoted)]
            data.append([name,sorted(rows,key=rfc8785.dumps)])
    return _digest([schema,data])


def _state(db):
    row = db.execute("SELECT "+",".join(_STATE)+" FROM d21_state WHERE singleton=1").fetchone()
    require(row is not None)
    return dict(zip(_STATE,row))


def _write_guard(path, value):
    require(not path.is_symlink())
    fd,name = tempfile.mkstemp(prefix=".d21-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as file:
            file.write(rfc8785.dumps(value))
            file.flush()
            os.fsync(file.fileno())
        os.replace(name,path)
        directory = os.open(path.parent,os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _clear_pending(path):
    path.unlink()
    directory = os.open(path.parent,os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _read_guard(path):
    _private(path)
    fd = os.open(path,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as file:
        raw = file.read(16385)
    require(len(raw) <= 16384)
    value = json.loads(raw)
    require(type(value) is dict and rfc8785.dumps(value) == raw)
    return value


def _mark(db):
    return {"status":"committed","state":_state(db),"db_sha256":_db_hash(db)}


def _wire_state(state, portal_high=0):
    return dict(guard=dict(state="intact",guard_revision=state["revision"],
                           commit_watermark=state["revision"]-1,
                           journal_head_sha256=state["journal_head"]),
                outbound=dict(stream_id=state["portal_stream"],sequence=portal_high),
                inbound=dict(stream_id=state["desktop_stream"],sequence=state["watermark"]))


def _ack(state, commit_id, sequence):
    return dict(stream_id=state["desktop_stream"],security_epoch_id=state["epoch_id"],
                contiguous_sequence=sequence,committed_watermark=sequence,commit_id=commit_id)


def _response(message, result, clock):
    response = {key:message[key] for key in ("contract_version","request_id","operation_id","endpoint")}
    response.update(status="committed",committed_at=clock().isoformat().replace("+00:00","Z"),result=result)
    version = message["contract_version"]
    validator = _validator(version).evolve(schema={"$ref":
        f"https://localterritorymanager.com/contracts/{directory(version)}/messages.schema.json#/$defs/syncResponse"})
    require(validator.is_valid(response))
    return _pack(response)


@dataclass(frozen=True)
class _LocalDomainWindow:
    source: object
    deadline: datetime
    window: object
    tls_witness: tuple
    watermark: int
    journal_head: str


@dataclass(frozen=True)
class _OwnedFixtureWriter:
    """The exact SQLite connection opened by this fixture, not a caller DB."""
    inbox: object
    db: sqlite3.Connection
    inode: tuple


class _GuardedDomainAction:
    """One bounded action; no connection or result is returned to the caller."""

    __slots__ = ("_db", "_inbox", "_source", "_operation", "_checks", "_result", "_attempted", "_published")

    def __init__(self, db, inbox, source, operation):
        self._db,self._inbox,self._source,self._operation = db,inbox,source,operation
        self._checks = self._result = None
        self._attempted = self._published = False

    def execute(self, session, *, evidence=None, group_id=None):
        require(self._db is not None and not self._attempted)
        self._attempted = True
        self._result,self._checks = self._inbox._evaluate_guarded_action(
            self._db,self._source,self._operation,session,evidence=evidence,group_id=group_id)

    def published(self):
        require(self._published)
        return self._result


class SyntheticInbox(TargetedInboxMixin):
    """Exclusive B08 temporary fixture, not a configurable listener service.

    source is an explicitly trusted LOCAL synthetic evidence adapter. Its
    callbacks are read-only, contain no network I/O, and must retain the
    original proof window. No source or proof is deserialized from a request.
    """
    def __init__(self, path, registry, binding, credential_id, desktop_stream, portal_stream, *, witness_key, tls,
                 synthetic_ib_enabled=False, fixture_marker=None, haos_fictional_slot=False, trusted_recipient=None):
        self.path = Path(path)
        require(type(haos_fictional_slot) is bool
                and os.name == "posix" and self.path.name == DB_NAME
                and type(registry) is PairingRegistry and registry.path == self.path
                and type(binding) is Binding)
        if haos_fictional_slot:
            # Nothing from HTTP or Supervisor options can select this path.
            # Only the versioned internal bridge may call it, and only for
            # an already provisioned V2 candidate owned by this app.
            require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1"
                    and self.path.parent == HAOS_PAIRED_FICTIONAL_SLOT
                    and binding.contract_version == V2)
            _check_files(self.path, startup=True)
            _existing_header(self.path)
            _private(self.path.with_name(".d21-guard.json"))
            require(not os.path.lexists(self.path.with_name(".d21-pending.json")))
        else:
            require(self.path.parent.parent == Path("/tmp").resolve()
                    and self.path.parent.name.startswith("ltm-portal-b08-"))
        self._haos_fictional_slot = haos_fictional_slot
        self._initialize(registry, binding, credential_id, desktop_stream, portal_stream,
                         witness_key=witness_key, tls=tls, synthetic_ib_enabled=synthetic_ib_enabled,
                         fixture_marker=fixture_marker, trusted_recipient=trusted_recipient)

    def _initialize(self, registry, binding, credential_id, desktop_stream, portal_stream, *,
                    witness_key, tls, synthetic_ib_enabled, fixture_marker, trusted_recipient):
        """Shared guarded journal machinery; callers must separately admit their fixed slot."""
        self.registry, self.binding = registry,binding.checked()
        self._init_targeted_intake(trusted_recipient)
        self.credential_id = uuid(credential_id)
        self.desktop_stream,self.portal_stream = uuid(desktop_stream),uuid(portal_stream)
        require(self.desktop_stream != self.portal_stream)
        require(type(witness_key) is bytes and len(witness_key) == 32)
        require(type(tls) is BoundPortalTLS)
        require(type(synthetic_ib_enabled) is bool and (not synthetic_ib_enabled or binding.contract_version == V2))
        require(fixture_marker is None or (binding.contract_version == V2 and callable(fixture_marker)))
        self._fixture_marker = fixture_marker
        self._synthetic_ib_enabled = synthetic_ib_enabled
        self._tls = tls
        self._witness_key = witness_key
        self._local_window = None
        self._active_writer = None
        from contextvars import ContextVar
        self._transfer_disabled_snapshot = ContextVar("ltm_private_transfer_disabled_snapshot",default=None)
        self._target_activation = ContextVar("ltm_private_target_activation",default=None)
        self._writer_lifetime = Lock()
        self.guard = self.path.with_name(".d21-guard.json")
        self.pending = self.path.with_name(".d21-pending.json")
        self.clock = lambda: datetime.fromtimestamp(self.registry.clock(),timezone.utc)

    @contextmanager
    def _db(self):
        _check_files(self.path,startup=True)
        _existing_header(self.path)
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,
                                     isolation_level=None,timeout=5)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
                    and db.execute("PRAGMA user_version").fetchone()[0] >= 19)
            require(fixture_contract(db) == self.binding.contract_version)
            if self.binding.contract_version == V2:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                require(21 <= version <= SCHEMA_VERSION)
                _validate(db,_scripts(V2),version)
            yield db

    def _identity(self, db, state, *, domain=False):
        require((state["desktop_id"],state["portal_id"],state["epoch_id"]) ==
                self.binding.identity()[:3]
                and (state["desktop_stream"],state["portal_stream"]) ==
                (self.desktop_stream,self.portal_stream)
                and state["witness_key_sha256"] == hashlib.sha256(self._witness_key).hexdigest()
                and journal_peer(db) == self.binding.desktop_id)
        source = db.execute("SELECT peer_id,stream_id,last_sequence FROM c16_source").fetchone()
        require(source == ((self.binding.desktop_id,self.desktop_stream,state["watermark"])
                           if state["watermark"] else None))
        high = state["watermark"]
        require(db.execute("SELECT count(*),count(DISTINCT sequence),count(DISTINCT event_id),"
                           "coalesce(max(sequence),0) FROM ("+_DESKTOP_RECEIPTS+")").fetchone() == (high,)*4)
        require(sum(db.execute("SELECT count(*) FROM "+table).fetchone()[0]
                    for table in ("c16_receipts","c65_inbound_receipts")) == high)
        # D22 reads the common C64/C65 journal without adopting an ACK.
        return portal_outbox_high(db,self.binding,self.portal_stream)

    def provision(self):
        """Explicit one-time empty-history fixture ceremony; never recover."""
        require(not self._haos_fictional_slot)
        with _slot_lock(self.path.parent), self._db() as db:
            require(not os.path.lexists(self.guard) and not os.path.lexists(self.pending))
            self.registry._require_root(db)
            require(journal_peer(db) == self.binding.desktop_id
                    and self.registry._peer(db) == self.binding.identity())
            require(any(row[:3] == (self.credential_id,self.binding.desktop_pin,self.binding.portal_pin)
                        for row in self.registry._active(db,self.registry._now())))
            for table in ("d21_state","d21_inbox","d21_requests","d21_freezes","d21_batches",
                          "d21_operations","events","c65_events","assignments","c16_source",
                          "c16_projections","c64_reservations","c64_stream","c64_loans"):
                require(db.execute("SELECT 1 FROM "+table).fetchone() is None)
            commit_id = str(uuid4())
            before = _db_hash(db)
            _write_guard(self.pending,{"status":"pending","next_commit_id":commit_id})
            _write_guard(self.guard,{"status":"pending","next_commit_id":commit_id})
            db.execute("BEGIN IMMEDIATE")
            try:
                require(_db_hash(db) == before)
                db.execute("INSERT INTO d21_state VALUES(1,?,?,?,?,?,0,1,?,?,?)",
                           (*self.binding.identity()[:3],self.desktop_stream,self.portal_stream,commit_id,_ZERO,hashlib.sha256(self._witness_key).hexdigest()))
                mark = _mark(db)
                self._identity(db,mark["state"])
                db.commit()
            except BaseException:
                if db.in_transaction:
                    db.rollback()
                raise
            _write_guard(self.guard,mark)
            require(_mark(db) == mark)
            _clear_pending(self.pending)

    def _local_pin(self, connection):
        try:
            return self._tls.local_pin(connection,binding=self.binding,credential_id=self.credential_id,
                                       registry_now=self.registry.clock())
        except (ValueError,OSError):
            raise AccessDenied() from None

    def _live_transport(self, connection):
        require(self.registry.transport_binding(connection,local_pin=self._local_pin(connection),
                                                binding=self.binding) == self.credential_id)

    def _transport(self, db, connection):
        require(self.registry._transport_binding_locked(db,connection,
            local_pin=self._local_pin(connection),binding=self.binding) == self.credential_id)

    def _capture_local_window(self, db, message, mark, connection, source, window, deadline):
        """Only a NEW, verified, complete hello may enable offline actions.

        No deadline is issued from a retry, restored DB or browser assertion.
        D21's synthetic witness remains the trusted local proof provider.
        """
        state = mark["state"]
        if message["body"]["state"]["outbound"]["sequence"] != state["watermark"]:
            self._local_window = None
            return
        now = self.registry.clock()
        self.registry.deadlines.check(window,now)
        require(not os.path.lexists(self.pending) and _read_guard(self.guard) == mark == _mark(db))
        if int(deadline.timestamp()) <= now:
            self._local_window = None
            return
        try:
            tls_witness = self._tls._local_domain_witness(connection,binding=self.binding,
                credential_id=self.credential_id,registry_now=now)
            local_window = self.registry.deadlines.capture(now,int(deadline.timestamp()))
            self.registry.deadlines.check(window,self.registry.clock())
        except (ValueError,OSError):
            self._local_window = None
            raise AccessDenied() from None
        self._local_window = _LocalDomainWindow(source,deadline,local_window,tls_witness,
                                                state["watermark"],state["journal_head"])

    def _domain_transport(self, db, connection, source):
        if connection is not None:
            self._transport(db,connection)
            return
        permit = self._local_window
        require(type(permit) is _LocalDomainWindow and permit.source is source and db.in_transaction)
        now = self.registry.clock()
        self.registry.deadlines.check(permit.window,now)
        require(self.clock() < permit.deadline)
        state = _state(db)
        require((state["watermark"],state["journal_head"]) == (permit.watermark,permit.journal_head))
        self.registry._require_root(db)
        self.registry._instance(db,self.binding)
        require(self.registry._now() >= self.registry._time(db) and not emergency_stopped(db)
                and self.registry._peer(db) == self.binding.identity())
        matches = [r[0] for r in self.registry._active(db,self.registry._now())
                   if r[1:3] == (self.binding.desktop_pin,self.binding.portal_pin)]
        require(matches == [self.credential_id])
        try:
            self._tls._check_local_domain_witness(permit.tls_witness,binding=self.binding,
                credential_id=self.credential_id,registry_now=now)
        except (ValueError,OSError):
            self._local_window = None
            raise AccessDenied() from None

    def _proof(self, source, window):
        self.registry.deadlines.check(window,self.registry.clock())
        require(source.binding == self.binding and source.credential_id == self.credential_id
                and source.desktop_stream == self.desktop_stream and source.portal_stream == self.portal_stream)
        original = source.check()
        require(type(original) is datetime and original.tzinfo is timezone.utc and self.clock() < original)
        return original

    def _final(self, db, source, window, connection, checks, original):
        changes = db.total_changes
        deadlines = [original]
        for check in checks:
            deadlines.append(check())
        deadlines.append(self._proof(source,window))
        self._domain_transport(db,connection,source)
        self.registry.deadlines.check(window,self.registry.clock())
        require(db.in_transaction and db.total_changes == changes)
        require(all(type(d) is datetime and d.tzinfo is timezone.utc for d in deadlines)
                and self.clock() < min(deadlines))
        return min(deadlines)

    def _commit_gate(self, db, connection, window, deadline, *, source=None):
        # The scope exit re-reads both guard files. Preserve the aggregate
        # original deadline even if those filesystem checks took time.
        require(db.in_transaction)
        self._domain_transport(db,connection,source)
        self.registry.deadlines.check(window,self.registry.clock())
        require(self.clock() < deadline)

    def _independent_fixture_marker(self, op, commit_id, mark):
        if self._haos_fictional_slot:
            require(self._fixture_marker is not None)
        if self._fixture_marker is not None:
            # Give the fixture transport a copy, never access to the DB/writer.
            require(self._fixture_marker(op, commit_id, json.loads(_pack(mark))) is True)

    def _card_commit_event(self, code, mark, result="ok"):
        if self._haos_fictional_slot:
            emit_card_event("portal", code, result, revision=mark["state"]["revision"])

    def _finish_card_guard(self, db, mark, commit_id):
        self._card_commit_event("LTM-CARD-201", mark)
        try:
            _write_guard(self.guard, mark)
            require(_mark(db) == mark and _read_guard(self.guard) == mark)
        except Exception:
            self._card_commit_event("LTM-CARD-203", mark, "not-confirmed")
            raise
        self._card_commit_event("LTM-CARD-202", mark)
        self._independent_fixture_marker("finish", commit_id, mark)
        _clear_pending(self.pending)

    def _publish_check(self, db, mark, connection, source, window, deadline, *, domain=False):
        # Revalidate committed guard and live credential at the response
        # linearization point under the same writer lock. No domain callback
        # may extend the original aggregate deadline.
        db.execute("BEGIN IMMEDIATE")
        try:
            require(not os.path.lexists(self.pending) and _read_guard(self.guard) == mark == _mark(db))
            self._identity(db,mark["state"],domain=domain)
            self._domain_transport(db,connection,source)
            self._proof(source,window)
            self._domain_transport(db,connection,source)
            self.registry.deadlines.check(window,self.registry.clock())
            require(self.clock() < deadline)
        finally:
            db.rollback()

    def receive(self, raw, *, endpoint, connection, source):
        """Return response bytes only after DB and committed guard are durable."""
        start = self.registry.clock()
        window = self.registry.deadlines.capture(start,int(start)+5)
        original = self._proof(source,window)
        with _slot_lock(self.path.parent):
            self._live_transport(connection)
            with self._db() as db:
                require(not os.path.lexists(self.pending))
                old = _read_guard(self.guard)
                require(old.get("status") == "committed" and old == _mark(db))
                self._independent_fixture_marker("verify", None, old)
                state = old["state"]
                portal_high = self._identity(db,state)
                message = parse_request(raw,endpoint=endpoint,binding=self.binding,
                    desktop_stream=self.desktop_stream,portal_stream=self.portal_stream,
                    desktop_committed=0 if endpoint.endswith("/hello") else state["watermark"],portal_high=portal_high)
                self._check_incoming_context(db,message,source)
                accepted = self._accepted_acks(db)
                accepted_high = max(accepted,default=0)
                if endpoint.endswith("/exchange"):
                    require("ack" not in message["body"])
                    require(message["body"]["receive_after"]["sequence"] <= accepted_high)
                elif endpoint.endswith("/hello"):
                    require(message["body"]["state"]["inbound"]["sequence"] <= accepted_high)
                digest = _digest(message)
                previous = db.execute("""SELECT envelope_sha256,response FROM d21_requests
                    WHERE request_id=?""",(message["request_id"],)).fetchone()
                if previous:
                    require(previous[0] == digest)
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        require(_mark(db) == old)
                        deadline = self._final(db,source,window,connection,(),original)
                        db.rollback()
                    except BaseException:
                        if db.in_transaction:
                            db.rollback()
                        raise
                    self._publish_check(db,old,connection,source,window,deadline)
                    return previous[1]
                if endpoint.endswith("/exchange"):
                    # A newly observed inbound batch cannot refresh the old
                    # local source window, even if intake is still blocked.
                    if "batch" in message["body"]:
                        self._local_window = None

                require(db.execute("""SELECT 1 FROM d21_requests
                    WHERE operation_id=? OR idempotency_key=?""",
                    (message["operation_id"],message["idempotency_key"])).fetchone() is None)
                commit_id = str(uuid4())
                self._independent_fixture_marker("prepare", commit_id, old)
                # A separate fsynced pending fence survives even if replacing
                # the committed guard succeeds but its directory fsync fails.
                _write_guard(self.pending,{"status":"pending","next_commit_id":commit_id})
                _write_guard(self.guard,{"status":"pending","previous":old,"next_commit_id":commit_id})
                attempted = False
                try:
                    db.execute("BEGIN IMMEDIATE")
                    require(_mark(db) == old)
                    with _verified_scope(db,self,connection,source,window,original,old,commit_id):
                        self._transport(db,connection)
                        self._proof(source,window)
                        checks = []
                        accounts = AccountAdministration(db,freshness_for=sync_directory.account_freshness(db,source,self.clock))
                        api = self._api(db,accounts,source)
                        result = {}
                        local_ready = False
                        if endpoint.endswith("/hello"):
                            require(message["body"]["state"]["outbound"]["sequence"] >= state["watermark"]
                                    and source.verify_state(message["body"]["state"]) is True)
                            self._local_window = None
                            # A matching sequence count alone proves nothing:
                            # require an exact source witness of every already
                            # committed D21 envelope identity and hash.
                            if message["body"]["state"]["outbound"]["sequence"] == state["watermark"]:
                                verify = getattr(source,"verify_applied_prefix",None)
                                receipts = tuple(db.execute("SELECT sequence,event_id,envelope_sha256 FROM ("
                                                            +_DESKTOP_RECEIPTS+") ORDER BY sequence"))
                                local_ready = callable(verify) and verify(receipts) is True
                            result["outcome"] = "ready"
                        elif endpoint.endswith("/ack"):
                            ack = message["body"]["ack"]
                            number = ack["contiguous_sequence"]
                            require(number > 0)
                            if number in accepted:
                                require(accepted[number] == ack)
                            else:
                                require(number > accepted_high and number <= self._sent_high(db))
                                fresh = api._verified_ack(ack)
                                checks.append(lambda: api._fresh_all((fresh,)))
                            result["accepted_ack"] = ack
                            if number == portal_high:
                                # One surrender advances the shared P stream. The next
                                # reservation waits for an ACK covering that new prefix;
                                # never relax C64's exact current-high closing proof.
                                for card,generation,handover in db.execute(
                                    "SELECT card_id,generation,handover_id FROM c64_reservations "
                                    "WHERE state='digital_return_pending' ORDER BY card_id,generation LIMIT 1").fetchall():
                                    api.surrender(card,generation,handover,ack)
                        else:
                            batch = message["body"].get("batch")
                            if batch is not None:
                                result["ack"] = self._apply_batch(db,api,batch,state,commit_id,checks)
                            outgoing,more = read_portal_prefix(db,self.binding,self.portal_stream,
                                maximum=message["body"]["max_events"],
                                after=message["body"]["receive_after"]["sequence"])
                            if outgoing is not None:
                                result["batch"] = outgoing
                            result["more_available"] = more
                        transfer=self._transfer_disabled_snapshot.get()
                        if transfer is not None:
                            plan,event,recheck=transfer
                            payload=event["payload"]
                            remapped=accounts.state(payload["account_id"])
                            require(recheck()==plan and remapped is not None and remapped.enabled is payload["enabled"]
                                    and (remapped.publisher_id,remapped.group_id,remapped.revision,remapped.role)
                                    ==(payload["publisher_id"],payload["group_id"],payload["auth_revision"],"publisher"))
                        state = _state(db)
                        db.execute("UPDATE d21_state SET revision=revision+1,commit_id=? WHERE singleton=1",(commit_id,))
                        state = _state(db)
                        if not endpoint.endswith("/ack"):
                            result["state"] = _wire_state(state,self._identity(db,state))
                        response = _response(message,result,self.clock)
                        db.execute("INSERT INTO d21_requests VALUES(?,?,?,?,?)",
                            (message["request_id"],message["operation_id"],message["idempotency_key"],digest,response))
                        self._identity(db,state)
                        mark = _mark(db)
                        deadline = self._final(db,source,window,connection,checks,original)
                        # No authority callback after aggregate final_checks.
                    self._commit_gate(db,connection,window,deadline)
                    attempted = True
                    db.commit()
                except BaseException:
                    if db.in_transaction:
                        db.rollback()
                    if attempted:
                        self._card_commit_event("LTM-CARD-204", mark, "not-confirmed")
                    if not attempted and _mark(db) == old:
                        _write_guard(self.guard,old)
                        _clear_pending(self.pending)
                        self._card_commit_event("LTM-CARD-205", old, "not-confirmed")
                    raise
                # A failed/uncertain guard commit leaves no usable ACK.
                self._finish_card_guard(db, mark, commit_id)
                self._publish_check(db,mark,connection,source,window,deadline)
                if local_ready:
                    self._capture_local_window(db,message,mark,connection,source,window,deadline)
                return response

    def domain(self, operation, *, connection, source, session, evidence=None, group_id=None):
        """Existing live-TLS synthetic domain dispatcher."""
        require(connection is not None)
        return self._domain(operation,connection=connection,source=source,
                            session=session,evidence=evidence,group_id=group_id)

    def owned_card_read(self, operation, *, connection, source, session, group):
        """Read only for the same live owned-login group in the guarded D21 slot."""
        require(operation in ("available","mine") and connection is not None
                and self._haos_fictional_slot and not self._synthetic_ib_enabled
                and callable(self._trusted_recipient))
        return self._domain(operation,connection=connection,source=source,
                            session=session,group_id=uuid(group))

    def owned_card_action(self, operation, *, connection, source, session, evidence, group):
        """Guard an installed fictional write for the same current publisher and group."""
        from .haos_deployment import isolated_owned_cards_image
        from .paired_beta_local_action import PairedBetaLocalAction

        require(operation in ("claim","return") and connection is not None
                and isolated_owned_cards_image() and self._haos_fictional_slot
                and not self._synthetic_ib_enabled and callable(self._trusted_recipient)
                and type(evidence) is PairedBetaLocalAction and evidence.session == session)
        return self._domain(operation,connection=connection,source=source,session=session,
                            evidence=evidence,group_id=uuid(group))

    def offline_domain(self, operation, *, session, evidence):
        """Local synthetic actions under a previously verified original window.

        No socket or Desktop callback may be provided by the caller. A new
        process has no local window and must contact D before new mutations.
        A v2 claim still requires the existing authoritative reservation,
        exact account and projection proofs, and the original local window.
        """
        require(operation in ("retain","return","physical_retain")
                or (operation == "claim" and self.binding.contract_version == V2))
        permit = self._local_window
        require(type(permit) is _LocalDomainWindow)
        return self._domain(operation,connection=None,source=permit.source,
                            session=session,evidence=evidence)

    def _domain(self, operation, *, connection, source, session, evidence=None, group_id=None):
        """Shared D21 transaction/guard path; no caller SQL or callback."""
        with self._guarded_domain_writer(operation,connection=connection,source=source) as action:
            action.execute(session,evidence=evidence,group_id=group_id)
        return action.published()

    @contextmanager
    def _guarded_domain_writer(self, operation, *, connection, source):
        """Own one verified D21 writer and withhold publication until the guard settles.

        Only the closed action API crosses this private boundary. This does
        not accept SQL callbacks or borrow a caller's database transaction.
        """
        ib_operation = operation in IB_OPERATIONS or operation in ("ib.cases","ib_list","ib_display")
        require(operation in ("available","mine","claim","detail","s12","retain","return","physical_retain")
                or (operation in ("group_status","group_mine","congregation_statistics")
                    and self.binding.contract_version == V2 and connection is not None)
                or (ib_operation and self._synthetic_ib_enabled and connection is not None))
        write = operation in ("claim","retain","return","physical_retain") or operation in IB_OPERATIONS
        with self._guarded_transaction(connection=connection,source=source,write=write) as (db, checks):
            action = _GuardedDomainAction(db,self,source,operation)
            try:
                yield action
                require(action._checks is not None)
                checks.extend(action._checks)
            finally:
                action._db = action._source = action._inbox = action._checks = None
        action._published = True

    @contextmanager
    def _owned_writer(self):
        """Keep connection-local TEMP alive across guarded commits; no app activation."""
        require(self._writer_lifetime.acquire(blocking=False))
        try:
            before = self._file_identity()
            with self._db() as db:
                db.execute("PRAGMA temp_store=MEMORY")
                owner = _OwnedFixtureWriter(self, db, before)
                self._active_writer = owner
                self._check_owned_writer(owner)
                yield owner
        finally:
            self._active_writer = None
            self._writer_lifetime.release()

    def _file_identity(self):
        info = self.path.stat(follow_symlinks=False)
        return info.st_dev, info.st_ino

    def _check_owned_writer(self, owner):
        require(type(owner) is _OwnedFixtureWriter and owner is self._active_writer
                and owner.inbox is self and self._file_identity() == owner.inode)
        db = owner.db
        paths = {name: filename for _,name,filename in db.execute("PRAGMA database_list")}
        require(paths.keys() <= {"main","temp"} and Path(paths["main"]) == self.path
                and db.execute("PRAGMA main.journal_mode").fetchone() == ("delete",)
                and db.execute("PRAGMA main.synchronous").fetchone()[0] >= 2
                and db.execute("PRAGMA temp_store").fetchone() == (2,)
                and db.execute("PRAGMA foreign_keys").fetchone() == (1,))

    def _before_guarded_domain_write(self, db, source):
        """Read-only check under the owned slot lock, before any journal prepare."""

    @contextmanager
    def _guarded_transaction(self, *, connection, source, write, owner=None):
        """Private transaction boundary for owned fixture code, never a request adapter.

        No caller connection, SQL callback, or commit hook is accepted. An
        exact owner allows connection-local TEMP state to survive between
        separately guarded commits. Trusted callers must keep results private
        until the context exits successfully.
        """
        require(type(write) is bool)
        if owner is not None:
            require(connection is not None)
            self._check_owned_writer(owner)
        start = self.registry.clock()
        window = self.registry.deadlines.capture(start,int(start)+5)
        original = self._proof(source,window)
        with _slot_lock(self.path.parent):
            if connection is None:
                permit = self._local_window
                require(type(permit) is _LocalDomainWindow and permit.source is source)
                original = min(original,permit.deadline)
                # Independently persist D19's clock high-water, exactly as
                # live transport does. No access to the Desktop database.
                with self.registry._transaction() as db:
                    self._domain_transport(db,None,source)
            else:
                self._live_transport(connection)
            with (self._db() if owner is None else nullcontext(owner.db)) as db:
                if owner is not None:
                    _check_files(self.path,startup=True)
                    _existing_header(self.path)
                    self._check_owned_writer(owner)
                require(not db.in_transaction and not os.path.lexists(self.pending))
                old = _read_guard(self.guard)
                require(old.get("status") == "committed" and old == _mark(db))
                self._identity(db,old["state"],domain=True)
                commit_id = str(uuid4()) if write else None
                if write:
                    self._before_guarded_domain_write(db,source)
                    require(not db.in_transaction and _mark(db)==old)
                    self._independent_fixture_marker("prepare", commit_id, old)
                    _write_guard(self.pending,{"status":"pending","next_commit_id":commit_id})
                    _write_guard(self.guard,{"status":"pending","previous":old,"next_commit_id":commit_id})
                else:
                    self._independent_fixture_marker("verify", None, old)
                attempted = False
                try:
                    db.execute("BEGIN IMMEDIATE")
                    with _verified_scope(db,self,connection,source,window,original,old,commit_id):
                        checks = []
                        yield db, checks
                        if owner is not None:
                            self._check_owned_writer(owner)
                        if write:
                            db.execute("UPDATE d21_state SET revision=revision+1,commit_id=? WHERE singleton=1",(commit_id,))
                            self._identity(db,_state(db),domain=True)
                            mark = _mark(db)
                        else:
                            # C's no-op writer acquisition is permitted, but
                            # reads must not persist any domain change.
                            require(_mark(db) == old)
                            mark = old
                        deadline = self._final(db,source,window,connection,checks,original)
                    if owner is not None:
                        self._check_owned_writer(owner)
                    self._commit_gate(db,connection,window,deadline,source=source)
                    if write:
                        attempted = True
                        db.commit()
                    else:
                        db.rollback()
                except BaseException:
                    if db.in_transaction:
                        db.rollback()
                    if attempted:
                        self._card_commit_event("LTM-CARD-204", mark, "not-confirmed")
                    if write and not attempted and _mark(db) == old:
                        _write_guard(self.guard,old)
                        _clear_pending(self.pending)
                        self._card_commit_event("LTM-CARD-205", old, "not-confirmed")
                    raise
                if write:
                    self._finish_card_guard(db, mark, commit_id)
                if owner is not None:
                    self._check_owned_writer(owner)
                self._publish_check(db,mark,connection,source,window,deadline,domain=True)

    def _fence_transfer_admission(self, *, connection, source, intent, recheck):
        """One guarded change, only through an already authenticated live card writer."""
        from dataclasses import replace
        from .haos_peer_transport import GroupIntentQuery,VerifiedDesktopScope,VerifiedGroupIntent
        from .storage import _D21_TRANSFER_ADMISSION,d21_transfer_admission_table

        require(connection is not None and callable(recheck) and type(intent) is VerifiedGroupIntent)
        scope,query = intent.scope,intent.query
        require(type(scope) is VerifiedDesktopScope and type(query) is GroupIntentQuery
                and query.checked() == query and scope.enabled is True and scope.role == "publisher"
                and (scope.publisher_id,scope.group_id,scope.revision)
                    == (query.publisher_id,query.old_group_id,query.access_revision)
                and replace(scope.binding,contract_version=V2) == self.binding
                and 1 < intent.committed_revision <= scope.desktop_pointer.revision)

        def verified_value(db):
            require(recheck() == scope and fixture_contract(db) == V2)
            state = AccountAdministration(db).state(scope.account_id)
            require(state is not None)
            require(state.enabled is True and state.local_deny is False
                    and (state.account_id,state.publisher_id,state.group_id,state.role)
                        == (scope.account_id,scope.publisher_id,scope.group_id,"publisher"))
            return (scope.account_id,scope.publisher_id,scope.epoch_id,scope.group_id,
                    scope.revision,state.revision,query.target_group,intent.committed_revision)

        def existing(db,value):
            return db.execute("""SELECT * FROM d21_transfer_admission_fence WHERE account_id=? AND epoch_id=?""",
                              (value[0],value[2])).fetchone() if d21_transfer_admission_table(db) else None

        def final():
            require(recheck() == scope)
            # This check adds no authority beyond the existing writer window.
            return datetime.max.replace(tzinfo=timezone.utc)

        with self._guarded_transaction(connection=connection,source=source,write=False) as (db,checks):
            checks.append(final)
            value = verified_value(db)
            prior = existing(db,value)
            if prior is not None:
                require(prior == value)
                return
        with self._guarded_transaction(connection=connection,source=source,write=True) as (db,checks):
            checks.append(final)
            require(verified_value(db) == value)
            prior = existing(db,value)
            require(prior is None)
            if not d21_transfer_admission_table(db):
                db.execute(_D21_TRANSFER_ADMISSION)
            db.execute("INSERT INTO d21_transfer_admission_fence VALUES (?,?,?,?,?,?,?,?)",value)
            require(verified_value(db) == value)

    def _read_fenced_transfer_cards(self, *, connection, source, intent, recheck):
        """Read same-account obligations under the independent D21 marker."""
        from dataclasses import replace
        from .haos_card_journal import _old_member_card_rows
        from .haos_peer_transport import VerifiedGroupIntent
        from .storage import d21_transfer_admission_table

        require(type(intent) is VerifiedGroupIntent and callable(recheck)
                and callable(self._fixture_marker) and connection is not None)
        scope,query = intent.scope,intent.query
        require(scope == recheck() and scope.enabled is True and scope.role == "publisher"
                and replace(scope.binding,contract_version=V2) == self.binding)
        with self._guarded_transaction(connection=connection,source=source,write=False) as (db,checks):
            require(d21_transfer_admission_table(db))
            row = db.execute("""SELECT publisher_id,old_group_id,source_access_revision,
                target_group,intent_revision,card_auth_revision FROM d21_transfer_admission_fence
                WHERE account_id=? AND epoch_id=?""",(scope.account_id,scope.epoch_id)).fetchone()
            state = AccountAdministration(db).state(scope.account_id)
            require(state is not None and state.enabled is True and state.local_deny is False
                    and (state.publisher_id,state.group_id,state.role) == (scope.publisher_id,scope.group_id,"publisher")
                    and row == (scope.publisher_id,scope.group_id,scope.revision,
                        query.target_group,intent.committed_revision,state.revision)
                    and recheck() == scope)
            mark = _mark(db)
            result = _old_member_card_rows(db,scope,admission_fenced=True)
            require(_mark(db) == mark and recheck() == scope)
        return mark,result

    def receive_disabled_target_snapshot(self, raw, *, connection, source, plan, event, recheck):
        """One owner-worker lane; no generic exchange or enabled target event."""
        from .haos_peer_transport import CommittedGroupRemap
        require(type(plan) is CommittedGroupRemap and connection is not None and callable(recheck)
                and type(event) is dict and event.get("event_type")=="authorization.snapshot"
                and self._transfer_disabled_snapshot.get() is None)
        value=plan.side_row(self.binding)
        data=event["payload"]
        require((data["account_id"],data["publisher_id"],data["group_id"],data["role"],data["enabled"])
                ==(value[0],value[1],value[4],"publisher",False) and data["enabled"] is False)
        token=self._transfer_disabled_snapshot.set((plan,event,recheck))
        try:
            require(recheck()==plan)
            return self.receive(raw,endpoint="/v1/sync/exchange",connection=connection,source=source)
        finally:
            self._transfer_disabled_snapshot.reset(token)

    def receive_reviewed_target_activation(self, raw, *, connection, source, plan, event,
                                           desktop_ack, portal_ack, directory, read_directory, recheck, marker):
        """Private D21 reactivation lane; V1 and B12 remain quarantined."""
        from .haos_peer_transport import _disabled_target_agreement
        from scripts.ltm2_fictional_pair_marker import PairMarker

        require(type(marker) is PairMarker and marker.participant("portal") is self._fixture_marker
                and connection is not None and self._transfer_disabled_snapshot.get() is None
                and self._target_activation.get() is None)
        _disabled_target_agreement(plan,desktop_ack,portal_ack,directory)
        require(callable(read_directory) and callable(recheck))

        def verify():
            require(recheck()==plan and read_directory()==directory)
            return plan
        value=plan.side_row(self.binding)
        payload=event["payload"]
        require(event["event_type"]=="authorization.snapshot" and event["security_epoch_id"]==value[2]
                and event["stream_sequence"]==portal_ack.sequence+1
                and (payload["account_id"],payload["publisher_id"],payload["group_id"],payload["role"])
                    ==(value[0],value[1],value[4],"publisher") and payload["enabled"] is True)
        require(verify()==plan)
        transfer=self._transfer_disabled_snapshot.set((plan,event,recheck))
        activation=self._target_activation.set((portal_ack,marker))
        try:
            response=self.receive(raw,endpoint="/v1/sync/exchange",connection=connection,source=source)
        finally:
            self._target_activation.reset(activation)
            self._transfer_disabled_snapshot.reset(transfer)
        # The other authority owns a separate lock. If it advanced, do not
        # export an ACK from this committed-but-not-published stage.
        require(verify()==plan)
        return response

    def _check_incoming_context(self,db,message,source):
        from .storage import side_group_remap_table,d21_transfer_admission_table

        context=self._transfer_disabled_snapshot.get()
        if context is None:
            batch=message["body"].get("batch")
            if type(batch) is dict and side_group_remap_table(db):
                for event in batch["events"]:
                    if event["event_type"]!="authorization.snapshot":
                        continue
                    # No generic snapshot can advance or replace a staged
                    # transfer; emergency disable/revoke still use their stock
                    # commands. A transfer-specific writer must prove lifecycle.
                    require(db.execute("SELECT 1 FROM transfer_group_side_stage WHERE account_id=?",
                                       (event["payload"]["account_id"],)).fetchone() is None)
            return super()._check_incoming_context(db,message,source)
        plan,event,recheck=context
        value=plan.side_row(self.binding)
        data=event["payload"]
        batch=message["body"].get("batch")
        require(message["endpoint"]=="/v1/sync/exchange" and type(batch) is dict
                and batch["events"]==[event] and batch["from_sequence"]==batch["to_sequence"]==event["stream_sequence"]
                and recheck()==plan and side_group_remap_table(db) and d21_transfer_admission_table(db))
        require(db.execute("SELECT * FROM transfer_group_side_stage WHERE account_id=?",(value[0],)).fetchone()==value)
        # This runs under the already authenticated, witnessed slot lock,
        # before the guarded domain transaction exists; read only the bound row.
        state=db.execute("""SELECT p.publisher_id,r.group_id,p.auth_revision,p.enabled,r.role,r.local_deny
            FROM accounts p JOIN account_authorization r USING(account_id) WHERE p.account_id=?""",(value[0],)).fetchone()
        require(state is not None and state[0]==value[1] and state[4:]==("publisher",0))
        old_card_revision,=db.execute("""SELECT card_auth_revision FROM d21_transfer_admission_fence
             WHERE account_id=? AND epoch_id=? AND old_group_id=? AND target_group=? AND source_access_revision=?""",
             (value[0],value[2],value[3],value[5],value[6]-1)).fetchone() or (None,)
        activation=self._target_activation.get()
        active=activation is not None
        require(type(old_card_revision) is int and data["auth_revision"]==old_card_revision+1+int(active)
                and db.execute("SELECT label FROM groups WHERE group_id=?",(value[4],)).fetchone()==(value[5],))
        watermark=db.execute("SELECT watermark FROM d21_state WHERE singleton=1").fetchone()[0]
        if active:
            from scripts.ltm2_fictional_pair_marker import _pointer
            ack,marker=activation
            require(self._desktop_receipt(db,ack.sequence)==(ack.event_id,ack.event_sha256,ack.commit_id))
            if watermark==event["stream_sequence"]-1:
                require(state[1:4]==(value[4],old_card_revision+1,0)
                        and ack.side.portal.request_value()==_pointer("portal",_mark(db))
                        and marker.participant("portal")("verify",None,_mark(db)) is True)
        elif watermark==event["stream_sequence"]-1:
            require(state[1:4]==(value[3],old_card_revision,1))
        if watermark!=event["stream_sequence"]-1:
            receipt=self._desktop_receipt(db,watermark)
            require(watermark==event["stream_sequence"] and receipt is not None
                    and receipt[:2]==(event["event_id"],_digest(event))
                    and state[1:4]==(value[4],old_card_revision+1+int(active),int(active)))

    def _read_acknowledged_disabled_target(self, *, connection, source, plan, event, recheck, marker):
        return self._read_acknowledged_transfer_target(connection=connection,source=source,plan=plan,
            event=event,recheck=recheck,marker=marker)

    def _read_acknowledged_active_target(self, *, connection, source, plan, event, recheck, marker, predecessor):
        from .haos_peer_transport import AcknowledgedDisabledTarget

        require(type(predecessor) is AcknowledgedDisabledTarget)
        return self._read_acknowledged_transfer_target(connection=connection,source=source,plan=plan,
            event=event,recheck=recheck,marker=marker,predecessor=predecessor)

    def _read_acknowledged_transfer_target(self, *, connection, source, plan, event, recheck, marker, predecessor=None):
        """Observe exact target projection and original receipt under current D21 authority."""
        from .haos_peer_transport import AcknowledgedActiveTarget, AcknowledgedDisabledTarget, CommittedGroupRemap, GroupSideReceipt
        from .haos_version_gate import VersionPointer
        from .storage import d21_transfer_admission_table, side_group_remap_table
        from scripts.ltm2_fictional_pair_marker import PairMarker, _pointer

        require(type(plan) is CommittedGroupRemap and callable(recheck) and type(marker) is PairMarker
                and marker.participant("portal") is self._fixture_marker)
        value=plan.side_row(self.binding)
        data=event["payload"]
        require(event["event_type"]=="authorization.snapshot" and event["security_epoch_id"]==value[2]
                and (data["account_id"],data["publisher_id"],data["group_id"],data["role"])
                    ==(value[0],value[1],value[4],"publisher") and data["enabled"] is (predecessor is not None))
        sequence=event["stream_sequence"]
        with self._guarded_transaction(connection=connection,source=source,write=False) as (db,checks):
            require(recheck()==plan and side_group_remap_table(db) and d21_transfer_admission_table(db))
            require(db.execute("SELECT * FROM transfer_group_side_stage WHERE account_id=?",(value[0],)).fetchone()==value)
            old=db.execute("""SELECT card_auth_revision FROM d21_transfer_admission_fence WHERE
                account_id=? AND epoch_id=? AND old_group_id=? AND target_group=? AND source_access_revision=?""",
                (value[0],value[2],value[3],value[5],value[6]-1)).fetchone()
            state=AccountAdministration(db).state(value[0])
            require(old is not None and state is not None and state.enabled is (predecessor is not None) and state.local_deny is False
                    and (state.publisher_id,state.group_id,state.role,state.revision)
                        ==(value[1],value[4],"publisher",old[0]+1+int(predecessor is not None))
                    and state.revision==data["auth_revision"]
                    and db.execute("SELECT label FROM groups WHERE group_id=?",(value[4],)).fetchone()==(value[5],))
            receipt=self._desktop_receipt(db,sequence)
            mark=_mark(db)
            require(receipt is not None and receipt[:2]==(event["event_id"],_digest(event))
                    and marker.participant("portal")("verify",None,mark) is True
                    and marker._pair["portal"]==_pointer("portal",mark) and recheck()==plan)
            proof=GroupSideReceipt(plan,"cards","portal",VersionPointer("desktop",**marker._pair["desktop"]),
                                   VersionPointer("portal",**marker._pair["portal"])).checked()
            if predecessor is not None:
                from .card_assignments import _time

                require(predecessor.side.plan==plan and predecessor.side.role=="portal"
                        and sequence==predecessor.sequence+1
                        and db.execute("SELECT watermark FROM d21_state WHERE singleton=1").fetchone()==(sequence,)
                        and self._desktop_receipt(db,predecessor.sequence)
                            ==(predecessor.event_id,predecessor.event_sha256,predecessor.commit_id))
                checks.append(lambda: _time(data["expires_at"]))
                result=AcknowledgedActiveTarget(proof,sequence,*receipt,predecessor,data["auth_revision"])
            else:
                result=AcknowledgedDisabledTarget(proof,sequence,*receipt)
        return result

    def _read_reviewed_group_card_side_stage(self, *, connection,source,plan,recheck,marker):
        """Prove exact D21 row through this worker's current independent pair."""
        from .haos_peer_transport import CommittedGroupRemap,GroupSideReceipt
        from .haos_version_gate import VersionPointer
        from .storage import side_group_remap_table
        from scripts.ltm2_fictional_pair_marker import PairMarker, _pointer

        require(type(plan) is CommittedGroupRemap and callable(recheck) and type(marker) is PairMarker
                and marker.participant("portal") is self._fixture_marker)
        value=plan.side_row(self.binding)
        with self._guarded_transaction(connection=connection,source=source,write=False) as (db,checks):
            require(recheck()==plan and side_group_remap_table(db))
            require(db.execute("SELECT * FROM transfer_group_side_stage WHERE account_id=?",
                               (value[0],)).fetchone()==value)
            mark=_mark(db)
            require(marker.participant("portal")("verify",None,mark) is True
                    and marker._pair["portal"]==_pointer("portal",mark) and recheck()==plan)
            state = AccountAdministration(db).state(value[0])
            require(state is not None and state.enabled is True and state.local_deny is False
                    and (state.publisher_id,state.group_id,state.role)==(value[1],value[3],"publisher"))
            result=GroupSideReceipt(plan,"cards","portal",VersionPointer("desktop",**marker._pair["desktop"]),
                                    VersionPointer("portal",**marker._pair["portal"]),state.revision).checked()
        return result

    def _stage_pending_group_remap(self, *, connection, source, plan, recheck):
        """Record the prospective D21 scope, keeping old account and fence unchanged."""
        from .haos_card_journal import _old_member_card_rows
        from .haos_peer_transport import CommittedGroupRemap
        from .storage import _SIDE_GROUP_REMAP,d21_transfer_admission_table,side_group_remap_table

        require(type(plan) is CommittedGroupRemap and callable(recheck) and connection is not None
                and callable(self._fixture_marker))
        value=plan.side_row(self.binding)
        scope=plan.retired.scope

        def check(db):
            require(recheck()==plan and d21_transfer_admission_table(db))
            current=AccountAdministration(db).state(scope.account_id)
            fence=db.execute("""SELECT publisher_id,old_group_id,target_group,source_access_revision,card_auth_revision
                FROM d21_transfer_admission_fence WHERE account_id=? AND epoch_id=?""",(value[0],value[2])).fetchone()
            require(current is not None and (current.publisher_id,current.group_id,current.role)
                ==(value[1],value[3],"publisher") and fence==(value[1],value[3],value[5],value[6]-1,current.revision)
                and not any(_old_member_card_rows(db,scope,admission_fenced=True).values()))
            return db.execute("SELECT * FROM transfer_group_side_stage WHERE account_id=?",(value[0],)).fetchone()                     if side_group_remap_table(db) else None

        def final():
            require(recheck()==plan)
            return datetime.max.replace(tzinfo=timezone.utc)

        with self._guarded_transaction(connection=connection,source=source,write=False) as (db,checks):
            checks.append(final)
            prior=check(db)
            if prior is not None:
                require(prior==value)
                return
        with self._guarded_transaction(connection=connection,source=source,write=True) as (db,checks):
            checks.append(final)
            require(check(db) is None)
            if not side_group_remap_table(db):
                db.execute(_SIDE_GROUP_REMAP)
            # A normal first card journal may only know the old group.
            # Provision solely the empty reviewed target from the separately
            # witnessed V1 plan. No publisher, member, account or data moves.
            target=db.execute("SELECT label FROM groups WHERE group_id=?",(value[4],)).fetchone()
            require(target is None or target==(value[5],))
            require(not db.execute("SELECT 1 FROM groups WHERE label=? AND group_id<>?",
                                   (value[5],value[4])).fetchall())
            if target is None:
                db.execute("INSERT INTO groups(group_id,label) VALUES (?,?)",(value[4],value[5]))
            db.execute("INSERT INTO transfer_group_side_stage VALUES (?,?,?,?,?,?,?,?)",value)

    def _domain_account_freshness(self, db, source, operation):
        return sync_directory.account_freshness(db,source,self.clock)

    def _evaluate_guarded_action(self, db, source, operation, session, *, evidence, group_id):
        """Evaluate a closed action only within the verified D21 writer scope.

        This does not start, commit, or publish a transaction and never accepts
        a caller-provided SQL function. The caller still owns the original
        deadline and must run every returned check before commit.
        """
        require(marked(db))
        require_domain(db)
        main = next(row[2] for row in db.execute("PRAGMA database_list") if row[1] == "main")
        require(Path(main) == self.path)
        ib_operation = operation in IB_OPERATIONS or operation in ("ib.cases","ib_list","ib_display")
        accounts = AccountAdministration(db,freshness_for=self._domain_account_freshness(db,source,operation))
        api = self._api(db,accounts,source,
            material=operation in ("detail","s12","retain","return","physical_retain"))
        policy = AccessPolicy(db,api,clock=self.clock)
        checks = []
        if operation in ("available","mine","claim","return") and group_id is not None:
            require(self._haos_fictional_slot and not self._synthetic_ib_enabled
                    and callable(self._trusted_recipient))
            expected = uuid(group_id)

            def same_group():
                current,_ = policy._actor(session)
                require(current.role == "publisher" and current.group_id == expected)
                return current.freshness.expires_at

            same_group()
            checks.append(same_group)
        if operation == "available":
            result = api.available(policy,session,final_checks=checks)
        elif operation == "mine":
            result = api.mine(policy,session,final_checks=checks)
        elif operation == "claim":
            result = api.claim(policy,session,evidence,final_checks=checks)
        elif operation == "return":
            result = api.return_loan(policy,session,evidence,final_checks=checks)
        elif operation in ("retain","physical_retain"):
            result = api.retain_loan(policy,session,evidence,
                physical=operation=="physical_retain",final_checks=checks)
        elif operation == "ib_list":
            result = api.list_entries(policy,session,evidence,final_checks=checks)
        elif operation == "ib_display":
            require(self._haos_fictional_slot and self._synthetic_ib_enabled)
            result = api.display_entries(policy,session,evidence,final_checks=checks)
        elif ib_operation:
            require(evidence is not None and evidence.operation == operation)
            handler = api.case_status if operation == "ib.cases" else api.submit
            protected = handler(policy,session,evidence)
            result = protected.result
            checks.append(protected.final_check)
        elif operation == "congregation_statistics":
            require(group_id is None and evidence is None)
            require(db.execute("PRAGMA user_version").fetchone()[0] >= 24)
            result = sync_directory.congregation_statistics(api,session,checks)
        elif operation in ("group_status","group_mine"):
            require((group_id is None) == (operation == "group_mine"))
            require(db.execute("PRAGMA user_version").fetchone()[0] >= 22)
            result = sync_directory.group_status(api,session,group_id,checks)
        else:
            require(evidence is not None and evidence.operation == "cards."+operation)
            protected = api.deliver(policy,session,evidence)
            result = protected.result
            checks.append(protected.final_check)
        return result, checks

    def _api(self, db, accounts, source, *, material=False):
        if self._trusted_recipient is not None:
            return self._targeted_api(db,accounts,source)
        kwargs = dict(authority=source,stream_id=self.portal_stream,clock=self.clock)
        if self._synthetic_ib_enabled or db.execute("SELECT 1 FROM c65_projection_ib LIMIT 1").fetchone():
            return IBChanges(db,accounts,synthetic_ib_enabled=self._synthetic_ib_enabled,
                authoritative_snapshots=self._synthetic_ib_enabled and db.execute("PRAGMA user_version").fetchone()[0] >= 23,
                **kwargs)
        cls = ProtectedCardDelivery if material else Reservations
        return cls(db,accounts,**kwargs)

    def verify_committed_account_scope(self, raw, *, stream_id, watermark, delivery_commit, connection):
        """Check already applied D66 account scope on the authenticated link.

        A match is correlation evidence for the challenge adapter. It does
        not create a session or mint/renew A04 freshness.
        """
        return self._verify_committed_account_evidence(raw, stream_id=stream_id, watermark=watermark,
                delivery_commit=delivery_commit, connection=connection)

    def _verify_committed_account_evidence(self, raw, *, stream_id, watermark, delivery_commit,
                                           connection, check_current=None, shared_history=False,
                                           fixture_history_guard=None, renewed_personal=False,
                                           renewed_release=None):
        require(type(raw) is bytes and 0 < len(raw) <= 8192
                and type(watermark) is int and watermark > 0 and type(shared_history) is bool)
        require(type(renewed_personal) is bool
                and (not renewed_personal or not shared_history and watermark==5 and callable(check_current)))
        if renewed_release is not None:
            require(renewed_personal and type(renewed_release) is bytes and 0<len(renewed_release)<=8192)
            release=_load(renewed_release)
            require(_pack(release)==renewed_release and release["event_type"]=="reservation.release"
                    and release["stream_sequence"]==6 and release["stream_id"]==stream_id)
        if shared_history:
            from .haos_shared_card_intake import SharedCardIntake
            require(type(self) is SharedCardIntake and callable(check_current) and watermark == 5)
        if fixture_history_guard is not None:
            require(shared_history and self._fixture_followup is True and callable(fixture_history_guard))
        uuid(stream_id)
        uuid(delivery_commit)
        event = _load(raw)
        require(_pack(event) == raw and event.get("event_type") == "authorization.snapshot")
        if renewed_personal:
            require(event["stream_sequence"]==2 and event["payload"]["auth_revision"]==3)
        self._live_transport(connection)
        with _slot_lock(self.path.parent), self._db() as db:
            require(not os.path.lexists(self.pending))
            mark = _read_guard(self.guard)
            db.execute("BEGIN IMMEDIATE")
            try:
                require(mark.get("status") == "committed" and mark == _mark(db))
                state = mark["state"]
                self._identity(db,state)
                self._transport(db,connection)
                require((event["installation_id"],event["peer_id"],event["security_epoch_id"],
                         event["contract_version"],event["stream_id"])
                        == (*self.binding.identity(),self.desktop_stream)
                        and stream_id == self.desktop_stream
                        and (watermark == state["watermark"]
                             or fixture_history_guard is not None and watermark < state["watermark"]
                             or renewed_release is not None and state["watermark"]==6))
                if renewed_release is not None and state["watermark"]==6:
                    saved=self._desktop_receipt(db,6)
                    require(saved is not None and saved[:2]==(release["event_id"],_digest(release)))
                if fixture_history_guard is not None:
                    fixture_history_guard(db,state["watermark"])
                latest = self._desktop_receipt(db,watermark)
                require(latest is not None and latest[2] == delivery_commit)
                prior = self._desktop_receipt(db,event["stream_sequence"])
                require(prior is not None and prior[:2] == (event["event_id"],_digest(event)))
                account = event["payload"]
                require(account["enabled"] is True and not emergency_stopped(db))
                current = db.execute("""SELECT a.publisher_id,a.auth_revision,a.enabled,
                          m.role,m.group_id,m.state,m.local_deny,p.group_id
                     FROM accounts a JOIN account_authorization m USING(account_id)
                     JOIN publishers p ON p.publisher_id=a.publisher_id
                    WHERE a.account_id=?""",(account["account_id"],)).fetchone()
                require(current == (account["publisher_id"],account["auth_revision"],1,account["role"],
                                    account["group_id"],"active",0,account["group_id"]))
                issued, expires = (datetime.fromisoformat(account[k].replace("Z","+00:00"))
                                    for k in ("issued_at","expires_at"))
                def authority_cutoff():
                    if check_current is None:
                        require(issued <= self.clock() < expires)
                    else:
                        # Historical evidence is only identity/provenance;
                        # the dedicated normal card adapter supplies a new
                        # live, role-bound proof for the current request.
                        require(issued <= self.clock() and issued < expires and (fixture_history_guard is not None or watermark == (5 if shared_history or renewed_personal else 4)))
                        check_current(account)

                authority_cutoff()
                self._independent_fixture_marker("verify", None, mark)
                self._transport(db,connection)
                authority_cutoff()
                if fixture_history_guard is not None:
                    fixture_history_guard(db,state["watermark"])
                return True
            finally:
                db.rollback()

    def committed_receipt(self, request_raw, response_raw, *, connection):
        """Separate local fixture witness of the exact durable response.

        Not returned by the wire listener. A synthetic test may transfer this
        proof out-of-band; it is not an independent production guard proof.
        """
        return self._committed_receipt(request_raw,response_raw,connection=connection)

    def committed_targeted_receipt(self, request_raw, response_raw, offer, *, connection):
        require(callable(self._trusted_recipient) and type(offer) is bytes)
        return self._committed_receipt(request_raw,response_raw,connection=connection,offer=offer)

    def _receipt_scope(self, db, offer, batch):
        target,expected = decode_targeted_offer(offer)
        require(expected == batch and
                (target.desktop_id,target.installation_id,target.epoch_id) == self.binding.identity()[:3])
        recipient = db.execute("""SELECT account_id,publisher_id,group_id,authorization_revision
            FROM c64_reservation_recipients WHERE card_id=? AND generation=?""",
            (target.card_id,target.generation)).fetchone()
        require(recipient == (target.account_id,target.publisher_id,target.group_id,target.authorization_revision))
        return "targeted_offer_sha256"

    def _committed_receipt(self, request_raw, response_raw, *, connection, offer=None):
        require(type(request_raw) is bytes and type(response_raw) is bytes)
        with _slot_lock(self.path.parent):
            self._live_transport(connection)
            with self._db() as db:
                require(not os.path.lexists(self.pending))
                mark = _read_guard(self.guard)
                db.execute("BEGIN IMMEDIATE")
                try:
                    require(mark.get("status") == "committed" and mark == _mark(db))
                    state = mark["state"]
                    self._identity(db,state)
                    self._transport(db,connection)
                    request = parse_request(request_raw,endpoint="/v1/sync/exchange",binding=self.binding,
                        desktop_stream=self.desktop_stream,portal_stream=self.portal_stream,
                        desktop_committed=state["watermark"],portal_high=portal_outbox_high(db,self.binding,self.portal_stream))
                    response = _load(response_raw)
                    require(_pack(response) == response_raw and response["status"] == "committed"
                            and all(request[k] == response[k] for k in ("contract_version","request_id","operation_id","endpoint")))
                    require(db.execute("SELECT envelope_sha256,response FROM d21_requests WHERE request_id=?",
                        (request["request_id"],)).fetchone() == (_digest(request),response_raw))
                    batch,ack = request["body"]["batch"],response["result"]["ack"]
                    if self._trusted_recipient is not None and any(
                            event["event_type"] == "reservation.grant" for event in batch["events"]):
                        require(offer is not None)
                    scope_field = self._receipt_scope(db,offer,batch) if offer is not None else None
                    prior = db.execute("SELECT batch_sha256,commit_id,ack FROM d21_batches WHERE first_sequence=? AND last_sequence=?",
                        (batch["from_sequence"],batch["to_sequence"])).fetchone()
                    require(prior == (_digest(batch),ack["commit_id"],_pack(ack)))
                    for event in batch["events"]:
                        require(self._desktop_receipt(db,event["stream_sequence"])
                                == (event["event_id"],_digest(event),ack["commit_id"]))
                    self._transport(db,connection)
                    self._independent_fixture_marker("verify", None, mark)
                    self._transport(db,connection)
                    witness = dict(desktop_id=self.binding.desktop_id,portal_id=self.binding.portal_id,
                        epoch_id=self.binding.epoch_id,contract_version=self.binding.contract_version,
                        credential_id=self.credential_id,desktop_pin=self.binding.desktop_pin,portal_pin=self.binding.portal_pin,
                        request_sha256=_digest(request),response_sha256=_digest(response),
                        batch_sha256=_digest(batch),ack=ack,guard_db_sha256=mark["db_sha256"],guard_revision=state["revision"])
                    if scope_field is not None:
                        witness[scope_field] = hashlib.sha256(offer).hexdigest()
                    return {"proof":witness,"signature":hmac.digest(self._witness_key,_pack(witness),"sha256").hex()}
                finally:
                    db.rollback()

    def committed_poll_receipt(self, request_raw, response_raw, *, connection):
        """D23 out-of-band witness of an exact already committed pure poll.

        The shared key belongs only to the explicitly provisioned synthetic
        fixture. No wire field, P ACK, cursor advancement, G41 or authority
        to release any reservation is provided.
        """
        require(type(request_raw) is bytes and type(response_raw) is bytes
                and 0 < len(request_raw) <= 8*1024*1024 and 0 < len(response_raw) <= 8*1024*1024)
        with _slot_lock(self.path.parent):
            self._live_transport(connection)
            with self._db() as db:
                require(not os.path.lexists(self.pending))
                mark = _read_guard(self.guard)
                db.execute("BEGIN IMMEDIATE")
                try:
                    require(mark.get("status") == "committed" and mark == _mark(db))
                    state = mark["state"]
                    portal_high = self._identity(db,state)
                    self._transport(db,connection)
                    request = parse_request(request_raw,endpoint="/v1/sync/exchange",binding=self.binding,
                        desktop_stream=self.desktop_stream,portal_stream=self.portal_stream,
                        desktop_committed=state["watermark"],portal_high=portal_high)
                    require(_pack(request) == request_raw and request["body"].keys() == {"receive_after","max_events"})
                    response = _load(response_raw)
                    version = self.binding.contract_version
                    validator = _validator(version).evolve(schema={"$ref":
                        f"https://localterritorymanager.com/contracts/{directory(version)}/messages.schema.json#/$defs/syncResponse"})
                    require(_pack(response) == response_raw and validator.is_valid(response)
                            and response["status"] == "committed"
                            and all(request[k] == response[k] for k in ("contract_version","request_id","operation_id","endpoint")))
                    require(db.execute("SELECT envelope_sha256,response FROM d21_requests WHERE request_id=?",
                        (request["request_id"],)).fetchone() == (_digest(request),response_raw))
                    result = response["result"]
                    batch = result.get("batch")
                    ib_submissions = {}
                    require("ack" not in result and result["state"]["outbound"]["stream_id"] == self.portal_stream
                            and result["state"]["outbound"]["sequence"] <= portal_high)
                    if batch is not None:
                        require(batch["from_sequence"] == request["body"]["receive_after"]["sequence"]+1
                                and batch["to_sequence"] == batch["from_sequence"]+len(batch["events"])-1
                                and len(batch["events"]) <= request["body"]["max_events"])
                        for seq,event in enumerate(batch["events"],batch["from_sequence"]):
                            rows = db.execute("SELECT e.stream_sequence,o.envelope FROM events e "
                                "JOIN c64_outbox o ON o.event_id=e.event_id WHERE e.event_id=? "
                                "UNION ALL SELECT e.stream_sequence,o.envelope FROM c65_events e "
                                "JOIN c65_outbox o ON o.event_id=e.event_id WHERE e.event_id=?",
                                (event["event_id"],event["event_id"])).fetchall()
                            require(rows == [(seq,_pack(event))])
                            if event["event_type"] in _IB_REQUESTS:
                                ib_submissions[event["event_id"]] = self._check_ib_case(db,event)
                    else:
                        require(result["state"]["outbound"]["sequence"] == request["body"]["receive_after"]["sequence"])
                    self._transport(db,connection)
                    witness = dict(desktop_id=self.binding.desktop_id,portal_id=self.binding.portal_id,
                        epoch_id=self.binding.epoch_id,contract_version=self.binding.contract_version,
                        credential_id=self.credential_id,desktop_pin=self.binding.desktop_pin,portal_pin=self.binding.portal_pin,
                        request_sha256=_digest(request),response_sha256=_digest(response),
                        batch_sha256=_digest(batch),guard_db_sha256=mark["db_sha256"],guard_revision=state["revision"])
                    if ib_submissions:
                        witness["ib_submissions"] = ib_submissions
                finally:
                    db.rollback()
                require(not os.path.lexists(self.pending) and _read_guard(self.guard) == mark and _mark(db) == mark)
                self._independent_fixture_marker("verify", None, mark)
                self._live_transport(connection)
                return {"proof":witness,"signature":hmac.digest(self._witness_key,_pack(witness),"sha256").hex()}

    @staticmethod
    def _check_ib_case(db,event):
        payload = event["payload"]
        row = db.execute("""
            SELECT c.case_id,c.kind,c.epoch_id,c.request_id,c.operation_id,c.card_id,c.loan_id,
                   c.ib_id,c.expected_ib_revision,c.address_id,c.note_sha256,c.account_id,l.publisher_id,
                   c.generation,r.handover_id,c.projection_revision,r.card_revision,c.auth_revision,claim.event_id
            FROM c65_cases c JOIN c64_loans l ON l.loan_id=c.loan_id AND l.card_id=c.card_id
            AND l.generation=c.generation AND l.account_id=c.account_id AND l.auth_revision=c.auth_revision
            JOIN c64_reservations r ON r.card_id=c.card_id AND r.generation=c.generation
            AND r.projection_revision=c.projection_revision
            JOIN c64_receipts q ON q.loan_id=c.loan_id AND q.account_id=c.account_id AND q.epoch_id=c.epoch_id
            JOIN events claim ON claim.request_id=q.request_id AND claim.operation_id=q.operation_id
            AND claim.event_type='digital.claim' AND claim.installation_id=? AND claim.peer_id=?
            AND claim.stream_id=? AND claim.security_epoch_id=c.epoch_id AND claim.stream_sequence<?
            LEFT JOIN events returned ON returned.event_id=l.return_event_id
            WHERE c.event_id=? AND (l.return_event_id IS NULL OR returned.stream_sequence>?)
        """, (event["installation_id"],event["peer_id"],event["stream_id"],event["stream_sequence"],
              event["event_id"],event["stream_sequence"])).fetchall()
        require(len(row) == 1)
        row = row[0]
        require(row is not None and row[:5] == (payload["case_id"],event["event_type"],
                event["security_epoch_id"],event["request_id"],event["operation_id"]))
        for field,value in zip(("card_id","loan_id","ib_id","expected_ib_revision","address_id"),row[5:10]):
            if field in payload:
                require(payload[field] == value)
        if "note" in payload:
            require(hashlib.sha256(payload["note"].encode()).hexdigest() == row[10])
        keys = ("account_id","publisher_id","generation","handover_id","projection_revision",
                "card_revision","auth_revision","claim_event_id")
        scope = dict(zip(keys,row[11:]),scope_version="1.0.0",card_id=row[5],loan_id=row[6],
                     event_id=event["event_id"],envelope_sha256=_digest(event),payload_sha256=event["payload_sha256"])
        if db.execute("PRAGMA user_version").fetchone()[0] >= 23:
            cursor = db.execute("SELECT desktop_sequence FROM d66_ib_submission_contexts WHERE case_id=?",(row[0],)).fetchone()
            if cursor is not None:
                scope["desktop_sequence"] = cursor[0]
        return scope

    @staticmethod
    def _desktop_receipt(db, sequence):
        rows = db.execute("SELECT event_id,envelope_sha256,commit_id FROM ("+_DESKTOP_RECEIPTS+
                          ") WHERE sequence=?", (sequence,)).fetchall()
        require(len(rows) <= 1)
        return rows[0] if rows else None

    @staticmethod
    def _accepted_acks(db):
        # Original exact responses are the durable journal. Never infer ACKs
        # from a caller cursor, current outbox high-water or elapsed time.
        accepted = {}
        for (raw,) in db.execute("SELECT response FROM d21_requests"):
            response = _load(raw)
            if response["endpoint"] == "/v1/sync/ack":
                ack = response["result"]["accepted_ack"]
                n = ack["contiguous_sequence"]
                require(n not in accepted or accepted[n] == ack)
                accepted[n] = ack
        return accepted

    @staticmethod
    def _sent_high(db):
        high = 0
        for (raw,) in db.execute("SELECT response FROM d21_requests"):
            response = _load(raw)
            batch = response.get("result",{}).get("batch")
            if batch is not None:
                high = max(high,batch["to_sequence"])
        return high

    def _apply_batch(self, db, api, batch, state, commit_id, checks):
        first,last = batch["from_sequence"],batch["to_sequence"]
        digest = _digest(batch)
        if last <= state["watermark"]:
            prior = db.execute("""SELECT batch_sha256,ack FROM d21_batches
                WHERE first_sequence=? AND last_sequence=?""",(first,last)).fetchone()
            require(prior is not None and prior[0] == digest)
            ack = _load(prior[1])
            for event in batch["events"]:
                receipt = self._desktop_receipt(db,event["stream_sequence"])
                require(receipt == (event["event_id"],_digest(event),ack["commit_id"]))
            return ack
        require(first == state["watermark"]+1)
        ack = _ack(state,commit_id,last)
        db.execute("INSERT INTO d21_batches VALUES(?,?,?,?,?)",(first,last,digest,commit_id,_pack(ack)))
        head = state["journal_head"]
        for event in batch["events"]:
            self._operation(db,event)
            self._apply_event(db,api,event,checks)
            envelope_hash = _digest(event)
            if event["event_type"] != "ib.case.result":
                db.execute("INSERT INTO d21_inbox VALUES(?,?,?,?)",
                    (event["stream_sequence"],event["event_id"],envelope_hash,commit_id))
            head = _digest([head,envelope_hash,commit_id])
        db.execute("UPDATE d21_state SET watermark=?,journal_head=? WHERE singleton=1",(last,head))
        return ack

    @staticmethod
    def _operation(db,event):
        operation,request,seq = (event[k] for k in ("operation_id","request_id","stream_sequence"))
        previous = db.execute("SELECT request_id,last_sequence FROM d21_operations WHERE operation_id=?",
                              (operation,)).fetchone()
        if previous is None:
            require(db.execute("SELECT 1 FROM d21_operations WHERE request_id=?",(request,)).fetchone() is None)
            db.execute("INSERT INTO d21_operations VALUES(?,?,?)",(operation,request,seq))
        else:
            require(previous == (request,seq-1) and event["event_type"] != "ib.case.result"
                    and db.execute("SELECT 1 FROM c65_events WHERE operation_id=? AND event_type='ib.case.result'",
                                   (operation,)).fetchone() is None)
            db.execute("UPDATE d21_operations SET last_sequence=? WHERE operation_id=?",(seq,operation))

    def _apply_event(self,db,api,event,checks):
        payload,kind = event["payload"],event["event_type"]
        raw = _pack(event)
        if kind in sync_directory.EVENTS:
            require(db.execute("PRAGMA user_version").fetchone()[0] >= 22)
            transfer=self._transfer_disabled_snapshot.get()
            reactivation=self._target_activation.get() is not None
            require(not reactivation or (transfer is not None and transfer[1]==event))
            sync_directory.apply_event(db,api,event,checks,reviewed_transfer=event if reactivation else None)
            return
        if kind == "ib.case.result":
            require(api.ingest_desktop(raw,final_checks=checks) is True)
            return
        card = payload["card_id"]
        freeze = db.execute("""SELECT generation,handover_id,card_revision,operation_id,request_id,
            projection_event_id,projection_revision,grant_event_id FROM d21_freezes WHERE card_id=?""",
            (card,)).fetchone()
        if kind in ("digital.revoke","reservation.fence","reservation.release","physical.retain.result"):
            require(api.ingest_desktop(raw,final_checks=checks) is True)
            return
        if kind == "reservation.freeze":
            # The trusted local witness proves the D20 ownership/commit, not
            # merely the wire event's paper_removed bit.
            evidence = api._source.verify_desktop(raw)
            require(type(evidence) is DesktopEvidence and evidence.handover_confirmed is True)
            fresh = api._fresh(evidence.freshness)
            latest = api._latest(card)
            require(payload["paper_removed"] is True and
                    ((freeze is None and latest is None and payload["generation"] == 1) or
                     (freeze is not None and latest is not None and latest[4] == "in_box"
                      and payload["generation"] == freeze[0]+1 == latest[0]+1)))
            api._no_active(card)
            old = api._record(card)
            require(old is None or old[2] == 0)
            api._record_incoming(event,_digest(event))
            db.execute("""INSERT INTO d21_freezes(card_id,generation,handover_id,card_revision,
                event_id,operation_id,request_id) VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(card_id) DO UPDATE SET generation=excluded.generation,handover_id=excluded.handover_id,
                card_revision=excluded.card_revision,event_id=excluded.event_id,operation_id=excluded.operation_id,
                request_id=excluded.request_id,projection_event_id=NULL,projection_revision=NULL,grant_event_id=NULL""",
                (card,payload["generation"],payload["handover_id"],payload["card_revision"],
                 event["event_id"],event["operation_id"],event["request_id"]))
            db.execute("""INSERT INTO c16_source VALUES(1,?,?,?) ON CONFLICT(singleton)
                DO UPDATE SET last_sequence=excluded.last_sequence""",
                (event["installation_id"],event["stream_id"],event["stream_sequence"]))
            checks.append(lambda: api._fresh_all((fresh,)))
            return
        if kind in ("card.projection.upsert","reservation.grant"):
            require(freeze is not None and freeze[:5] ==
                (payload["generation"],payload["handover_id"],payload["card_revision"],
                 event["operation_id"],event["request_id"]) and freeze[7] is None)
            if kind == "card.projection.upsert":
                require(freeze[5] is None)
            else:
                require(freeze[5] is not None and freeze[6] == payload["projection_revision"])
        else:
            require(payload["scope"] == "own_physical_loan" and
                    (freeze is None or api._latest(card)[4] == "in_box"))
        require(api.ingest_desktop(raw,final_checks=checks) is True)
        if kind == "card.projection.upsert":
            db.execute("UPDATE d21_freezes SET projection_event_id=?,projection_revision=? WHERE card_id=?",
                       (event["event_id"],payload["projection_revision"],card))
        elif kind == "reservation.grant":
            db.execute("UPDATE d21_freezes SET grant_event_id=? WHERE card_id=?",(event["event_id"],card))
