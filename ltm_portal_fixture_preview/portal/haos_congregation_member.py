"""Import individually authorized members into the common-card rehearsal."""
from datetime import timedelta
from hashlib import sha256
import json
from time import monotonic

from .access_policy import emergency_stopped, require, uuid
from .account_administration import AccountAdministration, AccountCommand
from .assignment_inbox import _digest
from .card_assignments import _pack, _time
from .card_delivery import MAX_SYNC
from .domain_guard import require_sync_domain
from .haos_card_front import verify_front_only
from .haos_card_scope import CardAccountTarget
from .haos_congregation_reservation import decode_congregation_offer, encode_congregation_reservation
from .haos_deployment import _unique
from .haos_shared_member_intake import SharedMemberSource


MAX_COMMON_SEQUENCE = 132

def congregation_member_evidence(offer, wire, *, binding):
    require(type(wire) is bytes and 0 < len(wire) <= MAX_SYNC)
    snapshot = json.loads(wire,object_pairs_hook=_unique)
    require(type(snapshot) is dict and _pack(snapshot) == wire)
    audience,batch = decode_congregation_offer(offer)
    first,last=batch["from_sequence"],batch["to_sequence"]
    require((first,last) in ((2,4),(3,5)))
    seq = snapshot["state"]["stream_sequence"]
    commits = snapshot.get("common_member_commits",[])
    require(type(seq) is int and last+1 <= seq <= MAX_COMMON_SEQUENCE
            and type(commits) is list and len(commits) == seq-last-1)
    for commit in commits:
        uuid(commit)
    require(snapshot.keys() == ({
        "state","events","cards","credential_id","desktop_pin","portal_pin",
        "inbound","ib_decisions","ib_updates","directory_admin","directory_delivery_commit"}
        | ({"common_member_commits"} if seq > last+1 else set())))
    require(snapshot["inbound"] == snapshot["ib_decisions"] == [] and snapshot["ib_updates"] == {})
    uuid(snapshot["directory_delivery_commit"])
    require((audience.desktop_id,audience.installation_id,audience.epoch_id) == binding.identity()[:3]
            and snapshot["state"]["targeted_tail_sha256"] == sha256(encode_congregation_reservation(audience)).hexdigest()
            and type(snapshot["events"]) is list and len(snapshot["events"]) == seq
            and snapshot["events"][first-1:last] == batch["events"]
            and snapshot["cards"] == [[audience.card_id,"reserved",audience.card_revision,audience.projection_revision]])
    accounts = [*snapshot["events"][:first-1],*snapshot["events"][last:]]
    require(sorted(snapshot["directory_admin"]) == sorted(e["event_id"] for e in accounts))
    seen_accounts,seen_publishers = set(),set()
    for n,e in zip((*range(1,first),*range(last+1,seq+1)),accounts,strict=True):
        data = e["payload"]
        require(e["event_type"] == "authorization.snapshot" and e["stream_sequence"] == n
                and data["role"] == "publisher" and data["enabled"] is True and data["auth_revision"] == 2
                and uuid(data["account_id"]) not in seen_accounts
                and uuid(data["publisher_id"]) not in seen_publishers)
        seen_accounts.add(data["account_id"])
        seen_publishers.add(data["publisher_id"])
    event = accounts[-1]
    new = event["payload"]
    projection = batch["events"][1]["payload"]
    require(projection.get("ib_count",0) == 0 and not projection.get("ib_entries"))
    verify_front_only(projection["card"])
    target = CardAccountTarget(*binding.identity()[:3],new["account_id"],new["publisher_id"],new["group_id"])
    return snapshot,audience,event,target.checked()


class CongregationMemberSource(SharedMemberSource):
    def check_portal_history(self, db, inbox):
        from .haos_congregation_intake import _stored_offer

        require(not emergency_stopped(db) and db.execute("PRAGMA user_version").fetchone()[0] >= 27
                and _stored_offer(db,self.audience) == (sha256(self.offer).hexdigest(),))
        from .haos_congregation_reservation import decode_congregation_offer

        _,batch=decode_congregation_offer(self.offer)
        start,end=batch["from_sequence"],batch["to_sequence"]
        latest = self.snapshot["directory_delivery_commit"]
        for event in self.snapshot["events"][:-1]:
            n = event["stream_sequence"]
            receipt = inbox._desktop_receipt(db,n)
            require(receipt is not None and receipt[:2] == (event["event_id"],_digest(event))
                    and (n < start or receipt[2] == (latest if n <= end else self.snapshot["common_member_commits"][n-end-1])))


def accept_congregation_member(request, offer, wire, *, marker, scope, registry, binding, credential_id,
                               tls, connection, witness_key, deadline):
    from .haos_card_provision import read_card_slot
    from .haos_targeted_intake import _CongregationIntake

    snapshot,audience,event,target = congregation_member_evidence(offer,wire,binding=binding)
    initial = scope.current()
    target.match_current_scope(initial,card_pair=binding)
    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
    batch = {key:snapshot["state"][key] for key in
             ("contract_version","installation_id","peer_id","security_epoch_id","stream_id")}
    sequence = event["stream_sequence"]
    batch.update(from_sequence=sequence,to_sequence=sequence,events=[event])
    start = registry.clock()
    source = CongregationMemberSource(snapshot,registry.deadlines.capture(start,int(start)+5),
        registry=registry,binding=binding,credential_id=credential_id,
        desktop_stream=slot["desktop_stream"],portal_stream=slot["portal_stream"],
        accounts=((target.account_id,target.publisher_id),),ib_enabled=False)
    source.audience,source.offer = audience,offer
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
        require(db.execute("SELECT 1 FROM accounts WHERE account_id=? OR publisher_id=?",
                           (target.account_id,target.publisher_id)).fetchone() is None
                and db.execute("SELECT 1 FROM publishers WHERE publisher_id=?", (target.publisher_id,)).fetchone() is None
                and source.verify_account_event(_pack(event),expected,target.installation_id,target.epoch_id) is True)
        if db.execute("SELECT 1 FROM groups WHERE group_id=?",(target.group_id,)).fetchone() is None:
            db.execute("INSERT INTO groups VALUES (?,?)",(target.group_id,""))
        db.execute("INSERT INTO publishers VALUES (?,?,?)",(target.publisher_id,target.group_id,""))
        command = AccountCommand("create",target.account_id,target.publisher_id,0,1)
        pending = AccountAdministration(db,verify_desktop=lambda c,i,e: (
            (c,i,e) == (command,target.installation_id,target.epoch_id))).apply(command)
        require(pending.state == "pending" and not pending.enabled)

    with marker.desktop_offer(snapshot["state"]):
        return inbox.first_card_account(request,batch,connection=connection,source=source,seed=seed,recheck=recheck)
