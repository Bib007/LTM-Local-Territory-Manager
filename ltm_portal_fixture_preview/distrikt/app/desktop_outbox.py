"""D20 transaction participant. Synthetic-only startup; no transport or activation."""
import hashlib
import hmac
import base64
import time
import json
import os
import sqlite3
import stat
import tempfile
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


class OutboxQuarantined(RuntimeError):
    pass


def require(condition):
    if not condition:
        raise OutboxQuarantined("Desktop outbox quarantined")


def canonical(value):
    """Use the same pinned RFC 8785 implementation as the A05/Portal tests."""
    import rfc8785
    return rfc8785.dumps(value)


class Contracts:
    """Load normative schemas locally. No network resolution or Portal import."""
    def __init__(self, directory):
        from jsonschema import Draft202012Validator, FormatChecker
        from referencing import Registry, Resource
        directory = Path(directory)
        messages, events = [json.loads((directory / name).read_text(encoding="utf-8"))
                            for name in ("messages.schema.json", "events.schema.json")]
        for schema in (messages, events):
            Draft202012Validator.check_schema(schema)
        self.version = messages["$defs"]["event"]["properties"]["contract_version"]["const"]
        require(self.version in ("1.0.0","2.0.0"))
        registry = Registry().with_resources((s["$id"], Resource.from_contents(s))
                                             for s in (messages, events))
        self.event = Draft202012Validator({"$ref": messages["$id"] + "#/$defs/event"},
                                           registry=registry, format_checker=FormatChecker())
        self.request = self.event.evolve(schema={"$ref": messages["$id"] + "#/$defs/request"})
        self.sync_response = self.event.evolve(schema={"$ref": messages["$id"] + "#/$defs/syncResponse"})
        self.direction = frozenset(messages["$defs"]["desktopBatch"]["allOf"][1]
                                   ["properties"]["events"]["items"]["properties"]["event_type"]["enum"])

    def validate(self, event):
        require(event.get("event_type") in self.direction)
        require(self.event.is_valid(event))
        require(event["payload_sha256"] == digest(event["payload"]))
        for key in ("generation", "card_revision", "loan_revision", "cycle_revision", "auth_revision"):
            if key in event:
                require(event["payload"].get(key) == event[key])


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def new_uuid():
    return str(uuid.uuid4())


def checked_uuid(value):
    try:
        require(type(value) is str and str(uuid.UUID(value)) == value)
    except (ValueError, TypeError, AttributeError) as exc:
        raise OutboxQuarantined('Invalid identity') from exc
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
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                    and info.st_size <= 16384 and info.st_mode & 0o077 == 0)
            raw = stream.read(16385)
        value = json.loads(raw)
        require(type(value) is dict and canonical(value) == raw)
        return value
    except (OSError, ValueError, UnicodeError) as exc:
        raise OutboxQuarantined("Invalid or missing Desktop guard") from exc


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


def verify_sqlite(db, root, *, read_snapshot=False):
    require(type(read_snapshot) is bool and
            (db.in_transaction and db.execute("PRAGMA query_only").fetchone()[0]==1
             if read_snapshot else not db.in_transaction))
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
    require(len(devices) == len(mounts) == 1 and len(seen) == 11)


# No automatic migration or bootstrap. Only synthetic tests provision these tables.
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
CREATE TABLE main.d20_accounts (local_publisher_id TEXT PRIMARY KEY,
    publisher_id TEXT NOT NULL UNIQUE, account_id TEXT NOT NULL UNIQUE);
CREATE TABLE main.d20_commits (watermark INTEGER PRIMARY KEY CHECK(watermark>0),
    commit_id TEXT NOT NULL UNIQUE, operation_id TEXT NOT NULL UNIQUE, request_id TEXT NOT NULL UNIQUE);
"""


# Additive, explicitly provisioned D21 test fixture; old D20 registries are
# unchanged and are not automatically upgraded.
D21_SCHEMA = """
CREATE TABLE main.d21_config (singleton INTEGER PRIMARY KEY CHECK(singleton=1), portal_stream TEXT NOT NULL, witness_key_sha256 TEXT NOT NULL);
CREATE TABLE main.d21_delivery (
    last_sequence INTEGER PRIMARY KEY CHECK(last_sequence>0),
    first_sequence INTEGER NOT NULL CHECK(first_sequence>0 AND first_sequence<=last_sequence),
    commit_id TEXT NOT NULL UNIQUE, batch_sha256 TEXT NOT NULL,
    ack TEXT NOT NULL, witness_sha256 TEXT NOT NULL);
