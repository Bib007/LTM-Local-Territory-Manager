"""Desktop's scoped, witnessed card workspace; never the normal application DB."""
from contextlib import contextmanager
import os
from pathlib import Path
from time import monotonic

from portal.access_policy import require, uuid
from portal.contract_version import V2
from portal.haos_card_provision import read_card_slot
from portal.haos_card_startup import _same_pair
from portal.haos_deployment import isolated_owned_login_image
from portal.peer_pairing import Binding
from portal.storage import _private, _safe_ancestors

from desktop_outbox import delivery_config, guard_path
from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry, HAOSDesktopPeerRegistry
from distrikt.app.store import MODULES, Store
from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker


def desktop_v2_contract_root():
    """Use the installed qualified Desktop layout, not a flat app module."""
    return Path(__file__).resolve().parents[2]/"shared"/"contracts"/"v2"


def _authorize_haos_desktop_card_peer(connection, *, peers, credential_id, deadline):
    from portal.haos_pair_setup import DESKTOP

    require(not isolated_owned_login_image() and type(peers) is HAOSDesktopCardPeerRegistry
            and peers.root == DESKTOP/peers.peer_directory and uuid(credential_id) == credential_id
            and type(deadline) in (float,int) and monotonic() < deadline)
    deadline = min(deadline,monotonic()+7)
    account = HAOSDesktopPeerRegistry()
    require(account.root == DESKTOP/account.peer_directory and account.deployment == peers.deployment)
    account_id = account.transport_credential()
    require(account_id != credential_id and peers.transport_credential() == credential_id)
    first = peers.authorize_transport(connection,credential_id)
    binding = Binding(*(getattr(first,k) for k in Binding.__dataclass_fields__)).checked()
    require(binding.contract_version == V2 and binding.desktop_id == peers.deployment.installation)
    first_account = account.binding(account_id)
    _same_pair(first_account,binding)

    def authorize():
        require(monotonic() < deadline and peers.transport_credential() == credential_id
                and peers.authorize_transport(connection,credential_id) == first
                and account.transport_credential() == account_id and account.binding(account_id) == first_account)
        return binding

    authorize()
    return binding, authorize, deadline


@contextmanager
def _open_haos_desktop_card_store(connection, *, peers, credential_id, deadline, v3_issue_account=None,v3_probe=False):
    """Hold only an existing card writer for one bonded transport/deadline.

    Do not open the ordinary store, adopt a journal, start a transaction
    before independent comparison, or reconnect on expiry. The local slot
    may be reopened after a clean restart only when the same witness agrees.
    """
    from portal.haos_pair_setup import DESKTOP

    binding, authorize, deadline = _authorize_haos_desktop_card_peer(
        connection, peers=peers, credential_id=credential_id, deadline=deadline)
    with _open_authorized_card_slot(connection,peers=peers,credential_id=credential_id,
            binding=binding,authorize=authorize,deadline=deadline,v3_issue_account=v3_issue_account,v3_probe=v3_probe) as store:
        yield store


