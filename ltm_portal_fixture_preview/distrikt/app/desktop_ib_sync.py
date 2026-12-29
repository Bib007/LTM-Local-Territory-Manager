"""D66 v2 fixture catalogue and evidence, committed by the Desktop Store."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from desktop_outbox import canonical, checked_uuid, digest, new_uuid, require

TABLES = {
    "d66_ib_addresses": """CREATE TABLE main.d66_ib_addresses (
    local_card_id TEXT NOT NULL REFERENCES d20_cards(local_id),
    address_id TEXT PRIMARY KEY NOT NULL, address_revision INTEGER NOT NULL CHECK(address_revision>0),
    label TEXT NOT NULL
);""",
    "d66_ib_entries": """CREATE TABLE main.d66_ib_entries (
    ib_id TEXT PRIMARY KEY NOT NULL, card_id TEXT NOT NULL,
    ib_revision INTEGER NOT NULL CHECK(ib_revision>0), ib_date TEXT NOT NULL,
    address_id TEXT REFERENCES d66_ib_addresses(address_id), approved_note TEXT,
    deleted INTEGER NOT NULL DEFAULT 0 CHECK(deleted IN (0,1)),
    CHECK((address_id IS NULL) <> (approved_note IS NULL))
);""",
    "d66_ib_scopes": """CREATE TABLE main.d66_ib_scopes (
    case_id TEXT PRIMARY KEY NOT NULL REFERENCES d66_ib_cases(case_id), evidence TEXT NOT NULL
);""",
    "d66_ib_updates": """CREATE TABLE main.d66_ib_updates (
    event_id TEXT PRIMARY KEY NOT NULL REFERENCES d20_events(event_id),
    card_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0), body TEXT NOT NULL,
    UNIQUE(card_id,revision)
);""",
}
SCOPE_FIELDS = frozenset(("scope_version", "event_id", "envelope_sha256", "payload_sha256", "claim_event_id",
                          "card_id", "loan_id", "account_id", "publisher_id", "generation", "handover_id",
                          "projection_revision", "card_revision", "auth_revision", "desktop_sequence"))
BINDING = ("card_id", "generation", "handover_id", "projection_revision", "card_revision")
AUTOMATIC = "automatic-address"
MAX_SNAPSHOT = 1024*1024


def enabled(db):
    return db.execute("SELECT 1 FROM main.sqlite_master WHERE name='d66_ib_scopes'").fetchone() is not None


def addresses(db, local_card):
    return [dict(zip(("address_id","address_revision","label"),row)) for row in db.execute("""
        SELECT address_id,address_revision,label FROM main.d66_ib_addresses WHERE local_card_id=? ORDER BY address_id
    """, (local_card,))]


def entries(db, card):
    result = []
    for iid, revision, day, aid, note in db.execute("""
        SELECT ib_id,ib_revision,ib_date,address_id,approved_note FROM main.d66_ib_entries
        WHERE card_id=? AND deleted=0 ORDER BY ib_id
    """, (card,)):
        entry = dict(ib_id=iid,ib_revision=revision,ib_date=day)
        if aid is None:
            entry["approved_note"] = note
        else:
            entry["address_id"] = aid
        result.append(entry)
    return result


def _projection(db, card, generation=None):
    row = db.execute("""SELECT body FROM main.d20_events
        WHERE json_extract(body,'$.event_type')='card.projection.upsert'
          AND json_extract(body,'$.payload.card_id')=?
          AND (? IS NULL OR json_extract(body,'$.payload.generation')=?)
        ORDER BY sequence DESC LIMIT 1""", (card,generation,generation)).fetchone()
    require(row is not None)
    return json.loads(row[0])["payload"]


def verify_scope(db, event, scope):
    p = event["payload"]
    require(type(scope) is dict and scope.keys() == SCOPE_FIELDS and scope["scope_version"] == "1.0.0"
            and (scope["event_id"],scope["envelope_sha256"],scope["payload_sha256"]) ==
                (event["event_id"],digest(event),event["payload_sha256"]))
    for key in ("card_id","loan_id","account_id","publisher_id","handover_id","claim_event_id"):
        checked_uuid(scope[key])
        require(key not in p or p[key] == scope[key])
    for key in ("generation","projection_revision","card_revision","auth_revision","desktop_sequence"):
        require(type(scope[key]) is int and 1 <= scope[key] <= 2**53-1)
    claim = db.execute("SELECT sequence,envelope FROM main.d23_inbox WHERE event_id=?",
                       (scope["claim_event_id"],)).fetchone()
    require(claim is not None and claim[0] < event["stream_sequence"])
    issued = json.loads(claim[1])
    require(issued["event_type"] == "digital.claim" and all(issued["payload"][k] == scope[k]
            for k in ("card_id","loan_id","generation","account_id","publisher_id")))
    require(db.execute("""SELECT 1 FROM main.d23_inbox WHERE sequence BETWEEN ? AND ?
        AND json_extract(envelope,'$.event_type')='digital.return'
        AND json_extract(envelope,'$.payload.loan_id')=?""",
        (claim[0]+1,event["stream_sequence"]-1,scope["loan_id"])).fetchone() is None)
    require(db.execute("SELECT 1 FROM main.d20_accounts WHERE account_id=? AND publisher_id=?",
                       (scope["account_id"],scope["publisher_id"])).fetchone() is not None)
    if scope["auth_revision"] != 1:
        require(db.execute("""SELECT 1 FROM main.d20_events e JOIN main.d66_directory_admin a USING(event_id)
            WHERE json_extract(e.body,'$.event_type')='authorization.snapshot'
              AND json_extract(e.body,'$.payload.account_id')=?
              AND json_extract(e.body,'$.payload.publisher_id')=?
              AND json_extract(e.body,'$.payload.auth_revision')=?
              AND json_extract(e.body,'$.payload.enabled')=1""",
            (scope["account_id"],scope["publisher_id"],scope["auth_revision"])).fetchone() is not None)
    original = _projection(db,scope["card_id"],scope["generation"])
    require(all(original[k] == scope[k] for k in BINDING) and "ib_entries" in original)
    grant = db.execute("""SELECT sequence FROM main.d20_events WHERE sequence<=?
        AND json_extract(body,'$.event_type')='reservation.grant'
        AND json_extract(body,'$.payload.card_id')=? AND json_extract(body,'$.payload.generation')=?
        AND json_extract(body,'$.payload.handover_id')=? AND json_extract(body,'$.payload.projection_revision')=?
        AND json_extract(body,'$.payload.card_revision')=?""",
        (scope["desktop_sequence"],*(scope[k] for k in BINDING))).fetchall()
    require(len(grant) == 1)
    if event["event_type"] in ("ib.date.request","ib.delete.request"):
        update = db.execute("""SELECT u.body FROM main.d66_ib_updates u JOIN main.d20_events e USING(event_id)
            WHERE u.card_id=? AND e.sequence BETWEEN ? AND ? ORDER BY e.sequence DESC LIMIT 1""",
            (scope["card_id"],grant[0][0]+1,scope["desktop_sequence"])).fetchone()
        historical = json.loads(update[0]) if update else original
        require(all(historical[k] == scope[k] for k in BINDING)
                and any((entry["ib_id"],entry["ib_revision"]) == (p["ib_id"],p["expected_ib_revision"])
                        for entry in historical["ib_entries"]))
    return original


def scope_for_case(db, case):
    row = db.execute("SELECT evidence FROM main.d66_ib_scopes WHERE case_id=?",(case,)).fetchone()
    require(row is not None)
    scope = json.loads(row[0])
    require(canonical(scope).decode() == row[0])
    return scope


def _date(raw, event):
    from datetime import date
    try:
        value = date.fromisoformat(raw)
        submitted = datetime.fromisoformat(event["occurred_at"]).astimezone(ZoneInfo("Europe/Copenhagen")).date()
        return value.isoformat() == raw and value <= submitted
    except (ValueError,TypeError):
        return False


def _apply(db, event, scope, original):
    """Return the outcome and mutated ID, or a terminal conflict."""
    kind, p = event["event_type"], event["payload"]
    card = scope["card_id"]
    if kind == "ib.address.report":
        aid, iid = p["address_id"], p["ib_id"]
        authorized = any((row["address_id"],row["address_revision"]) == (aid,p["address_revision"])
                         for row in original["card"]["addresses"])
        current = db.execute("""SELECT a.address_revision FROM main.d66_ib_addresses a
            JOIN main.d20_cards c ON c.local_id=a.local_card_id WHERE c.card_id=? AND a.address_id=?""",
            (card,aid)).fetchone()
        if (not authorized or current is None or current[0] != p["address_revision"] or not _date(p["ib_date"],event)
                or db.execute("SELECT 1 FROM main.d66_ib_entries WHERE ib_id=? OR (address_id=? AND deleted=0)",
                              (iid,aid)).fetchone() is not None):
            return "conflict", None
        db.execute("INSERT INTO main.d66_ib_entries VALUES(?,?,1,?,?,NULL,0)",(iid,card,p["ib_date"],aid))
        return "new_in_desktop", iid
    if kind == "ib.note.request":
        note = p["note"]
        if (not _date(p["ib_date"],event) or not note.strip()
                or any((ord(char)<32 and char not in "\t\n") or ord(char)==127 for char in note)
                or db.execute("SELECT 1 FROM main.d66_ib_entries WHERE card_id=? AND approved_note=? AND deleted=0",
                              (card,note)).fetchone() is not None):
            return "conflict", None
        iid = new_uuid()
        db.execute("INSERT INTO main.d66_ib_entries VALUES(?,?,1,?,NULL,?,0)",(iid,card,p["ib_date"],note))
        return "approved", iid
    require(kind in ("ib.date.request","ib.delete.request"))
    row = db.execute("SELECT ib_date FROM main.d66_ib_entries WHERE ib_id=? AND card_id=? AND ib_revision=? AND deleted=0",
                     (p["ib_id"],card,p["expected_ib_revision"])).fetchone()
    if row is None:
        return "conflict", None
    delete = kind == "ib.delete.request"
    if not delete and (not _date(p["new_date"],event) or p["new_date"] == row[0]):
        return "conflict", None
    require(db.execute("""UPDATE main.d66_ib_entries SET ib_date=?,ib_revision=ib_revision+1,deleted=?
        WHERE ib_id=? AND card_id=? AND ib_revision=? AND deleted=0""",
        (row[0] if delete else p["new_date"],int(delete),p["ib_id"],card,p["expected_ib_revision"])).rowcount == 1)
    return "approved", p["ib_id"]


def persist_decision(ticket, current, event, actor, approve):
    db, case = ticket.db, event["payload"]["case_id"]
    scope = scope_for_case(db,case)
    original = verify_scope(db,event,scope)
    status, iid = _apply(db,event,scope,original) if approve else ("rejected",None)
    payload = dict(case_id=case,case_revision=2,status=status)
    if iid is not None:
        payload["ib_id"] = iid
    ticket._append_event(current,"ib.case.result",payload)
    result = json.loads(db.execute("SELECT body FROM main.d20_events WHERE sequence=?",
                                   (current["stream_sequence"],)).fetchone()[0])
    require(db.execute("UPDATE main.d66_ib_cases SET actor_id=?,result_event_id=? WHERE case_id=? AND result_event_id IS NULL",
                       (actor,result["event_id"],case)).rowcount == 1)
    if status in ("approved","new_in_desktop"):
        card = scope["card_id"]
        latest = _projection(db,card)
        previous = db.execute("SELECT coalesce(max(revision),0) FROM main.d66_ib_updates WHERE card_id=?",(card,)).fetchone()[0]
        snapshot = {key:latest[key] for key in BINDING}
        snapshot.update(snapshot_version="1.0.0",previous_ib_revision=previous,ib_revision=previous+1,
                        result_event_id=result["event_id"],result_envelope_sha256=digest(result),
                        result_sequence=result["stream_sequence"],case_id=case,ib_entries=entries(db,card))
        raw = canonical(snapshot)
        require(len(raw) <= MAX_SNAPSHOT and len(snapshot["ib_entries"]) <= 10000)
        db.execute("INSERT INTO main.d66_ib_updates VALUES(?,?,?,?)",
                   (result["event_id"],card,snapshot["ib_revision"],raw.decode()))
