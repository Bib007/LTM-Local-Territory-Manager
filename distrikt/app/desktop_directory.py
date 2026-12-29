"""Private D66 directory publishers for an explicitly provisioned D20 fixture."""
from dataclasses import dataclass
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from desktop_outbox import DesktopOutbox, canonical, checked_uuid, delivery_high, require
from profile_accounts import ProfileAccounts
from portal_statistics import congregation_projection

STATISTICS = "congregation.statistics.project"
INVITE = "account.invite"


SCHEMA = """CREATE TABLE main.d66_directory_groups (
    group_id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL UNIQUE,
    overdue_days INTEGER NOT NULL CHECK(overdue_days>0)
);"""
ADMIN_SCHEMA = """CREATE TABLE main.d66_directory_admin (
    event_id TEXT PRIMARY KEY NOT NULL REFERENCES d20_events(event_id),
    actor_id TEXT NOT NULL
);"""


def enabled(db):
    return db.execute("SELECT 1 FROM main.sqlite_master WHERE name='d66_directory_groups'").fetchone() is not None


def _time(value):
    return value.isoformat(timespec="seconds").replace("+00:00","Z")


def _group(store, group_id, events, now):
    db = store.db
    row = db.execute("SELECT name,overdue_days FROM main.d66_directory_groups WHERE group_id=?",
                     (group_id,)).fetchone()
    require(row is not None and row[0].startswith("TEST-"))
    revisions = [event["payload"]["group_revision"] for event in events
                 if event["event_type"] == "group.status.project" and event["payload"]["group_id"] == group_id]
    local_people = {person["id"]:person for person in store.all("publishers") if person.get("group") == row[0]}
    members = {}
    for local_id, person in local_people.items():
        require(person["name"].startswith("TEST-"))
        mapping = db.execute("SELECT object_id FROM main.d20_objects WHERE module='publishers' AND local_id=?",
                             (local_id,)).fetchone()
        require(mapping is not None)
        members[local_id] = dict(publisher_id=mapping[0],display_name=person["name"],physical_loans=[])
    for loan in store.all("loans"):
        member = members.get(loan["publisher_id"])
        if member is None or loan.get("returned"):
            continue
        row_card = db.execute("SELECT card_id,ownership FROM main.d20_cards WHERE local_id=?",
                              (loan["card_id"],)).fetchone()
        require(row_card is not None)
        if row_card[1] == "desktop":
            card = store.require("cards",loan["card_id"])
            require(card["name"].startswith("TEST-D21-"))
            member["physical_loans"].append(dict(card_id=row_card[0],card_number=card["number"],
                                                issued_date=loan["assigned"],loan_type="physical"))
    for member in members.values():
        member["physical_loans"].sort(key=lambda loan:loan["card_id"])
    return dict(projection_version="1.0.0",group_id=group_id,group_revision=max(revisions,default=0)+1,
                as_of=now.astimezone(ZoneInfo("Europe/Copenhagen")).date().isoformat(),overdue_days=row[1],
                members=sorted(members.values(),key=lambda member:member["publisher_id"]))


def _account(store, kind, account_id, events, now):
    db = store.db
    row = db.execute("SELECT local_publisher_id,publisher_id FROM main.d20_accounts WHERE account_id=?",
                     (account_id,)).fetchone()
    require(row is not None)
    local_id, publisher_id = row
    previous = [event for event in events if event["event_type"] in ("authorization.snapshot","account.disable")
                and event["payload"]["account_id"] == account_id]
    require(not previous or previous[-1]["event_type"] != "account.disable")
    # Explicit fixture provisioning binds an existing B10 revision-1 account.
    revision = previous[-1]["payload"]["auth_revision"] if previous else 1
    data = dict(account_id=account_id,auth_revision=revision+1)
    if kind == "authorization.snapshot":
        publisher = store.require("publishers",local_id)
        group = db.execute("SELECT group_id FROM main.d66_directory_groups WHERE name=?",
                           (publisher.get("group"),)).fetchone()
        require(group is not None and publisher["name"].startswith("TEST-"))
        role = {"assistant":"group_assistant","overseer":"group_overseer"}.get(publisher.get("group_role"),"publisher")
        data.update(publisher_id=publisher_id,group_id=group[0],role=role,enabled=True,
                    issued_at=_time(now),expires_at=_time(now+timedelta(seconds=60)))
    return data