"""


@dataclass(frozen=True, repr=False)
class SyntheticDeliveryEvidence:
    request: bytes
    response: bytes
    witness: bytes
    signature: str
    witness_key: bytes
    wall: float
    mono: float
    final_check: object
    targeted: bytes | None = None
    shared: bytes | None = None
    shared_followup: bool = False
    congregation: bytes | None = None


def elapsed():
    return (time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time,"CLOCK_BOOTTIME")
            else time.monotonic())


def has_delivery(db):
    return db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='d21_delivery'").fetchone() is not None


def has_inbox(db):
    return db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='d23_inbox'").fetchone() is not None


def delivery_config(db):
    row = db.execute("SELECT portal_stream,witness_key_sha256 FROM main.d21_config WHERE singleton=1").fetchone()
    require(row is not None)
    checked_uuid(row[0])
    require(len(row[1]) == 64 and all(c in "0123456789abcdef" for c in row[1]))
    return tuple(row)


def delivery_high(db):
    require(has_delivery(db))
    return db.execute("SELECT coalesce(max(last_sequence),0) FROM main.d21_delivery").fetchone()[0]


TARGETED_SCHEMA = """CREATE TABLE main.d20_targeted_recipients (
    first_sequence INTEGER PRIMARY KEY CHECK(first_sequence>0),
    grant_sequence INTEGER NOT NULL UNIQUE CHECK(grant_sequence=first_sequence+2),
    card_id TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK(generation>0),
    binding BLOB NOT NULL,
    UNIQUE(card_id,generation)
) STRICT;"""


_TARGET_SIDE_STAGE = """CREATE TABLE d20_transfer_side_stage (
    account_id TEXT PRIMARY KEY NOT NULL, publisher_id TEXT NOT NULL, epoch_id TEXT NOT NULL,
    old_group_id TEXT NOT NULL, target_group_id TEXT NOT NULL, target_label TEXT NOT NULL,
    retirement_revision INTEGER NOT NULL CHECK(retirement_revision>1),
    credential_digest TEXT NOT NULL CHECK(length(credential_digest)=64)
) STRICT"""


def target_side_stage_table(db):
    schema=db.execute("SELECT sql FROM main.sqlite_master WHERE name='d20_transfer_side_stage'").fetchone()
    require(schema is None or tuple(schema)==(_TARGET_SIDE_STAGE,))
    return schema is not None


def targeted_enabled(db):
    return db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='d20_targeted_recipients'").fetchone() is not None


def require_shared_range(db, first, last):
    # A legacy batch cannot be allowed to publish a targeted reservation
    # without its binding, even if its freeze and grant fall in separate batches.
    if targeted_enabled(db) and first <= last:
        require(db.execute("""SELECT 1 FROM main.d20_targeted_recipients
            WHERE first_sequence<=? AND grant_sequence>=? LIMIT 1""", (last, first)).fetchone() is None)


def _journal_batch(db,current,first,last):
    require(type(first) is int and type(last) is int and 1 <= first <= last <= current["stream_sequence"]
            and last-first < 100)
    events = [json.loads(row[0]) for row in db.execute(
        "SELECT body FROM main.d20_events WHERE sequence BETWEEN ? AND ? ORDER BY sequence",(first,last))]
    require(len(events) == last-first+1 and all(e["stream_sequence"] == seq
                for seq,e in enumerate(events,first)))
    batch = {key:current[key] for key in ("contract_version","installation_id","peer_id","security_epoch_id","stream_id")}
    return dict(batch,from_sequence=first,to_sequence=last,events=events)



def journal_batch(db,current,first,last):
    require(type(first) is int and type(last) is int)
    require_shared_range(db, first, last)
    return _journal_batch(db,current,first,last)


def _targeted_journal_offer(db,current,first,*,pending=False):
    """Rebuild the exact historical offer, or insist it is still pending."""
    from portal.haos_targeted_reservation import decode_recipient_binding, encode_targeted_offer

    require(targeted_enabled(db) and type(first) is int)
    if pending:
        require(first == delivery_high(db)+1)
    row = db.execute("""SELECT grant_sequence,card_id,generation,binding
        FROM main.d20_targeted_recipients WHERE first_sequence=?""",(first,)).fetchone()
    require(row is not None)
    last, card, generation, raw = row
    require(last == first+2)
    recipient = decode_recipient_binding(raw)
    require((card,generation) == (recipient.card_id,recipient.generation))
    if pending:
        card_state = db.execute("""SELECT ownership,card_revision,projection_revision FROM main.d20_cards
            WHERE card_id=?""",(card,)).fetchone()
        require(card_state is not None and tuple(card_state) ==
                ("reserved",recipient.card_revision,recipient.projection_revision))
    return encode_targeted_offer(recipient, _journal_batch(db,current,first,last))


def targeted_offer(db,current,first):
    return _targeted_journal_offer(db,current,first,pending=True)


def shared_group_offer(db,current,first,*,pending=False,followup=False):
    """Rebuild the group frame from the immutable scoped row and journal events."""
    from portal.haos_shared_reservation import decode_shared_reservation, _restore_shared_group_offer

    require(type(followup) is bool and targeted_enabled(db) and type(first) is int
            and first == (6 if followup else 2) and current["stream_sequence"] >= first+2)
    if followup:
        manifest = current.get("card_offer_catalog",{})
        require(manifest.get("format") in ("haos-card-offer-catalog-readonly-v1",
                                           "haos-card-offer-catalog-fixture-v2")
                and current["stream_sequence"] == 8
                and all(db.execute("SELECT 1 FROM main.d21_delivery WHERE first_sequence=? AND last_sequence=?",
                    span).fetchone() for span in ((1,1),(2,4),(5,5))))
    if pending:
        require(first == delivery_high(db)+1 and current["stream_sequence"] == first+2)
    row = db.execute("""SELECT grant_sequence,card_id,generation,binding
        FROM main.d20_targeted_recipients WHERE first_sequence=?""",(first,)).fetchone()
    require(row is not None)
    last,card,generation,raw = row
    scope = decode_shared_reservation(raw)
    require(last == first+2 and (card,generation) == (scope.card_id,scope.generation))
    if followup:
        old_raw, = db.execute("SELECT binding FROM main.d20_targeted_recipients WHERE first_sequence=2").fetchone()
        old = decode_shared_reservation(old_raw)
        require(old.card_id != scope.card_id and old.group_id == scope.group_id
                and current["targeted_tail_sha256"] == hashlib.sha256(raw).hexdigest())

    if pending:
        reserved = db.execute("SELECT ownership,card_revision,projection_revision FROM main.d20_cards WHERE card_id=?",
                              (card,)).fetchone()
        require(current["targeted_tail_sha256"] == hashlib.sha256(raw).hexdigest()
                and reserved is not None
                and tuple(reserved) == ("reserved",scope.card_revision,scope.projection_revision))
    return _restore_shared_group_offer(scope,_journal_batch(db,current,first,last))



def _common_append_predecessor(db,current):
    """Use only the original addressed offer and the already adopted active loan."""
    from portal.haos_congregation_claim_progress import check_common_claim_events
    from portal.haos_targeted_reservation import decode_targeted_offer

    require(current["stream_sequence"] in (4,7) and delivery_high(db) in (4,7)
            and "card_offer_catalog" not in current and "catalog_span_index_sha256" not in current)
    offer = _targeted_journal_offer(db,current,2)
    target,_ = decode_targeted_offer(offer)
    receipt = db.execute("""SELECT commit_id,batch_sha256 FROM d21_delivery
        WHERE first_sequence=2 AND last_sequence=4""").fetchone()
    require(receipt is not None and receipt[1] == hashlib.sha256(offer).hexdigest())
    checked_uuid(receipt[0])
    entry = db.execute("SELECT envelope,local_loan_id FROM d23_inbox WHERE sequence=1").fetchone()
    require(entry is not None)
    claim = json.loads(entry[0])
    check_common_claim_events([claim],audience=target,account_id=target.account_id,
                               publisher_id=target.publisher_id,stream=delivery_config(db)[0])
    record = db.execute("""SELECT c.local_id,l.payload,l.deleted_at FROM d20_cards c
           JOIN loans.records l ON l.id=? WHERE c.card_id=? AND c.ownership='reserved'""",
           (entry[1],target.card_id)).fetchone()
    require(record is not None and record[2] is None)
    loan = json.loads(record[1])
    require(loan["id"] == entry[1] and loan["card_id"] == record[0] and not loan.get("returned"))
    return target,record[0],dict(offer=json.loads(offer),commit_id=receipt[0],claim=claim)

def _new_common_sponsor_prefix(db,current):
    """Match the two distinct, consecutively witnessed account records."""
    require(current["stream_sequence"]>=2 and delivery_high(db)>=2)
    old,new=_journal_batch(db,current,1,2)["events"]
    left,right=old["payload"],new["payload"]
    require(old["event_type"]==new["event_type"]=="authorization.snapshot"
            and left["auth_revision"]==right["auth_revision"]==2
            and left["enabled"] is right["enabled"] is True and left["role"]==right["role"]=="publisher"
            and left["account_id"]!=right["account_id"] and left["publisher_id"]!=right["publisher_id"]
            and all(db.execute("SELECT 1 FROM d21_delivery WHERE first_sequence=? AND last_sequence=?",
                               (seq,seq)).fetchone() for seq in (1,2)))
    return old,new


def _congregation_journal_offer(db,current,first,*,pending=True):
    """Correlate the common audience with the next sealed, still-held reservation."""
    from portal.haos_congregation_reservation import decode_congregation_reservation, encode_congregation_offer

    require(targeted_enabled(db) and type(first) is int and first in (2,3,5) and type(pending) is bool
            and "card_offer_catalog" not in current and "catalog_span_index_sha256" not in current)
    if first==3:
        _new_common_sponsor_prefix(db,current)
    if first == 5:
        _common_append_predecessor(db,current)
    if pending:
        require(first == delivery_high(db)+1 and current["stream_sequence"] == first+2)
    row = db.execute("""SELECT grant_sequence,card_id,generation,binding
        FROM main.d20_targeted_recipients WHERE first_sequence=?""",(first,)).fetchone()
    require(row is not None)
    last,card,generation,raw = row
    scope = decode_congregation_reservation(raw)
    require(last == first+2 and (card,generation) == (scope.card_id,scope.generation))
    if pending:
        reserved = db.execute("""SELECT ownership,card_revision,projection_revision FROM main.d20_cards
            WHERE card_id=?""",(card,)).fetchone()
        require(current.get("targeted_tail_sha256") == hashlib.sha256(raw).hexdigest()
                and reserved is not None and tuple(reserved) ==
                ("reserved",scope.card_revision,scope.projection_revision))
    return encode_congregation_offer(scope,_journal_batch(db,current,first,last))


def delivery_batch(db,current,first,last,offer,*,shared=None,shared_followup=False,congregation=None):
    """Select an explicit scoped path without weakening the legacy reader."""
    if congregation is not None:
        require(offer is shared is None and shared_followup is False and type(congregation) is bytes
                and (first,last) in ((2,4),(3,5),(5,7))
                and congregation == _congregation_journal_offer(db,current,first,pending=False))
        return _journal_batch(db,current,first,last),hashlib.sha256(congregation).hexdigest()
    if shared is not None:
        require(offer is None and type(shared) is bytes and last == (8 if shared_followup else 4)
                and shared == shared_group_offer(db,current,first,followup=shared_followup))
        return _journal_batch(db,current,first,last),hashlib.sha256(shared).hexdigest()
    if offer is None:
        batch = journal_batch(db,current,first,last)
        return batch,digest(batch)
    from portal.haos_targeted_reservation import decode_targeted_offer

    require(type(offer) is bytes and offer == _targeted_journal_offer(db,current,first))
    _,batch = decode_targeted_offer(offer)
    require(batch["to_sequence"] == last)
    return batch,hashlib.sha256(offer).hexdigest()


def _delivery_ack(current,ack,last):
    require(type(ack) is dict and ack.keys() == {"stream_id","security_epoch_id","contiguous_sequence",
        "committed_watermark","commit_id"} and ack["stream_id"] == current["stream_id"]
        and ack["security_epoch_id"] == current["security_epoch_id"]
        and type(ack["contiguous_sequence"]) is int and type(ack["committed_watermark"]) is int
        and ack["contiguous_sequence"] == ack["committed_watermark"] == last)
    checked_uuid(ack["commit_id"])


def verify_delivery(db,current,*,pending_v3=None):
    if "catalog_span_index_sha256" in current or pending_v3 is not None:
        from haos_normal_catalog_issue import _verify_desktop_v3_stored_spans

        return _verify_desktop_v3_stored_spans(db,current,pending_v3)
    if not has_delivery(db):
        return
    stream,_ = delivery_config(db)
    require(stream != current["stream_id"])
    high = 0
    for last,first,commit_id,batch_hash,raw,witness in rows(db,"main.d21_delivery"):
        require(first == high+1 and type(witness) is str and len(witness) == 64
                and all(c in "0123456789abcdef" for c in witness))
        ack = json.loads(raw)
        require(canonical(ack).decode() == raw and commit_id == ack["commit_id"])
        offer = shared = congregation = None
        followup = False
        scoped = (db.execute("SELECT binding FROM main.d20_targeted_recipients WHERE first_sequence=?",
                            (first,)).fetchone() if targeted_enabled(db) else None)
        if scoped is not None:
            kind = json.loads(scoped[0]).get("kind")
            if kind == "haos-beta-congregation-reservation-1":
                congregation = _congregation_journal_offer(db,current,first,pending=False)
            elif kind == "haos-beta-shared-reservation-1":
                followup = (first == 6 and current.get("card_offer_catalog",{}).get("format")
                                      == "haos-card-offer-catalog-fixture-v2")
                shared = shared_group_offer(db,current,first,followup=followup)
            else:
                offer = _targeted_journal_offer(db,current,first)
        require(delivery_batch(db,current,first,last,offer,shared=shared,shared_followup=followup,
                               congregation=congregation)[1] == batch_hash)
        _delivery_ack(current,ack,last)
        high = last


RECORD_MODULES = ("main", "cards", "publishers", "loans", "completions", "ib",
                  "visits", "maps", "geo", "ignored", "notes")
OBJECT_MODULES = tuple(module for module in RECORD_MODULES if module not in ("cards", "notes"))
DIRECT = frozenset(("cards", "loans", "completions", "ib", "maps", "notes"))
GLOBAL = frozenset(("main", "publishers", "visits", "geo", "ignored"))


def verify_schema(db):
    """Refuse unexpected persistent triggers, tables or views before access."""
    for module in RECORD_MODULES:
        expected = {"records"}
        if module == "main":
            expected.update(("d20_state","d20_events","d20_cards","d20_objects",
                             "d20_accounts","d20_commits"))
            if target_side_stage_table(db):
                require(state(db)["contract_version"]=="2.0.0" and has_inbox(db))
                expected.add("d20_transfer_side_stage")
            if targeted_enabled(db):
                expected.add("d20_targeted_recipients")
                sql = db.execute("SELECT sql FROM main.sqlite_master WHERE name='d20_targeted_recipients'").fetchone()
                require(sql is not None and tuple(sql) == (TARGETED_SCHEMA.rstrip(";").replace("main.d20_targeted_recipients", "d20_targeted_recipients"),))
            if has_delivery(db):
                expected.update(("d21_delivery","d21_config"))
                require(tuple(row[1] for row in db.execute("PRAGMA main.table_info(d21_config)")) ==
                        ("singleton","portal_stream","witness_key_sha256"))
                require(tuple(row[1] for row in db.execute("PRAGMA main.table_info(d21_delivery)")) ==
                        ("last_sequence","first_sequence","commit_id","batch_sha256","ack","witness_sha256"))
        if module == "main" and has_inbox(db):
            require(has_delivery(db))
            expected.add("d23_inbox")
            require(tuple(row[1] for row in db.execute("PRAGMA main.table_info(d23_inbox)")) ==
                    ("sequence","event_id","request_id","operation_id","envelope","envelope_sha256",
                     "commit_id","watermark","local_loan_id","completion_id"))
            from desktop_inbox import ib_enabled, d24_enabled, D66_CONFIG, D66_CASES
            if ib_enabled(db):
                require(d24_enabled(db))
                for name, schema in (("d66_ib_config", D66_CONFIG), ("d66_ib_cases", D66_CASES)):
                    expected.add(name)
                    sql = db.execute("SELECT sql FROM main.sqlite_master WHERE name=?", (name,)).fetchone()
                    require(sql is not None and sql[0] == schema.rstrip(";").replace("main." + name, name))
                import desktop_ib_sync as ib
                if ib.enabled(db):
                    for name, schema in ib.TABLES.items():
                        expected.add(name)
                        sql = db.execute("SELECT sql FROM main.sqlite_master WHERE name=?",(name,)).fetchone()
                        require(sql is not None and sql[0] == schema.rstrip(";").replace("main." + name,name))
            from desktop_directory import enabled, SCHEMA as DIRECTORY_SCHEMA, ADMIN_SCHEMA
            if enabled(db):
                require(d24_enabled(db))
                for name, schema in (("d66_directory_groups", DIRECTORY_SCHEMA), ("d66_directory_admin", ADMIN_SCHEMA)):
                    expected.add(name)
                    sql = db.execute("SELECT sql FROM main.sqlite_master WHERE name=?", (name,)).fetchone()
                    require(sql is not None and sql[0] == schema.rstrip(";").replace("main." + name, name))
        elif module == "notes":
            expected.add("task_images")
        actual = set(tuple(row) for row in db.execute(
            "SELECT type,name FROM "+module+".sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
        require(actual == {("table", name) for name in expected})
        require(tuple(row[1] for row in db.execute("PRAGMA "+module+".table_info(records)"))
                == ("id","payload","deleted_at","batch"))
        require([row[0] for row in db.execute("PRAGMA "+module+".quick_check")] == ["ok"])


def external_snapshot(db):
    """Detect ordinary out-of-band commits/replacements; not host fencing."""
    result = {}
    for _, alias, filename in db.execute("PRAGMA database_list"):
        if alias == "temp":
            continue
        path = Path(filename)
        require(not path.is_symlink())
        info = path.stat()
        result[alias] = (info.st_dev, info.st_ino,
                         db.execute("PRAGMA "+alias+".data_version").fetchone()[0])
    return result


def rows(db, table):
    return [list(row) for row in db.execute("SELECT * FROM " + table + " ORDER BY 1")]


def registry_hash(db, *, exclude_last_receipt_commit=None):
    names = ("d20_cards","d20_objects","d20_accounts","d20_commits")
    if has_delivery(db):
        names += ("d21_config","d21_delivery")
    if has_inbox(db):
        names += ("d23_inbox",)
    values = [rows(db,"main."+name) for name in names]
    if exclude_last_receipt_commit is not None:
        mark,commit_id,receipt = exclude_last_receipt_commit
        require(has_delivery(db) and values[3] and values[5]
                and tuple(values[3][-1][:2])==(mark,commit_id)
                and tuple(values[5][-1])==receipt and receipt[0:2]==(11,9))
        values[3] = values[3][:-1]
        values[5] = values[5][:-1]
    if targeted_enabled(db):
        values.append(["targeted-reservations-1", *[
            [first, last, card, generation, hashlib.sha256(raw).hexdigest()]
            for first, last, card, generation, raw in rows(db, "main.d20_targeted_recipients")
        ]])
    if has_inbox(db):
        from desktop_inbox import d24_enabled, D24_SCHEMA, ib_enabled
        if d24_enabled(db):
            schema = db.execute("SELECT sql FROM main.sqlite_master WHERE name='d23_inbox'").fetchone()[0]
            require(schema == D24_SCHEMA.strip().rstrip(";").replace("main.d23_inbox","d23_inbox"))
            values.append(["D24-fresh-v2",schema])
        if ib_enabled(db):
            front = db.execute("SELECT singleton,front FROM main.d66_ib_config").fetchall()
            require(len(front) == 1 and front[0][0] == 1
                    and type(front[0][1]) is bytes and 0 < len(front[0][1]) <= 2*1024*1024)
            values.extend((["D66-IB",hashlib.sha256(front[0][1]).hexdigest()], rows(db,"main.d66_ib_cases")))
            import desktop_ib_sync as ib
            if ib.enabled(db):
                values.append(["D66-IB-R2",*[rows(db,"main."+name) for name in ib.TABLES]])
        from desktop_directory import enabled
        if enabled(db):
            values.append(["D66-directory",rows(db,"main.d66_directory_groups"),rows(db,"main.d66_directory_admin")])
    if target_side_stage_table(db):
        values.append(["transfer-side-stage-1",rows(db,"main.d20_transfer_side_stage")])
    return digest(values)


def domain_hash(db):
    # Raw persisted record strings (including deletion metadata), not a lossy
    # projection. A selectively restored attached file must fail verification.
    return digest([rows(db, module + ".records") for module in RECORD_MODULES]
                  + [rows(db, "notes.task_images")])


def acquire_instance(root):
    import fcntl
    path = str(guard_path(root)) + ".instance"
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BaseException:
        os.close(fd)
        raise


def verify_bindings(db):
    # Every current or soft-deleted local card must have an explicit mapping.
    local = {row[0] for row in db.execute("SELECT id FROM cards.records")}
    registered = {row[0] for row in db.execute("SELECT local_id FROM main.d20_cards")}
    require(local <= registered)
    for module in OBJECT_MODULES:
        local_ids = {row[0] for row in db.execute("SELECT id FROM "+module+".records")}
        mapped_ids = {row[0] for row in db.execute(
            "SELECT local_id FROM main.d20_objects WHERE module=?", (module,))}
        require(local_ids <= mapped_ids)
    for local_id, card, ownership, revision, projection, loan, account in rows(db, "main.d20_cards"):
        checked_uuid(card)
        require(ownership in ("desktop", "reserved", "unresolved") and revision > 0)
        if loan is None:
            require(account is None)
            continue
        require(ownership == "desktop" and projection > 0)
        card_row = db.execute("SELECT payload,deleted_at FROM cards.records WHERE id=?", (local_id,)).fetchone()
        require(card_row is not None and card_row[1] is None)
        card_record = json.loads(card_row[0])
        require(not card_record.get("archived") and not card_record.get("planned"))
        checked_uuid(loan); checked_uuid(account)
        bound = db.execute("""SELECT l.payload,l.deleted_at,a.account_id
            FROM main.d20_objects o JOIN loans.records l ON l.id=o.local_id
            JOIN main.d20_accounts a ON a.local_publisher_id=json_extract(l.payload,'$.publisher_id')
            JOIN publishers.records p ON p.id=a.local_publisher_id AND p.deleted_at IS NULL
            WHERE o.module='loans' AND o.object_id=?""", (loan,)).fetchall()
        require(len(bound) == 1)
        payload, deleted, mapped = bound[0]
        record = json.loads(payload)
        require(deleted is None and not record.get("returned") and record["card_id"] == local_id
                and mapped == account)
    for module, local_id, ident, revision, cycle in rows(db, "main.d20_objects"):
        checked_uuid(ident)
        require(module in OBJECT_MODULES and type(local_id) is str and bool(local_id)
                and revision > 0 and (cycle > 0 if module == "loans" else cycle == 0))
    for local_id, publisher, account in rows(db, "main.d20_accounts"):
        checked_uuid(publisher); checked_uuid(account)
        bound = db.execute("SELECT object_id FROM main.d20_objects WHERE module='publishers' AND local_id=?",
                           (local_id,)).fetchone()
        require(bound is not None and bound[0] == publisher)



def _targeted_tail_hash(db):
    row = db.execute("""SELECT binding FROM main.d20_targeted_recipients
        ORDER BY first_sequence DESC LIMIT 1""").fetchone()
    return hashlib.sha256(row[0]).hexdigest() if row is not None else "0"*64

def state(db,*,pending_v3=None):
    rows = db.execute("SELECT body FROM main.d20_state WHERE singleton=1").fetchall()
    require(len(rows) == 1)
    result = json.loads(rows[0][0])
    require(type(result) is dict and canonical(result).decode() == rows[0][0])
    fields = {"contract_version","installation_id","peer_id","security_epoch_id","stream_id",
              "guard_revision","commit_watermark","commit_id","stream_sequence","journal_head_sha256",
              "registry_sha256","domain_sha256"}
    if targeted_enabled(db):
        fields.add("targeted_tail_sha256")
        require(result.get("targeted_tail_sha256") == _targeted_tail_hash(db))
    if "catalog_span_index_sha256" in result or pending_v3 is not None:
        from haos_normal_catalog_issue import _verify_desktop_v3_stored_spans

        fields.update(("catalog_span_index_sha256","card_offer_catalog"))
        require(set(result)==fields and targeted_enabled(db) and has_delivery(db))
        _verify_desktop_v3_stored_spans(db,result,pending_v3)
    elif "card_offer_catalog" in result:
        from haos_offer_catalog_state import STATE_FIELD, state_value

        require(targeted_enabled(db) and has_delivery(db) and result["contract_version"] == "2.0.0"
                and result[STATE_FIELD] == state_value(db,result))
        fields.add(STATE_FIELD)
    require(set(result) == fields)
    for key in ("guard_revision", "commit_watermark", "stream_sequence"):
        require(type(result[key]) is int and result[key] >= 0)
    require(result["guard_revision"] > 0)
    return result


def initial_state(db, installation_id, peer_id, security_epoch_id, stream_id, *, contract_version='1.0.0'):
    require(contract_version in ('1.0.0','2.0.0'))
    result = dict(contract_version=contract_version, installation_id=checked_uuid(installation_id),
                peer_id=checked_uuid(peer_id), security_epoch_id=checked_uuid(security_epoch_id),
                stream_id=checked_uuid(stream_id), guard_revision=1, commit_watermark=0,
                commit_id=new_uuid(), stream_sequence=0, journal_head_sha256="0"*64,
                registry_sha256=registry_hash(db), domain_sha256=domain_hash(db))
    if targeted_enabled(db):
        result["targeted_tail_sha256"] = _targeted_tail_hash(db)
    return result


def journal_head(db, current, contracts):
    head = "0"*64
    sequence = 0
    operations = set(tuple(row) for row in db.execute("SELECT operation_id,request_id FROM main.d20_commits"))
    for number, ident, raw in db.execute("SELECT sequence,event_id,body FROM main.d20_events ORDER BY sequence"):
        event = json.loads(raw)
        sequence += 1
        require(number == sequence == event["stream_sequence"] and ident == event["event_id"])
        require(canonical(event).decode() == raw)
        contracts.validate(event)
        require((event["operation_id"], event["request_id"]) in operations)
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
    def __init__(self, store, contracts, *, fixture_marker=None, isolated_v3_receipt=None, isolated_v3_progress=None):
        self.contracts = Contracts(contracts)
        require(fixture_marker is None or (self.contracts.version == "2.0.0" and callable(fixture_marker)))
        self._fixture_marker = fixture_marker
        require(isolated_v3_receipt is None or isolated_v3_progress is None)
        self._isolated_v3_receipt = isolated_v3_receipt
        self._isolated_v3_progress = isolated_v3_progress
        self.db = store.db
        self.lock = store.lock
        self.root = Path(store.root)
        self.path = guard_path(self.root)
        self.active = None
        self.poisoned = False
        self.internal = False
        self._creating_target_side_stage = False
        self.last_verified = None
        self.external = None
        verify_schema(self.db)
        # AFTER row triggers see the actual INSERT/UPDATE/DELETE (SQLite
        # BEFORE INSERT fires even for UPSERT's UPDATE branch). A trigger
        # denial rolls back the statement; ticket.denied prevents any commit.
        # The authorizer and triggers cover raw record SQL, including undo. Unknown tables,
        # DDL, direct commit and registry writes are not application entrypoints.
        self.db.execute("PRAGMA recursive_triggers=ON")
        self.db.create_function("d20_record_write", 3, self._record_write)
        for module in RECORD_MODULES:
            for operation, old, new in (("INSERT", "NULL", "NEW"),
                                        ("UPDATE", "OLD", "NEW"),
                                        ("DELETE", "OLD", "NULL")):
                def image(side):
                    return ("NULL" if side == "NULL" else
                            "json_array(" + ",".join(side + "." + k for k in
                                                     ("id","payload","deleted_at","batch")) + ")")
                self.db.execute(
                    "CREATE TEMP TRIGGER d20_" + module + "_" + operation.lower() +
                    " AFTER " + operation + " ON " + module + ".records BEGIN SELECT "
                    "d20_record_write('" + module + "'," + image(old) + "," + image(new) + "); END")
        self.db.set_authorizer(self._authorize)

    def _authorize(self, action, arg1, arg2, database, source):
        deny = sqlite3.SQLITE_DENY
        ok = sqlite3.SQLITE_OK
        if self.poisoned or (self.active is not None and self.active.thread_id != threading.get_ident()):
            return deny
        if action == sqlite3.SQLITE_FUNCTION and arg2 == "d20_record_write":
            if source not in {f"d20_{module}_{op}" for module in RECORD_MODULES
                              for op in ("insert","update","delete")}:
                if self.active is not None:
                    self.active.denied = True
                return deny
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
                      sqlite3.SQLITE_RECURSIVE):
            return ok
        if action == sqlite3.SQLITE_PRAGMA:
            return ok if arg2 is None and arg1 in ("database_list", "journal_mode", "synchronous",
                                                  "page_size", "freelist_count", "user_version", "data_version") else deny
        if action in (sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT):
            ticket = self.active
            # Only the Store's phase-specific, one-shot control operation may
            # prepare a transaction command. SAVEPOINT/RELEASE/ROLLBACK TO
            # are never authorised. The connection disables statement caching.
            if (action == sqlite3.SQLITE_TRANSACTION and ticket is not None
                    and ticket.thread_id == threading.get_ident()
                    and ticket.control == arg1
                    and {"BEGIN": "beginning", "COMMIT": "committing",
                         "ROLLBACK": "rolling_back"}.get(arg1) == ticket.phase):
                ticket.control = None
                return ok
            if ticket is not None:
                ticket.denied = True
            return deny
        if (self._creating_target_side_stage and self.internal and database=="main"
                and self.active is not None and self.active.phase=="persisting" and self.db.in_transaction):
            # Only SQLite's schema callbacks for the single static DDL below.
            if ((action == sqlite3.SQLITE_CREATE_TABLE and arg1=="d20_transfer_side_stage")
                    or (action == sqlite3.SQLITE_CREATE_INDEX and arg1=="sqlite_autoindex_d20_transfer_side_stage_1"
                        and arg2=="d20_transfer_side_stage")
                    or (action in (sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE) and arg1=="sqlite_master")):
                return ok
        if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE):
            if self.active is not None and self.active.thread_id == threading.get_ident():
                ticket = self.active
                if not ticket.denied and self.db.in_transaction:
                    if (ticket.phase == "persisting" and self.internal and database == "main"
                            and arg1 in ("d20_state", "d20_events", "d20_objects", "d20_cards", "d20_commits",
                                         "d21_delivery", "d23_inbox", "d66_ib_cases", "d66_directory_admin",
                                         "d66_ib_entries", "d66_ib_scopes", "d66_ib_updates", "d20_targeted_recipients")):
                        return ok
                    if (ticket.phase=="persisting" and self.internal and database=="main"
                            and action==sqlite3.SQLITE_INSERT and arg1=="d20_transfer_side_stage"
                            and ticket.target_side_stage is not None):
                        return ok
                    if (ticket.phase == "persisting" and self.internal and database == "main"
                            and action == sqlite3.SQLITE_INSERT and ticket.first_card_account is not None
                            and arg1 in ("d20_accounts","d66_directory_groups")):
                        return ok
                    if ticket.phase == "domain" and database in RECORD_MODULES and arg1 == "records":
                        return ok
                self.active.denied = True
            return deny
        if self.active is not None:
            self.active.denied = True
        return deny

    def verify(self):
        require(not self.poisoned and not self.db.in_transaction)
        verify_sqlite(self.db, self.root)
        observed = external_snapshot(self.db)
        require(self.external is None or self.external == observed)
        if self._isolated_v3_progress is not None:
            from haos_normal_catalog_issue import _verify_v3_progress_store

            current = _verify_v3_progress_store(self,self._isolated_v3_progress)
        elif self._isolated_v3_receipt is None:
            current = state(self.db)
        else:
            from haos_normal_catalog_issue import _verify_v3_receipt_store

            current = _verify_v3_receipt_store(self,self._isolated_v3_receipt)
        require(read_guard(self.path) == {"status": "committed", "state": current})
        require(current["registry_sha256"] == registry_hash(self.db))
        require(current["journal_head_sha256"] == journal_head(self.db, current, self.contracts))
        require(current["domain_sha256"] == domain_hash(self.db))
        verify_bindings(self.db)
        if self._isolated_v3_receipt is self._isolated_v3_progress is None:
            verify_delivery(self.db,current)
        if has_inbox(self.db):
            from desktop_inbox import verify_inbox
            verify_inbox(self.db,current,self.contracts)
            from desktop_inbox import d24_enabled
            if d24_enabled(self.db):
                from reconciliation import verify_release_commands
                verify_release_commands(self.db)
        commits = rows(self.db, "main.d20_commits")
        require(len(commits) == current["commit_watermark"] and
                all(row[0] == i for i, row in enumerate(commits, 1)))
        if commits:
            require(commits[-1][1] == current["commit_id"])
        require(current["guard_revision"] == current["commit_watermark"] + 1)
        for key in ("installation_id","peer_id","security_epoch_id","stream_id","commit_id"):
            checked_uuid(current[key])
        require(current["contract_version"] == self.contracts.version)
        require(external_snapshot(self.db) == observed)
        self.external = observed
        self.last_verified = current
        return current

    def pending_shared_group_batch(self, card_pair):
        """Read the exact first group-scoped reservation, without sending it."""
        from portal.haos_shared_reservation import decode_shared_reservation

        with self.lock:
            self.assert_readable()
            require(self.active is None and not self.db.in_transaction and targeted_enabled(self.db))
            current = self.verify()
            require(current["contract_version"] == "2.0.0" and delivery_high(self.db) == 1
                    and current["stream_sequence"] == 4)
            row = self.db.execute("""SELECT card_id,generation,binding FROM main.d20_targeted_recipients
                WHERE first_sequence=2 AND grant_sequence=4""").fetchone()
            require(row is not None)
            card, generation, raw = row
            require(current["targeted_tail_sha256"] == hashlib.sha256(raw).hexdigest())
            scope = decode_shared_reservation(raw)
            batch = _journal_batch(self.db,current,2,4)
            freeze, projection, grant = batch["events"]
            require((freeze["event_type"],projection["event_type"],grant["event_type"]) ==
                    ("reservation.freeze","card.projection.upsert","reservation.grant")
                    and len({event["operation_id"] for event in batch["events"]}) == 1
                    and len({event["request_id"] for event in batch["events"]}) == 1)
            grant = grant["payload"]
            require((scope.card_id,scope.generation) == (card,generation)
                    and scope.match_grant(grant,card_pair=card_pair) is scope
                    and freeze["payload"] == dict({k:grant[k] for k in (
                        "card_id","generation","handover_id","card_revision")},paper_removed=True)
                    and projection["payload"]["scope"] == "digital_reservation"
                    and all(projection["payload"][k] == value for k,value in grant.items()))
            return raw,batch

    def pending_congregation_offer(self, *, marker, deadline):
        """Read a still-held public-to-members offer from the paired journal.

        This does not grant browser access or settle a Portal receipt.
        """
        from haos_offer_catalog_state import _verified_marker
        from portal.haos_card_front import verify_front_only
        from portal.haos_congregation_reservation import decode_congregation_offer

        with self.lock:
            self.assert_readable()
            require(self.active is None and not self.db.in_transaction)
            current = self.verify()
            require(current["contract_version"] == "2.0.0" and "card_offer_catalog" not in current
                    and "catalog_span_index_sha256" not in current)
            _verified_marker(self,marker,current=current,deadline=deadline)
            result = _congregation_journal_offer(self.db,current,delivery_high(self.db)+1)
            _,batch = decode_congregation_offer(result)
            projection = batch["events"][1]["payload"]
            require(projection.get("ib_count",0) == 0 and not projection.get("ib_entries"))
            verify_front_only(projection["card"])
            require(self.verify() == current)
            _verified_marker(self,marker,current=current,deadline=deadline)
            return result

    def targeted_delivery_status(self):
        """Read only active reservations from the verified local Desktop journal."""
        with self.lock:
            self.assert_readable()
            require(self.active is None and not self.db.in_transaction)
            if not targeted_enabled(self.db) or not has_delivery(self.db):
                return {}
            from portal.haos_shared_reservation import decode_shared_reservation
            from portal.haos_targeted_reservation import decode_recipient_binding

            statuses = {}
            for local_id,revision,projection,raw,received in self.db.execute("""
                SELECT c.local_id,c.card_revision,c.projection_revision,r.binding,d.last_sequence IS NOT NULL
                  FROM main.d20_targeted_recipients r
                  JOIN main.d20_cards c ON c.card_id=r.card_id AND c.ownership='reserved'
             LEFT JOIN main.d21_delivery d ON d.first_sequence=r.first_sequence
                                          AND d.last_sequence=r.grant_sequence
                 WHERE r.generation=(SELECT max(e.generation)
                    FROM main.d20_targeted_recipients e WHERE e.card_id=r.card_id)
                 ORDER BY r.first_sequence
            """):
                kind = json.loads(raw).get("kind")
                if kind == "haos-beta-shared-reservation-1":
                    decode_shared_reservation(raw)
                    continue  # The addressed-card receipt UI is not a shared availability proof.
                if kind == "haos-beta-congregation-reservation-1":
                    from portal.haos_congregation_reservation import decode_congregation_reservation

                    decode_congregation_reservation(raw)
                    continue
                target = decode_recipient_binding(raw)
                # A subsequent shared-pool reservation must not inherit the
                # receipt from an older targeted generation of the same card.
                if (revision,projection) == (target.card_revision,target.projection_revision):
                    statuses[local_id] = "portal_received" if received else "awaiting_receipt"
            return statuses

    def assert_readable(self):
        require(not self.poisoned)
        if self.active is not None:
            ticket = self.active
            if (ticket.thread_id != threading.get_ident() or ticket.phase != "domain"
                    or ticket.denied or not self.db.in_transaction):
                ticket.denied = True
                raise OutboxQuarantined("Invalid Desktop transaction")
        else:
            require(self.last_verified is not None and read_guard(self.path) ==
                    {"status":"committed","state":self.last_verified})
            require(external_snapshot(self.db) == self.external)

    @contextmanager
    def writer(self):
        import fcntl
        with self.lock:
            require(self.active is None and not self.poisoned)
            fd = os.open(str(self.path) + ".lock",
                         os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                try:
                    previous = self.verify()
                    ticket = _Ticket(self, previous)
                    if self._fixture_marker is not None:
                        require(self._fixture_marker("prepare", ticket.commit_id, dict(previous)) is True)
                    durable_replace(self.path, {"status": "pending", "state": previous,
                                                "next_commit_id": ticket.commit_id})
                except BaseException:
                    self.poisoned = True
                    raise
                self.active = ticket
                try:
                    yield ticket
                    require(ticket.finished)
                finally:
                    self.active = None
                    if not ticket.finished:
                        if not ticket.attempted:
                            try:
                                require(ticket.phase == "rolled_back" and not self.db.in_transaction)
                                if self._isolated_v3_receipt is self._isolated_v3_progress is None:
                                    require(state(self.db)==previous)
                                else:
                                    require(self.db.execute("SELECT body FROM main.d20_state WHERE singleton=1").fetchone()[0]
                                            ==canonical(previous).decode())
                                require(registry_hash(self.db) == previous["registry_sha256"])
                                require(domain_hash(self.db) == previous["domain_sha256"])
                                require(journal_head(self.db, previous, self.contracts) == previous["journal_head_sha256"])
                                durable_replace(self.path, {"status": "committed", "state": previous})
                            except BaseException:
                                self.poisoned = True
                                raise
                        else:
                            self.poisoned = True
            finally:
                os.close(fd)

    def stage_assignment(self, local_id, *, expected_revision, paper_removed=False,
                         auth_revision=None):
        """One synthetic fixture operation; the Store still owns commit.

        The exact local card, loan and account mappings are checked inside the
        existing guarded transaction. No arbitrary event or material input.
        Digital freeze is one-way pending D24. No production Store is opened
        with this participant.
        """
        ticket = self.active
        try:
            require(ticket is not None and ticket.thread_id == threading.get_ident()
                    and ticket.phase == "domain" and self.db.in_transaction
                    and not ticket.denied and ticket.assignment is None and ticket.delivery is None
                    and ticket.inbound is None and not ticket.changes and not ticket.retained)
            wall = time.time()
            mono = elapsed()
            ticket.assignment = (local_id, expected_revision, paper_removed,
                                 auth_revision, wall, mono)
            ticket._assignment_deadline()
        except BaseException:
            if ticket is not None:
                ticket.denied = True
            raise

    def stage_targeted_assignment(self, store, candidate, *, expected_revision, paper_removed,
                                  authorization_revision):
        """Opt-in only. Bind the approved recipient within the existing freeze."""
        from haos_card_offer import CardOfferCandidate
        ticket = self.active
        try:
            require(store._desktop_outbox is self and store.db is self.db
                    and type(candidate) is CardOfferCandidate and candidate.workspace_revision == store.revision
                    and paper_removed is True and type(authorization_revision) is int
                    and 0 < authorization_revision < 2**53 and targeted_enabled(self.db))
            require(ticket is not None and ticket.previous["contract_version"] == "2.0.0")
            require(self.db.execute("""SELECT publisher_id,account_id FROM main.d20_accounts
                WHERE publisher_id=? AND account_id=?""", (candidate.publisher_id,candidate.account_id)).fetchone()
                is not None)
            self.stage_assignment(candidate.card_id, expected_revision=expected_revision, paper_removed=True)
            ticket.targeted_recipient = (candidate, authorization_revision)
        except BaseException:
            if ticket is not None:
                ticket.denied = True
            raise

    def stage_reviewed_haos_assignment(self, store, candidate, *, expected_revision, paper_removed,
                                       authorization_revision, shared_group=None, congregation=False, renewed_personal=False,renewed_common=False):
        """Freeze only the approved card using the normal front-only renderer."""
        from portal.haos_deployment import isolated_owned_login_image
        from portal.haos_pair_setup import DESKTOP
        from haos_card_projection import read_reviewed_front

        ticket = self.active
        try:
            require(not isolated_owned_login_image() and self.root == DESKTOP/"card-journal"/"workspace"
                    and self._fixture_marker is not None and ticket is not None and type(congregation) is bool
                    and type(renewed_personal) is type(renewed_common) is bool
                    and (not renewed_common or congregation and authorization_revision==2)
                    and (not renewed_personal or not congregation and shared_group is None
                         and ticket.previous["stream_sequence"] == delivery_high(self.db) == 2
                         and authorization_revision == 3)
                    and (not congregation or shared_group is None
                         and os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1"
                         and ticket.previous["stream_sequence"] == delivery_high(self.db) in ((2,) if renewed_common else (1,4))
                         and "card_offer_catalog" not in ticket.previous
                         and "catalog_span_index_sha256" not in ticket.previous))
            if renewed_common:
                _,event=_new_common_sponsor_prefix(self.db,ticket.previous)
                require(tuple(event["payload"][k] for k in ("account_id","publisher_id","group_id"))
                        ==(candidate.account_id,candidate.publisher_id,candidate.group_id))
            if congregation and ticket.previous["stream_sequence"] == 4:
                target,old,_ = _common_append_predecessor(self.db,ticket.previous)
                require(old != candidate.card_id and (candidate.account_id,candidate.publisher_id,candidate.group_id)
                        == (target.account_id,target.publisher_id,target.group_id))
            self.stage_targeted_assignment(store,candidate,expected_revision=expected_revision,
                paper_removed=paper_removed,authorization_revision=authorization_revision)
            if shared_group is not None:
                require(checked_uuid(shared_group) == candidate.group_id and self.db.execute(
                    "SELECT 1 FROM main.d66_directory_groups WHERE group_id=?", (shared_group,)).fetchone() is not None)
                ticket.shared_group = shared_group
                ticket.targeted_recipient = None
            if congregation:
                # The checked publisher sponsors admission; the stored
                # audience deliberately has no account or group.
                ticket.congregation_assignment = True
                ticket.targeted_recipient = None
            ticket.normal_front = read_reviewed_front(self.db,candidate.card_id,revision=expected_revision)
        except BaseException:
            if ticket is not None:
                ticket.denied = True
            raise

    def _stage_held_haos_card(self, local_id, handoff_id, proof, *, common_append=False, renewed_personal=False,renewed_common=False):
        from haos_normal_desktop_issue import _HeldFictionalCard
        from portal.haos_deployment import isolated_owned_login_image
        from portal.haos_pair_setup import DESKTOP

        ticket = self.active
        try:
            require(type(proof) is _HeldFictionalCard and proof.card["id"] == local_id
                    and proof.handoff_id == checked_uuid(handoff_id)
                    and self.root == DESKTOP/"card-journal"/"workspace" and not isolated_owned_login_image()
                    and self._fixture_marker is not None and ticket is not None
                    and ticket.thread_id == threading.get_ident() and ticket.phase == "domain"
                    and self.db.in_transaction and not ticket.denied and not ticket.changes
                    and ticket.held_haos_card is ticket.first_card_account is ticket.assignment is ticket.directory
                        is ticket.delivery is ticket.inbound is None
                    and type(common_append) is type(renewed_personal) is type(renewed_common) is bool
                    and sum((common_append,renewed_personal,renewed_common))<=1
                    and ticket.previous["stream_sequence"] == delivery_high(self.db)
                        == (4 if common_append else 2 if renewed_personal or renewed_common else 1))
            if common_append:
                require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1"
                        and local_id not in ticket.ownership)
                target,old,_ = _common_append_predecessor(self.db,ticket.previous)
                require(ticket.ownership == {old:"reserved"} and proof.handoff_id != target.card_id)
                ticket.common_append_card = True
            else:
                require(not ticket.ownership and self.db.execute("SELECT 1 FROM cards.records LIMIT 1").fetchone() is None)
            proof.recheck()
            ticket.held_haos_card = proof
            ticket.ownership[local_id] = "desktop"
        except BaseException:
            if ticket is not None:
                ticket.denied = True
            raise

    def _stage_fixture_held_followup(self, proof, *, marker, first_scope):
        """Unexported fixture-only extension; mixed scope must first pass exact Desktop marker admission."""
        from uuid import UUID
        from haos_normal_desktop_issue import _HeldFictionalCard
        from portal.haos_pair_setup import DESKTOP
        from portal.haos_shared_reservation import SharedReservationBinding
        from scripts.ltm2_fictional_pair_marker import PairMarker

        ticket = self.active
        try:
            require(ticket is not None and type(proof) is _HeldFictionalCard and type(first_scope) is SharedReservationBinding
                    and type(marker) is PairMarker and marker._writer_role in (None,"desktop")
                    and marker._held == ("desktop",UUID(ticket.commit_id).hex)
                    and (self._fixture_marker is marker.participant("desktop")
                         or getattr(self,"_haos_card_marker_observation",None)==(marker,self._fixture_marker))
                    and self.root == DESKTOP/"card-journal"/"workspace"
                    and ticket.thread_id == threading.get_ident() and ticket.phase == "domain"
                    and self.db.in_transaction and not ticket.denied and not ticket.changes
                    and ticket.held_haos_card is ticket.first_card_account is ticket.assignment is ticket.directory
                        is ticket.delivery is ticket.inbound is None
                    and ticket.previous["stream_sequence"] == delivery_high(self.db) == 5
                    and ticket.previous.get("card_offer_catalog",{}).get("format") == "haos-card-offer-catalog-readonly-v1"
                    and len(ticket.ownership) == 1 and proof.card["id"] not in ticket.ownership
                    and checked_uuid(proof.handoff_id) != first_scope.card_id)
            old_card, = ticket.ownership
            require(ticket.ownership[old_card] == "reserved"
                    and self.db.execute("""SELECT 1 FROM main.d20_cards WHERE local_id=? AND card_id=?
                                          AND ownership='reserved'""",(old_card,first_scope.card_id)).fetchone()
                        is not None)
            proof.recheck()
            ticket.held_haos_card = proof
            ticket.fixture_followup_card = True
            ticket.ownership[proof.card["id"]] = "desktop"
        except BaseException:
            if ticket is not None:
                ticket.denied = True
            raise

    def _stage_first_haos_account(self, account, *, shared_member=False, congregation_member=False):
        from haos_card_authorization import _InitialCardAccount
        from portal.haos_deployment import isolated_owned_login_image
        from portal.haos_pair_setup import DESKTOP

        ticket = self.active
        try:
            require(type(account) is _InitialCardAccount and account.checked() == account
                    and self.root == DESKTOP/"card-journal"/"workspace" and not isolated_owned_login_image()
                    and self._fixture_marker is not None and ticket is not None
                    and ticket.thread_id == threading.get_ident() and ticket.phase == "domain"
                    and self.db.in_transaction and not ticket.denied and not ticket.changes
                    and ticket.first_card_account is ticket.assignment is ticket.directory is ticket.delivery
                        is ticket.inbound is ticket.reservation is None
                    and type(shared_member) is bool and type(congregation_member) is bool
                    and not (shared_member and congregation_member))
            if shared_member or congregation_member:
                from portal.haos_shared_reservation import decode_shared_reservation

                high = delivery_high(self.db)
                require(ticket.previous["stream_sequence"] == high)
                row = self.db.execute("""SELECT binding FROM main.d20_targeted_recipients
                    WHERE first_sequence=2 AND grant_sequence=4""").fetchone()
                if congregation_member:
                    from portal.haos_congregation_member import MAX_COMMON_SEQUENCE

                    starter=2 if row is not None else 3
                    require(starter+2 <= high < MAX_COMMON_SEQUENCE and os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1"
                            and (starter==2 or os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1")
                            and _congregation_journal_offer(self.db,ticket.previous,starter,pending=False))
                    known_group = self.db.execute("SELECT name FROM main.d66_directory_groups WHERE group_id=?",
                                                  (account.access.group_id,)).fetchone()
                    require(known_group is None or known_group[0] == account.group)
                    ticket.congregation_card_member = True
                else:
                    require(high == 4 and row is not None)
                    audience = decode_shared_reservation(row[0])
                    known_group = self.db.execute("SELECT name FROM main.d66_directory_groups WHERE group_id=?",
                                                  (audience.group_id,)).fetchone()
                    require(audience.group_id == account.access.group_id
                            and known_group is not None and known_group[0] == account.group)
                require(self.db.execute("SELECT COUNT(*) FROM main.d20_accounts").fetchone()[0] == high-3
                        and self.db.execute("""SELECT 1 FROM main.d20_accounts
                            WHERE local_publisher_id=? OR publisher_id=? OR account_id=?""",
                            (account.local_id,account.access.publisher_id,account.access.account_id)).fetchone() is None)
                ticket.followup_card_member = True
            else:
                require((ticket.previous["guard_revision"],ticket.previous["stream_sequence"]) == (1,0)
                    and all(self.db.execute("SELECT 1 FROM "+table+" LIMIT 1").fetchone() is None
                            for table in ("main.d20_cards","main.d20_accounts","main.d66_directory_groups",
                                          "main.d66_directory_admin","publishers.records")))
            ticket.first_card_account = account
        except BaseException:
            if ticket is not None:
                ticket.denied = True
            raise

    def _stage_opening_account_renewal(self, account, *, reviewed, operation_id, recheck, now):
        """Stage an exact reviewed renewal, or a new approved common sponsor."""
        from haos_card_authorization import _InitialCardAccount
        from portal.haos_opening_account_recovery import OpeningRenewalIntent, desktop_opening_checkpoint
        from portal.haos_pair_setup import DESKTOP

        ticket = self.active
        try:
            require(type(account) is _InitialCardAccount and account.checked()==account
                    and type(reviewed) is OpeningRenewalIntent and reviewed.checked()==reviewed
                    and self.root==DESKTOP/"card-journal"/"workspace"
                    and self._fixture_marker is not None and ticket is not None
                    and ticket.thread_id==threading.get_ident() and ticket.phase=="domain"
                    and self.db.in_transaction and not ticket.denied and not ticket.changes and not ticket.retained
                    and ticket.first_card_account is ticket.assignment is ticket.directory is ticket.delivery
                        is ticket.inbound is ticket.reservation is ticket.held_haos_card is None
                    and callable(recheck))
            require(desktop_opening_checkpoint(self.db,ticket.previous,now=now,_in_guarded_transaction=True)==reviewed.prior)
            old = json.loads(self.db.execute("SELECT body FROM d20_events WHERE sequence=1").fetchone()[0])["payload"]
            identity=(account.access.account_id,account.access.publisher_id,account.access.group_id)
            require(identity==(reviewed.account_id,reviewed.publisher_id,reviewed.group_id)
                    and account.access.revision==reviewed.account_revision)
            old_identity=(old["account_id"],old["publisher_id"],old["group_id"])
            alternate=identity!=old_identity
            group=self.db.execute("SELECT name FROM d66_directory_groups WHERE group_id=?",(identity[2],)).fetchone()
            if alternate:
                require(reviewed.audience=="congregation" and identity[0]!=old_identity[0]
                        and identity[1]!=old_identity[1] and (group is None or group[0]==account.group)
                        and self.db.execute("""SELECT 1 FROM d20_accounts
                            WHERE local_publisher_id=? OR account_id=? OR publisher_id=?""",
                            (account.local_id,identity[0],identity[1])).fetchone() is None
                        and self.db.execute("SELECT 1 FROM publishers.records WHERE id=?",
                                            (account.local_id,)).fetchone() is None)
            else:
                mapped=self.db.execute("SELECT local_publisher_id FROM d20_accounts WHERE account_id=? AND publisher_id=?",
                                       identity[:2]).fetchone()
                require(mapped is not None and mapped[0]==account.local_id and group is not None and group[0]==account.group)
            recheck()
            operation_id=checked_uuid(operation_id)
            require(self.db.execute("SELECT 1 FROM d20_commits WHERE operation_id=?",
                                    (operation_id,)).fetchone() is None)
            ticket.operation_id=operation_id
            ticket.first_card_account=account
            ticket.opening_account_renewal=recheck
            ticket.opening_common_sponsor=alternate
        except BaseException:
            if ticket is not None:
                ticket.denied=True
            raise

    def stage_delivery(self, evidence):
        """Narrow local synthetic ACK adoption; never an ownership transition."""
        ticket = self.active
        try:
            require(type(evidence) is SyntheticDeliveryEvidence and type(evidence.shared_followup) is bool
                    and (not evidence.shared_followup or evidence.targeted is None and type(evidence.shared) is bytes)
                    and (evidence.congregation is None or evidence.targeted is evidence.shared is None
                         and type(evidence.congregation) is bytes)
                    and ticket is not None
                    and ticket.thread_id == threading.get_ident() and ticket.phase == "domain"
                    and self.db.in_transaction and not ticket.denied and ticket.assignment is None
                    and ticket.delivery is None and ticket.inbound is None and not ticket.changes and not ticket.retained
                    and has_delivery(self.db))
            ticket.delivery = evidence
            ticket._assignment_deadline()
        except BaseException:
            if ticket is not None:
                ticket.denied = True
            raise

    def stage_reservation_command(self, kind, payload, *, request_id, operation_id):
        """Explicit synthetic local command. No ownership changes or arbitrary enqueue."""
        ticket = self.active
        try:
            require(ticket is not None and ticket.thread_id == threading.get_ident()
                    and ticket.phase == "domain" and self.db.in_transaction and not ticket.denied
                    and ticket.reservation is None and ticket.assignment is None
                    and ticket.delivery is None and ticket.inbound is None and not ticket.changes
                    and not ticket.retained and has_inbox(self.db)
                    and kind in ("reservation.fence","digital.revoke") and type(payload) is dict)
            from desktop_inbox import d24_enabled
            require(d24_enabled(self.db) and ticket.previous["contract_version"] == "2.0.0")
            checked_uuid(request_id)
            checked_uuid(operation_id)
            ticket.reservation = (kind,json.loads(canonical(payload)),request_id,operation_id)
        except BaseException:
            if ticket is not None:
                ticket.denied = True
            raise

    def _record_write(self, module, old, new):
        ticket = self.active
        try:
            require(ticket is not None and ticket.thread_id == threading.get_ident()
                    and ticket.phase == "domain" and not ticket.denied
                    and not ticket.attempted and ticket.assignment is None and ticket.delivery is None
                    and (ticket.inbound is None or (ticket.inbound_mutating and
                         module in ("cards","loans","completions")))
                    and self.db.in_transaction)
            before = json.loads(old) if old is not None else None
            after = json.loads(new) if new is not None else None
            if before == after:
                return 1
            require(before is None or after is None or before[0] == after[0])
            records = [json.loads(row[1]) for row in (before, after) if row is not None]
            require(all(record.get("id") == (after or before)[0] for record in records))
            ident = (after or before)[0]
            key = (module, ident)
            original = ticket.changes.get(key, (before, None))[0]
            ticket.changes[key] = (original, after)
            if ticket.fixture_followup_card or ticket.common_append_card:
                proof = ticket.held_haos_card
                require(module == "cards" and ident == proof.card["id"] and before is None
                        and after is not None and after[2:] == [None,None] and records == [proof.card])
                ticket.cards.add(ident)
                return 1
            if ticket.followup_card_member:
                account = ticket.first_card_account
                require(module == "publishers" and ident == account.local_id and before is None
                        and after is not None and after[2:] == [None,None]
                        and records == [{"id":account.local_id,"group":account.group}])
                # This distinct account authorization does not edit the
                # reserved card, its original audience, or any existing actor.
                return 1
            if module == "notes" and all(record.get("entity") == "activity"
                                        and not record.get("card_id") and not record.get("loan_id")
                                        for record in records):
                # Generated local audit metadata has no authority over cards.
                return 1
            if module == "cards":
                # A geometry/identity edit on one card may affect another without
                # directly writing the other row. Only ordinary paper placement
                # and completion date are classified as purely local.
                if before is None or after is None or before[2:] != after[2:]:
                    ticket.global_change = True
                else:
                    old_record, new_record = records
                    keys = set(old_record) | set(new_record)
                    if any(old_record.get(key) != new_record.get(key)
                           for key in keys - {"in_folder", "last_completed"}):
                        ticket.global_change = True
            if module in DIRECT:
                for record in records:
                    card = record["id"] if module == "cards" else record.get("card_id")
                    if card:
                        owner = ticket.ownership.get(card)
                        require(owner == "desktop" or (owner == "reserved" and
                                ticket.inbound is not None and ticket.inbound_mutating and
                                card == ticket.inbound_card))
                        if ticket.inbound is not None:
                            require(card == ticket.inbound_card)
                        ticket.cards.add(card)
                    elif module == "notes" and not record.get("loan_id"):
                        # Unbound notes are local-only; no domain authority.
                        continue
                    elif module in ("maps", "ib"):
                        ticket.global_change = True
                    else:
                        require(False)
            elif module in GLOBAL:
                # Broad edits can affect geometry, identity, authorisation or
                # projections indirectly. Conservative global fence until
                # D24/D66/F33 provide narrower audited dependency mappings.
                ticket.global_change = True
            else:
                require(False)
            if ticket.global_change:
                require(all(value == "desktop" for value in ticket.ownership.values()))
                ticket.cards.update(ticket.ownership)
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
        self.thread_id = threading.get_ident()
        self.commit_id = new_uuid()
        self.operation_id = new_uuid()
        self.request_id = new_uuid()
        self.ownership = dict(self.db.execute("SELECT local_id,ownership FROM main.d20_cards"))
        self.cards = set()
        self.changes = {}
        self.retained = set()
        self.assignment = None
        self.targeted_recipient = None
        self.shared_group = None
        self.congregation_assignment = False
        self.normal_front = None
        self.reservation = None
        self.delivery = None
        self.inbound = None
        self.inbound_card = None
        self.inbound_mutating = False
        self.inbound_result = None
        self.inbound_rejection = None
        self.ib_decision = None
        self.ib_scope = None
        self.directory = None
        self.first_card_account = None
        self.opening_account_renewal = None
        self.opening_common_sponsor = False
        self.followup_card_member = False
        self.congregation_card_member = False
        self.held_haos_card = None
        self.common_append_card = False
        self.fixture_followup_card = False
        self.isolated_v3 = None
        self.isolated_v3_adopt = None
        self.isolated_v3_progress = None
        self.catalog_readonly_migration = None
        self.target_side_stage = None
        self.external_ids = {}
        self.global_change = False
        self.denied = self.attempted = self.finished = False
        self.phase = "pending"
        self.control = None

    def _control(self, command, phase, execute):
        """One SQL authorisation, only while the Store controls this ticket."""
        require(self.owner.active is self and self.thread_id == threading.get_ident()
                and self.control is None)
        self.phase = phase
        self.control = command
        try:
            execute()
            require(self.control is None)
        finally:
            self.control = None

    def _begin(self):
        require(self.phase == "pending" and not self.denied and not self.db.in_transaction)
        self._control("BEGIN", "beginning", lambda: self.db.execute("BEGIN IMMEDIATE"))
        require(self.db.in_transaction)
        self.phase = "domain"

    def _commit(self):
        require(self.phase == "prepared" and self.attempted and not self.denied
                and self.db.in_transaction)
        self._assignment_deadline()
        try:
            self._control("COMMIT", "committing", self.db.commit)
            require(not self.db.in_transaction)
        except Exception:
            if getattr(self.owner, "_haos_card_marker_observation", None) is not None:
                from portal.card_diagnostics import emit_card_event
                emit_card_event("desktop", "LTM-CARD-204", "not-confirmed",
                                revision=self.next.get("guard_revision"))
            raise
        self.phase = "db_committed"

    def _rollback(self):
        # SQLite may already have rolled back (OR ROLLBACK, FULL, IOERR).
        # Never try to BEGIN again or reuse this ticket.
        require(self.owner.active is self and self.thread_id == threading.get_ident())
        self.denied = True
        if self.db.in_transaction:
            self._control("ROLLBACK", "rolling_back", self.db.rollback)
        require(not self.db.in_transaction)
        self.phase = "rolled_back"

    def _validate_changes(self):
        """Prove the actual SQL delta against the previously committed hash.

        AFTER triggers are not a transactional Python journal: SQLite can undo
        a statement without undoing callbacks. Compare every tracked final row,
        then reconstruct the prior domain image. This detects both ghost and
        missing deltas, including direct SQL and same-day retain completions.
        """
        require(self.phase == "domain" and self.db.in_transaction and not self.denied)
        actual = [rows(self.db, module + ".records") for module in RECORD_MODULES]
        images = [rows(self.db, "notes.task_images")]
        indexes = {module: {row[0]: row for row in table}
                   for module, table in zip(RECORD_MODULES, actual)}
        for (module, ident), (before, after) in self.changes.items():
            require(module in indexes and indexes[module].get(ident) == after)
            if before is None:
                indexes[module].pop(ident, None)
            else:
                require(before[0] == ident)
                indexes[module][ident] = before
        prior = [[table[key] for key in sorted(table)] for table in indexes.values()] + images
        require(digest(prior) == self.previous["domain_sha256"])
        if self.owner._isolated_v3_progress is not None:
            from haos_normal_catalog_issue import _verify_v3_d23_ticket

            _verify_v3_d23_ticket(self)
            require(self.db.execute("SELECT body FROM main.d20_state WHERE singleton=1").fetchone()[0]
                    ==canonical(self.previous).decode())
        elif self.owner._isolated_v3_receipt is None:
            require(state(self.db)==self.previous)
        else:
            require(self.isolated_v3_adopt is self.owner._isolated_v3_receipt and not self.changes
                    and self.db.execute("SELECT body FROM main.d20_state WHERE singleton=1").fetchone()[0]
                        ==canonical(self.previous).decode())
        require(registry_hash(self.db) == self.previous["registry_sha256"]
                and journal_head(self.db, self.previous, self.owner.contracts)
                    == self.previous["journal_head_sha256"])
        for ident in self.retained:
            loan_row = self.db.execute("SELECT payload,deleted_at FROM loans.records WHERE id=?",
                                       (ident,)).fetchone()
            require(loan_row is not None and loan_row[1] is None)
            loan = json.loads(loan_row[0])
            require(not loan.get("returned"))
            require(any(module == "completions" and before is None and after is not None
                        and after[2] is None
                        and json.loads(after[1]).get("loan_id") == ident
                        and json.loads(after[1]).get("card_id") == loan["card_id"]
                        and json.loads(after[1]).get("date") == loan["cycle_start"]
                        for (module, _), (before, after) in self.changes.items()))
        return digest(actual + images)

    def before_commit(self):
        try:
            self._assignment_deadline()
            domain = self._validate_changes()
            current = dict(self.previous)
            self.phase = "persisting"
            self.owner.internal = True
            try:
                self._persist(current)
            finally:
                self.owner.internal = False
            self._assignment_deadline()
            require(self.db.in_transaction and not self.denied
                    and domain_hash(self.db) == domain == current["domain_sha256"])
        except BaseException:
            self.denied = True
            raise
        self.next = current
        self.phase = "prepared"
        # Preserve R1's conservative quarantine after an attempted commit.
        self.attempted = True

    def _persist(self, current):
        if self.isolated_v3_adopt is not None:
            from haos_normal_catalog_issue import _persist_isolated_v3_receipt

            _persist_isolated_v3_receipt(self,current)
            return
        changed = {key: pair for key, pair in self.changes.items() if pair[0] != pair[1]}
        account = self.first_card_account
        catalog_migration = self.catalog_readonly_migration
        if catalog_migration is not None:
            from haos_offer_catalog_state import STATE_FIELD, state_value

            require(STATE_FIELD not in current and current["contract_version"] == "2.0.0"
                    and not changed and not self.retained and self.assignment is self.reservation is None
                    and self.delivery is self.inbound is self.directory is self.ib_decision is None
                    and account is self.held_haos_card is None
                    and catalog_migration==state_value(self.db,current))
            current[STATE_FIELD] = catalog_migration
        if self.opening_account_renewal is not None and not self.opening_common_sponsor:
            require(account is not None and not changed and not self.retained
                    and self.assignment is self.reservation is self.delivery is self.inbound is self.directory
                        is self.ib_decision is self.held_haos_card is None)
        elif account is not None:
            key = ("publishers",account.local_id)
            require(set(changed) == {key} and not self.retained and self.assignment is self.reservation is None
                    and self.delivery is self.inbound is self.directory is self.ib_decision is None)
            old,new = changed[key]
            require(old is None and new is not None and new[2:] == [None,None]
                    and json.loads(new[1]) == {"id":account.local_id,"group":account.group})
        # A same-day retain is not distinguishable from a no-op loan row update.
        # The existing Store loan.finish path records that exact operation.
        completed = self.retained
        for (module, ident), (before, after) in sorted(changed.items()):
            if module in ("cards", "notes"):
                continue
            old = json.loads(before[1]) if before else {}
            new = json.loads(after[1]) if after else {}
            cycle = (module == "loans" and ident not in completed and before is not None
                     and after is not None and old.get("cycle_start") != new.get("cycle_start"))
            external = self.external_ids.get((module,ident))
            if external is not None:
                require(self.inbound is not None and before is None and after is not None)
                checked_uuid(external)
            self.db.execute("""INSERT INTO main.d20_objects VALUES(?,?,?,?,?)
                ON CONFLICT(module,local_id) DO UPDATE SET revision=revision+1,
                cycle_revision=cycle_revision+?""",
                (module, ident, account.access.publisher_id if account is not None else (external or new_uuid()),
                 1, int(module == "loans"), int(cycle)))
        if self.opening_account_renewal is not None:
            if self.opening_common_sponsor:
                self.db.execute("INSERT INTO main.d20_accounts VALUES(?,?,?)",
                    (account.local_id,account.access.publisher_id,account.access.account_id))
                if self.db.execute("SELECT 1 FROM main.d66_directory_groups WHERE group_id=?",
                                   (account.access.group_id,)).fetchone() is None:
                    self.db.execute("INSERT INTO main.d66_directory_groups VALUES(?,?,?)",
                                    (account.access.group_id,account.group,365))
            payload = dict(account.payload(),auth_revision=2 if self.opening_common_sponsor else 3)
            self._append_event(current,"authorization.snapshot",payload)
            require(current["stream_sequence"]==2)
            require(self.db.execute("""INSERT INTO main.d66_directory_admin
                SELECT event_id,? FROM main.d20_events WHERE sequence=2""",(account.actor,)).rowcount==1)
        elif account is not None:
            self.db.execute("INSERT INTO main.d20_accounts VALUES(?,?,?)",
                            (account.local_id,account.access.publisher_id,account.access.account_id))
            if (not self.followup_card_member or self.congregation_card_member and self.db.execute(
                    "SELECT 1 FROM main.d66_directory_groups WHERE group_id=?",
                    (account.access.group_id,)).fetchone() is None):
                self.db.execute("INSERT INTO main.d66_directory_groups VALUES(?,?,?)",
                                (account.access.group_id,account.group,365))
            self._append_event(current,"authorization.snapshot",account.payload())
            expected_sequence = self.previous["stream_sequence"]+1 if self.followup_card_member else 1
            require(current["stream_sequence"] == expected_sequence)
            require(self.db.execute("""INSERT INTO main.d66_directory_admin
                SELECT event_id,? FROM main.d20_events WHERE sequence=?""",(account.actor,expected_sequence)).rowcount == 1)
        frozen = self.held_haos_card
        if frozen is not None:
            key = ("cards",frozen.card["id"])
            require(set(changed) == {key} and not self.retained and self.assignment is self.reservation is None
                    and self.delivery is self.inbound is self.directory is self.ib_decision is self.first_card_account is None)
            old,new = changed[key]
            require(old is None and new is not None and new[2:] == [None,None]
                    and json.loads(new[1]) == frozen.card)
            self.db.execute("INSERT INTO main.d20_cards VALUES(?,?, 'desktop',1,0,NULL,NULL)",
                            (frozen.card["id"],frozen.handoff_id))
        # Apply the explicit retain cycle exactly once, independently of
        # whether the serialized loan row itself changed.
        for ident in completed:
            row = self.db.execute("SELECT payload,deleted_at FROM loans.records WHERE id=?", (ident,)).fetchone()
            require(row is not None and row[1] is None and not json.loads(row[0]).get("returned"))
            updated = self.db.execute("""UPDATE main.d20_objects SET revision=revision+?,
                cycle_revision=cycle_revision+1 WHERE module='loans' AND local_id=?""",
                (int(("loans", ident) not in changed), ident))
            require(updated.rowcount == 1)
        affected = set()
        card_versions = set()
        for (module, ident), (before, after) in changed.items():
            records = [json.loads(row[1]) for row in (before, after) if row is not None]
            if module == "cards":
                affected.add(ident)
                # A05 freezes the grant card version for the digital generation.
                # Only this exact scoped import of loan/completion metadata is
                # exempt; ordinary local card writes keep the D20 revision rule.
                if not (self.inbound is not None and ident == self.inbound_card
                        and self.ownership[ident] == "reserved"):
                    card_versions.add(ident)
                # Cross-card geometry/identity effects are not proven narrow.
                if self.fixture_followup_card or self.common_append_card:
                    require(self.held_haos_card is not None and self.held_haos_card.card["id"] == ident
                            and before is None and after is not None)
                elif before is None or after is None or before[2:] != after[2:]:
                    affected.update(self.ownership)
                else:
                    old, new = records
                    if any(old.get(key) != new.get(key)
                           for key in (set(old)|set(new)) - {"in_folder","last_completed"}):
                        affected.update(self.ownership)
            elif module in GLOBAL:
                affected.update(self.ownership)
                if module in ("main","geo","ignored"):
                    card_versions.update(self.ownership)
            elif module in ("loans","completions","ib","maps","notes"):
                for record in records:
                    card = record.get("card_id")
                    if card:
                        affected.add(card)
                        if module in ("ib","maps"):
                            card_versions.add(card)
                    elif module in ("ib","maps"):
                        affected.update(self.ownership)
                        card_versions.update(self.ownership)
        for local_id in sorted(affected):
            row = self.db.execute("""SELECT card_id,card_revision,projection_revision,
                projected_loan_id,projected_account_id FROM main.d20_cards WHERE local_id=?""",
                (local_id,)).fetchone()
            require(row is not None)
            card, revision, projection, loan, account = row
            if local_id in card_versions:
                self.db.execute("UPDATE main.d20_cards SET card_revision=? WHERE local_id=?",
                                (revision+1, local_id))
            if loan is None:
                continue
            require(projection > 0)
            projected = self.db.execute("""SELECT l.payload,l.deleted_at FROM main.d20_objects o
                JOIN loans.records l ON l.id=o.local_id WHERE o.module='loans' AND o.object_id=?""",(loan,)).fetchone()
            reason = "card_changed"
            if projected is None or projected[1] is not None or json.loads(projected[0]).get("returned"):
                active = self.db.execute("""SELECT 1 FROM loans.records WHERE deleted_at IS NULL
                    AND json_extract(payload,'$.card_id')=?
                    AND COALESCE(json_extract(payload,'$.returned'),'') IN ('',0)""",(local_id,)).fetchone()
                reason = "reissued" if active else "physical_return"
            payload = dict(projection_version="1.0.0", card_id=checked_uuid(card),
                           previous_projection_revision=projection, projection_revision=projection+1,
                           scope="own_physical_loan", loan_id=checked_uuid(loan),
                           account_id=checked_uuid(account), reason=reason)
            self._append_event(current, "projection.invalidate", payload)
            self.db.execute("""UPDATE main.d20_cards SET projection_revision=?,
                projected_loan_id=NULL,projected_account_id=NULL WHERE local_id=?""",
                (projection+1, local_id))
        if self.isolated_v3 is not None:
            from haos_normal_catalog_issue import _persist_isolated_desktop_v3_assignment

            _persist_isolated_desktop_v3_assignment(self,current,changed)
        elif self.assignment is not None:
            require(not changed and not self.retained)
            self._persist_assignment(current)
        command_changed = False
        if self.reservation is not None:
            require(not changed and not self.retained and self.assignment is None
                    and self.delivery is None and self.inbound is None)
            from reconciliation import persist_command
            command_changed = persist_command(self,current)
        delivery_changed = False
        if self.delivery is not None:
            require(not changed and not self.retained and self.assignment is None)
            delivery_changed = self._persist_delivery(current)
        if self.inbound is not None:
            from desktop_inbox import IB_REQUESTS, persist_inbound
            receipt_only = IB_REQUESTS | {"digital.revoke.result", "reservation.fence.result", "reservation.surrender"}
            require(self.assignment is None and self.delivery is None
                    and (bool(changed) if self.inbound_rejection is None
                         and self.inbound_result[0]["event_type"] not in receipt_only else not changed))
            persist_inbound(self,current)
        if self.ib_decision is not None:
            require(not changed and not self.retained and self.assignment is self.reservation is None
                    and self.delivery is self.inbound is self.directory is None)
            from desktop_inbox import persist_ib_decision
            persist_ib_decision(self,current)
        if self.directory is not None:
            require(not changed and not self.retained and self.assignment is self.reservation is None
                    and self.delivery is self.inbound is self.ib_decision is None)
            from desktop_directory import persist
            persist(self,current)
        if self.target_side_stage is not None:
            require(not changed and not self.retained and self.assignment is self.reservation is None
                    and self.delivery is self.inbound is self.directory is self.ib_decision is catalog_migration is None
                    and self.first_card_account is self.isolated_v3 is self.isolated_v3_progress is None)
            plan,binding,recheck = self.target_side_stage
            value = plan.side_row(binding)
            require(recheck()==plan and current["contract_version"]=="2.0.0"
                    and (current["installation_id"],current["peer_id"],current["security_epoch_id"])==binding.identity()[:3])
            qualified=self.db.execute("SELECT publisher_id FROM main.d20_accounts WHERE account_id=?",
                                      (value[0],)).fetchone()
            require(qualified is not None and tuple(qualified)==(value[1],))
            from distrikt.app.haos_card_workspace import _old_group_card_rows
            require(not any(_old_group_card_rows(self.db,account=value[0],publisher=value[1]).values()))
            if not target_side_stage_table(self.db):
                self.owner._creating_target_side_stage = True
                try:
                    self.db.execute(_TARGET_SIDE_STAGE)
                finally:
                    self.owner._creating_target_side_stage = False
            self.db.execute("INSERT INTO main.d20_transfer_side_stage VALUES (?,?,?,?,?,?,?,?)",value)
            require(recheck()==plan)
        if (not changed and self.assignment is None and not delivery_changed and not command_changed
                and self.opening_account_renewal is None
                and self.inbound is self.ib_decision is self.directory is catalog_migration is self.target_side_stage is None):
            return
        watermark = current["commit_watermark"] + 1
        self.db.execute("INSERT INTO main.d20_commits VALUES(?,?,?,?)",
                        (watermark, self.commit_id, self.operation_id, self.request_id))
        current.update(guard_revision=current["guard_revision"]+1,
                       commit_watermark=watermark, commit_id=self.commit_id,
                       registry_sha256=registry_hash(self.db), domain_sha256=domain_hash(self.db))
        if targeted_enabled(self.db):
            current["targeted_tail_sha256"] = _targeted_tail_hash(self.db)
        if self.isolated_v3 is self.isolated_v3_progress is None and "card_offer_catalog" in current:
            from haos_offer_catalog_state import STATE_FIELD, state_value

            current[STATE_FIELD] = state_value(self.db,current)
        self.db.execute("UPDATE main.d20_state SET body=? WHERE singleton=1",
                        (canonical(current).decode(),))
        verify_bindings(self.db)
        if self.isolated_v3_progress is not None:
            from haos_normal_catalog_issue import _verify_v3_progress_snapshot

            _verify_v3_progress_snapshot(self.db,current,self.isolated_v3_progress)
        elif self.isolated_v3 is None:
            verify_delivery(self.db,current)
        else:
            from haos_normal_catalog_issue import _validate_desktop_v3_draft

            proof,marker,authorize,lease,deadline = self.isolated_v3
            _validate_desktop_v3_draft(self,current,proof=proof,marker=marker,authorize=authorize,
                                      recheck_local=lease,deadline=deadline)
        if has_inbox(self.db):
            from desktop_inbox import verify_inbox
            verify_inbox(self.db,current,self.owner.contracts)
            from desktop_inbox import d24_enabled
            if d24_enabled(self.db):
                from reconciliation import verify_release_commands
                verify_release_commands(self.db)

    def _assignment_deadline(self):
        if self.first_card_account is not None:
            self.first_card_account.checked()
        if self.opening_account_renewal is not None:
            self.opening_account_renewal()
        if self.held_haos_card is not None:
            self.held_haos_card.recheck()
        if self.inbound is not None:
            require(not self.owner.internal and self.db.in_transaction and not self.denied)
            self.inbound.poll.final_check()
            require(self.db.in_transaction and not self.denied)
        if self.assignment is not None:
            wall, mono = self.assignment[-2:]
            require(wall <= time.time() < wall + 60
                    and mono <= elapsed() < mono + 60)
        if self.delivery is not None:
            proof = self.delivery
            require(proof.wall <= time.time() < proof.wall+60 and proof.mono <= elapsed() < proof.mono+60)
            # Never run a caller callback while internal registry writes are authorised.
            require(not self.owner.internal)
            proof.final_check()
            require(self.db.in_transaction and not self.denied
                    and proof.wall <= time.time() < proof.wall+60 and proof.mono <= elapsed() < proof.mono+60)

    def _persist_delivery(self,current):
        proof = self.delivery
        request,response,witness = (json.loads(raw) for raw in (proof.request,proof.response,proof.witness))
        require(all(canonical(obj) == raw for obj,raw in ((request,proof.request),(response,proof.response),(witness,proof.witness))))
        portal_stream,key_hash = delivery_config(self.db)
        require(type(proof.witness_key) is bytes and len(proof.witness_key) == 32
                and hashlib.sha256(proof.witness_key).hexdigest() == key_hash
                and type(proof.signature) is str
                and hmac.compare_digest(hmac.digest(proof.witness_key,proof.witness,"sha256").hex(),proof.signature))
        cursor = int(proof.congregation is not None and request["body"]["batch"]["from_sequence"] == 5)
        require(self.owner.contracts.request.is_valid(request) and self.owner.contracts.sync_response.is_valid(response)
                and request["endpoint"] == "/v1/sync/exchange" and response["status"] == "committed"
                and all(request[k] == current[k] for k in ("installation_id","peer_id","security_epoch_id","contract_version"))
                and request["payload_sha256"] == digest(request["body"])
                and all(request[k] == response[k] for k in ("contract_version","request_id","operation_id","endpoint"))
                and request["body"]["receive_after"] == {"stream_id":portal_stream,"sequence":cursor}
                and "ack" not in request["body"])
        batch,ack = request["body"]["batch"],response["result"]["ack"]
        require((witness["desktop_id"],witness["portal_id"],witness["epoch_id"],witness["contract_version"]) ==
                (current["installation_id"],current["peer_id"],current["security_epoch_id"],current["contract_version"])
                and witness["request_sha256"] == digest(request) and witness["response_sha256"] == digest(response)
                and witness["batch_sha256"] == digest(batch) and witness["ack"] == ack
                and response["result"]["state"]["outbound"]["stream_id"] == portal_stream
                and response["result"]["state"]["inbound"]["stream_id"] == batch["stream_id"]
                and response["result"]["state"]["inbound"]["sequence"] >= batch["to_sequence"])
        if cursor == 1:
            require(response["result"]["state"]["outbound"]["sequence"] == 1
                    and response["result"].get("batch") is None
                    and response["result"]["more_available"] is False)
        ack_raw = canonical(ack).decode()
        first,last = batch["from_sequence"],batch["to_sequence"]
        saved_batch,delivery_hash = delivery_batch(self.db,current,first,last,proof.targeted,shared=proof.shared,
                                                      shared_followup=proof.shared_followup,congregation=proof.congregation)
        require(batch == saved_batch)
        if proof.targeted is None:
            require("targeted_offer_sha256" not in witness)
        else:
            require(witness.get("targeted_offer_sha256") == delivery_hash)
        if proof.shared is None:
            require("shared_offer_sha256" not in witness)
        else:
            require(witness.get("shared_offer_sha256") == delivery_hash)
        if proof.congregation is None:
            require("congregation_offer_sha256" not in witness)
        else:
            require(witness.get("congregation_offer_sha256") == delivery_hash)
        _delivery_ack(current,ack,last)
        previous = self.db.execute("SELECT first_sequence,commit_id,batch_sha256,ack FROM main.d21_delivery WHERE last_sequence=?",
                                   (last,)).fetchone()
        if previous is not None:
            require(tuple(previous) == (first,ack["commit_id"],delivery_hash,ack_raw))
            return False
        require(first == delivery_high(self.db)+1)
        if proof.targeted is not None:
            require(proof.targeted == targeted_offer(self.db,current,first))
        if proof.shared is not None:
            require(proof.shared == shared_group_offer(self.db,current,first,pending=True,followup=proof.shared_followup))
        if proof.congregation is not None:
            require(proof.congregation == _congregation_journal_offer(self.db,current,first))
        self.db.execute("INSERT INTO main.d21_delivery VALUES(?,?,?,?,?,?)",
            (last,first,ack["commit_id"],delivery_hash,ack_raw,digest({"proof":witness,"signature":proof.signature})))
        if proof.shared_followup:
            require((first,last) == (6,8) and current["card_offer_catalog"]["format"]
                    == "haos-card-offer-catalog-readonly-v1")
            current["card_offer_catalog"] = dict(format="haos-card-offer-catalog-fixture-v2")
        return True

    def _persist_assignment(self, current, *, assignment=None):
        if assignment is None:
            local_id, expected, paper_removed, auth_revision, wall, _ = self.assignment
            self._assignment_deadline()
        else:
            require(self.inbound is not None and self.inbound_result is not None
                    and self.inbound_result[-1] is True and self.assignment is None)
            local_id, expected, paper_removed, auth_revision, wall, mono = assignment
            require(local_id == self.inbound_card and paper_removed is False
                    and wall <= time.time() < wall+60 and mono <= elapsed() < mono+60)
        row = self.db.execute("""SELECT card_id,ownership,card_revision,projection_revision,
            projected_loan_id,projected_account_id FROM main.d20_cards WHERE local_id=?""",
            (local_id,)).fetchone()
        require(row is not None)
        card, owner, revision, projection, old_loan, old_account = row
        require(owner == "desktop" and type(expected) is int and revision == expected)
        raw = self.db.execute("SELECT payload,deleted_at FROM cards.records WHERE id=?", (local_id,)).fetchone()
        require(raw is not None and raw[1] is None)
        record = json.loads(raw[0])
        from desktop_inbox import ib_enabled
        if self.normal_front is not None:
            require(sum((self.targeted_recipient is not None,self.shared_group is not None,
                         self.congregation_assignment)) == 1 and auth_revision is None and not ib_enabled(self.db))
            from portal.haos_card_front import verify_front_only

            verify_front_only(self.normal_front)
            detail = self.normal_front
        else:
            require(record["name"].startswith("TEST-D21-") and not record.get("archived")
                    and not record.get("planned") and not record.get("addresses")
                    and not record.get("area_id") and not record.get("in_folder"))
            # Explicit fixture-only material. No real geometry, S-12 or addresses.
            asset_bytes = b"%PDF-fixture"
            if ib_enabled(self.db):
                asset_bytes = self.db.execute("SELECT front FROM main.d66_ib_config WHERE singleton=1").fetchone()[0]
            elif self.targeted_recipient is not None:
                from desktop_directory import enabled as directory_enabled
                from portal.haos_owned_card_material import OWNED_CARD_NAME, OWNED_CARD_NUMBER, OWNED_FRONT

                if (record["name"],record["number"]) == (OWNED_CARD_NAME,OWNED_CARD_NUMBER):
                    require(directory_enabled(self.db) and current["stream_sequence"] == 1)
                    asset_bytes = OWNED_FRONT
            detail = dict(base=dict(number=record["number"],name=record["name"],area="",
                boundary_simplified=[[[0,0],[0,1],[1,1],[0,0]]],visit_count=0,
                last_completed_date=record.get("last_completed")),addresses=[],street_lines=[],
                s12_front=dict(asset_id=new_uuid(),asset_revision=1,media_type="application/pdf",
                    content_sha256=hashlib.sha256(asset_bytes).hexdigest(),
                    content_b64=base64.b64encode(asset_bytes).decode(),byte_length=len(asset_bytes)))
        loans = self.db.execute("""SELECT id,payload FROM loans.records
            WHERE deleted_at IS NULL AND json_extract(payload,'$.card_id')=?
            AND COALESCE(json_extract(payload,'$.returned'),'') IN ('',0)""", (local_id,)).fetchall()
        common = dict(projection_version="1.0.0",card_id=card,card_revision=revision,
                      projection_revision=projection+1,card=detail)
        if auth_revision is None:
            require(paper_removed is True and not loans
                    and old_loan is None and old_account is None)
            from reconciliation import _events
            history = [e for e in _events(self.db,"d20_events","body")
                       if e["payload"].get("card_id") == card]
            freezes = [e for e in history if e["event_type"] == "reservation.freeze"]
            previous = freezes[-1]["payload"]["generation"] if freezes else 0
            if previous:
                require(any(e["event_type"] == "reservation.release" and
                            e["payload"]["generation"] == previous for e in history))
            generation = previous+1
            handover = new_uuid()
            if self.isolated_v3 is not None:
                proposed = json.loads(self.isolated_v3[0].index)["pending"]
                from haos_normal_catalog_issue import _LOCAL_PREPARED_V3
                from portal.haos_offer_cutover import _bytes

                prepared = json.loads(_bytes(self.owner.root.parent/_LOCAL_PREPARED_V3))
                require((card,generation)==(proposed["card_id"],proposed["generation"])
                        and prepared["local_card"]==local_id and prepared["remote_card"]==card)
                handover = checked_uuid(prepared["handover_id"])
            freeze = dict(card_id=card,generation=generation,card_revision=revision,
                          handover_id=handover,paper_removed=True)
            self.db.execute("""UPDATE main.d20_cards SET ownership='reserved',
                projection_revision=? WHERE local_id=?""",(projection+1,local_id))
            self._append_event(current,"reservation.freeze",freeze)
            binding = {k:v for k,v in freeze.items() if k != "paper_removed"}
            if ib_enabled(self.db):
                require(self.db.execute("""SELECT 1 FROM ib.records WHERE deleted_at IS NULL
                    AND json_extract(payload,'$.card_id')=?""", (local_id,)).fetchone() is None)
                import desktop_ib_sync as ib
                entries = ib.entries(self.db,card) if ib.enabled(self.db) else []
                if ib.enabled(self.db):
                    detail["addresses"] = ib.addresses(self.db,local_id)
                common.update(ib_entries=entries,ib_count=len(entries))
            self._append_event(current,"card.projection.upsert",
                dict(common,scope="digital_reservation",generation=generation,handover_id=freeze["handover_id"]))
            grant = dict(binding,projection_revision=projection+1)
            self._append_event(current,"reservation.grant",grant)
            if self.targeted_recipient is not None:
                from portal.haos_targeted_reservation import TargetedReservationBinding, encode_recipient_binding

                candidate, recipient_revision = self.targeted_recipient
                require(candidate.card_id == local_id)
                target = TargetedReservationBinding(current["installation_id"], current["peer_id"],
                    current["security_epoch_id"], **grant, account_id=candidate.account_id,
                    publisher_id=candidate.publisher_id, group_id=candidate.group_id,
                    authorization_revision=recipient_revision)
                last = current["stream_sequence"]
                self.db.execute("INSERT INTO main.d20_targeted_recipients VALUES (?,?,?,?,?)",
                                (last-2,last,card,generation,encode_recipient_binding(target)))
            elif self.congregation_assignment:
                from portal.haos_congregation_reservation import (
                    CongregationReservationBinding, encode_congregation_reservation,
                )

                scope = CongregationReservationBinding(current["installation_id"],current["peer_id"],
                                                        current["security_epoch_id"],**grant)
                last = current["stream_sequence"]
                require(last == self.previous["stream_sequence"]+3 and last in (4,5,7))
                self.db.execute("INSERT INTO main.d20_targeted_recipients VALUES (?,?,?,?,?)",
                                (last-2,last,card,generation,encode_congregation_reservation(scope)))
            elif self.shared_group is not None:
                from portal.haos_shared_reservation import SharedReservationBinding, encode_shared_reservation

                scope = SharedReservationBinding(current["installation_id"], current["peer_id"],
                    current["security_epoch_id"], **grant, group_id=self.shared_group)
                last = current["stream_sequence"]
                # Historical table name: a scoped batch, whether addressed or
                # shared with one group, must never use raw A05 export.
                self.db.execute("INSERT INTO main.d20_targeted_recipients VALUES (?,?,?,?,?)",
                                (last-2,last,card,generation,encode_shared_reservation(scope)))
        else:
            require(type(auth_revision) is int and auth_revision > 0 and paper_removed is False
                    and len(loans) == 1 and old_loan is None and old_account is None)
            local_loan, raw_loan = loans[0]
            loan = json.loads(raw_loan)
            bound = self.db.execute("""SELECT object_id,revision,cycle_revision FROM main.d20_objects
                WHERE module='loans' AND local_id=?""",(local_loan,)).fetchone()
            account = self.db.execute("""SELECT publisher_id,account_id FROM main.d20_accounts
                WHERE local_publisher_id=?""",(loan["publisher_id"],)).fetchone()
            require(bound is not None and account is not None)
            expires = datetime.fromtimestamp(wall+60,timezone.utc).isoformat().replace("+00:00","Z")
            self._append_event(current,"physical.loan.project",dict(common,scope="own_physical_loan",
                loan_id=bound[0],loan_revision=bound[1],cycle_revision=bound[2],
                publisher_id=account[0],account_id=account[1],auth_revision=auth_revision,
                issued_date=loan["assigned"],cycle_start=loan["cycle_start"],expires_at=expires))
            self.db.execute("""UPDATE main.d20_cards SET projection_revision=?,projected_loan_id=?,
                projected_account_id=? WHERE local_id=?""",(projection+1,bound[0],account[1],local_id))

    def _append_event(self, current, event_type, payload):
        # Private transaction primitive: future D21/D24/D66 adapters must first
        # implement exact domain authorisation/binding, never expose arbitrary enqueue.
        require(self.phase == "persisting" and self.owner.internal and self.db.in_transaction
                and not self.denied and not self.attempted)
        sequence = current["stream_sequence"] + 1
        event = {key: current[key] for key in ("contract_version", "installation_id",
                 "peer_id", "security_epoch_id", "stream_id")}
        event.update(operation_id=self.operation_id, request_id=self.request_id,
                     occurred_at=datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
                     event_id=new_uuid(), stream_sequence=sequence,
                     event_type=event_type, payload=payload, payload_sha256=digest(payload))
        self.owner.contracts.validate(event)
        self.db.execute("INSERT INTO main.d20_events VALUES(?,?,?)",
                        (sequence, event["event_id"], canonical(event).decode()))
        current["stream_sequence"] = sequence
        current["journal_head_sha256"] = digest([current["journal_head_sha256"], event])

    def after_commit(self):
        if self.isolated_v3_progress is not None:
            from haos_normal_catalog_issue import _finish_v3_d23_ticket

            _finish_v3_d23_ticket(self)
            return
        if self.isolated_v3_adopt is not None:
            from haos_normal_catalog_issue import _finish_isolated_v3_receipt

            _finish_isolated_v3_receipt(self)
            return
        if self.isolated_v3 is not None:
            from haos_normal_catalog_issue import _finish_isolated_desktop_v3

            _finish_isolated_desktop_v3(self)
            return
        from portal.card_diagnostics import emit_card_event, remember_desktop_finish

        diagnosed = getattr(self.owner, "_haos_card_marker_observation", None) is not None
        def event(code, result="ok"):
            if diagnosed:
                emit_card_event("desktop", code, result, revision=self.next.get("guard_revision"))

        event("LTM-CARD-201")
        try:
            require(self.phase == "db_committed" and self.attempted and not self.denied
                    and not self.db.in_transaction and state(self.db) == self.next)
            require(registry_hash(self.db) == self.next["registry_sha256"])
            require(journal_head(self.db, self.next, self.owner.contracts) == self.next["journal_head_sha256"])
            require(domain_hash(self.db) == self.next["domain_sha256"])
            durable_replace(self.owner.path, {"status": "committed", "state": self.next})
            require(external_snapshot(self.db) == self.owner.external)
            self.owner.last_verified = self.next
            if self.owner._fixture_marker is not None:
                require(self.owner.verify() == self.next)
        except Exception:
            event("LTM-CARD-203", "not-confirmed")
            raise
        event("LTM-CARD-202")
        if self.owner._fixture_marker is not None:
            try:
                require(self.owner._fixture_marker("finish", self.commit_id, dict(self.next)) is True)
            except Exception:
                if diagnosed:
                    remember_desktop_finish(self.next, confirmed=False)
                raise
            if diagnosed:
                remember_desktop_finish(self.next, confirmed=True)
        self.finished = True
        self.phase = "finished"