@contextmanager
def _open_authorized_card_slot(connection, *, peers, credential_id, binding, authorize, deadline, v3_issue_account,v3_probe=False):
    """Compose the guarded slot only after the caller has authorized this socket."""
    from portal.haos_pair_setup import DESKTOP

    require(authorize()==binding and monotonic()<deadline and type(v3_probe) is bool
            and (not v3_probe or v3_issue_account is not None))
    if v3_issue_account is not None:
        require(os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
                and os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1")
        uuid(v3_issue_account)
    folder = DESKTOP/"card-journal"
    workspace = folder/"workspace"
    metadata = read_card_slot(folder,role="desktop",binding=binding)
    _safe_ancestors(workspace)
    _private(workspace,directory=True)
    for name in MODULES.values():
        path = workspace/(name+".sqlite3")
        _private(path)
        require(not any(os.path.lexists(str(path)+suffix) for suffix in ("-wal","-shm","-journal")))
    _private(guard_path(workspace))

    store = Store.__new__(Store)
    store._initialize(workspace)
    # No caller-supplied schemas. The packaged Desktop uses the same
    # installed V2 contract files as its other guarded card paths.
    contracts = desktop_v2_contract_root()
    try:
        # Merely opening registers TEMP guards. No write operation is exposed
        # while the marker and peer are still being verified.
        store._open_sealed_d20(contracts,None)
        outbox = store._desktop_outbox

        def current():
            state = outbox.verify()
            require(outbox.active is None
                    and tuple(state[k] for k in ("installation_id","peer_id","security_epoch_id",
                                                 "contract_version")) == binding.identity()
                    and state["stream_id"] == metadata["desktop_stream"]
                    and delivery_config(store.db) == (metadata["portal_stream"],metadata["witness_key_sha256"])
                    and read_card_slot(folder,role="desktop",binding=binding) == metadata)
            return state

        with store.lock:
            def compare_versions():
                authorize()
                marker = negotiate_congregation_card_marker("desktop",connection,local_journal=current,
                                                             authorize=authorize,deadline=deadline)
                writer = marker.participant("desktop")

                def verified_marker(operation,commit,state):
                    authorize()
                    require(read_card_slot(folder,role="desktop",binding=binding) == metadata)
                    result = writer(operation,commit,state)
                    authorize()
                    return result

                # Refresh this after a durable Portal write before a Desktop
                # receipt commit; never keep using its earlier Portal pointer.
                outbox._fixture_marker = verified_marker
                outbox._haos_card_marker_observation = (marker,verified_marker)
                return marker

            if v3_issue_account is not None:
                from portal.haos_card_delivery_transport import _frame
                from portal.haos_offer_expand import V3_CATALOG_ISSUE,V3_CATALOG_PROBE

                state = current()
                require(state["stream_sequence"]==8 and
                        state["card_offer_catalog"]["format"]=="haos-card-offer-catalog-fixture-v2"
                        and authorize()==binding)
                connection.sendall(V3_CATALOG_PROBE if v3_probe else V3_CATALOG_ISSUE)
                _frame(connection,b"U",36,deadline,v3_issue_account.encode("ascii"))
            initial = compare_versions()
            store._haos_v3_issue_account = None if v3_probe else v3_issue_account
            store._haos_v3_probe_account = v3_issue_account if v3_probe else None
            store._haos_card_exchange = (connection,peers,credential_id,authorize,compare_versions,initial)
            try:
                yield store
                authorize()
            finally:
                store._haos_card_exchange = None
                store._haos_v3_issue_account = None
                store._haos_v3_probe_account = None
    finally:
        if store._d20_instance is not None:
            store.close()


def _old_group_card_rows(db, *, account, publisher):
    """Closed audit of actual D20/D23/C65 obligations in the verified snapshot."""
    import json
    from desktop_ib_sync import enabled as ib_enabled, scope_for_case
    from desktop_outbox import has_delivery,has_inbox,targeted_enabled
    from portal.haos_targeted_reservation import decode_recipient_binding
    from portal.haos_shared_reservation import decode_shared_reservation

    require(has_delivery(db) and has_inbox(db) and targeted_enabled(db)
            and uuid(account)==account and uuid(publisher)==publisher)
    delivered = tuple(db.execute("SELECT first_sequence,last_sequence FROM main.d21_delivery"))
    def acknowledged(seq):
        return any(lo <= seq <= hi for lo,hi in delivered)

    releases = {}
    for seq,raw in db.execute("SELECT sequence,body FROM main.d20_events ORDER BY sequence"):
        event = json.loads(raw)
        if event["event_type"] == "reservation.release":
            data = event["payload"]
            releases[(data["card_id"],data["generation"])] = seq

    def released(key):
        return key in releases and acknowledged(releases[key])

    found_cards = False
    for raw, in db.execute("SELECT binding FROM main.d20_targeted_recipients"):
        if json.loads(raw).get("kind") == "haos-beta-shared-reservation-1":
            decode_shared_reservation(raw)
            continue
        recipient = decode_recipient_binding(raw)
        if recipient.account_id == account:
            require(recipient.publisher_id == publisher)
            found_cards |= not released((recipient.card_id,recipient.generation))
    for raw, in db.execute("SELECT envelope FROM main.d23_inbox"):
        event = json.loads(raw)
        if event["event_type"] != "digital.claim":
            continue
        row = event["payload"]
        if row["account_id"] == account:
            require(row["publisher_id"] == publisher)
            found_cards |= not released((row["card_id"],row["generation"]))

    mapped = db.execute("SELECT local_publisher_id,publisher_id FROM main.d20_accounts WHERE account_id=?",(account,)).fetchone()
    require(mapped is not None and mapped[1] == publisher)
    local = mapped[0]
    physical = db.execute("""SELECT EXISTS(SELECT 1 FROM loans.records WHERE deleted_at IS NULL
        AND json_extract(payload,'$.publisher_id')=? AND coalesce(json_extract(payload,'$.returned'),'') IN ('',0))""",
        (local,)).fetchone()[0]
    cases = False
    if ib_enabled(db):
        for case_id,result_seq in db.execute("""SELECT c.case_id,e.sequence FROM main.d66_ib_cases c
            LEFT JOIN main.d20_events e ON e.event_id=c.result_event_id"""):
            case = scope_for_case(db,case_id)
            if case["account_id"] == account:
                require(case["publisher_id"] == publisher)
                cases |= result_seq is None or not acknowledged(result_seq)

    return {"cards_pending":bool(found_cards or physical), "card_ib_pending":bool(cases)}


def observe_old_group_card_drain(cards, *, intent):
    """Read only within the qualified live Desktop card worker."""
    from dataclasses import replace
    from portal.haos_peer_transport import VerifiedGroupIntent
    from portal.haos_version_gate import VersionPointer

    require(type(cards) is Store and type(intent) is VerifiedGroupIntent
            and getattr(cards,"_haos_card_exchange",None) is not None)
    _,_,_,authorize,_,marker=cards._haos_card_exchange
    scope = intent.scope
    require(scope.enabled is True and scope.role == "publisher"
            and replace(scope.binding,contract_version=V2)==authorize())
    outbox = cards._desktop_outbox
    with cards.lock,outbox.lock:
        before = outbox.verify()
        require(outbox.active is None and not outbox.db.in_transaction
                and marker.participant("desktop")("verify",None,before) is True)
        result = _old_group_card_rows(outbox.db,account=scope.account_id,publisher=scope.publisher_id)
        require(outbox.verify()==before and authorize()==replace(scope.binding,contract_version=V2)
                and marker.participant("desktop")("verify",None,before) is True)
        return (VersionPointer("desktop",**marker._pair["desktop"]),
                VersionPointer("portal",**marker._pair["portal"]),result)

def observe_joint_group_drain(cards, directory, ordinary_store, *, observation):
    """Compare live counterpart pointers and inspect custody without settling it."""
    from portal.haos_directory_receipts import DesktopDirectoryReceipts
    from portal.haos_peer_transport import WitnessedGroupDrain
    from portal.haos_pair_setup import DESKTOP
    from distrikt.app.haos_normal_desktop_issue import _fictional_source
    from store import Store as OrdinaryStore

    require(type(observation) is WitnessedGroupDrain and type(directory) is DesktopDirectoryReceipts
            and type(ordinary_store) in (Store,OrdinaryStore) and _fictional_source(ordinary_store,DESKTOP))
    observation.body()
    intent = observation.intent
    def card():
        local, peer, pending = observe_old_group_card_drain(cards,intent=intent)
        require(peer == observation.card_pointer)
        return local,peer,pending
    def ib():
        local, peer, pending = directory.observe_old_group_ib_drain(intent)
        require(peer == observation.directory_pointer)
        return local,peer,pending

    with ordinary_store.lock:
        local = None
        with cards.lock,cards._desktop_outbox.lock:
            before = cards._desktop_outbox.verify()
            row = cards.db.execute("SELECT local_publisher_id,publisher_id FROM main.d20_accounts WHERE account_id=?",
                                   (intent.scope.account_id,)).fetchone()
            # Never assume the D20 workspace's local key is the ordinary
            # publisher key. Join only through authorized exact approval.
            require(row is not None and row[1] == intent.scope.publisher_id)
        from haos_publisher_approvals import DesktopPublisherApprovals
        owner = DesktopPublisherApprovals(DESKTOP)
        with owner._open() as db:
            require(owner._pointer(db) == intent.scope.desktop_pointer)
            item = db.execute("SELECT local_id,publisher_id,group_id,group_name FROM people WHERE account_id=?",
                              (intent.scope.account_id,)).fetchone()
            require(item is not None and item[1:3] == (intent.scope.publisher_id,intent.scope.group_id))
            local = item[0]
            member = ordinary_store.get("publishers",local)
            require(member is not None and member.get("group") == item[3])
        paper = any(row.get("publisher_id")==local and not row.get("returned")
                    for row in ordinary_store.all("loans"))
        card_result, ib_result = card(), ib()
        require(card()==card_result and ib()==ib_result
                and cards._desktop_outbox.verify()==before
                and owner.pointer()==intent.scope.desktop_pointer)
    return {"status":"joint_observation_only","desktop_card_pointer":card_result[0],
            "desktop_directory_pointer":ib_result[0],
            "cards_pending":observation.cards_pending or paper or card_result[2]["cards_pending"],
            "ib_pending":observation.ib_pending or ib_result[2] or card_result[2]["card_ib_pending"]}

def retire_jointly_drained_old_scope(cards, directory, ordinary_store, accounts, token, *,
                                   local_publisher_id, observation, account_gate, read_portal, deadline):
    """Explicit trusted owner operation. Close old scope only; never activate target."""
    from haos_publisher_approvals import DesktopPublisherApprovals,PublisherAccess
    from haos_publisher_selection import verified_selection
    from portal.haos_pair_setup import DESKTOP
    from portal.haos_peer_transport import WitnessedGroupDrain
    from portal.haos_version_gate import HAOSVersionGate

    require(type(observation) is WitnessedGroupDrain and type(account_gate) is HAOSVersionGate
            and callable(read_portal) and monotonic() < deadline)
    owner=DesktopPublisherApprovals(DESKTOP)
    scope=observation.intent.scope
    require(account_gate.settings == owner.settings)
    outbox=cards._desktop_outbox
    with verified_selection(ordinary_store,accounts,token,owner.settings,{"publisher_id":local_publisher_id},
                            extra_rights=frozenset(("publishers.manage",))) as selected:
        require(selected.fictional_workspace is True and selected.portal_role == "publisher"
                and read_portal() == observation.intent.portal_pointer)
        with cards.lock,outbox.lock:
            owner.require_current_group_drain_receipt(local_id=local_publisher_id,observation=observation)
            status=observe_joint_group_drain(cards,directory,ordinary_store,observation=observation)
            require(status["status"]=="joint_observation_only" and not status["cards_pending"]
                    and not status["ib_pending"] and read_portal()==observation.intent.portal_pointer
                    and monotonic()<deadline)
            fenced=owner.record_portal_access(ordinary_store,accounts,token,expected=selected,enable=False,
                gate=account_gate,read_portal=read_portal,deadline=deadline,retirement=observation)
            require(type(fenced) is PublisherAccess and fenced.enabled is False
                    and (fenced.account_id,fenced.publisher_id,fenced.group_id,fenced.revision,fenced.role)
                        == (scope.account_id,scope.publisher_id,scope.group_id,scope.revision+1,"publisher"))
    return {"status":"old_group_scope_retired"}

def stage_reviewed_group_card_remap(cards, *, plan, recheck):
    """Only the qualified authenticated Desktop card worker can stage this row."""
    from desktop_outbox import target_side_stage_table
    from portal.haos_peer_transport import CommittedGroupRemap

    require(type(cards) is Store and type(plan) is CommittedGroupRemap and callable(recheck)
            and getattr(cards,"_haos_card_exchange",None) is not None)
    _,_,_,authorize,_,marker=cards._haos_card_exchange
    binding=authorize()
    value=plan.side_row(binding)
    outbox=cards._desktop_outbox
    with cards.lock,outbox.lock:
        fresh=getattr(outbox,"_haos_card_marker_observation",None)
        if fresh is not None:
            require(fresh[1] is outbox._fixture_marker)
            marker=fresh[0]
        before=outbox.verify()
        require(outbox.active is None and recheck()==plan and callable(outbox._fixture_marker)
                and marker.participant("desktop")("verify",None,before) is True)
        row=outbox.db.execute("SELECT * FROM main.d20_transfer_side_stage WHERE account_id=?",
             (value[0],)).fetchone() if target_side_stage_table(outbox.db) else None
        if row is not None:
            require(tuple(row)==value)
        else:
            require(not any(_old_group_card_rows(outbox.db,account=value[0],publisher=value[1]).values()))
            with cards.transaction():
                outbox.active.target_side_stage=(plan,binding,recheck)
        after=outbox.verify()
        require(recheck()==plan and authorize()==binding and marker.participant("desktop")("verify",None,after) is True)
        return marker._pair["desktop"].copy()

def read_reviewed_group_card_side_stage(cards, *, plan, recheck):
    """Read the exact witnessed stage without opening the writer."""
    from desktop_outbox import target_side_stage_table
    from portal.haos_peer_transport import CommittedGroupRemap,GroupSideReceipt
    from portal.haos_version_gate import VersionPointer

    require(type(cards) is Store and type(plan) is CommittedGroupRemap and callable(recheck)
            and getattr(cards,"_haos_card_exchange",None) is not None)
    _,_,_,authorize,_,marker=cards._haos_card_exchange
    binding=authorize()
    value=plan.side_row(binding)
    outbox=cards._desktop_outbox
    with cards.lock,outbox.lock:
        fresh=getattr(outbox,"_haos_card_marker_observation",None)
        if fresh is not None:
            require(fresh[1] is outbox._fixture_marker)
            marker=fresh[0]
        mark=outbox.verify()
        require(not cards.db.in_transaction and outbox.active is None and recheck()==plan
                and target_side_stage_table(outbox.db) and marker.participant("desktop")("verify",None,mark) is True)
        row=outbox.db.execute("SELECT * FROM main.d20_transfer_side_stage WHERE account_id=?",(value[0],)).fetchone()
        require(row is not None and tuple(row)==value and recheck()==plan and authorize()==binding
                and outbox.verify()==mark and marker.participant("desktop")("verify",None,mark) is True)
        return GroupSideReceipt(plan,"cards","desktop",VersionPointer("desktop",**marker._pair["desktop"]),
                                VersionPointer("portal",**marker._pair["portal"])).checked()

def write_reviewed_disabled_target_snapshot(cards, ordinary, accounts, token, *, local_publisher_id, plan, read_sides):
    """One private Desktop admin command; no local or remote account enables."""
    from datetime import datetime,timedelta,timezone
    from haos_publisher_selection import verified_selection
    from haos_publisher_approvals import DesktopPublisherApprovals
    from portal.haos_pair_setup import DESKTOP
    from portal.haos_peer_transport import CommittedGroupRemap,checked_group_side_agreement
    from desktop_outbox import target_side_stage_table

    require(type(cards) is Store and type(plan) is CommittedGroupRemap and callable(read_sides)
            and getattr(cards,"_haos_card_exchange",None) is not None)
    _,peers,_,authorize,_,marker=cards._haos_card_exchange
    binding=authorize()
    value=plan.side_row(binding)
    approvals=DesktopPublisherApprovals(DESKTOP)
    outbox=cards._desktop_outbox
    with verified_selection(ordinary,accounts,token,approvals.settings,{"publisher_id":local_publisher_id},
                            extra_rights=frozenset(("publishers.manage",))) as selected:
        require(selected.fictional_workspace is True and selected.portal_role=="publisher"
                and approvals.pointer()==plan.retired.scope.desktop_pointer)
        with approvals._open() as db:
            require(db.execute("SELECT local_id,group_name FROM people WHERE account_id=?",(value[0],)).fetchone()
                    ==(local_publisher_id,selected.group))
        with cards.lock,outbox.lock:
            fresh=getattr(outbox,"_haos_card_marker_observation",None)
            if fresh is not None:
                require(fresh[1] is outbox._fixture_marker)
                marker=fresh[0]
            before=outbox.verify()
            require(target_side_stage_table(outbox.db))
            row=outbox.db.execute("SELECT * FROM main.d20_transfer_side_stage WHERE account_id=?",(value[0],)).fetchone()
            require(row is not None and tuple(row)==value)
            side=read_sides()
            agreement=checked_group_side_agreement(plan,side)
            old,=tuple(receipt.old_card_revision for receipt in side
                       if (receipt.channel,receipt.role)==("cards","portal"))
            require(type(old) is int)
            # A prior event for this same target is insufficient: bind the
            # exact publisher, old+1 card revision and same guarded epoch.
            for raw, in outbox.db.execute("""SELECT body FROM main.d20_events WHERE
                json_extract(body,'$.event_type')='authorization.snapshot'
                AND json_extract(body,'$.payload.account_id')=?
                AND json_extract(body,'$.payload.group_id')=?
                AND json_extract(body,'$.payload.auth_revision')=?
                AND json_extract(body,'$.payload.enabled')=0""",(value[0],value[4],old+1)):
                import json
                existing=json.loads(raw)
                data=existing["payload"]
                require(existing["security_epoch_id"]==value[2] and data["publisher_id"]==value[1]
                        and data["role"]=="publisher" and data["enabled"] is False
                        and marker.participant("desktop")("verify",None,before) is True)
                return existing
            from portal.haos_version_gate import VersionPointer
            require(agreement["cards"]==(VersionPointer("desktop",**marker._pair["desktop"]),
                                         VersionPointer("portal",**marker._pair["portal"]))
                    and not any(_old_group_card_rows(outbox.db,account=value[0],publisher=value[1]).values()))
            now=datetime.fromtimestamp(peers.clock(),timezone.utc).replace(microsecond=0)
            payload={"account_id":value[0],"publisher_id":value[1],"group_id":value[4],"role":"publisher",
                "enabled":False,"auth_revision":old+1,"issued_at":now.isoformat().replace("+00:00","Z"),
                "expires_at":(now+timedelta(seconds=60)).isoformat().replace("+00:00","Z")}

            def recheck():
                require(authorize()==binding and approvals.pointer()==plan.retired.scope.desktop_pointer)
                return plan

            from desktop_directory import enabled
            require(enabled(cards.db) and recheck()==plan)
            with cards.transaction():
                require(recheck()==plan and outbox.active is not None)
                outbox.active.directory=("authorization.snapshot",payload,selected.actor)
            after=outbox.verify()
            require(after["stream_sequence"]==before["stream_sequence"]+1
                    and marker.participant("desktop")("verify",None,after) is True)
            import json
            event,=outbox.db.execute("SELECT body FROM main.d20_events WHERE sequence=?",(after["stream_sequence"],)).fetchone()
            return json.loads(event)


def read_acknowledged_disabled_target(cards, *, plan, event, recheck):
    return _read_acknowledged_transfer_target(cards,plan=plan,event=event,recheck=recheck)


def read_acknowledged_active_target(cards, *, plan, event, recheck, predecessor):
    from portal.haos_peer_transport import AcknowledgedDisabledTarget

    require(type(predecessor) is AcknowledgedDisabledTarget)
    return _read_acknowledged_transfer_target(cards,plan=plan,event=event,recheck=recheck,predecessor=predecessor)


def _read_acknowledged_transfer_target(cards, *, plan, event, recheck, predecessor=None):
    """Read the exact one-event delivery under the current witnessed D20 lock."""
    import hashlib
    import json
    from desktop_outbox import canonical, has_delivery, target_side_stage_table
    from portal.haos_peer_transport import AcknowledgedActiveTarget, AcknowledgedDisabledTarget, CommittedGroupRemap, GroupSideReceipt
    from portal.haos_version_gate import VersionPointer

    require(type(cards) is Store and type(plan) is CommittedGroupRemap and callable(recheck)
            and getattr(cards,"_haos_card_exchange",None) is not None)
    _,peers,_,authorize,_,marker=cards._haos_card_exchange
    binding=authorize()
    value=plan.side_row(binding)
    data=event["payload"]
    require(event["event_type"]=="authorization.snapshot" and event["security_epoch_id"]==value[2]
            and (data["account_id"],data["publisher_id"],data["group_id"],data["role"])
                ==(value[0],value[1],value[4],"publisher") and data["enabled"] is (predecessor is not None))
    sequence=event["stream_sequence"]
    outbox=cards._desktop_outbox
    with cards.lock,outbox.lock:
        fresh=getattr(outbox,"_haos_card_marker_observation",None)
        if fresh is not None:
            require(fresh[1] is outbox._fixture_marker)
            marker=fresh[0]
        mark=outbox.verify()
        require(not cards.db.in_transaction and outbox.active is None and recheck()==plan
                and target_side_stage_table(outbox.db) and has_delivery(outbox.db)
                and marker.participant("desktop")("verify",None,mark) is True)
        row=outbox.db.execute("SELECT * FROM main.d20_transfer_side_stage WHERE account_id=?",
                              (value[0],)).fetchone()
        require(row is not None and tuple(row)==value)
        saved=outbox.db.execute("SELECT body FROM main.d20_events WHERE sequence=?",(sequence,)).fetchone()
        ack=outbox.db.execute("SELECT first_sequence,commit_id FROM main.d21_delivery WHERE last_sequence=?",
                              (sequence,)).fetchone()
        require(saved is not None and json.loads(saved[0])==event and ack is not None and ack[0]==sequence
                and recheck()==plan and authorize()==binding and outbox.verify()==mark)
        if predecessor is not None:
            from datetime import datetime,timezone

            require(predecessor.side.plan==plan and predecessor.side.role=="desktop"
                    and sequence==predecessor.sequence+1 and mark["stream_sequence"]==sequence
                    and datetime.fromtimestamp(peers.clock(),timezone.utc)
                        < datetime.fromisoformat(data["expires_at"].replace("Z","+00:00")))
            prior=outbox.db.execute("SELECT body FROM main.d20_events WHERE sequence=?",
                                    (predecessor.sequence,)).fetchone()
            prior_ack=outbox.db.execute("SELECT first_sequence,commit_id FROM main.d21_delivery WHERE last_sequence=?",
                                        (predecessor.sequence,)).fetchone()
            require(prior is not None and prior_ack is not None
                    and tuple(prior_ack)==(predecessor.sequence,predecessor.commit_id))
            old=json.loads(prior[0])
            require(old["event_id"]==predecessor.event_id
                    and hashlib.sha256(canonical(old)).hexdigest()==predecessor.event_sha256
                    and old["payload"]["enabled"] is False
                    and data["auth_revision"]==old["payload"]["auth_revision"]+1)
        proof=GroupSideReceipt(plan,"cards","desktop",VersionPointer("desktop",**marker._pair["desktop"]),
                               VersionPointer("portal",**marker._pair["portal"])).checked()
        if predecessor is not None:
            return AcknowledgedActiveTarget(proof,sequence,event["event_id"],hashlib.sha256(canonical(event)).hexdigest(),
                                            ack[1],predecessor,data["auth_revision"])
        return AcknowledgedDisabledTarget(proof,sequence,event["event_id"],hashlib.sha256(canonical(event)).hexdigest(),ack[1])


def write_reviewed_target_activation(cards, ordinary, accounts, token, *, local_publisher_id, plan,
                                     disabled_event, read_current):
    """Append the reviewed successor to an exact acknowledged disabled target.

    The result is not delivered authority. In particular, the generic
    exchange cannot consume it while the transfer stage exists.
    """
    import json
    from datetime import datetime,timedelta,timezone

    from desktop_directory import enabled
    from haos_publisher_approvals import DesktopPublisherApprovals
    from haos_publisher_selection import verified_selection
    from portal.haos_pair_setup import DESKTOP
    from portal.haos_peer_transport import CommittedGroupRemap, checked_disabled_target_agreement

    require(type(cards) is Store and type(plan) is CommittedGroupRemap and callable(read_current)
            and getattr(cards,"_haos_card_exchange",None) is not None)
    _,peers,_,authorize,_,marker=cards._haos_card_exchange
    approvals=DesktopPublisherApprovals(DESKTOP)
    outbox=cards._desktop_outbox
    binding=authorize()
    value=plan.side_row(binding)
    with verified_selection(ordinary,accounts,token,approvals.settings,{"publisher_id":local_publisher_id},
                            extra_rights=frozenset(("publishers.manage",))) as selected:
        require(selected.fictional_workspace is True and selected.portal_role=="publisher")
        with approvals._open() as db:
            require(db.execute("SELECT local_id,group_name FROM people WHERE account_id=?",(value[0],)).fetchone()
                    ==(local_publisher_id,selected.group))
        # Read paired witnesses outside the local writer lock, then check
        # the resulting local pointer again under lock immediately on entry.
        dack,pack,directory=read_current()
        checked_disabled_target_agreement(plan,dack,pack,directory,read_current=read_current)

        def recheck():
            require(authorize()==binding and approvals.pointer()==plan.retired.scope.desktop_pointer)
            require(read_acknowledged_disabled_target(cards,plan=plan,event=disabled_event,
                                                       recheck=lambda:plan)==dack)

        with cards.lock,outbox.lock:
            recheck()
            before=outbox.verify()
            require(before["stream_sequence"]==dack.sequence and enabled(cards.db)
                    and not any(_old_group_card_rows(outbox.db,account=value[0],publisher=value[1]).values()))
            now=datetime.fromtimestamp(peers.clock(),timezone.utc).replace(microsecond=0)
            payload={"account_id":value[0],"publisher_id":value[1],"group_id":value[4],"role":"publisher",
                "enabled":True,"auth_revision":disabled_event["payload"]["auth_revision"]+1,
                "issued_at":now.isoformat().replace("+00:00","Z"),
                "expires_at":(now+timedelta(seconds=60)).isoformat().replace("+00:00","Z")}
            with cards.transaction():
                require(outbox.active is not None and authorize()==binding
                        and approvals.pointer()==plan.retired.scope.desktop_pointer)
                outbox.active.directory=("authorization.snapshot",payload,selected.actor)
            after=outbox.verify()
            require(after["stream_sequence"]==dack.sequence+1
                    and marker.participant("desktop")("verify",None,after) is True)
            event,=outbox.db.execute("SELECT body FROM main.d20_events WHERE sequence=?",(after["stream_sequence"],)).fetchone()
            return json.loads(event)


def apply_reviewed_joined_group_drain(cards,directory,ordinary,accounts,token,*,local_publisher_id,
                                      observation,account_gate,read_portal,authorize,deadline,retire):
    """Record readiness only after a real joined read; retirement needs a separate fresh Owner action."""
    from haos_publisher_approvals import DesktopPublisherApprovals
    from haos_publisher_selection import verified_selection
    from portal.haos_pair_setup import DESKTOP

    require(type(retire) is bool and callable(authorize) and callable(read_portal))
    journal=DesktopPublisherApprovals(DESKTOP)
    with verified_selection(ordinary,accounts,token,journal.settings,{"publisher_id":local_publisher_id},
                            extra_rights=frozenset(("publishers.manage",))) as selected:
        require(selected.fictional_workspace is True and selected.portal_role=="publisher"
                and monotonic()<deadline and read_portal()==observation.intent.portal_pointer)
        authorize()
        joined=observe_joint_group_drain(cards,directory,ordinary,observation=observation)
        if joined["cards_pending"] or joined["ib_pending"]:
            return {"status":"old_group_obligations_pending","cards_pending":joined["cards_pending"],
                    "ib_pending":joined["ib_pending"]}
        if retire:
            return retire_jointly_drained_old_scope(cards,directory,ordinary,accounts,token,
                local_publisher_id=local_publisher_id,observation=observation,account_gate=account_gate,
                read_portal=read_portal,deadline=deadline)
        return journal.record_portal_group_drain_observation(ordinary,observation=observation,
            authorize=authorize,gate=account_gate,read_portal=read_portal,deadline=deadline)