@dataclass(frozen=True)
class DeliveredAccountScope:
    """Material for a peer verifier, not by itself a freshness grant."""
    event: bytes
    stream_id: str
    delivered_sequence: int
    delivered_commit_id: str


def read_delivered_account_scope(store, *, account_id, publisher_id, group_id, role, revision=None, now=None, _normal_haos=False, _current_review=None):
    """Read the exact current, acknowledged D66 account snapshot.

    Compare against current Desktop records to refuse stale access before
    an updated group or revocation has even reached the outbox. Callers must
    separately authenticate the peer, challenge and independent version, and
    validate Portal's adopted state; this function cannot confer access.
    """
    require(type(_normal_haos) is bool and (_current_review is None or (_normal_haos and callable(_current_review))))
    if _normal_haos:
        from portal.haos_pair_setup import DESKTOP
        require(store.root == DESKTOP/"card-journal"/"workspace"
                and getattr(store,"_haos_card_exchange",None) is not None)
    for ident in (account_id,publisher_id,group_id):
        checked_uuid(ident)
    require(role in ("publisher","group_assistant","group_overseer")
            and (revision is None or type(revision) is int and revision > 0))
    stamp = now if now is not None else datetime.now(timezone.utc)
    require(type(stamp) is datetime and stamp.tzinfo is timezone.utc)
    outbox = store._desktop_outbox
    require(type(outbox) is DesktopOutbox)
    with outbox.lock:
        db = outbox.db
        require(outbox.active is None and not db.in_transaction and enabled(db))
        current = outbox.verify()
        delivered = delivery_high(db)
        require(current["contract_version"] == "2.0.0" and delivered == current["stream_sequence"])
        mapping = db.execute("""SELECT a.local_publisher_id,g.name FROM main.d20_accounts a
             JOIN main.d66_directory_groups g ON g.group_id=?
             WHERE a.account_id=? AND a.publisher_id=?""",(group_id,account_id,publisher_id)).fetchone()
        require(mapping is not None)
        person = store.get("publishers",mapping[0])
        require(person is not None and person.get("group") == mapping[1]
                and (_normal_haos or person.get("name","").startswith("TEST-")))
        local_role = {"assistant":"group_assistant","overseer":"group_overseer"}.get(person.get("group_role"),"publisher")
        require(local_role == role)
        row = db.execute("""SELECT e.sequence,e.body,admin.actor_id FROM main.d20_events e
              LEFT JOIN main.d66_directory_admin admin ON admin.event_id=e.event_id
              WHERE json_extract(e.body,'$.payload.account_id')=?
                AND json_extract(e.body,'$.event_type') IN
                  ('authorization.snapshot','authorization.revoke','account.disable')
              ORDER BY e.sequence DESC LIMIT 1""",(account_id,)).fetchone()
        require(row is not None and row[2] is not None and row[0] <= delivered)
        event = json.loads(row[1])
        body = event["payload"]
        require(event["event_type"] == "authorization.snapshot" and body["enabled"] is True
                and (body["account_id"],body["publisher_id"],body["group_id"],body["role"])
                    == (account_id,publisher_id,group_id,role)
                and (revision is None or body["auth_revision"] == revision))
        issued = datetime.fromisoformat(body["issued_at"].replace("Z","+00:00"))
        expires = datetime.fromisoformat(body["expires_at"].replace("Z","+00:00"))
        require(issued <= stamp and timedelta(0) < expires-issued <= timedelta(seconds=60))
        if _current_review is None:
            require(stamp < expires)
        else:
            # One acknowledged opening snapshot is evidence of who was
            # enrolled, not authority to renew access. The caller must hold
            # the currently live operator-approved scope for this person.
            require(delivered == row[0] == 1)
            _current_review()
        commit = db.execute("SELECT commit_id FROM main.d21_delivery WHERE last_sequence=?",
                            (delivered,)).fetchone()
        require(commit is not None and outbox.verify() == current)
        checked_uuid(commit[0])
        return DeliveredAccountScope(canonical(event),current["stream_id"],delivered,commit[0])


