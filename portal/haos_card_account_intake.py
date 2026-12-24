"""Install one witnessed publisher scope into an otherwise empty card journal."""
import json
from datetime import timedelta
from time import monotonic

from scripts.ltm2_fictional_sync_witness import CommittedSource
from .access_policy import require
from .account_administration import AccountAdministration, AccountCommand
from .card_assignments import _pack, _time
from .domain_guard import require_sync_domain
from .haos_card_provision import read_card_slot
from .haos_card_scope import CardAccountTarget, pin_card_account_scope
from .haos_deployment import _unique

_FIRST_ACTIVE_REVISION = 2
_MAX_EVIDENCE = 8192
_BATCH_FIELDS = ("contract_version","installation_id","peer_id","security_epoch_id","stream_id")
_SNAPSHOT_FIELDS = {"state","events","cards","credential_id","desktop_pin","portal_pin",
                    "inbound","ib_decisions","ib_updates","directory_admin"}


def _exact_object(raw):
    require(type(raw) is bytes and 0 < len(raw) <= _MAX_EVIDENCE)
    parsed = json.loads(raw,object_pairs_hook=_unique)
    require(type(parsed) is dict and _pack(parsed) == raw)
    return parsed


def _account_source(evidence, binding):
    snapshot = _exact_object(evidence)
    require(snapshot.keys() == _SNAPSHOT_FIELDS and
            snapshot["cards"] == snapshot["inbound"] == snapshot["ib_decisions"] == []
            and snapshot["ib_updates"] == {} and type(snapshot["events"]) is list
            and len(snapshot["events"]) == 1)
    event, = snapshot["events"]
    state, data = snapshot["state"], event["payload"]
    require(type(state) is dict and type(data) is dict
            and event["event_type"] == "authorization.snapshot" and event["stream_sequence"] == 1
            and snapshot["directory_admin"] == [event["event_id"]]
            and state["stream_sequence"] == state["commit_watermark"] == 1
            and state["targeted_tail_sha256"] == "0"*64
            and data["role"] == "publisher" and data["enabled"] is True
            and data["auth_revision"] == _FIRST_ACTIVE_REVISION)
    target = CardAccountTarget(*binding.identity()[:3],data["account_id"],data["publisher_id"],data["group_id"])
    return snapshot,event,target.checked()


def _seed_disabled(db, source, event, target, scope, now):
    """Only under the exact D21 exchange that will also apply the D66 event."""
    require_sync_domain(db)
    target.match_current_scope(scope,card_pair=source.binding)
    raw = _pack(event)
    data = event["payload"]
    issued, expires = _time(data["issued_at"]), _time(data["expires_at"])
    require(issued <= now < expires and timedelta(0) < expires-issued <= timedelta(seconds=60))
    require(all(db.execute("SELECT 1 FROM "+table+" LIMIT 1").fetchone() is None
                for table in ("groups","publishers","accounts","b12_credentials",
                              "d66_authorization_windows","d21_inbox","d21_requests")))
    expected = AccountCommand("snapshot",target.account_id,target.publisher_id,
        _FIRST_ACTIVE_REVISION-1,_FIRST_ACTIVE_REVISION,role="publisher",group_id=target.group_id,enabled=True)
    require(source.verify_account_event(raw,expected,target.installation_id,target.epoch_id) is True)
    command = AccountCommand("create",target.account_id,target.publisher_id,0,_FIRST_ACTIVE_REVISION-1)
    db.execute("INSERT INTO groups VALUES (?,?)",(target.group_id,""))
    db.execute("INSERT INTO publishers VALUES (?,?,?)",(target.publisher_id,target.group_id,""))
    baseline = AccountAdministration(db,verify_desktop=lambda c,i,e: (
        (c,i,e) == (command,target.installation_id,target.epoch_id))).apply(command)
    require(baseline.state == "pending" and not baseline.enabled)
    return expires


def receive_first_card_account(request, evidence, *, registry, binding, credential_id, tls,
                               connection, witness_key, account_runtime, deadline):
    """Use a fresh paired lookup and a distinct witnessed Desktop D66 commit."""
    snapshot,event,target = _account_source(evidence,binding)
    with pin_card_account_scope(account_runtime,target,card_pair=binding,deadline=deadline) as scope:
        result = _receive_first_card_account(request,snapshot,event,target,scope,registry=registry,
            binding=binding,credential_id=credential_id,tls=tls,connection=connection,
            witness_key=witness_key,deadline=deadline)
        scope.before_receipt()
        return result


def _receive_first_card_account(request,snapshot,event,target,scope,*,registry,binding,credential_id,
                                tls,connection,witness_key,deadline):
    from .haos_targeted_intake import _CongregationIntake
    from .haos_card_journal import _negotiate_portal_card_journal

    initial = scope.current()
    target.match_current_scope(initial,card_pair=binding)
    slot = read_card_slot(registry.path.parent,role="portal",binding=binding)
    state = snapshot["state"]
    batch = {key:state[key] for key in _BATCH_FIELDS}
    batch.update(from_sequence=1,to_sequence=1,events=[event])
    message = _exact_object(request)
    require(message.get("body") == {"batch":batch,"max_events":1,
                         "receive_after":{"stream_id":slot["portal_stream"],"sequence":0}})
    start = registry.clock()
    source = CommittedSource(snapshot,registry.deadlines.capture(start,int(start)+5),
        registry=registry,binding=binding,credential_id=credential_id,
        desktop_stream=slot["desktop_stream"],portal_stream=slot["portal_stream"],
        accounts=((target.account_id,target.publisher_id),),ib_enabled=False)
    expires = _time(event["payload"]["expires_at"])

    def recheck():
        require(monotonic() < deadline and scope.current() == initial)
        cutoff = min(expires,source.check())
        require(registry.clock() < cutoff.timestamp())
        return cutoff

    recheck()
    marker,_ = _negotiate_portal_card_journal(connection,registry=registry,binding=binding,
                                              credential_id=credential_id,tls=tls,deadline=deadline)
    inbox = _CongregationIntake(registry=registry,binding=binding,credential_id=credential_id,
        slot=slot,tls=tls,witness_key=witness_key,marker=marker,trusted_recipient=lambda *_: None)
    with marker.desktop_offer(source.snapshot["state"]):
        def seed(db):
            return min(recheck(),_seed_disabled(db,source,event,target,initial,inbox.clock()))

        return inbox.first_card_account(request,batch,connection=connection,source=source,
                                        seed=seed,recheck=recheck)
