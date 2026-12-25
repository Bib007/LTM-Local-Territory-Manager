"""Install a second separately approved member of an already committed group."""
import json
from datetime import timedelta
from hashlib import sha256
from time import monotonic

from scripts.ltm2_fictional_sync_witness import CommittedSource
from .access_policy import emergency_stopped, require, uuid
from .account_administration import AccountAdministration, AccountCommand
from .assignment_inbox import _digest
from .card_assignments import _pack, _time
from .card_delivery import MAX_SYNC
from .domain_guard import require_sync_domain
from .haos_card_front import verify_front_only
from .haos_card_provision import read_card_slot
from .haos_card_scope import CardAccountTarget
from .haos_deployment import _unique
from .haos_shared_reservation import decode_shared_group_offer, encode_shared_reservation

_FIELDS = ("contract_version","installation_id","peer_id","security_epoch_id","stream_id")


def member_evidence(offer, wire, *, binding):
    require(type(wire) is bytes and 0 < len(wire) <= MAX_SYNC)
    snapshot = json.loads(wire,object_pairs_hook=_unique)
    require(type(snapshot) is dict and _pack(snapshot) == wire and snapshot.keys() == {
        "state","events","cards","credential_id","desktop_pin","portal_pin",
        "inbound","ib_decisions","ib_updates","directory_admin","directory_delivery_commit"})
    require(snapshot["inbound"] == snapshot["ib_decisions"] == [] and snapshot["ib_updates"] == {})
    uuid(snapshot["directory_delivery_commit"])
    audience,batch = decode_shared_group_offer(offer,card_pair=binding)
    require((batch["from_sequence"],batch["to_sequence"]) == (2,4)
            and snapshot["state"]["stream_sequence"] == 5
            and snapshot["state"]["targeted_tail_sha256"] == sha256(encode_shared_reservation(audience)).hexdigest()
            and type(snapshot["events"]) is list and len(snapshot["events"]) == 5
            and snapshot["events"][1:4] == batch["events"]
            and snapshot["cards"] == [[audience.card_id,"reserved",audience.card_revision,audience.projection_revision]])
    previous,event = snapshot["events"][0],snapshot["events"][-1]
    require(previous["event_type"] == event["event_type"] == "authorization.snapshot"
            and event["stream_sequence"] == 5
            and sorted(snapshot["directory_admin"]) == sorted((previous["event_id"],event["event_id"])))
    old,new = previous["payload"],event["payload"]
    require(old["role"] == new["role"] == "publisher" and old["enabled"] is new["enabled"] is True
            and old["group_id"] == new["group_id"] == audience.group_id and new["auth_revision"] == 2
            and old["account_id"] != new["account_id"] and old["publisher_id"] != new["publisher_id"])
    grant = snapshot["events"][2]["payload"]
    require(grant.get("ib_count",0) == 0 and not grant.get("ib_entries"))
    verify_front_only(grant["card"])
    target = CardAccountTarget(*binding.identity()[:3],new["account_id"],new["publisher_id"],new["group_id"])
    return snapshot,audience,event,target.checked()


class SharedMemberSource(CommittedSource):
    def check_portal_history(self, db, inbox):
        require(not emergency_stopped(db) and db.execute("PRAGMA user_version").fetchone()[0] >= 27)
        group = self.audience
        require(db.execute("SELECT group_id FROM c64_shared_groups WHERE card_id=? AND generation=?",
                           (group.card_id,group.generation)).fetchone() == (group.group_id,))
        latest = self.snapshot["directory_delivery_commit"]
        for event in self.snapshot["events"][:4]:
            n = event["stream_sequence"]
            receipt = inbox._desktop_receipt(db,n)
            require(receipt is not None and receipt[:2] == (event["event_id"],_digest(event))
                    and (n == 1 or receipt[2] == latest))


def accept_shared_member(request, offer, wire, *, marker, scope, registry, binding, credential_id,
                         tls, connection, witness_key, deadline):
    from .haos_targeted_intake import _CongregationIntake

    snapshot,audience,event,target = member_evidence(offer,wire,binding=binding)
    initial = scope.current()
    target.match_current_scope(initial,card_pair=binding)
    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
    batch = {key:snapshot["state"][key] for key in _FIELDS}
    batch.update(from_sequence=5,to_sequence=5,events=[event])
    start = registry.clock()
    source = SharedMemberSource(snapshot,registry.deadlines.capture(start,int(start)+5),
        registry=registry,binding=binding,credential_id=credential_id,
        desktop_stream=slot["desktop_stream"],portal_stream=slot["portal_stream"],
        accounts=((target.account_id,target.publisher_id),),ib_enabled=False)
    source.audience = audience
    data = event["payload"]
    issued,expires = _time(data["issued_at"]),_time(data["expires_at"])
    require(timedelta(0) < expires-issued <= timedelta(seconds=60))

    def recheck():
        require(monotonic() < deadline and scope.current() == initial)
        cutoff = min(expires,source.check())
        require(issued.timestamp() <= registry.clock() < cutoff.timestamp())
        return cutoff

    expected = AccountCommand("snapshot",target.account_id,target.publisher_id,1,2,
                              role="publisher",group_id=target.group_id,enabled=True)
    inbox = _CongregationIntake(registry=registry,binding=binding,credential_id=credential_id,slot=slot,
        tls=tls,witness_key=witness_key,marker=marker,trusted_recipient=lambda *_: None)

    def seed(db):
        require_sync_domain(db)
        recheck()
        source.check_portal_history(db,inbox)
        require(db.execute("SELECT group_id FROM groups").fetchall() == [(target.group_id,)]
                and db.execute("SELECT 1 FROM publishers WHERE publisher_id=?", (target.publisher_id,)).fetchone() is None
                and source.verify_account_event(_pack(event),expected,target.installation_id,target.epoch_id) is True)
        command = AccountCommand("create",target.account_id,target.publisher_id,0,1)
        db.execute("INSERT INTO publishers VALUES (?,?,?)",(target.publisher_id,target.group_id,""))
        pending = AccountAdministration(db,verify_desktop=lambda c,i,e: (
            (c,i,e) == (command,target.installation_id,target.epoch_id))).apply(command)
        require(pending.state == "pending" and not pending.enabled)

    with marker.desktop_offer(snapshot["state"]):
        return inbox.first_card_account(request,batch,connection=connection,source=source,seed=seed,recheck=recheck)