def _invite(store, account_id, events, now):
    row = store.db.execute("SELECT local_publisher_id,publisher_id FROM main.d20_accounts WHERE account_id=?",
                           (account_id,)).fetchone()
    require(row is not None)
    local_id, publisher_id = row
    require(store.require("publishers",local_id)["name"].startswith("TEST-"))
    decisions = [event for event in events
                 if event["event_type"] in ("authorization.snapshot","authorization.revoke","account.disable")
                 and event["payload"]["account_id"] == account_id]
    require(bool(decisions) and decisions[-1]["event_type"] == "authorization.snapshot")
    authority = decisions[-1]["payload"]
    require(authority["publisher_id"] == publisher_id and authority["enabled"] is True
            and authority["role"] == "publisher")
    expiry = min(datetime.fromisoformat(authority["expires_at"].replace("Z","+00:00")),
                 now+timedelta(seconds=60))
    require(now < expiry)
    for event in reversed(events):
        if event["event_type"] == INVITE and event["payload"]["account_id"] == account_id:
            require(event["payload"]["expires_at"] <= _time(now))
            break
    return dict(account_id=account_id,publisher_id=publisher_id,auth_revision=authority["auth_revision"],
                invitation_id=str(uuid4()),expires_at=_time(expiry))


def publish(store, accounts, token, *, kind, target_id=None):
    """Derive one event from current locked Desktop records and stable mappings."""
    require(kind in ("group.status.project","authorization.snapshot","account.disable",STATISTICS,INVITE))
    if kind == STATISTICS:
        require(target_id is None)
    else:
        checked_uuid(target_id)
    require(type(accounts) is ProfileAccounts and accounts.root.resolve() == store.root.resolve())
    owner = store._desktop_outbox
    require(type(owner) is DesktopOutbox)
    with accounts.authorized_session(token) as actor, owner.lock:
        require({"users.manage","roles.manage"} <= actor["permissions"])
        if kind == STATISTICS:
            require("reports.view" in actor["permissions"])
        require(owner.active is None and not store.db.in_transaction)
        with store.transaction():
            ticket = owner.active
            require(ticket is not None and ticket.previous["contract_version"] == "2.0.0" and enabled(store.db))
            events = [json.loads(row[0]) for row in store.db.execute("SELECT body FROM main.d20_events ORDER BY sequence")]
            now = datetime.now(timezone.utc)
            if kind == STATISTICS:
                revisions = [event["payload"]["statistics_revision"] for event in events
                             if event["event_type"] == STATISTICS]
                payload = congregation_projection(store,statistics_revision=max(revisions,default=0)+1,
                    as_of=now.astimezone(ZoneInfo("Europe/Copenhagen")).date(),projection_version="1.0.0")
            elif kind == INVITE:
                payload = _invite(store,target_id,events,now)
            else:
                payload = (_group(store,target_id,events,now) if kind == "group.status.project"
                           else _account(store,kind,target_id,events,now))
            ticket.directory = (kind,payload,actor["id"])


def persist(ticket, current):
    kind, payload, actor = ticket.directory
    ticket._append_event(current,kind,payload)
    require(ticket.db.execute("""INSERT INTO main.d66_directory_admin
        SELECT event_id,? FROM main.d20_events WHERE sequence=?""", (actor,current["stream_sequence"])).rowcount == 1)
