"""Desktop operator selection for the explicitly isolated catalog sender."""
from contextlib import contextmanager
from time import monotonic

from desktop_outbox import require
from distrikt.app.haos_card_workspace import desktop_v2_contract_root
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.peer_pairing import Binding
from scripts.ltm2_fictional_pair_marker import PairMarker


def stage_operator_catalog_group(card_store,profile,accounts,journal,token,*,marker,binding,peers,
                                 connection,credential_id,expected,publisher_id,gate,portal_pointer,
                                 deadline,paper_removed,peer_scope,publication_opt_in=None,available_predecessor=None):
    """Select and hold only; never represent a draft or TLS reachability as ACK."""
    from portal.haos_card_provision import read_card_slot
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_next_group import stage_fictional_next_group

    require(publication_opt_in=="isolated-catalog-offer-v2" and paper_removed is True
            and type(marker) is PairMarker and marker._writer_role=="desktop"
            and type(binding) is Binding and binding.checked().contract_version=="2.0.0"
            and type(peer_scope) is VerifiedDesktopScope and peer_scope.binding is not None
            and peer_scope.binding.identity()==(*binding.identity()[:3],"1.0.0")
            and (peer_scope.binding.desktop_pin,peer_scope.binding.portal_pin)==(binding.desktop_pin,binding.portal_pin)
            and peer_scope.enabled is True and peer_scope.invitation is None
            and (peer_scope.account_id,peer_scope.publisher_id,peer_scope.group_id)==
                (expected.account_id,expected.publisher_id,expected.group_id)
            and monotonic()<deadline)
    slot = read_card_slot(DESKTOP/"card-journal",role="desktop",binding=binding)
    actual = peers.authorize_transport(connection,credential_id)
    require(actual.identity()[:4]==binding.identity() and actual.desktop_pin==binding.desktop_pin
            and actual.portal_pin==binding.portal_pin)
    before = card_store._desktop_outbox.verify()
    require(before["stream_id"]==slot["desktop_stream"] and marker._pair is not None
            and marker.participant("desktop")("verify",None,before) is True)
    offer = stage_fictional_next_group(card_store,profile,accounts,journal,token,marker=marker,binding=binding,
        expected=expected,publisher_id=publisher_id,gate=gate,portal_pointer=portal_pointer,deadline=deadline,
        available_predecessor=available_predecessor)
    require(peers.authorize_transport(connection,credential_id)==actual and monotonic()<deadline)
    return offer


def send_operator_catalog_draft(store,*, peers,connection,credential_id,witness_key,marker,
                                old_offer,offer,actor,authorize,deadline,publication_opt_in=None):
    """Send only the pre-held draft. A missing reply leaves it unconfirmed."""
    import json
    from portal.card_delivery import MAX_SYNC
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_offer_publish_trial import CATALOG_GROUP_PUBLISH
    from portal.haos_shared_reservation import decode_shared_group_offer
    from scripts.ltm2_fictional_next_group import capture_fictional_followup_snapshot
    from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker
    from distrikt.app.haos_shared_group_sender import shared_group_request
    from desktop_outbox import delivery_config

    require(publication_opt_in=="isolated-catalog-offer-v2" and callable(authorize)
            and type(actor) is VerifiedDesktopScope and actor.enabled is True and actor.invitation is None
            and type(witness_key) is bytes and len(witness_key)==32 and monotonic()<deadline)
    binding = authorize()
    require(actor.binding is not None and actor.binding.identity()==(*binding.identity()[:3],"1.0.0"))
    _,batch = decode_shared_group_offer(offer,card_pair=binding)
    outbox = store._desktop_outbox
    request = shared_group_request(batch,delivery_config(outbox.db)[0])
    snapshot = capture_fictional_followup_snapshot(store,peers,connection,credential_id,marker=marker)
    connection.sendall(CATALOG_GROUP_PUBLISH)
    _frame(connection,b"U",36,deadline,actor.account_id.encode("ascii"))
    negotiate_congregation_card_marker("desktop",connection,authorize=authorize,deadline=deadline,
                                       local_journal=outbox.verify)
    for code,raw in ((b"T",old_offer),(b"G",offer),(b"O",snapshot),(b"Q",request)):
        _frame(connection,code,MAX_SYNC,deadline,raw)
    response = _frame(connection,b"E",MAX_SYNC,deadline)
    committed = json.loads(_frame(connection,b"P",16384,deadline))
    receipt = json.loads(_frame(connection,b"R",16384,deadline))
    require(authorize()==binding)
    return request,response,committed,receipt


def adopt_operator_catalog_receipt(store,*, peers,connection,credential_id,witness_key,portal_guard,
                                    request,response,offer,receipt,marker,authorize,publication_opt_in=None):
    """Require a fresh independent role observation of the exact Portal receipt."""
    from distrikt.app.assignment_sync import _prepare_committed_exchange
    from distrikt.app.haos_shared_group_sender import adopt_shared_group_receipt
    from scripts.ltm2_fictional_pair_marker import _pointer
    from desktop_outbox import delivery_high

    require(publication_opt_in=="isolated-catalog-offer-v2"
            and type(marker) is PairMarker and marker._writer_role=="desktop"
            and callable(authorize) and marker._pair is not None
            and portal_guard["status"]=="committed"
            and marker._pair["portal"]==_pointer("portal",portal_guard)
            and receipt["proof"]["guard_db_sha256"]==portal_guard["db_sha256"]
            and receipt["proof"]["guard_revision"]==portal_guard["state"]["revision"])
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        require(current["stream_sequence"]==portal_guard["state"]["watermark"]==8 and delivery_high(outbox.db)==5
                and marker.participant("desktop")("verify",None,current) is True)
        attempt = _prepare_committed_exchange(store,peers,connection,credential_id,request,
            witness_key=witness_key,shared=offer,shared_followup=True)
        if getattr(outbox,"_haos_card_marker_observation",None) != (marker,outbox._fixture_marker):
            outbox._fixture_marker = marker.participant("desktop")
        ack = adopt_shared_group_receipt(attempt,response,receipt,marker=marker,recheck=authorize)
        require(ack["contiguous_sequence"]==delivery_high(outbox.db)==8)
        return ack


from dataclasses import dataclass

_READY_SEAL = object()


@dataclass(frozen=True, repr=False)
class _CatalogIssueReady:
    seal: object
    workspace: object
    group: str
    checkpoint: tuple


def observe_catalog_issue_ready(store,*, marker,binding,portal_guard,authorize,deadline):
    """No paper permission or issue; exact two-role readiness at the first floor."""
    from hashlib import sha256
    from portal.haos_card_provision import read_card_slot
    from portal.haos_offer_catalog import OfferEntry,read_catalog_entry
    from portal.haos_pair_setup import DESKTOP
    from portal.haos_shared_reservation import decode_shared_group_offer,encode_shared_reservation
    from scripts.ltm2_fictional_pair_marker import _pointer
    from desktop_outbox import delivery_high,shared_group_offer

    require(type(marker) is PairMarker and marker._writer_role=="desktop" and callable(authorize)
            and authorize()==binding and monotonic()<deadline and store.root==DESKTOP/"card-journal"/"workspace")
    slot = read_card_slot(store.root.parent,role="desktop",binding=binding)
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        require(current["stream_sequence"]==delivery_high(outbox.db)==portal_guard["state"]["watermark"]==5
                and portal_guard["status"]=="committed"
                and current["stream_id"]==slot["desktop_stream"]
                and portal_guard["state"]["desktop_stream"]==slot["desktop_stream"]
                and portal_guard["state"]["portal_stream"]==slot["portal_stream"]
                and marker._pair is not None and marker._pair["portal"]==_pointer("portal",portal_guard)
                and marker.participant("desktop")("verify",None,current) is True)
        scope,batch = decode_shared_group_offer(shared_group_offer(outbox.db,current,2),card_pair=binding)
        entry = OfferEntry(scope.card_id,scope.generation,batch["from_sequence"],batch["to_sequence"],
                           sha256(encode_shared_reservation(scope)).hexdigest())
        require("card_offer_catalog" in current)
        manifest = current["card_offer_catalog"]
        require(manifest["watermark"]==5 and manifest["format"]=="haos-card-offer-catalog-readonly-v1"
                and read_catalog_entry((entry,),stream_id=current["stream_id"],watermark=5,
                    witnessed_digest=manifest["sha256"],card_id=entry.card_id,generation=entry.generation)==entry
                and authorize()==binding and outbox.verify()==current and monotonic()<deadline)
        pointers = tuple((name,part["revision"],part["digest"]) for name,part in sorted(marker._pair.items()))
        return _CatalogIssueReady(_READY_SEAL,store.root,scope.group_id,pointers)


_EXPANSION_FLOOR_SEAL = object()


@dataclass(frozen=True, repr=False)
class DesktopCatalogExpansionFloor:
    """One read observation. Never an authorization to place a third hold."""
    seal: object
    workspace: object
    group: str
    stream: str
    prior_digest: str
    checkpoint: tuple
    entries: tuple
    holds: tuple
    receipts: tuple
    proposed_span: tuple


def observe_catalog_expansion_floor(store, *, marker, binding, portal_guard, authorize, deadline, opt_in):
    """Verify current role-local ACK8 receipts and independent old paper holds."""
    from haos_offer_catalog_state import CATALOG_FIXTURE_V2, STATE_FIELD, read_group_offer_catalog
    from haos_normal_desktop_issue import _PAPER_HOLDS_V1, _card_hold_name, _paper_fence, _read_card_sidecar
    from desktop_outbox import delivery_high, shared_group_offer
    from portal.haos_card_provision import read_card_slot
    from portal.haos_offer_expand import HeldCatalogEntry, _OPT
    from portal.haos_pair_setup import DESKTOP
    from portal.haos_shared_reservation import decode_shared_group_offer
    from portal.storage import _private
    from scripts.ltm2_fictional_pair_marker import _pointer

    root = DESKTOP
    require(opt_in == _OPT and callable(authorize) and authorize()==binding
            and store.root==root/"card-journal"/"workspace" and monotonic()<deadline)
    slot = read_card_slot(store.root.parent,role="desktop",binding=binding)
    owner = store._desktop_outbox
    keys = {"card_id","handoff_id"}
    hold_root = root/_PAPER_HOLDS_V1
    _private(hold_root,directory=True)

    def observe_holds(entries):
        old = _read_card_sidecar(root,"paper-handoff.json",keys)
        values = []
        for index,entry in enumerate(entries):
            mapping = owner.db.execute("SELECT local_id FROM main.d20_cards WHERE card_id=?",
                                       (entry.card_id,)).fetchall()
            require(len(mapping)==1)
            local, = mapping[0]
            hold = _read_card_sidecar(hold_root,_card_hold_name(local),keys)
            require(hold is not None and hold["card_id"]==local and _paper_fence(root,local)
                    and (index!=0 or hold==old))
            values.append(HeldCatalogEntry(local,entry.card_id,entry.generation,hold["handoff_id"]))
        require(len({row.local_card_id for row in values})==len({row.handoff_id for row in values})==2)
        return tuple(values)

    with owner.lock:
        current,entries = read_group_offer_catalog(store,marker=marker,deadline=deadline)
        manifest = current.get(STATE_FIELD,{})
        require(len(entries)==2 and manifest.get("format")==CATALOG_FIXTURE_V2 and
                manifest["watermark"]==current["stream_sequence"]==delivery_high(owner.db)==8
                and (current["installation_id"],current["peer_id"],current["security_epoch_id"],
                     current["contract_version"])==binding.identity()
                and current["stream_id"]==slot["desktop_stream"]
                and portal_guard["status"]=="committed" and portal_guard["state"]["watermark"]==8
                and portal_guard["state"]["desktop_stream"]==slot["desktop_stream"]
                and portal_guard["state"]["portal_stream"]==slot["portal_stream"]
                and marker._pair["portal"]==_pointer("portal",portal_guard))
        scopes = tuple(decode_shared_group_offer(shared_group_offer(owner.db,current,entry.first_sequence,
            followup=index==1),card_pair=binding)[0] for index,entry in enumerate(entries))
        require(scopes[0].group_id==scopes[1].group_id and len({entry.card_id for entry in entries})==2)
        receipts = tuple(owner.db.execute("""SELECT first_sequence,last_sequence,commit_id,batch_sha256,witness_sha256
            FROM main.d21_delivery ORDER BY first_sequence""").fetchall())
        require(tuple(row[:2] for row in receipts)==((1,1),(2,4),(5,5),(6,8))
                and len({row[2] for row in receipts})==len(receipts))
        holds = observe_holds(entries)
        checkpoint = tuple((name,part["revision"],part["digest"]) for name,part in sorted(marker._pair.items()))
        require(authorize()==binding and (current,entries)==read_group_offer_catalog(store,marker=marker,deadline=deadline)
                and holds==observe_holds(entries)
                and checkpoint==tuple((name,part["revision"],part["digest"]) for name,part in sorted(marker._pair.items()))
                and monotonic()<deadline)
        return DesktopCatalogExpansionFloor(_EXPANSION_FLOOR_SEAL,store.root,scopes[0].group_id,
            current["stream_id"],manifest["sha256"],checkpoint,entries,holds,receipts,(9,11))


_PENDING_SPANS_V3 = "haos-desktop-ack8-pending-spans-v3"


_DESKTOP_V3_PREPARED = ".catalog-v3-desktop-prepared.json"


def desktop_v3_prepared_descriptor(store, *, floor, pending_scope, read_live_scope,
                                   marker, binding, portal_guard, authorize, deadline, opt_in, prepare=False):
    """Persist or re-read a prepared plan, not a V3 journal or paper hold."""
    import json
    from hashlib import sha256
    from desktop_outbox import canonical
    from portal.haos_offer_activation import _stage_owned_bytes
    from portal.haos_offer_catalog import OfferEntry
    from portal.haos_offer_cutover import _bytes
    from portal.haos_offer_expand import _OPT
    from portal.haos_shared_reservation import SharedReservationBinding, encode_shared_reservation
    from portal.storage import _slot_lock

    require(opt_in==_OPT and type(prepare) is bool and type(floor) is DesktopCatalogExpansionFloor
            and floor.seal is _EXPANSION_FLOOR_SEAL and type(pending_scope) is SharedReservationBinding
            and callable(read_live_scope))
    scope = read_live_scope()
    pending_scope.match_live_group(scope,card_pair=binding)
    require(pending_scope.group_id==floor.group and
            pending_scope.card_id not in {entry.card_id for entry in floor.entries}
            and pending_scope.handover_id not in {hold.handoff_id for hold in floor.holds})
    digest = sha256(encode_shared_reservation(pending_scope)).hexdigest()
    entry = OfferEntry(pending_scope.card_id,pending_scope.generation,*floor.proposed_span,digest).checked()
    index = canonical(dict(format=_PENDING_SPANS_V3,stream=floor.stream,acknowledged=8,
                           prior_digest=floor.prior_digest,pending=entry.value()))
    details = canonical(dict(format="haos-desktop-prepared-expansion-v3",pair=list(binding.identity()),
        checkpoint=floor.checkpoint,prior_entries=[entry.value() for entry in floor.entries],
        prior_holds=[vars(hold) for hold in floor.holds],prior_receipts=[tuple(row) for row in floor.receipts],
        prepared_index=json.loads(index),prepared_index_sha256=sha256(index).hexdigest(),status="prepared-only"))
    require(len(details)<=3072)
    folder = store.root.parent

    def check():
        require(read_live_scope()==scope and observe_catalog_expansion_floor(store,
            marker=marker,binding=binding,portal_guard=portal_guard,authorize=authorize,deadline=deadline,
            opt_in=opt_in)==floor and read_live_scope()==scope and monotonic()<deadline)

    with store._desktop_outbox.lock, _slot_lock(folder):
        check()
        if prepare:
            # Exclusive, synced write. A partial/interrupted record is
            # quarantined by exact durable readback; no replace or cleanup.
            _stage_owned_bytes(folder,_DESKTOP_V3_PREPARED,details)
        require(_bytes(folder/_DESKTOP_V3_PREPARED)==details)
        check()
    return index


_STORED_PENDING_FORMAT_V3 = "haos-card-offer-catalog-v3-pending"


@dataclass(frozen=True, repr=False)
class IsolatedDesktopPendingV3:
    """Read-only opt-in; a future paired coordinator must authenticate the state."""
    floor: DesktopCatalogExpansionFloor
    binding: Binding
    index: bytes
    opt_in: str


def _verify_desktop_v3_stored_spans(db, current, proof):
    """Version dispatch for a stored-state snapshot, not a writer or mount."""
    from portal.haos_offer_expand import _OPT

    require(type(proof) is IsolatedDesktopPendingV3 and proof.opt_in==_OPT
            and type(proof.floor) is DesktopCatalogExpansionFloor
            and proof.floor.seal is _EXPANSION_FLOOR_SEAL
            and type(proof.binding) is Binding and proof.binding.checked().contract_version=="2.0.0"
            and db.in_transaction and db.execute("PRAGMA query_only").fetchone()[0]==1)
    manifest = current.get("card_offer_catalog")
    if manifest==dict(format=_STORED_PENDING_FORMAT_V3,watermark=8,sha256=proof.floor.prior_digest):
        return read_desktop_v3_pending_offers(db,proof.index,current=current,floor=proof.floor,
                                            binding=proof.binding,opt_in=proof.opt_in)
    require(manifest==_adopted_v3_manifest(proof))
    old,_ = _desktop_v3_span_material(db,proof.index,current=current,floor=proof.floor,
                                     binding=proof.binding,opt_in=proof.opt_in,adopted=True)
    return old


def read_isolated_desktop_pending_v3_snapshot(db, *, proof):
    """Return stored state and exact prior offers from one query-only snapshot.

    This is not DesktopOutbox.verify(), which continues to deny V3 on normal
    open. A future negotiated opener must also check the physical guard,
    full journal/domain hashes and reciprocal witness pointers.
    """
    from desktop_outbox import state, verify_delivery

    current = state(db,pending_v3=proof)
    return current,verify_delivery(db,current,pending_v3=proof)


def verify_isolated_desktop_pending_v3_guard(db, *, proof, predecessor, marker, authorize, deadline):
    """Authenticate a genuinely committed V3 snapshot; never stage or repair it."""
    import json
    from pathlib import Path
    from desktop_outbox import (Contracts, delivery_config, domain_hash, guard_path, journal_head,
        read_guard, registry_hash, rows, verify_bindings, verify_schema, verify_sqlite)
    from haos_normal_desktop_issue import _PAPER_HOLDS_V1, _card_hold_name, _paper_fence, _read_card_sidecar
    from portal.haos_card_provision import read_card_slot
    from portal.haos_offer_expand import _OPT
    from portal.haos_pair_setup import DESKTOP
    from portal.storage import _private
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(proof) is IsolatedDesktopPendingV3 and proof.opt_in==_OPT
            and type(proof.floor) is DesktopCatalogExpansionFloor and proof.floor.seal is _EXPANSION_FLOOR_SEAL
            and type(proof.binding) is Binding and proof.binding.checked().contract_version=="2.0.0"
            and type(marker) is PairMarker and marker._writer_role=="desktop"
            and marker._pair is not None and callable(authorize) and authorize()==proof.binding
            and monotonic()<deadline and db.in_transaction and db.execute("PRAGMA query_only").fetchone()[0]==1)
    workspace = proof.floor.workspace
    require(workspace==DESKTOP/"card-journal"/"workspace")
    floor = {role:dict(revision=revision,digest=digest) for role,revision,digest in proof.floor.checkpoint}
    require(set(floor)=={"desktop","portal"} and type(predecessor) is dict
            and predecessor.get("stream_sequence")==8 and _pointer("desktop",predecessor)==floor["desktop"]
            and marker._pair["portal"]==floor["portal"]
            and marker._pair["desktop"]["revision"]==floor["desktop"]["revision"]+1)
    slot = read_card_slot(workspace.parent,role="desktop",binding=proof.binding)
    require(delivery_config(db)==(slot["portal_stream"],slot["witness_key_sha256"]))
    verify_sqlite(db,workspace,read_snapshot=True)
    verify_schema(db)
    current,offers = read_isolated_desktop_pending_v3_snapshot(db,proof=proof)
    def check_guard():
        require(read_guard(guard_path(workspace))=={"status":"committed","state":current}
                and marker._pair["desktop"]==_pointer("desktop",current)
                and marker._pair["portal"]==floor["portal"]
                and authorize()==proof.binding and monotonic()<deadline)

    check_guard()
    contracts = Contracts(desktop_v2_contract_root())
    require(current["stream_id"]==slot["desktop_stream"]
            and current["guard_revision"]==predecessor["guard_revision"]+1
            and current["commit_watermark"]==predecessor["commit_watermark"]+1
            and current["registry_sha256"]==registry_hash(db) and current["domain_sha256"]==domain_hash(db)
            and current["journal_head_sha256"]==journal_head(db,current,contracts))
    commits = rows(db,"main.d20_commits")
    require(len(commits)==current["commit_watermark"] and len(commits)>=2
            and all(row[0]==i for i,row in enumerate(commits,1))
            and commits[-2][1]==predecessor["commit_id"] and commits[-1][1]==current["commit_id"])
    from desktop_outbox import digest

    head = "0"*64
    for seq,raw in db.execute("SELECT sequence,body FROM main.d20_events ORDER BY sequence"):
        event = json.loads(raw)
        if seq==9:
            require(head==predecessor["journal_head_sha256"])
        if seq>=9:
            require((event["operation_id"],event["request_id"])==tuple(commits[-1][2:]))
        head = digest([head,event])
    verify_bindings(db)
    from desktop_inbox import verify_inbox, d24_enabled
    from desktop_outbox import has_inbox

    if has_inbox(db):
        verify_inbox(db,current,contracts)
        if d24_enabled(db):
            from reconciliation import verify_release_commands

            verify_release_commands(db)
    hold_root = DESKTOP/_PAPER_HOLDS_V1
    _private(hold_root,directory=True)
    keys = {"card_id","handoff_id"}
    legacy = _read_card_sidecar(DESKTOP,"paper-handoff.json",keys)
    for i,hold in enumerate(proof.floor.holds):
        expected = dict(card_id=hold.local_card_id,handoff_id=hold.handoff_id)
        mapping = db.execute("SELECT card_id,ownership FROM main.d20_cards WHERE local_id=?",
                             (hold.local_card_id,)).fetchone()
        require(mapping is not None and tuple(mapping)==(hold.remote_card_id,"reserved")
                and _paper_fence(DESKTOP,hold.local_card_id)
                and _read_card_sidecar(hold_root,_card_hold_name(hold.local_card_id),keys)==expected
                and (i!=0 or legacy==expected))
    pending = json.loads(proof.index)["pending"]
    third = db.execute("SELECT local_id FROM main.d20_cards WHERE card_id=?",(pending["card_id"],)).fetchone()
    require(third is not None and third[0] not in {hold.local_card_id for hold in proof.floor.holds}
            and _paper_fence(DESKTOP,third[0])
            and _read_card_sidecar(hold_root,_card_hold_name(third[0]),keys)==
                dict(card_id=third[0],handoff_id=pending["card_id"]))
    require(marker.participant("desktop")("verify",None,current) is True)
    check_guard()
    return current,offers


def read_desktop_v3_pending_offers(db, raw, *, current, floor, binding, opt_in):
    """Rebuild only ACK8 offers from a read-only V3 projected snapshot.

    The future paired adapter must supply the independently verified V3
    Desktop state and the original ACK8 floor. This decoder does not install
    a manifest, witness a state, stage a write, or produce the pending offer.
    """
    require(db.in_transaction and db.execute("PRAGMA query_only").fetchone()[0]==1)
    offers,_ = _desktop_v3_span_material(db,raw,current=current,floor=floor,binding=binding,opt_in=opt_in)
    return offers


def _desktop_v3_span_material(db, raw, *, current, floor, binding, opt_in, adopted=False):
    """Shared invariant only. The caller must enforce its transaction mode."""
    import json
    from hashlib import sha256
    from desktop_outbox import _delivery_ack, _journal_batch, canonical
    from portal.haos_offer_catalog import OfferEntry, catalog_digest
    from portal.haos_offer_expand import _OPT
    from portal.haos_shared_reservation import decode_shared_reservation, _restore_shared_group_offer

    require(opt_in==_OPT and type(floor) is DesktopCatalogExpansionFloor
            and floor.seal is _EXPANSION_FLOOR_SEAL and db.in_transaction
            and type(raw) is bytes and 0<len(raw)<=4096
            and current.get("catalog_span_index_sha256")==sha256(raw).hexdigest())
    descriptor = json.loads(raw)
    require(type(descriptor) is dict and canonical(descriptor)==raw and descriptor.keys()=={
        "format","stream","acknowledged","prior_digest","pending"})
    require(descriptor["format"]==_PENDING_SPANS_V3
            and descriptor["stream"]==current["stream_id"]==floor.stream
            and type(descriptor["acknowledged"]) is int and descriptor["acknowledged"]==8
            and descriptor["prior_digest"]==floor.prior_digest
            and tuple(current[k] for k in ("installation_id","peer_id","security_epoch_id","contract_version"))
                ==binding.identity())
    pending = descriptor["pending"]
    require(type(pending) is dict and pending.keys()=={
        "card_id","generation","first_sequence","last_sequence","binding_sha256"})
    proposed = OfferEntry(**pending).checked()
    require((proposed.first_sequence,proposed.last_sequence)==floor.proposed_span==(9,11)
            and current["stream_sequence"]==11 and current["targeted_tail_sha256"]==proposed.binding_sha256
            and proposed.card_id not in {entry.card_id for entry in floor.entries}
            and catalog_digest(floor.entries,stream_id=floor.stream,watermark=8)==floor.prior_digest)
    receipts = tuple(tuple(row) for row in db.execute("""SELECT first_sequence,last_sequence,commit_id,batch_sha256,witness_sha256
        FROM main.d21_delivery ORDER BY first_sequence"""))
    require(type(adopted) is bool and receipts[:4]==tuple(map(tuple,floor.receipts))
            and tuple(row[:2] for row in receipts)==((1,1),(2,4),(5,5),(6,8))+(((9,11),) if adopted else ()))
    for last,commit_id,raw_ack in db.execute("SELECT last_sequence,commit_id,ack FROM main.d21_delivery"):
        ack = json.loads(raw_ack)
        require(canonical(ack).decode()==raw_ack and ack["commit_id"]==commit_id)
        _delivery_ack(current,ack,last)
    require(tuple(row[0] for row in db.execute("SELECT sequence FROM main.d20_events ORDER BY sequence LIMIT 12"))
            ==tuple(range(1,12)))
    rows = tuple(db.execute("""SELECT first_sequence,grant_sequence,card_id,generation,binding
        FROM main.d20_targeted_recipients ORDER BY first_sequence LIMIT 4"""))
    offers = []
    require(len(rows)==3 and len(floor.entries)==2)
    for entry,row in zip((*floor.entries,proposed),rows,strict=True):
        first,last,card,generation,scope_raw = row
        require((first,last,card,generation)==(entry.first_sequence,entry.last_sequence,
                entry.card_id,entry.generation) and sha256(scope_raw).hexdigest()==entry.binding_sha256)
        scope = decode_shared_reservation(scope_raw)
        require((scope.card_id,scope.generation,scope.group_id)==(card,generation,floor.group))
        batch = _journal_batch(db,current,first,last)
        offer = _restore_shared_group_offer(scope,batch)
        if last>8:
            pending_batch = batch
            projected = db.execute("""SELECT ownership,card_revision,projection_revision
                FROM main.d20_cards WHERE card_id=?""",(card,)).fetchone()
            require(projected is not None and tuple(projected)==("reserved",scope.card_revision,scope.projection_revision))
        if last<=8 or adopted:
            receipt, = [receipt for receipt in receipts if receipt[:2]==(first,last)]
            require(sha256(offer).hexdigest()==receipt[3])
            if last<=8:
                offers.append(offer)
    return tuple(offers),pending_batch


def _validate_desktop_v3_draft(ticket, current, *, proof, marker, authorize, recheck_local, deadline):
    """Internal post-persist/pre-commit assertion; no mutation and no receipt."""
    import json
    import threading
    from hashlib import sha256
    from uuid import UUID
    from desktop_outbox import _Ticket, DesktopOutbox, domain_hash, guard_path, journal_head, read_guard, registry_hash
    from haos_normal_desktop_issue import _PAPER_HOLDS_V1, _card_hold_name, _read_card_sidecar
    from portal.haos_card_front import verify_front_only
    from portal.haos_offer_cutover import _bytes
    from portal.haos_offer_expand import _OPT
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(proof) is IsolatedDesktopPendingV3 and proof.opt_in==_OPT
            and type(proof.floor) is DesktopCatalogExpansionFloor and proof.floor.seal is _EXPANSION_FLOOR_SEAL
            and type(proof.binding) is Binding and proof.binding.checked().contract_version=="2.0.0"
            and type(marker) is PairMarker and marker._writer_role=="desktop"
            and callable(authorize) and authorize()==proof.binding
            and type(recheck_local) is _HeldDesktopV3LocalRecheck and monotonic()<deadline
            and type(ticket) is _Ticket and type(ticket.owner) is DesktopOutbox)
    owner = ticket.owner
    observed = _pointer("desktop",ticket.previous)
    checkpoint = {role:dict(revision=revision,digest=digest) for role,revision,digest in proof.floor.checkpoint}
    require(owner.root==proof.floor.workspace==DESKTOP/"card-journal"/"workspace"
            and owner.active is ticket and owner.internal and not owner.poisoned and ticket.db is owner.db
            and ticket.phase=="persisting" and not ticket.denied and not ticket.attempted
            and ticket.thread_id==threading.get_ident() and ticket.db.in_transaction
            and (owner._fixture_marker is marker.participant("desktop")
                 or getattr(owner,"_haos_card_marker_observation",None)==(marker,owner._fixture_marker))
            and checkpoint==marker._pair and observed==checkpoint["desktop"]
            and marker._held==("desktop",UUID(ticket.commit_id).hex)
            and read_guard(guard_path(owner.root))==dict(status="pending",state=ticket.previous,next_commit_id=ticket.commit_id))
    require(ticket.previous["stream_sequence"]==8 and current["stream_sequence"]==11
            and current["guard_revision"]==ticket.previous["guard_revision"]+1
            and current["commit_watermark"]==ticket.previous["commit_watermark"]+1
            and current["commit_id"]==ticket.commit_id
            and current.get("card_offer_catalog")==dict(format=_STORED_PENDING_FORMAT_V3,
                watermark=8,sha256=proof.floor.prior_digest))
    local = recheck_local.read(ticket,marker)
    plan_bytes = _bytes(owner.root.parent/_LOCAL_PREPARED_V3)
    require(type(local) is DesktopLocalHandoffV3 and local.phase=="profile-held"
            and local.plan_sha256==sha256(plan_bytes).hexdigest())
    plan = json.loads(plan_bytes)
    require(plan["format"]=="haos-v3-local-handoff-1" and plan["paper_removed"] is True
            and plan["prepared_index_sha256"]==sha256(proof.index).hexdigest())
    local_id = plan["local_card"]
    require(set(ticket.changes)=={("cards",local_id)} and ticket.changes["cards",local_id][0] is None
            and not ticket.retained and ticket.inbound is ticket.delivery is ticket.directory is ticket.ib_decision is None)
    hold = _read_card_sidecar(DESKTOP/_PAPER_HOLDS_V1,_card_hold_name(local_id),{"card_id","handoff_id"})
    require(hold==dict(card_id=local_id,handoff_id=plan["remote_card"]))
    db = ticket.db
    mapping = db.execute("SELECT local_id FROM main.d20_cards WHERE card_id=?", (plan["remote_card"],)).fetchone()
    require(mapping is not None and mapping[0]==local_id)
    _,batch = _desktop_v3_span_material(db,proof.index,current=current,floor=proof.floor,
                                       binding=proof.binding,opt_in=proof.opt_in)
    require(all((event["operation_id"],event["request_id"])==(ticket.operation_id,ticket.request_id)
                for event in batch["events"])
            and current["registry_sha256"]==registry_hash(db) and current["domain_sha256"]==domain_hash(db)
            and current["journal_head_sha256"]==journal_head(db,current,owner.contracts))
    projection = batch["events"][1]["payload"]
    grant = batch["events"][2]["payload"]
    require(grant["card_id"]==plan["remote_card"] and grant["handover_id"]==plan["handover_id"]
            and type(ticket.normal_front) is dict and projection["card"]==ticket.normal_front
            and not projection.get("ib_entries") and projection.get("ib_count",0)==0)
    verify_front_only(projection["card"])
    require((authorize()==proof.binding and monotonic()<deadline and marker._pair==checkpoint
             and marker._held==("desktop",UUID(ticket.commit_id).hex)))


@dataclass(frozen=True, repr=False)
class DesktopCatalogIssueArm:
    """Trusted local startup composition; never construct from HTTP data."""
    observe: object
    issue_receipted: object

    def ready(self):
        require(callable(self.observe) and callable(self.issue_receipted))
        ready = self.observe()
        require(type(ready) is _CatalogIssueReady and ready.seal is _READY_SEAL)
        return ready

    def issue(self,ready,*,token,publisher_id,expected):
        require(self.ready()==ready and expected.group_id==ready.group)
        result = self.issue_receipted(ready,token=token,publisher_id=publisher_id,expected=expected)
        require(type(result) is dict and result.get("contiguous_sequence")==8)
        return result


def _catalog_view_name(card_id):
    from haos_normal_desktop_issue import _card_hold_name
    return "catalog-publication-"+_card_hold_name(card_id)


def record_catalog_publication(root,card_id):
    """Display-only acknowledgment; it cannot unblock or create a paper fence."""
    from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_card_hold_name,_read_card_sidecar,_write_card_sidecar

    held = _read_card_sidecar(root/_PAPER_HOLDS_V1,_card_hold_name(card_id),{"card_id","handoff_id"})
    require(held is not None and held["card_id"]==card_id)
    receipt = dict(held,audience="group")
    try:
        _write_card_sidecar(root,_catalog_view_name(card_id),receipt)
    except FileExistsError:
        require(_read_card_sidecar(root,_catalog_view_name(card_id),set(receipt))==receipt)


def catalog_publication_state(root,card_id):
    from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_card_hold_name,_read_card_sidecar

    held = _read_card_sidecar(root/_PAPER_HOLDS_V1,_card_hold_name(card_id),{"card_id","handoff_id"})
    if held is None or held["card_id"]!=card_id:
        return None
    record = _read_card_sidecar(root,_catalog_view_name(card_id),set(held)|{"audience"})
    return "group" if record==dict(held,audience="group") else None


def bind_provisioned_catalog_issue_arm(server,root,*, opted_in=False):
    """Normal private launcher composition; absent outside explicit fictional profile."""
    import json
    import os
    from portal.haos_offer_publish_trial import CATALOG_GROUP_PROBE
    from portal.haos_card_delivery_transport import _frame
    from portal.card_delivery import MAX_SYNC
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from distrikt.app.haos_peer_registry import HAOSDesktopPeerRegistry
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from haos_publisher_approvals import DesktopPublisherApprovals
    from desktop_outbox import shared_group_offer

    profile,accounts = server.store,server.accounts
    from haos_normal_desktop_issue import _fictional_source

    require(type(opted_in) is bool)
    if not opted_in or not _fictional_source(profile,root):
        return
    journal = DesktopPublisherApprovals(root)
    opt = "isolated-catalog-offer-v2"

    def run(*, ready=None,token=None,publisher_id=None,expected=None,provision=False):
        issue = ready is not None
        if issue:
            gate = HAOSVersionGate.load(root,role="desktop")
            with server.portal_probe_lock:
                portal_pointer = read_verified_portal_pointer()
            account_pointer = journal.pointer()

        def guarded(connection,*,peers,credential_id,witness_key,deadline):
            available = (issue and os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
                         and (os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1"
                              or os.environ.get("LTM_CATALOG_UNCLAIMED_ACK5_FIXTURE")=="1"))
            connection.sendall(CATALOG_GROUP_PROBE)
            _frame(connection,b"M",1,deadline,b"2" if provision else (b"3" if available else b"1" if issue else b"0"))
            with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                               deadline=deadline) as store:
                link,registry,cid,authorize,compare,marker = store._haos_card_exchange
                require((link,registry,cid)==(connection,peers,credential_id))
                binding = authorize()
                portal_guard = json.loads(_frame(connection,b"P",16384,deadline))
                if provision:
                    from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_mirror_legacy_paper_fence
                    from haos_offer_catalog_state import CATALOG_V1,migrate_group_offer_catalog

                    migrate_group_offer_catalog(store,marker=marker,opt_in=CATALOG_V1,deadline=deadline)
                    _mirror_legacy_paper_fence(root,opt_in=_PAPER_HOLDS_V1)
                    _frame(connection,b"A",1,deadline,b"1")
                    marker = compare()
                observed = observe_catalog_issue_ready(store,marker=marker,binding=binding,
                    portal_guard=portal_guard,authorize=authorize,deadline=deadline)
                if not issue:
                    return observed
                require(observed==ready and expected.group_id==observed.group)
                paired = HAOSDesktopPeerRegistry()
                account_binding = paired.binding(paired.transport_credential())
                account_binding = Binding(*(getattr(account_binding,k) for k in Binding.__dataclass_fields__)).checked()
                with journal.checked_live_card_target(profile,accounts,token,publisher_id=publisher_id,
                        gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (access,recheck):
                    actor = VerifiedDesktopScope(access.account_id,access.publisher_id,access.group_id,
                        access.revision,access.enabled,binding.portal_id,binding.epoch_id,account_pointer,
                        binding=account_binding)
                    recheck()
                require(journal.pointer()==account_pointer)
                old_offer = shared_group_offer(store.db,store._desktop_outbox.verify(),2)
                available_predecessor = None
                if available:
                    from portal.haos_offer_expand import _OPT
                    from scripts.ltm2_fictional_next_group import accept_isolated_available_ack5

                    _frame(connection,b"T",MAX_SYNC,deadline,old_offer)
                    available_predecessor = accept_isolated_available_ack5(_frame(connection,b"F",4096,deadline),
                        store=store,marker=marker,binding=binding,credential_id=credential_id,
                        witness_key=witness_key,authorize=authorize,deadline=deadline,opt_in=_OPT)
                offer = stage_operator_catalog_group(store,profile,accounts,journal,token,marker=marker,
                    binding=binding,peers=peers,connection=connection,credential_id=credential_id,
                    expected=expected,publisher_id=publisher_id,gate=gate,portal_pointer=portal_pointer,
                    deadline=deadline,paper_removed=True,peer_scope=actor,publication_opt_in=opt,
                    available_predecessor=available_predecessor)
                request,response,committed,receipt = send_operator_catalog_draft(store,peers=peers,
                    connection=connection,credential_id=credential_id,witness_key=witness_key,marker=marker,
                    old_offer=old_offer,offer=offer,actor=actor,authorize=authorize,deadline=deadline,
                    publication_opt_in=opt)
                return adopt_operator_catalog_receipt(store,peers=peers,connection=connection,
                    credential_id=credential_id,witness_key=witness_key,portal_guard=committed,
                    request=request,response=response,offer=offer,receipt=receipt,marker=compare(),
                    authorize=authorize,publication_opt_in=opt)
        return _run_pending_exchange(guarded,deadline=monotonic()+7)

    server.haos_catalog_issue_arm = DesktopCatalogIssueArm(
        lambda:run(), lambda ready,**args:run(ready=ready,**args))

    def prepare_catalog_without_new_hold():
        try:
            return run(provision=True)
        except (OSError,ValueError,TypeError,RuntimeError):
            return None

    server.haos_catalog_prepare = prepare_catalog_without_new_hold


_LOCAL_PREPARED_V3 = ".catalog-v3-local-handoff.json"


@dataclass(frozen=True, repr=False)
class DesktopLocalHandoffV3:
    plan_sha256: str
    phase: str


def advance_isolated_desktop_v3_local_handoff(store, profile, accounts, journal, token, *,
        expected, local_publisher_id, gate, portal_pointer, paper_removed, floor, pending_scope, read_live_scope,
        marker, binding, portal_guard, authorize, deadline, opt_in, operation):
    """Persist, inspect or resume only the local paper fence/profile hold.

    No operation here sends to Portal or changes the D20 journal. A surviving
    physical fence is never removed on failure, including profile rollback.
    """
    import json
    from hashlib import sha256

    from desktop_outbox import canonical
    from haos_card_offer import CardOfferCandidate
    from haos_normal_desktop_issue import (
        _PAPER_HOLDS_V1, _card_hold_name, _fictional_source, _paper_fence, _read_card_sidecar,
        _snapshot, _write_card_sidecar,
    )
    from haos_publisher_approvals import DesktopPublisherApprovals
    from portal.haos_offer_activation import _stage_owned_bytes
    from portal.haos_offer_cutover import _bytes
    from portal.haos_offer_expand import _OPT
    from portal.haos_pair_setup import DESKTOP
    from portal.storage import _slot_lock

    require(opt_in==_OPT and operation in ("prepare","observe","resume-local")
            and paper_removed is True and type(expected) is CardOfferCandidate
            and type(journal) is DesktopPublisherApprovals and journal.root==DESKTOP
            and _fictional_source(profile,DESKTOP) and profile._desktop_outbox is None)
    folder = store.root.parent
    hold_folder = DESKTOP/_PAPER_HOLDS_V1
    local_id = expected.card_id
    keys = {"card_id","handoff_id"}
    hold = dict(card_id=local_id,handoff_id=pending_scope.card_id)
    require(local_id not in {item.local_card_id for item in floor.holds})

    def verify_predecessor():
        return desktop_v3_prepared_descriptor(store,floor=floor,pending_scope=pending_scope,
            read_live_scope=read_live_scope,marker=marker,binding=binding,portal_guard=portal_guard,
            authorize=authorize,deadline=deadline,opt_in=opt_in)

    def inspect_local(plan):
        card = dict(profile.require("cards",local_id))
        profile_hold = card.pop("haos_portal_hold",None)
        require(sha256(canonical(card)).hexdigest()==plan["card_sha256"]
                and profile.active_loan(local_id) is None and profile_hold in (None,hold["handoff_id"]))
        fence = _read_card_sidecar(hold_folder,_card_hold_name(local_id),keys)
        require(fence in (None,hold) and (profile_hold is None or fence==hold))
        return ("profile-held" if profile_hold is not None else
                "fenced-profile-pending" if fence is not None else "prepared")

    # The descriptor lock is separate from the card-journal slot lock used
    # by verify_predecessor. The guarded Profile Store serializes its changes.
    lock_folder = hold_folder
    with profile.lock, store._desktop_outbox.lock, _slot_lock(lock_folder):
        index = verify_predecessor()
        with journal.checked_live_card_target(profile,accounts,token,publisher_id=local_publisher_id,
                gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (access,recheck):
            require((access.account_id,access.publisher_id,access.group_id)==
                    (expected.account_id,expected.publisher_id,expected.group_id))
            live = read_live_scope()
            require((live.account_id,live.publisher_id,live.group_id,live.revision)==
                    (access.account_id,access.publisher_id,access.group_id,access.revision))
            pending_scope.match_live_group(live,card_pair=binding)
            common = dict(format="haos-v3-local-handoff-1",local_card=local_id,profile_revision=expected.workspace_revision,
                account=access.account_id,publisher=access.publisher_id,local_publisher=local_publisher_id,
                group=access.group_id,paper_removed=True,
                remote_card=pending_scope.card_id,handover_id=pending_scope.handover_id,
                prepared_index_sha256=sha256(index).hexdigest())
            if operation=="prepare":
                require(profile.revision==expected.workspace_revision and not _paper_fence(DESKTOP,local_id))
                with profile.transaction():
                    original,_ = _snapshot(profile,local_id)
                    card = dict(original)
                    card.pop("haos_portal_hold",None)
                    recheck()
                    data = canonical(dict(common,card_sha256=sha256(canonical(card)).hexdigest()))
                    _stage_owned_bytes(folder,_LOCAL_PREPARED_V3,data)
            else:
                data = _bytes(folder/_LOCAL_PREPARED_V3)
            plan = json.loads(data)
            require(type(plan) is dict and canonical(plan)==data and plan.keys()=={*common,"card_sha256"}
                    and all(plan[k]==v for k,v in common.items()))
            phase = inspect_local(plan)
            if operation=="resume-local" and phase=="prepared":
                # Use the existing guarded ordering: write the profile row
                # inside the transaction before the independent fence blocks
                # any further card edit; commit only after the fence is synced.
                require(profile.revision==expected.workspace_revision)
                with profile.transaction():
                    original,_ = _snapshot(profile,local_id)
                    require(inspect_local(plan)==phase and verify_predecessor()==index and read_live_scope()==live)
                    recheck()
                    profile.put("cards",dict(original,haos_portal_hold=hold["handoff_id"]))
                    _write_card_sidecar(hold_folder,_card_hold_name(local_id),hold)
                    require(_read_card_sidecar(hold_folder,_card_hold_name(local_id),keys)==hold)
                    recheck()
                phase = inspect_local(plan)
                require(phase=="profile-held")
            # An already-fenced but rolled-back profile is an explicit
            # non-success receipt. The ordinary Store quite properly rejects
            # a card edit at this point. Do not remove, overwrite or bypass
            # that fence in an attempt to resume.
            require(verify_predecessor()==index and read_live_scope()==live and monotonic()<deadline)
            return DesktopLocalHandoffV3(sha256(data).hexdigest(),phase)

_HELD_LOCAL_V3_SEAL = object()


@dataclass(frozen=True, repr=False)
class _HeldDesktopV3LocalRecheck:
    seal: object
    check: object

    def read(self,ticket,marker):
        require(self.seal is _HELD_LOCAL_V3_SEAL)
        return self.check(ticket,marker)


@contextmanager
def hold_isolated_desktop_v3_local_recheck(store, profile, accounts, journal, token, *,
        marker, authorize, deadline, **scope):
    """Maintain one approved local hold through the actual held writer ticket."""
    import json
    import threading
    from hashlib import sha256
    from uuid import UUID

    from desktop_outbox import _Ticket, canonical, guard_path, read_guard
    from haos_normal_desktop_issue import _PAPER_HOLDS_V1, _card_hold_name, _read_card_sidecar
    from portal.haos_offer_cutover import _bytes
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import _pointer

    owner = store._desktop_outbox
    binding, floor = scope["binding"], scope["floor"]
    require(type(marker) is PairMarker and marker._writer_role=="desktop" and marker._held is None
            and callable(authorize) and authorize()==binding and monotonic()<deadline)
    checkpoint = {role:dict(revision=revision,digest=digest) for role,revision,digest in floor.checkpoint}
    require(marker._pair==checkpoint and (owner._fixture_marker is marker.participant("desktop")
            or getattr(owner,"_haos_card_marker_observation",None)==(marker,owner._fixture_marker)))
    with profile.lock,owner.lock:
        observed = advance_isolated_desktop_v3_local_handoff(store,profile,accounts,journal,token,
            marker=marker,authorize=authorize,deadline=deadline,operation="observe",**scope)
        require(observed.phase=="profile-held")
        plan_path = store.root.parent/_LOCAL_PREPARED_V3
        raw = _bytes(plan_path)
        require(sha256(raw).hexdigest()==observed.plan_sha256)
        plan = json.loads(raw)
        card = plan["local_card"]
        profile_revision = profile.revision
        live = scope["read_live_scope"]()
        thread = threading.get_ident()
        live_context = True
        exact_hold = dict(card_id=card,handoff_id=plan["remote_card"])

        with journal.checked_live_card_target(profile,accounts,token,publisher_id=scope["local_publisher_id"],
                gate=scope["gate"],portal_pointer=scope["portal_pointer"],deadline=deadline) as (access,recheck):
            require((access.account_id,access.publisher_id,access.group_id,access.revision)==
                    (live.account_id,live.publisher_id,live.group_id,live.revision))
            def check(ticket,held_marker):
                require(live_context and threading.get_ident()==thread and monotonic()<deadline
                        and type(ticket) is _Ticket and ticket.owner is owner and owner.active is ticket
                        and ticket.thread_id==thread and ticket.db.in_transaction and not ticket.denied
                        and ticket.phase in ("domain","persisting","prepared")
                        and held_marker is marker and marker._pair==checkpoint
                        and marker._held==("desktop",UUID(ticket.commit_id).hex)
                        and _pointer("desktop",ticket.previous)==checkpoint["desktop"]
                        and authorize()==binding
                        and read_guard(guard_path(store.root))==dict(status="pending",state=ticket.previous,
                                                                     next_commit_id=ticket.commit_id))
                require(profile.revision==profile_revision and _bytes(plan_path)==raw
                        and scope["read_live_scope"]()==live and profile.active_loan(card) is None)
                record = dict(profile.require("cards",card))
                require(record.pop("haos_portal_hold",None)==exact_hold["handoff_id"]
                        and sha256(canonical(record)).hexdigest()==plan["card_sha256"]
                        and _read_card_sidecar(DESKTOP/_PAPER_HOLDS_V1,_card_hold_name(card),
                                               {"card_id","handoff_id"})==exact_hold)
                # This is the original V1 operator/account check. It does
                # not access the already-held V2 card marker.
                recheck()
                require(scope["read_live_scope"]()==live and authorize()==binding and monotonic()<deadline)
                return observed
            try:
                yield _HeldDesktopV3LocalRecheck(_HELD_LOCAL_V3_SEAL,check)
            finally:
                live_context = False


def stage_reviewed_v3_card_issue(store, profile, accounts, journal, token, *,
                                 negotiate, expected, local_publisher_id, gate, portal_pointer,
                                 paper_removed, floor, pending_scope, read_live_scope, marker,
                                 binding, portal_guard, authorize, deadline, opt_in, reviewed_stage=None):
    """Stage exactly one reviewed prepared card; transport publication is separate."""
    import os
    from hashlib import sha256
    from haos_normal_desktop_issue import _fictional_source
    from portal.haos_offer_expand import _OPT
    from portal.haos_pair_setup import DESKTOP

    if reviewed_stage is None:
        require(os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1")
    else:
        from haos_card_offer import _check_reviewed_stage

        _check_reviewed_stage(reviewed_stage,store=store,profile=profile,token=token,expected=expected,deadline=deadline)
        require(reviewed_stage._attempt.locked())
    require(opt_in==_OPT and paper_removed is True and callable(negotiate) and _fictional_source(profile,DESKTOP))
    scope = dict(floor=floor,pending_scope=pending_scope,read_live_scope=read_live_scope,marker=marker,
                 binding=binding,portal_guard=portal_guard,authorize=authorize,deadline=deadline,opt_in=opt_in)
    from portal.haos_offer_cutover import _bytes

    descriptor = store.root.parent/_DESKTOP_V3_PREPARED
    # A prior denied negotiation may leave only the exact prepared bytes.
    # Read and verify them; never replace a plan or retry a staged mutation.
    index = desktop_v3_prepared_descriptor(store,prepare=not os.path.lexists(descriptor),**scope)
    prepared = _bytes(descriptor)
    require(0<len(prepared)<=3072)
    exact = negotiate(prepared,sha256(index).hexdigest())
    require(type(exact) is PairMarker and exact._pair==marker._pair
            and getattr(exact,"_catalog_v3_predecessor",None)==(
                "desktop",binding,floor.checkpoint,sha256(index).hexdigest()))
    owner = store._desktop_outbox
    owner._fixture_marker = exact.participant("desktop")
    args = dict(scope,marker=exact,expected=expected,local_publisher_id=local_publisher_id,gate=gate,
                portal_pointer=portal_pointer,paper_removed=paper_removed)
    prepared_local = advance_isolated_desktop_v3_local_handoff(store,profile,accounts,journal,token,
                                                              operation="prepare",**args)
    require(prepared_local.phase=="prepared")
    held = advance_isolated_desktop_v3_local_handoff(store,profile,accounts,journal,token,
                                                    operation="resume-local",**args)
    require(held.phase=="profile-held" and held.plan_sha256==prepared_local.plan_sha256)
    proof = IsolatedDesktopPendingV3(floor,binding,index,opt_in)
    result = write_isolated_desktop_v3_pending(store,profile,accounts,journal,token,proof=proof,**args)
    return proof,result


def write_isolated_desktop_v3_pending(store, profile, accounts, journal, token, *, proof, **scope):
    """Commit a private Desktop reservation draft, never send or publish it."""
    import json
    from hashlib import sha256
    from desktop_outbox import _Ticket
    from haos_normal_desktop_issue import _HeldFictionalCard
    from portal.haos_offer_cutover import _bytes
    from portal.haos_shared_reservation import encode_shared_reservation

    marker,authorize,deadline = scope["marker"],scope["authorize"],scope["deadline"]
    require(type(proof) is IsolatedDesktopPendingV3 and proof.floor==scope["floor"]
            and proof.binding==scope["binding"] and proof.opt_in==scope["opt_in"]
            and type(proof.index) is bytes and type(marker) is PairMarker
            and getattr(marker,"_catalog_v3_predecessor",None)==(
                "desktop",proof.binding,proof.floor.checkpoint,sha256(proof.index).hexdigest()))
    owner = store._desktop_outbox
    require(type(proof.index) is bytes and json.loads(proof.index)["pending"]["binding_sha256"]==
            sha256(encode_shared_reservation(scope["pending_scope"])).hexdigest())
    with hold_isolated_desktop_v3_local_recheck(store,profile,accounts,journal,token,**scope) as lease:
        plan = json.loads(_bytes(owner.root.parent/_LOCAL_PREPARED_V3))
        card_id = plan["local_card"]
        original = profile.require("cards",card_id)
        # Use the same minimized card shape as ordinary reviewed issue.
        from geography import valid_polygon

        polygon = original["geo_polygon"]
        if polygon and polygon[0]==polygon[-1]:
            polygon=polygon[:-1]
        card = dict(id=card_id,name=original.get("name") or "",number=original["number"],
                    geo_polygon=valid_polygon(polygon,limit=5000),last_completed=original.get("last_completed") or None,
                    in_folder=False,archived=False,planned=False)
        with store.transaction():
            ticket = owner.active
            require(type(ticket) is _Ticket and card_id not in ticket.ownership and not ticket.changes)
            lease.read(ticket,marker)
            ticket.held_haos_card = _HeldFictionalCard(card,plan["remote_card"],lambda:lease.read(ticket,marker))
            ticket.fixture_followup_card = True
            ticket.ownership[card_id] = "desktop"
            ticket.isolated_v3 = (proof,marker,authorize,lease,deadline)
            store.put("cards",card)
        return dict(status="desktop-pending",last_sequence=11,acknowledged=8)


def _persist_isolated_desktop_v3_assignment(ticket,current,changed):
    """Run only within the existing guarded D20 SQL transaction."""
    import json
    import time
    from hashlib import sha256
    from desktop_outbox import elapsed
    from haos_card_projection import read_reviewed_front

    proof,marker,authorize,lease,deadline = ticket.isolated_v3
    lease.read(ticket,marker)
    card = ticket.held_haos_card.card["id"]
    require(set(changed)=={("cards",card)} and not ticket.retained and ticket.assignment is None
            and ticket.inbound is ticket.delivery is ticket.reservation is None and current["stream_sequence"]==8)
    revision, = ticket.db.execute("SELECT card_revision FROM main.d20_cards WHERE local_id=?",(card,)).fetchone()
    ticket.normal_front = read_reviewed_front(ticket.db,card,revision=revision)
    ticket.shared_group = proof.floor.group
    ticket.assignment = (card,revision,True,None,time.time(),elapsed())
    ticket._persist_assignment(current)
    require(current["stream_sequence"]==11)
    current["catalog_span_index_sha256"] = sha256(proof.index).hexdigest()
    current["card_offer_catalog"] = dict(format=_STORED_PENDING_FORMAT_V3,watermark=8,sha256=proof.floor.prior_digest)


def _finish_isolated_desktop_v3(ticket):
    """Durable local guard then independent finish; nothing sent to Portal."""
    import sqlite3
    from contextlib import closing
    from pathlib import Path
    from desktop_outbox import durable_replace, external_snapshot, registry_hash, domain_hash, journal_head

    proof,marker,authorize,_,deadline = ticket.isolated_v3
    owner = ticket.owner
    require(ticket.phase=="db_committed" and ticket.attempted and not ticket.denied
            and not ticket.db.in_transaction and owner.active is ticket
            and authorize()==proof.binding and monotonic()<deadline)
    paths = tuple((alias,Path(filename).as_uri()+"?mode=ro") for _,alias,filename in
                  ticket.db.execute("PRAGMA database_list") if alias!="temp")
    main, = [path for alias,path in paths if alias=="main"]
    with closing(sqlite3.connect(main,uri=True,isolation_level=None)) as snapshot:
        for alias,path in paths:
            if alias!="main":
                require(alias.isidentifier())
                snapshot.execute(f"ATTACH DATABASE ? AS {alias}",(path,))
        snapshot.execute("PRAGMA query_only=ON")
        snapshot.execute("BEGIN")
        observed,_ = read_isolated_desktop_pending_v3_snapshot(snapshot,proof=proof)
        require(observed==ticket.next and registry_hash(snapshot)==observed["registry_sha256"]
                and domain_hash(snapshot)==observed["domain_sha256"]
                and journal_head(snapshot,observed,owner.contracts)==observed["journal_head_sha256"]
                and external_snapshot(ticket.db)==owner.external and monotonic()<deadline
                and authorize()==proof.binding)
        durable_replace(owner.path,dict(status="committed",state=observed))
        require(owner._fixture_marker("finish",ticket.commit_id,dict(observed)) is True)
        verify_isolated_desktop_pending_v3_guard(snapshot,proof=proof,predecessor=ticket.previous,
            marker=marker,authorize=authorize,deadline=deadline)
    owner.last_verified = ticket.next
    ticket.finished = True
    ticket.phase = "finished"


def _adopted_v3_manifest(proof):
    import json
    from portal.haos_offer_catalog import OfferEntry,catalog_digest

    entry = OfferEntry(**json.loads(proof.index)["pending"]).checked()
    return dict(format="haos-card-offer-catalog-v3-adopted",watermark=11,
                sha256=catalog_digest((*proof.floor.entries,entry),stream_id=proof.floor.stream,watermark=11))


_V3_RECEIPT_SEAL = object()


@dataclass(frozen=True, repr=False)
class _IsolatedV3Receipt:
    seal: object
    proof: IsolatedDesktopPendingV3
    predecessor: dict
    portal_guard: dict
    marker: PairMarker
    authorize: object
    deadline: float
    row: tuple
    credential_id: str
    _pending_recovery_guard: dict | None = None


def _verify_v3_hold_bytes(db,proof):
    import json
    from haos_normal_desktop_issue import _paper_fence
    from portal.haos_pair_setup import DESKTOP

    from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_card_hold_name,_read_card_sidecar
    keys = {"card_id","handoff_id"}
    legacy = _read_card_sidecar(DESKTOP,"paper-handoff.json",keys)
    for i,hold in enumerate(proof.floor.holds):
        exact = dict(card_id=hold.local_card_id,handoff_id=hold.handoff_id)
        require((i!=0 or legacy==exact) and _paper_fence(DESKTOP,hold.local_card_id)
                and _read_card_sidecar(DESKTOP/_PAPER_HOLDS_V1,_card_hold_name(hold.local_card_id),keys)==exact)
    card = json.loads(proof.index)["pending"]["card_id"]
    third = db.execute("SELECT local_id FROM main.d20_cards WHERE card_id=?",(card,)).fetchone()
    require(third is not None and _paper_fence(DESKTOP,third[0])
            and _read_card_sidecar(DESKTOP/_PAPER_HOLDS_V1,_card_hold_name(third[0]),keys)==
                dict(card_id=third[0],handoff_id=card))


def _read_v3_receipt_snapshot(db, view):
    from hashlib import sha256
    import json
    from desktop_outbox import _journal_batch,delivery_config,registry_hash
    from portal.haos_shared_reservation import decode_shared_reservation,_restore_shared_group_offer
    from portal.haos_card_provision import read_card_slot
    from portal.haos_pair_setup import DESKTOP

    current,old = read_isolated_desktop_pending_v3_snapshot(db,proof=view.proof)
    require(view.proof.floor.workspace==DESKTOP/"card-journal"/"workspace")
    slot = read_card_slot(view.proof.floor.workspace.parent,role="desktop",binding=view.proof.binding)
    require(delivery_config(db)==(slot["portal_stream"],slot["witness_key_sha256"]))
    _verify_v3_hold_bytes(db,view.proof)
    card = json.loads(view.proof.index)["pending"]["card_id"]
    raw_scope, = db.execute("SELECT binding FROM main.d20_targeted_recipients WHERE first_sequence=9").fetchone()
    exact_offer = _restore_shared_group_offer(decode_shared_reservation(raw_scope),_journal_batch(db,current,9,11))
    require(sha256(exact_offer).hexdigest()==view.row[3])
    if current!=view.predecessor:
        require(current["card_offer_catalog"]==_adopted_v3_manifest(view.proof)
                and current["guard_revision"]==view.predecessor["guard_revision"]+1
                and current["commit_watermark"]==view.predecessor["commit_watermark"]+1
                and all(current[k]==view.predecessor[k] for k in ("stream_sequence",
                    "domain_sha256","journal_head_sha256","catalog_span_index_sha256","targeted_tail_sha256"))
                and registry_hash(db,exclude_last_receipt_commit=(current["commit_watermark"],
                    current["commit_id"],view.row))==view.predecessor["registry_sha256"])
        row = db.execute("SELECT * FROM main.d21_delivery WHERE first_sequence=9 AND last_sequence=11").fetchone()
        require(row is not None and tuple(row)==view.row)
    return current,old


from contextlib import contextmanager as _contextmanager


@_contextmanager
def _v3_read_connection(owner):
    import sqlite3
    from contextlib import closing
    from pathlib import Path

    paths = tuple((alias,Path(filename).as_uri()+"?mode=ro") for _,alias,filename in
                  owner.db.execute("PRAGMA database_list") if alias!="temp")
    main, = [path for alias,path in paths if alias=="main"]
    with closing(sqlite3.connect(main,uri=True,isolation_level=None)) as snapshot:
        for alias,path in paths:
            if alias!="main":
                require(alias.isidentifier())
                snapshot.execute(f"ATTACH DATABASE ? AS {alias}",(path,))
        snapshot.execute("PRAGMA query_only=ON")
        snapshot.execute("BEGIN")
        yield snapshot


def _v3_receipt_authority(view):
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(view) is _IsolatedV3Receipt and view.seal is _V3_RECEIPT_SEAL
            and view.authorize()==view.proof.binding and monotonic()<view.deadline
            and view.marker._pair["portal"]==_pointer("portal",
                    view.portal_guard if view._pending_recovery_guard is None else view._pending_recovery_guard))


def _verify_v3_receipt_store(owner,view):
    from desktop_outbox import read_guard,verify_sqlite
    from scripts.ltm2_fictional_pair_marker import _pointer

    _v3_receipt_authority(view)
    require(owner.root==view.proof.floor.workspace and view.marker._writer_role=="desktop"
            and owner._fixture_marker is view.marker.participant("desktop"))
    with _v3_read_connection(owner) as db:
        verify_sqlite(db,owner.root,read_snapshot=True)
        current,_ = _read_v3_receipt_snapshot(db,view)
        require(read_guard(owner.path)==dict(status="committed",state=current)
                and _pointer("desktop",current)==view.marker._pair["desktop"]
                and view.marker.participant("desktop")("verify",None,current) is True)
    _v3_receipt_authority(view)
    return current


def _persist_isolated_v3_receipt(ticket,current):
    from uuid import UUID
    from desktop_outbox import canonical,read_guard,registry_hash
    from scripts.ltm2_fictional_pair_marker import _pointer

    view = ticket.isolated_v3_adopt
    _v3_receipt_authority(view)
    require(ticket.phase=="persisting" and ticket.owner.internal and ticket.db.in_transaction
            and ticket.owner.active is ticket and not ticket.denied and not ticket.changes
            and not ticket.retained and ticket.assignment is ticket.delivery is ticket.inbound is None
            and current==ticket.previous==view.predecessor
            and view.marker._pair["desktop"]==_pointer("desktop",current)
            and view.marker._held==("desktop",UUID(ticket.commit_id).hex)
            and read_guard(ticket.owner.path)==dict(status="pending",state=current,next_commit_id=ticket.commit_id))
    ticket.db.execute("INSERT INTO main.d21_delivery VALUES(?,?,?,?,?,?)",view.row)
    mark = current["commit_watermark"]+1
    ticket.db.execute("INSERT INTO main.d20_commits VALUES(?,?,?,?)",
                      (mark,ticket.commit_id,ticket.operation_id,ticket.request_id))
    current.update(guard_revision=current["guard_revision"]+1,commit_watermark=mark,
                   commit_id=ticket.commit_id,registry_sha256=registry_hash(ticket.db),
                   card_offer_catalog=_adopted_v3_manifest(view.proof))
    ticket.db.execute("UPDATE main.d20_state SET body=? WHERE singleton=1",(canonical(current).decode(),))
    _desktop_v3_span_material(ticket.db,view.proof.index,current=current,floor=view.proof.floor,
                              binding=view.proof.binding,opt_in=view.proof.opt_in,adopted=True)


def _finish_isolated_v3_receipt(ticket):
    from desktop_outbox import durable_replace,external_snapshot,registry_hash,domain_hash,journal_head

    view=ticket.isolated_v3_adopt
    owner=ticket.owner
    _v3_receipt_authority(view)
    require(ticket.phase=="db_committed" and ticket.attempted and not ticket.denied and not owner.db.in_transaction)
    with _v3_read_connection(owner) as db:
        current,_ = _read_v3_receipt_snapshot(db,view)
        require(current==ticket.next and registry_hash(db)==current["registry_sha256"]
                and domain_hash(db)==current["domain_sha256"]
                and journal_head(db,current,owner.contracts)==current["journal_head_sha256"]
                and external_snapshot(owner.db)==owner.external)
    durable_replace(owner.path,dict(status="committed",state=ticket.next))
    require(owner._fixture_marker("finish",ticket.commit_id,dict(ticket.next)) is True)
    require(owner.verify()==ticket.next)
    ticket.finished = True
    ticket.phase = "finished"


def prepare_isolated_desktop_v3_receipt(*, proof, predecessor, portal_guard, marker, authorize, deadline,
        credential_id, witness_key, request, response, receipt, offer, _reopened_state=None, _cold_descendant=None,
        _pending_recovery_guard=None):
    """Authenticate one received receipt against the new independently current pair."""
    import hmac
    import json
    from hashlib import sha256
    from pathlib import Path
    from desktop_outbox import Contracts, canonical, digest, _delivery_ack
    from distrikt.app.haos_shared_group_sender import shared_group_request
    from portal.haos_card_provision import read_card_slot
    from portal.haos_offer_expand import _OPT
    from portal.haos_shared_reservation import decode_shared_group_offer,encode_shared_reservation
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(proof) is IsolatedDesktopPendingV3 and proof.opt_in==_OPT and
            type(proof.floor) is DesktopCatalogExpansionFloor and proof.floor.seal is _EXPANSION_FLOOR_SEAL
            and type(proof.binding) is Binding and type(marker) is PairMarker and marker._writer_role=="desktop"
            and marker._held is None and marker._pair is not None and callable(authorize)
            and authorize()==proof.binding and monotonic()<deadline
            and type(receipt) is dict and receipt.keys()=={"proof","signature"}
            and type(request) is type(response) is type(offer) is bytes)
    slot = read_card_slot(proof.floor.workspace.parent,role="desktop",binding=proof.binding)
    require(type(witness_key) is bytes and len(witness_key)==32 and sha256(witness_key).hexdigest()==slot["witness_key_sha256"]
            and portal_guard["state"]["witness_key_sha256"]==slot["witness_key_sha256"])
    actual_desktop,actual_portal = predecessor,portal_guard
    if _reopened_state is not None:
        from desktop_outbox import guard_path,read_guard

        require(_reopened_state != predecessor and _reopened_state["guard_revision"]==predecessor["guard_revision"]+1
                and _reopened_state["card_offer_catalog"]==_adopted_v3_manifest(proof)
                and _reopened_state["commit_watermark"]==predecessor["commit_watermark"]+1)
        actual_desktop = _reopened_state
        if _cold_descendant is not None:
            actual_desktop,actual_portal = _cold_descendant
            require(actual_desktop["guard_revision"]>_reopened_state["guard_revision"]
                    and actual_portal["status"]=="committed"
                    and actual_portal["state"]["watermark"]==11
                    and actual_portal["state"]["revision"]>portal_guard["state"]["revision"])
        if _pending_recovery_guard is not None:
            require(_cold_descendant is None and _pending_recovery_guard["status"]=="committed"
                    and _pending_recovery_guard["state"]["watermark"]==11
                    and _pending_recovery_guard["state"]["revision"]>portal_guard["state"]["revision"])
            actual_portal = _pending_recovery_guard
        require(read_guard(guard_path(proof.floor.workspace))==dict(status="committed",state=actual_desktop))
    else:
        require(_cold_descendant is _pending_recovery_guard is None)
    require(marker._pair=={"desktop":_pointer("desktop",actual_desktop),"portal":_pointer("portal",actual_portal)}
            and predecessor["stream_sequence"]==11 and predecessor["catalog_span_index_sha256"]==sha256(proof.index).hexdigest()
            and predecessor["card_offer_catalog"]==dict(format=_STORED_PENDING_FORMAT_V3,watermark=8,sha256=proof.floor.prior_digest)
            and predecessor["stream_id"]==slot["desktop_stream"]
            and portal_guard["status"]=="committed" and portal_guard["state"]["watermark"]==11
            and portal_guard["state"]["desktop_stream"]==slot["desktop_stream"]
            and portal_guard["state"]["portal_stream"]==slot["portal_stream"])
    checkpoint = {side:revision for side,revision,_ in proof.floor.checkpoint}
    require(predecessor["guard_revision"]==checkpoint["desktop"]+1
            and portal_guard["state"]["revision"]==checkpoint["portal"]+1)
    group,batch = decode_shared_group_offer(offer,card_pair=proof.binding)
    entry = json.loads(proof.index)["pending"]
    require((group.card_id,group.generation,batch["from_sequence"],batch["to_sequence"])==
            (entry["card_id"],entry["generation"],9,11)
            and sha256(encode_shared_reservation(group)).hexdigest()==entry["binding_sha256"]
            and request==shared_group_request(batch,slot["portal_stream"]))
    b = json.loads(response)
    a = json.loads(request)
    contracts = Contracts(desktop_v2_contract_root())
    require(canonical(b)==response and contracts.sync_response.is_valid(b) and contracts.request.is_valid(a) and
            b["status"]=="committed" and all(b[k]==a[k] for k in ("contract_version","request_id","operation_id","endpoint")))
    ack = b["result"]["ack"]
    _delivery_ack(predecessor,ack,11)
    require(ack["commit_id"]==portal_guard["state"]["commit_id"]
            and b["result"]["state"]["inbound"]==dict(stream_id=slot["desktop_stream"],sequence=11)
            and b["result"]["state"]["outbound"]["stream_id"]==slot["portal_stream"])
    complete = dict(desktop_id=proof.binding.desktop_id,portal_id=proof.binding.portal_id,
        epoch_id=proof.binding.epoch_id,contract_version=proof.binding.contract_version,credential_id=credential_id,
        desktop_pin=proof.binding.desktop_pin,portal_pin=proof.binding.portal_pin,request_sha256=digest(a),
        response_sha256=digest(b),batch_sha256=digest(batch),ack=ack,guard_db_sha256=portal_guard["db_sha256"],
        guard_revision=portal_guard["state"]["revision"],shared_offer_sha256=sha256(offer).hexdigest())
    require(receipt["proof"]==complete and type(receipt["signature"]) is str and
            hmac.compare_digest(hmac.digest(witness_key,canonical(complete),"sha256").hex(),receipt["signature"]))
    row = (11,9,ack["commit_id"],complete["shared_offer_sha256"],canonical(ack).decode(),digest(receipt))
    view = _IsolatedV3Receipt(_V3_RECEIPT_SEAL,proof,predecessor,portal_guard,marker,authorize,deadline,row,
                              credential_id,_pending_recovery_guard)
    if _cold_descendant is None:
        _v3_receipt_authority(view)
    return view


@_contextmanager
def open_isolated_desktop_v3_receipt(view):
    from pathlib import Path
    from store import Store

    _v3_receipt_authority(view)
    store = Store.__new__(Store)
    store._initialize(view.proof.floor.workspace)
    try:
        store._open_sealed_d20(desktop_v2_contract_root(),
                               view.marker.participant("desktop"),isolated_v3_receipt=view)
        yield store
    finally:
        store.close()


class DesktopV3ReceiptHandoff:
    """Process-local custody of an adopted ACK11 view, never a serialized grant."""

    def __init__(self, root):
        from threading import Lock
        from portal.haos_pair_setup import DESKTOP
        from os import environ

        require(root==DESKTOP and environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1")
        self.root, self._lock, self._view = root, Lock(), None
        self._flight, self._progress = Lock(), None

    def _accept(self, view):
        require(type(view) is _IsolatedV3Receipt and view.seal is _V3_RECEIPT_SEAL
                and view.proof.floor.workspace==self.root/"card-journal"/"workspace")
        with self._lock:
            require(self._view is None)
            self._view = view

    def current(self):
        with self._lock:
            return self._view


    @contextmanager
    def flight(self):
        require(self._flight.acquire(blocking=False))
        try:
            yield
        finally:
            self._flight.release()

    def progress(self):
        require(self._flight.locked())
        return self._progress

    def _advance(self,previous,current):
        require(self._flight.locked() and self._progress is previous
                and type(current) is _IsolatedV3Progress and current.seal is _V3_PROGRESS_SEAL
                and current.original is self.current()
                and current.prefix==(previous.prefix+previous.events if previous is not None else ()))
        self._progress = current


def adopt_isolated_desktop_v3_receipt(store,view,*,handoff=None):
    """A receipt-only local commit. No operation resends or exposes the third card."""
    require(view._pending_recovery_guard is None)
    require(handoff is None or type(handoff) is DesktopV3ReceiptHandoff and handoff.current() is None)
    owner = store._desktop_outbox
    require(owner._isolated_v3_receipt is view and owner.verify()==view.predecessor)
    with store.transaction():
        owner.active.isolated_v3_adopt = view
    require(owner.verify()["card_offer_catalog"]==_adopted_v3_manifest(view.proof))
    if handoff is not None:
        handoff._accept(view)
    return {"status":"desktop-adopted","acknowledged":11}


def capture_isolated_adopted_v3_catalog(store,view,*,credential_id):
    """An internal mTLS payload, not public card data or a mount."""
    owner = store._desktop_outbox
    require(owner._isolated_v3_receipt is view and credential_id==view.credential_id
            and view._pending_recovery_guard is None)
    return _capture_v3_catalog(owner,view,credential_id)


def capture_isolated_progress_v3_catalog(store,view,*,credential_id):
    owner = store._desktop_outbox
    _progress_authority(view)
    require(owner._isolated_v3_progress is view and credential_id==view.original.credential_id
            and view._pending_recovery_guard is None)
    return _capture_v3_catalog(owner,view.original,credential_id)


def _capture_v3_catalog(owner,view,credential_id):
    import json
    from desktop_outbox import _journal_batch,canonical
    from portal.haos_shared_reservation import decode_shared_reservation,_restore_shared_group_offer

    with owner.lock:
        current = owner.verify()
        require(current["card_offer_catalog"]==_adopted_v3_manifest(view.proof))
        scoped = tuple(owner.db.execute("""SELECT r.first_sequence,r.grant_sequence,r.binding,d.commit_id
            FROM main.d20_targeted_recipients r JOIN main.d21_delivery d ON r.first_sequence=d.first_sequence
                AND r.grant_sequence=d.last_sequence ORDER BY r.first_sequence LIMIT 21"""))
        require(1<=len(scoped)<=20)
        offers = [_restore_shared_group_offer(decode_shared_reservation(raw),
                                              _journal_batch(owner.db,current,first,last)).decode()
                  for first,last,raw,_ in scoped]
        payload = canonical(dict(state=current,offers=offers,commits=[row[3] for row in scoped],
            events=[json.loads(row[0]) for row in owner.db.execute("SELECT body FROM main.d20_events ORDER BY sequence")],
            cards=[list(row) for row in owner.db.execute(
                "SELECT card_id,ownership,card_revision,projection_revision FROM main.d20_cards ORDER BY card_id")],
            directory_admin=[row[0] for row in owner.db.execute("SELECT event_id FROM main.d66_directory_admin ORDER BY event_id")],
            credential_id=credential_id,desktop_pin=view.proof.binding.desktop_pin,portal_pin=view.proof.binding.portal_pin,
            inbound=[],ib_decisions=[],ib_updates={}))
        require(owner.verify()==current)
        return payload


_V3_PROGRESS_SEAL = object()


@dataclass(frozen=True, repr=False)
class _IsolatedV3Progress:
    seal: object
    original: _IsolatedV3Receipt
    prior: dict
    marker: PairMarker
    portal_guard: dict
    authorize: object
    deadline: float
    prefix: tuple
    events: tuple
    request: bytes
    response: bytes
    receipt: bytes
    _pending_recovery_guard: dict | None = None


def prepare_isolated_v3_next_progress(original, *, prior, marker, portal_guard, authorize, deadline,
                                          account_id, request, response, receipt, previous=None):
    """A same-card next suffix, distinct from its historical D21 ACK."""
    import json
    from portal.access_policy import AccessDenied
    from portal.haos_offer_expand import checked_isolated_loan_prefix
    from desktop_outbox import canonical,checked_uuid
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(original) is _IsolatedV3Receipt and original.seal is _V3_RECEIPT_SEAL
            and type(marker) is PairMarker and marker._writer_role=="desktop" and marker._pair is not None
            and callable(authorize) and authorize()==original.proof.binding and monotonic()<deadline
            and portal_guard["status"]=="committed"
            and portal_guard["state"]["watermark"]==original.portal_guard["state"]["watermark"]==11
            and portal_guard["state"]["revision"]>original.portal_guard["state"]["revision"]
            and marker._pair=={"desktop":_pointer("desktop",prior),"portal":_pointer("portal",portal_guard)}
            and prior["card_offer_catalog"]==_adopted_v3_manifest(original.proof))
    require(type(receipt) is dict and receipt.keys()=={"proof","signature"}
            and receipt["proof"]["guard_revision"]==portal_guard["state"]["revision"]
            and receipt["proof"]["guard_db_sha256"]==portal_guard["db_sha256"])
    result = json.loads(response)["result"]
    events = result["batch"]["events"]
    card = json.loads(original.proof.index)["pending"]
    cursor = json.loads(request)["body"]["receive_after"]["sequence"]
    require(type(cursor) is int and 0<=cursor<3 and result["more_available"] is False and events)
    if previous is None:
        require(cursor==0)
        prefix = ()
    else:
        require(type(previous) is _IsolatedV3Progress and previous.seal is _V3_PROGRESS_SEAL
                and previous.original is original
                and prior["guard_revision"]==previous.prior["guard_revision"]+len(previous.events)
                and prior["commit_watermark"]==previous.prior["commit_watermark"]+len(previous.events)
                and portal_guard["state"]["revision"]>previous.portal_guard["state"]["revision"])
        prefix = previous.prefix+previous.events
    require(cursor in (0,len(prefix)))
    if cursor==0 and prefix:
        require(tuple(map(canonical,events[:len(prefix)]))==prefix)
        events = events[len(prefix):]
    require(events)
    try:
        checked_isolated_loan_prefix([*map(json.loads,prefix),*events],
            card_key=(card["card_id"],card["generation"]),account_id=checked_uuid(account_id))
    except (AccessDenied,KeyError,TypeError,ValueError):
        require(False)
    return _IsolatedV3Progress(_V3_PROGRESS_SEAL,original,prior,marker,portal_guard,authorize,deadline,
                              prefix,tuple(map(canonical,events)),request,response,canonical(receipt))


def _progress_authority(view):
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(view) is _IsolatedV3Progress and view.seal is _V3_PROGRESS_SEAL
            and view.authorize()==view.original.proof.binding and monotonic()<view.deadline
            and view.marker._pair["portal"]==_pointer("portal",view.portal_guard if
                            view._pending_recovery_guard is None else view._pending_recovery_guard))


def _verify_v3_progress_snapshot(db,current,view):
    from desktop_outbox import verify_delivery
    from desktop_inbox import high

    _progress_authority(view)
    first = view.prior
    require(current["card_offer_catalog"]==first["card_offer_catalog"]==_adopted_v3_manifest(view.original.proof)
            and all(current[k]==first[k] for k in ("stream_sequence","journal_head_sha256",
                "catalog_span_index_sha256","targeted_tail_sha256")))
    n = high(db)
    offset = len(view.prefix)
    require(offset<=n<=offset+len(view.events) and current["guard_revision"]==first["guard_revision"]+n-offset
            and current["commit_watermark"]==first["commit_watermark"]+n-offset)
    receipt = db.execute("SELECT * FROM d21_delivery WHERE first_sequence=9 AND last_sequence=11").fetchone()
    require(receipt is not None and tuple(receipt)==view.original.row)
    _verify_v3_hold_bytes(db,view.original.proof)
    payloads = tuple(row[0].encode() for row in db.execute("SELECT envelope FROM main.d23_inbox ORDER BY sequence"))
    require(payloads==view.prefix+view.events[:n-offset])
    # The write path's SQL authorizer disallows PRAGMA. Verify the exact
    # material independently of the caller's transaction mode.
    offers,_ = _desktop_v3_span_material(db,view.original.proof.index,current=current,floor=view.original.proof.floor,
        binding=view.original.proof.binding,opt_in=view.original.proof.opt_in,adopted=True)
    return offers


def _verify_v3_progress_store(owner,view):
    from desktop_outbox import read_guard,verify_sqlite
    from scripts.ltm2_fictional_pair_marker import _pointer

    _progress_authority(view)
    require(owner.root==view.original.proof.floor.workspace and view.marker._writer_role=="desktop"
            and owner._fixture_marker is view.marker.participant("desktop"))
    with _v3_read_connection(owner) as db:
        verify_sqlite(db,owner.root,read_snapshot=True)
        current,_ = read_isolated_desktop_pending_v3_snapshot(db,proof=view.original.proof)
        _verify_v3_progress_snapshot(db,current,view)
        require(read_guard(owner.path)==dict(status="committed",state=current)
                and view.marker._pair["desktop"]==_pointer("desktop",current)
                and view.marker.participant("desktop")("verify",None,current) is True)
    return current


def _bind_v3_d23_event(ticket,evidence,event,events):
    from desktop_outbox import canonical
    view = ticket.owner._isolated_v3_progress
    _progress_authority(view)
    import json
    cursor = json.loads(view.request)["body"]["receive_after"]["sequence"]
    wire_events = view.prefix+view.events if cursor==0 else view.events
    require(evidence.poll.request==view.request and evidence.response==view.response
            and canonical(dict(proof=json.loads(evidence.witness),signature=evidence.signature))==view.receipt
            and tuple(map(canonical,events))==wire_events
            and canonical(event) in view.events)
    ticket.isolated_v3_progress = view


def _verify_v3_d23_ticket(ticket):
    import json
    from desktop_outbox import canonical
    from uuid import UUID
    from scripts.ltm2_fictional_pair_marker import _pointer

    view = ticket.isolated_v3_progress
    _progress_authority(view)
    require(ticket.owner._isolated_v3_progress is view and ticket.inbound is not None
            and view.marker._held==("desktop",UUID(ticket.commit_id).hex)
            and view.marker._pair["desktop"]==_pointer("desktop",ticket.previous)
            and canonical(ticket.inbound_result[0]) in view.events)
    target = json.loads(view.original.proof.index)["pending"]["card_id"]
    local, = ticket.db.execute("SELECT local_id FROM d20_cards WHERE card_id=?",(target,)).fetchone()
    require(ticket.inbound_card==local and
            all(module in ("loans","completions","cards") and
                all(json.loads(row[1]).get("card_id" if module!="cards" else "id")==local
                    for row in delta if row is not None)
                for (module,_),delta in ticket.changes.items()))


def _finish_v3_d23_ticket(ticket):
    from desktop_outbox import domain_hash,registry_hash,journal_head,durable_replace,external_snapshot

    owner,view = ticket.owner,ticket.isolated_v3_progress
    _progress_authority(view)
    require(ticket.phase=="db_committed" and ticket.attempted and not ticket.denied and not owner.db.in_transaction)
    with _v3_read_connection(owner) as db:
        current,_ = read_isolated_desktop_pending_v3_snapshot(db,proof=view.original.proof)
        _verify_v3_progress_snapshot(db,current,view)
        require(current==ticket.next and registry_hash(db)==current["registry_sha256"]
                and domain_hash(db)==current["domain_sha256"]
                and journal_head(db,current,owner.contracts)==current["journal_head_sha256"]
                and external_snapshot(owner.db)==owner.external)
    durable_replace(owner.path,dict(status="committed",state=ticket.next))
    require(owner._fixture_marker("finish",ticket.commit_id,dict(ticket.next)) is True)
    require(owner.verify()==ticket.next)
    ticket.finished = True
    ticket.phase = "finished"


@_contextmanager
def open_isolated_desktop_v3_progress(view):
    from pathlib import Path
    from store import Store

    _progress_authority(view)
    store = Store.__new__(Store)
    store._initialize(view.original.proof.floor.workspace)
    try:
        store._open_sealed_d20(desktop_v2_contract_root(),
            view.marker.participant("desktop"),isolated_v3_progress=view)
        yield store
    finally:
        store.close()


_V3_PREVIEW_SEAL = object()


@dataclass(frozen=True,repr=False)
class DesktopV3ReviewedPreview:
    seal: object
    expected: object
    actor: VerifiedDesktopScope
    floor: DesktopCatalogExpansionFloor


def capture_bound_v3_preview(store,*,connection,credential_id,actor,expected,deadline):
    """Read only; consume the Portal proof already negotiated by the scoped opener."""
    import json
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_offer_expand import _OPT

    link,_,cid,authorize,_,marker = store._haos_card_exchange
    require(link is connection and cid==credential_id and type(actor) is VerifiedDesktopScope
            and actor.enabled is True and actor.invitation is None and store._haos_v3_probe_account==actor.account_id
            and (expected.account_id,expected.publisher_id,expected.group_id)==
                (actor.account_id,actor.publisher_id,actor.group_id))
    binding = authorize()
    guard = json.loads(_frame(link,b"P",16384,deadline))
    floor = observe_catalog_expansion_floor(store,marker=marker,binding=binding,portal_guard=guard,
                                            authorize=authorize,deadline=deadline,opt_in=_OPT)
    members = tuple(json.loads(raw)["payload"] for raw, in store.db.execute(
        "SELECT body FROM main.d20_events WHERE sequence IN (1,5)"))
    require(floor.group==expected.group_id and len([member for member in members if
        (member["account_id"],member["publisher_id"],member["group_id"])==
        (actor.account_id,actor.publisher_id,actor.group_id) and member["enabled"] is True])==1)
    return DesktopV3ReviewedPreview(_V3_PREVIEW_SEAL,expected,actor,floor)


def issue_reviewed_v3_catalog_transport(store,profile,accounts,journal,token,*,connection,credential_id,
        witness_key,binding,authorize,deadline,expected,local_publisher_id,gate,portal_pointer,read_live_scope,
        pending_scope,paper_removed,handoff,opt_in,preview=None,reviewed_stage=None):
    """Run one staged issue on the already authorized private card transport."""
    import json
    import os
    from desktop_outbox import _journal_batch,canonical,delivery_config,shared_group_offer
    from distrikt.app.haos_shared_group_sender import shared_group_request
    from portal.card_delivery import MAX_SYNC
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_offer_expand import _OPT,V3_CATALOG_ISSUE
    from portal.haos_shared_reservation import encode_shared_reservation,_restore_shared_group_offer
    from scripts.ltm2_fictional_pair_marker import (
        negotiate_congregation_card_marker,negotiate_isolated_catalog_v3_predecessor,
    )

    require(opt_in==_OPT and paper_removed is True and authorize()==binding and monotonic()<deadline)
    if reviewed_stage is None:
        require(os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
                and type(handoff) is DesktopV3ReceiptHandoff and handoff.current() is None)
    else:
        from haos_card_offer import _check_reviewed_stage
        from portal.haos_offer_expand import owned_catalog_offer_ids

        require(handoff is preview is None and store._haos_card_exchange[0] is connection
                and getattr(store,"_haos_v3_issue_account",None) is None)
        _check_reviewed_stage(reviewed_stage,store=store,profile=profile,token=token,expected=expected,deadline=deadline)
        require((pending_scope.card_id,pending_scope.handover_id)==owned_catalog_offer_ids(
                                                                           reviewed_stage.proposal_sha256)
                and reviewed_stage._attempt.acquire(blocking=False))
    actor = read_live_scope()
    require(type(actor) is VerifiedDesktopScope and actor.enabled and actor.invitation is None
            and (actor.account_id,actor.publisher_id,actor.group_id)==
                (expected.account_id,expected.publisher_id,expected.group_id))
    owner = store._desktop_outbox

    def live_authorize():
        require(authorize()==binding and read_live_scope()==actor and monotonic()<deadline)
        return binding

    opened_account = getattr(store,"_haos_v3_issue_account",None)
    if opened_account is None:
        if reviewed_stage is None:
            connection.sendall(V3_CATALOG_ISSUE)
        _frame(connection,b"U",36,deadline,actor.account_id.encode("ascii"))
        marker = negotiate_congregation_card_marker("desktop",connection,local_journal=owner.verify,
                                                    authorize=live_authorize,deadline=deadline)
    else:
        link,_,credential,bound_authorize,_,marker = store._haos_card_exchange
        require(opened_account==actor.account_id and link is connection and credential==credential_id
                and live_authorize()==bound_authorize()==binding and type(marker) is PairMarker
                and owner._haos_card_marker_observation[0] is marker)
    portal_guard = json.loads(_frame(connection,b"P",16384,deadline))
    owner._fixture_marker = marker.participant("desktop")
    floor = observe_catalog_expansion_floor(store,marker=marker,binding=binding,portal_guard=portal_guard,
        authorize=live_authorize,deadline=deadline,opt_in=_OPT)
    require(preview is None or type(preview) is DesktopV3ReviewedPreview
            and preview.seal is _V3_PREVIEW_SEAL and preview.expected==expected
            and preview.actor==actor and preview.floor==floor)
    if reviewed_stage is not None:
        _frame(connection,b"C",4096,deadline,reviewed_stage._draft)
    current = owner.verify()
    old = (shared_group_offer(owner.db,current,2),shared_group_offer(owner.db,current,6,followup=True))
    approval, = (e for raw, in owner.db.execute("SELECT body FROM main.d20_events WHERE sequence IN (1,5)")
                 if (e:=json.loads(raw))["payload"]["account_id"]==actor.account_id)
    def negotiate(prepared,index_hash):
        for code,raw,size in ((b"D",prepared,3072),(b"T",old[0],MAX_SYNC),(b"T",old[1],MAX_SYNC),
            (b"G",encode_shared_reservation(pending_scope),4096),(b"A",canonical(approval),MAX_SYNC)):
            _frame(connection,code,size,deadline,raw)
        exact = negotiate_isolated_catalog_v3_predecessor("desktop",connection,binding=binding,verified_floor=floor,
            prepared_index_sha256=index_hash,local_journal=owner.verify,authorize=live_authorize,
            deadline=deadline,opt_in=opt_in)
        require(_frame(connection,b"A",1,deadline)==b"1" and live_authorize()==binding)
        return exact

    proof,_ = stage_reviewed_v3_card_issue(store,profile,accounts,journal,token,negotiate=negotiate,
        expected=expected,local_publisher_id=local_publisher_id,gate=gate,portal_pointer=portal_pointer,
        paper_removed=paper_removed,floor=floor,pending_scope=pending_scope,read_live_scope=read_live_scope,
        marker=marker,binding=binding,portal_guard=portal_guard,authorize=live_authorize,deadline=deadline,
        opt_in=opt_in,reviewed_stage=reviewed_stage)
    with _v3_read_connection(owner) as db:
        def read_pending():
            return read_isolated_desktop_pending_v3_snapshot(db,proof=proof)[0]
        committed = read_pending()
        require(live_authorize()==binding)
        _frame(connection,b"Y",1,deadline,b"1")
        successor = negotiate_congregation_card_marker("desktop",connection,local_journal=read_pending,
                                                        authorize=live_authorize,deadline=deadline)
        require(successor._pair["portal"]==marker._pair["portal"])
        batch = _journal_batch(db,committed,9,11)
        offer = _restore_shared_group_offer(pending_scope,batch)
        request = shared_group_request(batch,delivery_config(db)[0])
        snapshot = canonical(dict(state=committed,events=[json.loads(raw) for raw, in
            db.execute("SELECT body FROM main.d20_events ORDER BY sequence")],
            cards=[list(row) for row in db.execute("SELECT card_id,ownership,card_revision,projection_revision FROM main.d20_cards")],
            credential_id=credential_id,desktop_pin=binding.desktop_pin,portal_pin=binding.portal_pin,
            inbound=[],ib_decisions=[],ib_updates={},directory_admin=[row[0] for row in db.execute(
                "SELECT event_id FROM main.d66_directory_admin")],directory_delivery_commit=floor.receipts[1][2],
            membership_delivery_commit=floor.receipts[2][2],followup_delivery_commit=floor.receipts[3][2]))
        for code,raw in ((b"T",offer),(b"O",snapshot),(b"Q",request)):
            _frame(connection,code,MAX_SYNC,deadline,raw)
        response = _frame(connection,b"E",MAX_SYNC,deadline)
        portal_ack = json.loads(_frame(connection,b"P",16384,deadline))
        receipt = json.loads(_frame(connection,b"R",16384,deadline))
        paired = negotiate_congregation_card_marker("desktop",connection,local_journal=read_pending,
                                                     authorize=live_authorize,deadline=deadline)
    store.close()
    view = prepare_isolated_desktop_v3_receipt(proof=proof,predecessor=committed,portal_guard=portal_ack,
        marker=paired,authorize=live_authorize,deadline=deadline,credential_id=credential_id,witness_key=witness_key,
        request=request,response=response,receipt=receipt,offer=offer)
    persist_v3_ack11_reopen_material(view,witness_key=witness_key,request=request,response=response,
                                      receipt=receipt,offer=offer)
    with open_isolated_desktop_v3_receipt(view) as adopted:
        return adopt_isolated_desktop_v3_receipt(adopted,view,handoff=handoff)


def issue_paired_shared_reviewed_catalog_link(store,profile,accounts,journal,token,*, connection,
        credential_id,witness_key,binding,authorize,deadline,local_publishers,gate,portal_pointer,
        card_id,read_live_scope,paper_removed,selection=None):
    """Compose one actual guarded D20 → Portal D21 → Desktop ACK11 shared issue.

    The caller owns the independently paired disposable connection. The stock
    launcher does not mount this writer until shared member settlement exists.
    """
    from dataclasses import replace
    from desktop_outbox import shared_group_offer
    from haos_card_offer import ReviewedCatalogSelection,observe_shared_reviewed_catalog_stage
    from portal.haos_offer_expand import _OPT,owned_catalog_offer_ids
    from portal.haos_shared_reservation import decode_shared_group_offer

    require(paper_removed is True and store._haos_card_exchange[0] is connection
            and store._haos_card_exchange[2]==credential_id and authorize()==binding)
    stage = observe_shared_reviewed_catalog_stage(store,profile,accounts,journal,token,card_id=card_id,
        local_publishers=local_publishers,gate=gate,portal_pointer=portal_pointer,
        deadline=deadline,paper_removed=paper_removed)
    if selection is not None:
        require(type(selection) is ReviewedCatalogSelection and selection==
                ReviewedCatalogSelection(stage.candidate,stage.proposal_sha256,stage.portal_receipt_sha256))
    prior,_ = decode_shared_group_offer(shared_group_offer(store.db,store._desktop_outbox.verify(),
                                                           6,followup=True),card_pair=binding)
    remote_card,handover = owned_catalog_offer_ids(stage.proposal_sha256)
    pending = replace(prior,card_id=remote_card,handover_id=handover)
    require(pending.group_id==stage.candidate.group_id)
    return issue_reviewed_v3_catalog_transport(store,profile,accounts,journal,token,
        connection=connection,credential_id=credential_id,witness_key=witness_key,binding=binding,
        authorize=authorize,deadline=deadline,expected=stage.candidate,local_publisher_id=local_publishers[0],
        gate=gate,portal_pointer=portal_pointer,read_live_scope=read_live_scope,pending_scope=pending,
        paper_removed=True,handoff=None,opt_in=_OPT,reviewed_stage=stage)


def issue_provisioned_v3_catalog(server,root,token,*,publisher_id,expected,paper_removed,preview=None):
    """Disposable controller entry; does not itself expose a browser route.

    An official caller must already have consumed the exact reviewed preview
    permit. Portal independently looks up this same publisher via the live V1
    worker, which must not be held by this card transport.
    """
    import os
    from dataclasses import replace
    from uuid import uuid4
    from desktop_outbox import shared_group_offer
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from distrikt.app.haos_peer_registry import HAOSDesktopPeerRegistry
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from haos_card_offer import CardOfferCandidate,inspect_card_offer
    from haos_normal_desktop_issue import _fictional_source
    from haos_publisher_approvals import DesktopPublisherApprovals
    from portal.haos_offer_expand import _OPT
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_shared_reservation import decode_shared_group_offer
    from portal.haos_version_gate import HAOSVersionGate,VersionPointer

    profile,accounts = server.store,server.accounts
    handoff = getattr(server,"haos_v3_read_handoff",None)
    require(os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
            and os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1"
            and type(handoff) is DesktopV3ReceiptHandoff and handoff.root==root and handoff.current() is None
            and _fictional_source(profile,root) and type(paper_removed) is bool
            and type(expected) is CardOfferCandidate
            and (not paper_removed and preview is None or paper_removed
                 and type(preview) is DesktopV3ReviewedPreview and preview.seal is _V3_PREVIEW_SEAL
                 and preview.expected==expected))
    journal = DesktopPublisherApprovals(root)
    require(inspect_card_offer(profile,accounts,journal,token,card_id=expected.card_id,
                               publisher_id=publisher_id)==expected)
    gate = HAOSVersionGate.load(root,role="desktop")
    with server.portal_probe_lock:
        pointer = read_verified_portal_pointer()
    require(type(pointer) is VersionPointer and pointer.role=="portal")
    account_peer = HAOSDesktopPeerRegistry()
    account_credential = account_peer.transport_credential()
    first = account_peer.binding(account_credential)
    v1 = Binding(*(getattr(first,key) for key in Binding.__dataclass_fields__)).checked()
    desktop_pointer = journal.pointer()

    def exchange(link,*,peers,credential_id,witness_key,deadline):
        def independently_observed_subject():
            with journal.checked_live_card_target(profile,accounts,token,publisher_id=publisher_id,
                    gate=gate,portal_pointer=pointer,deadline=deadline) as (access,recheck):
                require((access.account_id,access.publisher_id,access.group_id)==
                    (expected.account_id,expected.publisher_id,expected.group_id) and access.enabled is True)
                recheck()
            require(journal.pointer()==desktop_pointer and account_peer.transport_credential()==account_credential
                    and account_peer.binding(account_credential)==first)
            return VerifiedDesktopScope(access.account_id,access.publisher_id,access.group_id,
                access.revision,True,v1.portal_id,v1.epoch_id,desktop_pointer,binding=v1)

        initial = independently_observed_subject()

        def subject():
            # Called also inside the guarded local profile/ticket section,
            # which already owns and rechecks its live journal. Do not try
            # to reopen that journal while its slot lock is held.
            require(monotonic()<deadline and account_peer.transport_credential()==account_credential
                    and account_peer.binding(account_credential)==first)
            return initial
        with _open_haos_desktop_card_store(link,peers=peers,credential_id=credential_id,
                deadline=deadline,v3_issue_account=initial.account_id,v3_probe=not paper_removed) as store:
            if not paper_removed:
                return capture_bound_v3_preview(store,connection=link,credential_id=credential_id,actor=initial,
                                                 expected=expected,deadline=deadline)
            _,_,_,authorize,_,_ = store._haos_card_exchange
            binding = authorize()
            current = store._desktop_outbox.verify()
            prior,_ = decode_shared_group_offer(shared_group_offer(store.db,current,6,followup=True),
                                                 card_pair=binding)
            pending = replace(prior,card_id=str(uuid4()),handover_id=str(uuid4()))
            require(pending.group_id==expected.group_id)
            result = issue_reviewed_v3_catalog_transport(store,profile,accounts,journal,token,connection=link,
                credential_id=credential_id,witness_key=witness_key,binding=binding,authorize=authorize,
                deadline=deadline,expected=expected,local_publisher_id=publisher_id,gate=gate,
                portal_pointer=pointer,read_live_scope=subject,pending_scope=pending,paper_removed=True,
                handoff=handoff,opt_in=_OPT,preview=preview)

        require(independently_observed_subject()==initial)
        return result

    return _run_pending_exchange(exchange,deadline=monotonic()+7)


@dataclass(frozen=True, repr=False)
class DesktopReviewedCatalogIssueWorker:
    """Exact paired issue composition; no ordinary launcher arms it yet."""
    server: object
    root: object

    def run(self, token, *, card_id, publisher_id, selected=None, paper_removed=False):
        from dataclasses import replace
        from desktop_outbox import shared_group_offer
        from distrikt.app.haos_card_workspace import _authorize_haos_desktop_card_peer, _open_authorized_card_slot
        from distrikt.app.haos_peer_registry import HAOSDesktopPeerRegistry
        from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
        from haos_card_offer import (ReviewedCatalogSelection, inspect_reviewed_catalog_selection,
                                    observe_reviewed_catalog_stage)
        from haos_publisher_approvals import DesktopPublisherApprovals
        from portal.haos_offer_expand import (OWNED_CATALOG_ISSUE, OWNED_CATALOG_PREVIEW,
                                              _OPT, owned_catalog_offer_ids)
        from portal.haos_pair_setup import DESKTOP
        from portal.haos_peer_transport import read_verified_portal_pointer
        from portal.haos_shared_reservation import decode_shared_group_offer
        from portal.haos_version_gate import HAOSVersionGate, VersionPointer

        require(self.root==DESKTOP and type(paper_removed) is bool and (
            selected is None and not paper_removed or type(selected) is ReviewedCatalogSelection
            and paper_removed and selected.candidate.card_id==card_id))
        profile,accounts = self.server.store,self.server.accounts
        journal = DesktopPublisherApprovals(self.root)
        gate = HAOSVersionGate.load(self.root,role="desktop")
        with self.server.portal_probe_lock:
            pointer = read_verified_portal_pointer()
        require(type(pointer) is VersionPointer and pointer.role=="portal")
        peer = HAOSDesktopPeerRegistry()
        actor_credential = peer.transport_credential()
        actor_pair = peer.binding(actor_credential)
        v1 = Binding(*(getattr(actor_pair,k) for k in Binding.__dataclass_fields__)).checked()
        desktop_pointer = journal.pointer()

        def exchange(link,*,peers,credential_id,witness_key,deadline):
            binding,authorize,deadline = _authorize_haos_desktop_card_peer(
                link,peers=peers,credential_id=credential_id,deadline=deadline)
            link.settimeout(deadline-monotonic())
            link.sendall(OWNED_CATALOG_ISSUE if paper_removed else OWNED_CATALOG_PREVIEW)
            with _open_authorized_card_slot(link,peers=peers,credential_id=credential_id,binding=binding,
                    authorize=authorize,deadline=deadline,v3_issue_account=None) as guarded:
                picked = dict(card_id=card_id,publisher_id=publisher_id,gate=gate,portal_pointer=pointer,
                              deadline=deadline)
                if not paper_removed:
                    return inspect_reviewed_catalog_selection(guarded,profile,accounts,journal,token,**picked)
                stage = observe_reviewed_catalog_stage(guarded,profile,accounts,journal,token,
                                                       paper_removed=True,**picked)
                require(ReviewedCatalogSelection(stage.candidate,stage.proposal_sha256,
                                                 stage.portal_receipt_sha256)==selected)
                with journal.checked_live_card_target(profile,accounts,token,publisher_id=publisher_id,
                         gate=gate,portal_pointer=pointer,deadline=deadline) as (access,recheck):
                    require(access.enabled is True)
                    recheck()
                require(journal.pointer()==desktop_pointer)
                actor = VerifiedDesktopScope(access.account_id,access.publisher_id,access.group_id,access.revision,
                    True,v1.portal_id,v1.epoch_id,desktop_pointer,binding=v1)

                def subject():
                    require(monotonic()<deadline and peer.transport_credential()==actor_credential
                            and peer.binding(actor_credential)==actor_pair)
                    return actor

                prior,_ = decode_shared_group_offer(shared_group_offer(guarded.db,
                    guarded._desktop_outbox.verify(),6,followup=True),card_pair=binding)
                card,handover = owned_catalog_offer_ids(stage.proposal_sha256)
                pending_scope = replace(prior,card_id=card,handover_id=handover)
                return issue_reviewed_v3_catalog_transport(guarded,profile,accounts,journal,token,
                    connection=link,credential_id=credential_id,witness_key=witness_key,binding=binding,
                    authorize=authorize,deadline=deadline,expected=stage.candidate,local_publisher_id=publisher_id,
                    gate=gate,portal_pointer=pointer,read_live_scope=subject,pending_scope=pending_scope,
                    paper_removed=True,handoff=None,opt_in=_OPT,reviewed_stage=stage)

        return _run_pending_exchange(exchange,deadline=monotonic()+7)


    def run_shared(self,token,*,card_id,local_publishers,selection=None,paper_removed=False):
        from distrikt.app.haos_card_workspace import _authorize_haos_desktop_card_peer,_open_authorized_card_slot
        from distrikt.app.haos_peer_registry import HAOSDesktopPeerRegistry
        from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
        from haos_card_offer import ReviewedCatalogSelection,observe_shared_reviewed_catalog_stage
        from haos_publisher_approvals import DesktopPublisherApprovals
        from portal.haos_offer_expand import SHARED_CATALOG_ISSUE,SHARED_CATALOG_PREVIEW
        from portal.haos_pair_setup import DESKTOP
        from portal.haos_peer_transport import read_verified_portal_pointer
        from portal.haos_version_gate import HAOSVersionGate,VersionPointer

        require(self.root==DESKTOP and type(local_publishers) is tuple and len(local_publishers)==2
                and len(set(local_publishers))==2 and type(paper_removed) is bool
                and (type(selection) is ReviewedCatalogSelection if paper_removed else selection is None))
        profile,accounts = self.server.store,self.server.accounts
        journal = DesktopPublisherApprovals(self.root)
        gate = HAOSVersionGate.load(self.root,role="desktop")
        with self.server.portal_probe_lock:
            pointer = read_verified_portal_pointer()
        require(type(pointer) is VersionPointer and pointer.role=="portal")
        peer = HAOSDesktopPeerRegistry()
        account_credential = peer.transport_credential()
        initial = peer.binding(account_credential)
        v1 = Binding(*(getattr(initial,k) for k in Binding.__dataclass_fields__)).checked()
        desktop_pointer = journal.pointer()

        def exchange(link,*,peers,credential_id,witness_key,deadline):
            binding,authorize,deadline = _authorize_haos_desktop_card_peer(
                link,peers=peers,credential_id=credential_id,deadline=deadline)
            if paper_removed:
                with journal.checked_live_card_target(profile,accounts,token,publisher_id=local_publishers[0],
                        gate=gate,portal_pointer=pointer,deadline=deadline) as (access,recheck):
                    require(access.enabled is True)
                    recheck()
                require(journal.pointer()==desktop_pointer)
                actor = VerifiedDesktopScope(access.account_id,access.publisher_id,access.group_id,access.revision,
                    True,v1.portal_id,v1.epoch_id,desktop_pointer,binding=v1)

                def read_actor():
                    require(monotonic()<deadline and peer.transport_credential()==account_credential
                            and peer.binding(account_credential)==initial)
                    return actor

            link.settimeout(deadline-monotonic())
            link.sendall(SHARED_CATALOG_ISSUE if paper_removed else SHARED_CATALOG_PREVIEW)
            with _open_authorized_card_slot(link,peers=peers,credential_id=credential_id,binding=binding,
                   authorize=authorize,deadline=deadline,v3_issue_account=None) as guarded:
                args = dict(card_id=card_id,local_publishers=local_publishers,gate=gate,portal_pointer=pointer,
                            deadline=deadline,paper_removed=paper_removed)
                if not paper_removed:
                    return observe_shared_reviewed_catalog_stage(guarded,profile,accounts,journal,token,
                                                                 readonly=True,**args)
                return issue_paired_shared_reviewed_catalog_link(guarded,profile,accounts,journal,token,
                    connection=link,credential_id=credential_id,witness_key=witness_key,binding=binding,
                    authorize=authorize,read_live_scope=read_actor,selection=selection,**args)

        return _run_pending_exchange(exchange,deadline=monotonic()+7)


def fetch_isolated_v3_progress_evidence(link, *, view, snapshot, request, account_id, credential_id,
                                         authorize, deadline, opt_in, previous=None):
    """One same-card scoped poll. No D23 write until its signed receipt is adopted."""
    import json
    import os
    from desktop_outbox import canonical,guard_path,read_guard
    from portal.access_policy import uuid
    from portal.card_delivery import MAX_SYNC
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_offer_ack_reconcile import V3_CATALOG_PROGRESS
    from portal.haos_offer_expand import _OPT
    from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker

    require(opt_in==_OPT and os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
            and os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1"
            and type(view) is _IsolatedV3Receipt and view.seal is _V3_RECEIPT_SEAL
            and credential_id==view.credential_id and authorize()==view.proof.binding
            and type(snapshot) is bytes and 0<len(snapshot)<=MAX_SYNC and monotonic()<deadline)
    account_id = uuid(account_id)
    card = json.loads(view.proof.index)["pending"]
    contents = json.loads(snapshot)
    require(canonical(contents)==snapshot and contents["credential_id"]==credential_id)

    def current():
        guard = read_guard(guard_path(view.proof.floor.workspace))
        require(guard["status"]=="committed" and guard["state"]==contents["state"]
                and guard["state"]["card_offer_catalog"]==_adopted_v3_manifest(view.proof))
        return guard["state"]

    prior = current()
    link.sendall(V3_CATALOG_PROGRESS)
    _frame(link,b"U",36,deadline,account_id.encode("ascii"))
    negotiate_congregation_card_marker("desktop",link,local_journal=current,authorize=authorize,deadline=deadline)
    for code,raw,limit in ((b"C",uuid(card["card_id"]).encode("ascii"),36),
        (b"G",card["generation"].to_bytes(8,"big"),8),(b"O",snapshot,MAX_SYNC),(b"Q",request,MAX_SYNC)):
        _frame(link,code,limit,deadline,raw)
    response = _frame(link,b"E",MAX_SYNC,deadline)
    guard = json.loads(_frame(link,b"P",16384,deadline))
    receipt = json.loads(_frame(link,b"R",16384,deadline))
    marker = negotiate_congregation_card_marker("desktop",link,local_journal=current,
                                                authorize=authorize,deadline=deadline)
    return prepare_isolated_v3_next_progress(view,prior=prior,marker=marker,portal_guard=guard,
        authorize=authorize,deadline=deadline,account_id=account_id,request=request,response=response,
        receipt=receipt,previous=previous)


def import_isolated_v3_progress_evidence(progress, *, peers, connection, credential_id, witness_key, _recover_prepared=False):
    """Adopt the exact signed suffix locally, without sending any Portal ACK."""
    import json
    from distrikt.app.desktop_inbox import _prepare_committed_portal_poll,adopt_portal_poll

    _progress_authority(progress)
    require(credential_id==progress.original.credential_id)
    with open_isolated_desktop_v3_progress(progress) as store:
        poll = _prepare_committed_portal_poll(store,peers,connection,credential_id,progress.request,
                                             witness_key=witness_key,recheck=progress.authorize)
        if json.loads(progress.request)["body"]["receive_after"]["sequence"]==0:
            if _recover_prepared:
                persist_v3_d23_reopen_material(progress,witness_key=witness_key,_recover_prepared=True)
            else:
                persist_v3_d23_reopen_material(progress,witness_key=witness_key)
        adopted = adopt_portal_poll(poll,progress.response,json.loads(progress.receipt))
        require(adopted is not None and adopted["contiguous_sequence"]==len(progress.prefix)+len(progress.events))
        snapshot = capture_isolated_progress_v3_catalog(store,progress,credential_id=credential_id)
        return adopted,snapshot


_V3_ACK11_REOPEN = ".catalog-v3-desktop-ack11-reopen.json"
_V3_ACK11_REOPEN_DOMAIN = b"ltm-desktop-ack11-reopen-v1\x00"


def persist_v3_ack11_reopen_material(view, *, witness_key, request, response, receipt, offer):
    """Keep bounded wire evidence before local D21 adoption, never a live capability."""
    import hmac
    from hashlib import sha256
    from desktop_outbox import canonical,digest
    from portal.card_delivery import MAX_SYNC
    from portal.haos_card_provision import read_card_slot
    from portal.haos_offer_activation import _stage_owned_bytes
    from portal.haos_offer_cutover import _bytes

    _v3_receipt_authority(view)
    file_root = view.proof.floor.workspace.parent
    slot = read_card_slot(file_root,role="desktop",binding=view.proof.binding)
    require(type(witness_key) is bytes and len(witness_key)==32
            and sha256(witness_key).hexdigest()==slot["witness_key_sha256"]
            and all(type(part) is bytes and 0<len(part)<=MAX_SYNC for part in (request,response,offer))
            and digest(receipt)==view.row[5])
    checked = prepare_isolated_desktop_v3_receipt(proof=view.proof,predecessor=view.predecessor,
        portal_guard=view.portal_guard,marker=view.marker,authorize=view.authorize,deadline=view.deadline,
        credential_id=view.credential_id,witness_key=witness_key,request=request,response=response,
        receipt=receipt,offer=offer)
    require(checked.row==view.row)
    body = dict(format="haos-desktop-ack11-wire-v2",binding=vars(view.proof.binding),
        local_plan_sha256=sha256(_bytes(file_root/_LOCAL_PREPARED_V3)).hexdigest(),
        prepared_sha256=sha256(_bytes(file_root/_DESKTOP_V3_PREPARED)).hexdigest(),
        predecessor=view.predecessor,portal_guard=view.portal_guard,request=request.decode("utf-8"),
        response=response.decode("utf-8"),receipt=receipt,offer=offer.decode("utf-8"))
    raw = canonical(body)
    envelope = canonical(dict(body=body,integrity=hmac.digest(witness_key,_V3_ACK11_REOPEN_DOMAIN+raw,"sha256").hex()))
    require(len(envelope)<=6*MAX_SYNC+32768)
    _stage_owned_bytes(file_root,_V3_ACK11_REOPEN,envelope)
    _v3_receipt_authority(view)


def _rehydrate_v3_ack11_wire(*, binding, marker, authorize, deadline, credential_id, witness_key,
                             descendant=None,pending_recovery_guard=None):
    """Inspect historical bytes; callers must verify the resulting actual store."""
    import hmac
    import json
    import os
    from hashlib import sha256
    from desktop_outbox import canonical,guard_path,read_guard
    from portal.card_delivery import MAX_SYNC
    from portal.haos_card_provision import read_card_slot
    from portal.haos_deployment import _unique
    from portal.haos_offer_catalog import OfferEntry
    from portal.haos_offer_cutover import _bytes
    from portal.haos_offer_expand import HeldCatalogEntry,_OPT
    from portal.haos_pair_setup import DESKTOP
    from portal.haos_shared_reservation import decode_shared_group_offer
    from portal.storage import _private
    from scripts.ltm2_fictional_pair_marker import _pointer

    folder = DESKTOP/"card-journal"
    workspace = folder/"workspace"
    require(type(binding) is Binding and binding.checked().contract_version=="2.0.0"
            and type(marker) is PairMarker and marker._writer_role=="desktop" and marker._held is None
            and authorize()==binding and monotonic()<deadline)
    slot = read_card_slot(folder,role="desktop",binding=binding)
    require(type(witness_key) is bytes and len(witness_key)==32
            and sha256(witness_key).hexdigest()==slot["witness_key_sha256"])
    checkpoint = read_guard(guard_path(workspace))
    require(checkpoint["status"]=="committed" and checkpoint["state"]["stream_sequence"]==11
            and marker._pair["desktop"]==_pointer("desktop",checkpoint["state"])
            and checkpoint["state"]["card_offer_catalog"]["format"]=="haos-card-offer-catalog-v3-adopted")
    leaf = folder/_V3_ACK11_REOPEN
    require(os.path.lexists(leaf))
    _private(leaf)
    maximum = 6*MAX_SYNC+32768
    with os.fdopen(os.open(leaf,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as source:
        raw = source.read(maximum+1)
    require(0<len(raw)<=maximum)
    try:
        envelope = json.loads(raw,object_pairs_hook=_unique)
    except (ValueError,UnicodeError):
        require(False)
    require(type(envelope) is dict and set(envelope)=={"body","integrity"} and canonical(envelope)==raw
            and type(envelope["integrity"]) is str
            and hmac.compare_digest(envelope["integrity"],hmac.digest(witness_key,
                _V3_ACK11_REOPEN_DOMAIN+canonical(envelope["body"]),"sha256").hex()))
    body = envelope["body"]
    require(type(body) is dict and set(body)=={"format","binding","prepared_sha256","local_plan_sha256","predecessor",
                 "portal_guard","request","response","receipt","offer"}
            and body["format"]=="haos-desktop-ack11-wire-v2" and body["binding"]==vars(binding)
            and marker._pair["portal"]==_pointer("portal",
                    descendant[1] if descendant is not None else
                    pending_recovery_guard if pending_recovery_guard is not None else body["portal_guard"]))
    raw_prepared = _bytes(folder/_DESKTOP_V3_PREPARED)
    require(sha256(raw_prepared).hexdigest()==body["prepared_sha256"]
            and sha256(_bytes(folder/_LOCAL_PREPARED_V3)).hexdigest()==body["local_plan_sha256"])
    prepared = json.loads(raw_prepared,object_pairs_hook=_unique)
    require(canonical(prepared)==raw_prepared and prepared["format"]=="haos-desktop-prepared-expansion-v3"
            and prepared["pair"]==list(binding.identity()) and prepared["status"]=="prepared-only")
    index_value = prepared["prepared_index"]
    index = canonical(index_value)
    require(sha256(index).hexdigest()==prepared["prepared_index_sha256"])
    offer = body["offer"].encode("utf-8")
    scope,_ = decode_shared_group_offer(offer,card_pair=binding)
    floor = DesktopCatalogExpansionFloor(_EXPANSION_FLOOR_SEAL,workspace,scope.group_id,
        index_value["stream"],index_value["prior_digest"],tuple(map(tuple,prepared["checkpoint"])),
        tuple(OfferEntry(**entry).checked() for entry in prepared["prior_entries"]),
        tuple(HeldCatalogEntry(**hold) for hold in prepared["prior_holds"]),
        tuple(map(tuple,prepared["prior_receipts"])),(9,11))
    proof = IsolatedDesktopPendingV3(floor,binding,index,_OPT)
    view = prepare_isolated_desktop_v3_receipt(proof=proof,predecessor=body["predecessor"],
        portal_guard=body["portal_guard"],marker=marker,authorize=authorize,deadline=deadline,
        credential_id=credential_id,witness_key=witness_key,request=body["request"].encode("utf-8"),
        response=body["response"].encode("utf-8"),receipt=body["receipt"],offer=offer,
        _reopened_state=checkpoint["state"] if descendant is None else descendant[0],
        _cold_descendant=None if descendant is None else (checkpoint["state"],descendant[1]),
        _pending_recovery_guard=pending_recovery_guard)
    return view,checkpoint["state"]


@_contextmanager
def reopen_v3_ack11_from_durable_material(*, binding, marker, authorize, deadline, credential_id, witness_key):
    """Cold reopen at exact witnessed ACK11 only; no pending mutation."""
    view,current = _rehydrate_v3_ack11_wire(binding=binding,marker=marker,authorize=authorize,
        deadline=deadline,credential_id=credential_id,witness_key=witness_key)
    with open_isolated_desktop_v3_receipt(view) as store:
        require(store._desktop_outbox.verify()==current)
        yield store,view


_V3_D23_REOPEN_DOMAIN = b"ltm-desktop-d23-reopen-v1\x00"


def _d23_reopen_filename(sequence):
    require(type(sequence) is int and 1<=sequence<=3)
    return ".catalog-v3-desktop-d23-reopen-"+str(sequence)+".json"


def _verified_d23_reopen_events(body, *, binding, credential_id, witness_key, slot):
    """Validate historical transport bytes, not a fresh poll or authority."""
    import hmac,json
    from desktop_outbox import Contracts,canonical,digest

    require(type(body) is dict and set(body)=={"format","binding","credential_id","prior","portal_guard",
                                              "request","response","receipt"}
            and body["format"]=="haos-desktop-d23-wire-v1" and body["binding"]==vars(binding)
            and body["credential_id"]==credential_id)
    request,response = (json.loads(body[k]) for k in ("request","response"))
    contracts = Contracts(desktop_v2_contract_root())
    require(canonical(request).decode()==body["request"] and canonical(response).decode()==body["response"]
            and contracts.request.is_valid(request) and contracts.sync_response.is_valid(response)
            and request["body"]["receive_after"]==dict(stream_id=slot["portal_stream"],sequence=0)
            and response["status"]=="committed"
            and all(response[k]==request[k] for k in ("contract_version","request_id","operation_id","endpoint")))
    result = response["result"]
    batch,state = result["batch"],result["state"]
    require("ack" not in result and result["more_available"] is False
            and state["guard"]["state"]=="intact"
            and state["outbound"]==dict(stream_id=slot["portal_stream"],sequence=batch["to_sequence"])
            and state["inbound"]==dict(stream_id=slot["desktop_stream"],sequence=11)
            and batch["from_sequence"]==1 and len(batch["events"])==batch["to_sequence"]
            and 1<=len(batch["events"])<=3)
    portal_guard = body["portal_guard"]
    receipt = body["receipt"]
    require(portal_guard["status"]=="committed" and portal_guard["state"]["watermark"]==11
            and type(receipt) is dict and set(receipt)=={"proof","signature"})
    witness = dict(desktop_id=binding.desktop_id,portal_id=binding.portal_id,epoch_id=binding.epoch_id,
        contract_version=binding.contract_version,credential_id=credential_id,desktop_pin=binding.desktop_pin,
        portal_pin=binding.portal_pin,request_sha256=digest(request),response_sha256=digest(response),
        batch_sha256=digest(batch),guard_db_sha256=portal_guard["db_sha256"],
        guard_revision=portal_guard["state"]["revision"])
    require(receipt["proof"]==witness and type(receipt["signature"]) is str
            and hmac.compare_digest(hmac.digest(witness_key,canonical(witness),"sha256").hex(),receipt["signature"]))
    return batch["events"]


def persist_v3_d23_reopen_material(view, *, witness_key, _recover_prepared=False):
    """Append one exact full-prefix wire receipt before D23 adopts its sole new event."""
    import hmac,json
    from hashlib import sha256
    from desktop_outbox import canonical
    from portal.card_delivery import MAX_SYNC
    from portal.haos_card_provision import read_card_slot
    from portal.haos_offer_activation import _stage_owned_bytes

    _progress_authority(view)
    folder = view.original.proof.floor.workspace.parent
    binding = view.original.proof.binding
    credential_id = view.original.credential_id
    slot = read_card_slot(folder,role="desktop",binding=binding)
    require(type(witness_key) is bytes and len(witness_key)==32
            and sha256(witness_key).hexdigest()==slot["witness_key_sha256"] and len(view.events)==1)
    body = dict(format="haos-desktop-d23-wire-v1",binding=vars(binding),credential_id=credential_id,
        prior=view.prior,portal_guard=view.portal_guard,request=view.request.decode(),response=view.response.decode(),
        receipt=json.loads(view.receipt))
    events = _verified_d23_reopen_events(body,binding=binding,credential_id=credential_id,
                                         witness_key=witness_key,slot=slot)
    require(tuple(map(canonical,events))==view.prefix+view.events)
    name = _d23_reopen_filename(len(events))
    if _recover_prepared:
        original,old_raw = _read_d23_reopen_packet(folder/name,witness_key)
        _check_prepared_recovery(original,body,binding=binding,credential_id=credential_id,
                                 witness_key=witness_key,slot=slot)
        body = dict(format="haos-desktop-d23-prepared-recovery-v1",original_sha256=sha256(old_raw).hexdigest(),
                    fresh_wire=body)
        name = _d23_prepared_recovery_filename(len(events))
    raw = canonical(dict(body=body,integrity=hmac.digest(witness_key,_V3_D23_REOPEN_DOMAIN+
                                                      canonical(body),"sha256").hex()))
    require(len(raw)<=4*MAX_SYNC+16384)
    try:
        _stage_owned_bytes(folder,name,raw)
    except FileExistsError:
        # Exact committed replay remains idempotent. Never replace bytes
        # from a distinct request or try to finish a partially written file.
        import os
        from portal.storage import _private

        leaf = folder/name
        _private(leaf)
        with os.fdopen(os.open(leaf,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as source:
            require(source.read(len(raw)+1)==raw)


@_contextmanager
def reopen_v3_d23_from_durable_material(*, binding, marker, authorize, deadline, credential_id, witness_key,
                                        _pending_guard=None,_committed_count=None):
    """Cold recover the whole current committed lane; never import an event."""
    import json,os
    from hashlib import sha256
    from desktop_outbox import canonical,guard_path,read_guard
    from portal.haos_card_provision import read_card_slot
    from portal.haos_offer_expand import checked_isolated_loan_prefix
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import _pointer

    folder = DESKTOP/"card-journal"
    current_guard = read_guard(guard_path(folder/"workspace"))
    current = current_guard["state"]
    require(current_guard["status"]=="committed" and type(marker) is PairMarker
            and marker._writer_role=="desktop" and marker._held is None
            and marker._pair["desktop"]==_pointer("desktop",current) and authorize()==binding and monotonic()<deadline)
    slot = read_card_slot(folder,role="desktop",binding=binding)
    require(type(witness_key) is bytes and len(witness_key)==32
            and sha256(witness_key).hexdigest()==slot["witness_key_sha256"])
    files = tuple(i for i in (1,2,3) if os.path.lexists(folder/_d23_reopen_filename(i)))
    require(files and files==tuple(range(1,len(files)+1)))
    if _pending_guard is None:
        require(_committed_count is None)
    else:
        require(type(_committed_count) is int and 1<=_committed_count<=2
                and len(files) in (_committed_count,_committed_count+1))
        files = files[:_committed_count]
    saved = []
    prefix = ()
    for i in files:
        body,raw = _read_d23_reopen_packet(folder/_d23_reopen_filename(i),witness_key)
        recovered = folder/_d23_prepared_recovery_filename(i)
        if os.path.lexists(recovered):
            replacement,_ = _read_d23_reopen_packet(recovered,witness_key)
            require(set(replacement)=={"format","original_sha256","fresh_wire"}
                    and replacement["format"]=="haos-desktop-d23-prepared-recovery-v1"
                    and replacement["original_sha256"]==sha256(raw).hexdigest())
            _check_prepared_recovery(body,replacement["fresh_wire"],binding=binding,
                credential_id=credential_id,witness_key=witness_key,slot=slot)
            body = replacement["fresh_wire"]
        events = _verified_d23_reopen_events(body,binding=binding,credential_id=credential_id,
                                             witness_key=witness_key,slot=slot)
        layer = tuple(map(canonical,events))
        require(len(layer)==i and layer[:-1]==prefix)
        if saved:
            previous = saved[-1]
            require(body["prior"]["guard_revision"]==previous["prior"]["guard_revision"]+1
                    and body["prior"]["commit_watermark"]==previous["prior"]["commit_watermark"]+1
                    and body["portal_guard"]["state"]["revision"]>previous["portal_guard"]["state"]["revision"])
        saved.append(body)
        prefix = layer
    last = saved[-1]
    if _pending_guard is not None:
        require(_same_portal_claim_checkpoint(last["portal_guard"],_pending_guard)
                and _pending_guard["state"]["revision"]>last["portal_guard"]["state"]["revision"])
    active_portal_guard = last["portal_guard"] if _pending_guard is None else _pending_guard
    require(marker._pair["portal"]==_pointer("portal",active_portal_guard)
            and current["guard_revision"]==last["prior"]["guard_revision"]+1
            and current["commit_watermark"]==last["prior"]["commit_watermark"]+1)
    original,checked_current = _rehydrate_v3_ack11_wire(binding=binding,marker=marker,authorize=authorize,
        deadline=deadline,credential_id=credential_id,witness_key=witness_key,
        descendant=(saved[0]["prior"],active_portal_guard))
    require(checked_current==current)
    card = json.loads(original.proof.index)["pending"]
    decoded = list(map(json.loads,prefix))
    checked_isolated_loan_prefix(decoded,card_key=(card["card_id"],card["generation"]),
                                  account_id=decoded[0]["payload"]["account_id"])
    progress = _IsolatedV3Progress(_V3_PROGRESS_SEAL,original,last["prior"],marker,last["portal_guard"],
                    authorize,deadline,prefix[:-1],prefix[-1:],last["request"].encode(),
                    last["response"].encode(),canonical(last["receipt"]),_pending_guard)
    with open_isolated_desktop_v3_progress(progress) as store:
        require(store._desktop_outbox.verify()==current)
        yield store,original,progress


def _verify_boot_owner_review(store, view):
    """A published card's recovery needs its exact original two-owner review."""
    import json
    from hashlib import sha256
    from desktop_outbox import canonical
    from haos_card_offer import _read_owned_catalog_review,_verify_reciprocal_issuance_review
    from portal.haos_offer_cutover import _bytes

    root = view.proof.floor.workspace.parent.parent
    consent = _read_owned_catalog_review(root,"catalog-issuance-local-consent-v1.json")
    paired = _read_owned_catalog_review(root,"catalog-issuance-paired-review-v1.json")
    require(consent.get("kind")=="haos-desktop-catalog-local-consent-v1"
            and consent.get("role")=="desktop" and consent.get("phase")=="local-review-only"
            and type(paired.get("portal_admin_public")) is str)
    draft = consent["proposal"]
    verified = _verify_reciprocal_issuance_review(canonical(draft),canonical(paired["portal_review"]),
                                                  bytes.fromhex(paired["portal_admin_public"]))
    require(canonical(verified)==canonical(paired) and draft["binding"]==vars(view.proof.binding))
    historic = {side:dict(revision=revision,digest=digest)
                for side,revision,digest in view.proof.floor.checkpoint}
    plan_raw = _bytes(view.proof.floor.workspace.parent/_LOCAL_PREPARED_V3)
    plan = json.loads(plan_raw)
    selected = draft["candidate"]
    card = json.loads(view.proof.index)["pending"]["card_id"]
    local, = store.db.execute("SELECT local_id FROM d20_cards WHERE card_id=?",(card,)).fetchone()
    require(draft["desktop_ack8"]==historic["desktop"] and draft["portal_ack8"]==historic["portal"]
            and (selected["account_id"],selected["publisher_id"],selected["group_id"],selected["card_id"],
                 selected["workspace_revision"])==
                (plan["account"],plan["publisher"],plan["group"],plan["local_card"],plan["profile_revision"])
            and selected["group_id"]==view.proof.floor.group and canonical(plan)==plan_raw
            and plan["remote_card"]==card and plan["local_card"]==local and plan["paper_removed"] is True
            and plan["prepared_index_sha256"]==sha256(view.proof.index).hexdigest())


def has_selected_shared_catalog_publication(root):
    """Find the candidate lane only; never authorizes serving or writing it."""
    import json,os
    from hashlib import sha256
    from desktop_outbox import canonical
    from haos_card_offer import _read_owned_catalog_review
    from portal.haos_offer_cutover import _bytes
    from portal.haos_offer_expand import owned_catalog_offer_ids

    if not os.path.lexists(root/"catalog-shared-group-paired-review-v1.json"):
        return False
    review = _read_owned_catalog_review(root,"catalog-shared-group-paired-review-v1.json")
    if not os.path.lexists(root/"card-journal"/_LOCAL_PREPARED_V3):
        return False
    proposal = review["receipt"]["body"]["proposal"]
    expected = owned_catalog_offer_ids(sha256(canonical(proposal)).hexdigest())
    raw = _bytes(root/"card-journal"/_LOCAL_PREPARED_V3)
    plan = json.loads(raw)
    require(canonical(plan)==raw)
    return (plan["remote_card"],plan["handover_id"])==expected


def _verify_boot_shared_group_review(store, view):
    """Reopen only the exact separately reviewed shared offer and its paper hold."""
    import json
    from hashlib import sha256
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from desktop_outbox import canonical
    from haos_card_offer import _read_owned_catalog_review
    from haos_normal_desktop_issue import _paper_fence
    from portal.haos_offer_cutover import _bytes
    from portal.haos_offer_expand import owned_catalog_offer_ids,verify_shared_group_review_receipt

    workspace = view.proof.floor.workspace
    root = workspace.parent.parent
    consent = _read_owned_catalog_review(root,"catalog-shared-group-review-v1.json")
    paired = _read_owned_catalog_review(root,"catalog-shared-group-paired-review-v1.json")
    require(set(paired)=={"kind","role","phase","receipt","portal_admin_public"}
            and (paired["kind"],paired["role"],paired["phase"])==
                ("haos-desktop-paired-shared-catalog-review-v1","desktop","review-only")
            and type(paired["portal_admin_public"]) is str and len(paired["portal_admin_public"])==64)
    trust = Ed25519PublicKey.from_public_bytes(bytes.fromhex(paired["portal_admin_public"]))
    draft,members,digest = verify_shared_group_review_receipt(paired["receipt"],portal_admin=trust,
                                                              binding=view.proof.binding)
    require(type(consent.get("operator_id")) is str and consent["operator_id"]
            and consent==dict(draft,role="desktop",operator_id=consent["operator_id"]))
    checkpoint = {side:dict(revision=revision,digest=check)
                  for side,revision,check in view.proof.floor.checkpoint}
    require((draft["desktop_ack8"],draft["portal_ack8"])==(checkpoint["desktop"],checkpoint["portal"]))
    plan_raw = _bytes(workspace.parent/_LOCAL_PREPARED_V3)
    plan = json.loads(plan_raw)
    pending = json.loads(view.proof.index)["pending"]
    card,handover = owned_catalog_offer_ids(digest)
    require(canonical(plan)==plan_raw and pending["card_id"]==card and plan["remote_card"]==card)
    require(plan["handover_id"]==handover and plan["paper_removed"] is True)
    require((draft["card_id"],draft["group_id"],draft["workspace_revision"])==
            (plan["local_card"],plan["group"],plan["profile_revision"]))
    require(plan["group"]==view.proof.floor.group)
    require((plan["account"],plan["publisher"]) in {(account,publisher) for account,publisher,_ in members})
    require(plan["prepared_index_sha256"]==sha256(view.proof.index).hexdigest())
    row = store.db.execute("SELECT local_id FROM d20_cards WHERE card_id=?",(card,)).fetchone()
    require(row is not None and tuple(row)==(plan["local_card"],))
    require(_paper_fence(root,plan["local_card"]))
    return draft


def verify_normal_catalog_boot_link(connection, *, binding, authorize, deadline, credential_id, witness_key,
                                    shared=False):
    """Normal role-owned cold validation, not a member or writer lease."""
    import os,json
    from desktop_outbox import canonical,guard_path,read_guard
    from desktop_inbox import high
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_card_startup import CATALOG_BOOT_RECOVERY
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import _pointer,negotiate_congregation_card_marker

    folder = DESKTOP/"card-journal"
    def current():
        guard = read_guard(guard_path(folder/"workspace"))
        require(guard["status"]=="committed" and guard["state"]["stream_sequence"]==11
                and guard["state"]["card_offer_catalog"]["format"]=="haos-card-offer-catalog-v3-adopted")
        return guard["state"]

    current()
    require(authorize()==binding and monotonic()<deadline)
    connection.settimeout(deadline-monotonic())
    connection.sendall(CATALOG_BOOT_RECOVERY)
    marker = negotiate_congregation_card_marker("desktop",connection,local_journal=current,
                                                 authorize=authorize,deadline=deadline)
    raw = _frame(connection,b"P",16384,deadline)
    portal_guard = json.loads(raw)
    require(canonical(portal_guard)==raw and marker._pair["portal"]==_pointer("portal",portal_guard))
    args = dict(binding=binding,marker=marker,authorize=authorize,deadline=deadline,
                credential_id=credential_id,witness_key=witness_key)
    have_progress = any(os.path.lexists(folder/_d23_reopen_filename(i)) for i in (1,2,3))
    require(type(shared) is bool)
    if have_progress:
        with reopen_v3_d23_from_durable_material(**args) as (store,view,progress):
            if shared:
                from portal.haos_offer_expand import _shared_group_review_members

                review = _verify_boot_shared_group_review(store,view)
                original = json.loads((progress.prefix or progress.events)[0])["payload"]
                require((original["account_id"],original["publisher_id"]) in
                        {(account,publisher) for account,publisher,_ in _shared_group_review_members(review)})
            else:
                _verify_boot_owner_review(store,view)
            count = high(store.db)
    else:
        with reopen_v3_ack11_from_durable_material(**args) as (store,view):
            (_verify_boot_shared_group_review if shared else _verify_boot_owner_review)(store,view)
            count = high(store.db)
            require(count==0)
    require(authorize()==binding and monotonic()<deadline)
    return {"status":"verified_read_only","progress":count}


def probe_normal_catalog_boot_recovery():
    """Run once in the ordinary startup probe using the established V2 relay."""
    from distrikt.app.haos_card_workspace import _authorize_haos_desktop_card_peer
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from portal.haos_pair_setup import DESKTOP

    shared = has_selected_shared_catalog_publication(DESKTOP)
    def recover(link,*,peers,credential_id,witness_key,deadline):
        binding,authorize,deadline = _authorize_haos_desktop_card_peer(link,peers=peers,
                                                                credential_id=credential_id,deadline=deadline)
        return verify_normal_catalog_boot_link(link,binding=binding,authorize=authorize,deadline=deadline,
                                                credential_id=credential_id,witness_key=witness_key,shared=shared)

    return _run_pending_exchange(recover,deadline=monotonic()+7)


def discover_shared_catalog_winner_link(link, *, binding, authorize, deadline):
    """One cold, paired discovery of the candidate account/step; no mutation."""
    import json
    from desktop_outbox import canonical,guard_path,read_guard
    from haos_card_offer import _read_owned_catalog_review
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_offer_ack_reconcile import SHARED_CATALOG_WINNER_STATUS
    from portal.haos_offer_expand import _shared_group_review_members
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import _pointer,negotiate_congregation_card_marker

    consent = _read_owned_catalog_review(DESKTOP,"catalog-shared-group-review-v1.json")
    draft = {k:v for k,v in consent.items() if k not in {"role","operator_id"}}
    members = _shared_group_review_members(draft)
    folder = DESKTOP/"card-journal"/"workspace"

    def current():
        guard = read_guard(guard_path(folder))
        require(guard["status"]=="committed" and guard["state"]["stream_sequence"]==11
                and guard["state"]["card_offer_catalog"]["format"]=="haos-card-offer-catalog-v3-adopted")
        return guard["state"]

    require(draft["binding"]==vars(binding) and authorize()==binding and monotonic()<deadline)
    link.settimeout(deadline-monotonic())
    link.sendall(SHARED_CATALOG_WINNER_STATUS)
    marker = negotiate_congregation_card_marker("desktop",link,local_journal=current,
                                              authorize=authorize,deadline=deadline)
    raw = _frame(link,b"W",1024,deadline)
    require(authorize()==binding and marker._pair["desktop"]==_pointer("desktop",current()))
    if raw==b"0":
        return None
    row = json.loads(raw)
    require(type(row) is dict and row.keys()=={"account_id","step"} and canonical(row)==raw
            and row["account_id"] in {member[0] for member in members}
            and type(row["step"]) is int and 1<=row["step"]<=3)
    return row


def next_owned_catalog_settlement_step(*, binding, authorize, witness_key):
    """Choose the single passive D23 poll from the locally committed checkpoint.

    This is scheduling only. The wire settlement still independently verifies
    historical owner review, both live roles and exact event/receipt scope.
    """
    import os
    from hashlib import sha256
    from desktop_outbox import guard_path,read_guard
    from portal.haos_card_provision import read_card_slot
    from portal.haos_pair_setup import DESKTOP

    folder = DESKTOP/"card-journal"
    require(authorize()==binding)
    slot = read_card_slot(folder,role="desktop",binding=binding)
    require(type(witness_key) is bytes and len(witness_key)==32
            and sha256(witness_key).hexdigest()==slot["witness_key_sha256"])
    state = read_guard(guard_path(folder/"workspace"))
    guard = state["state"]
    require(state["status"]=="committed" and guard["stream_sequence"]==11
            and guard["card_offer_catalog"]["format"]=="haos-card-offer-catalog-v3-adopted")
    files = tuple(i for i in (1,2,3) if os.path.lexists(folder/_d23_reopen_filename(i)))
    require(files==tuple(range(1,len(files)+1)))
    count = 0
    if files:
        first,_ = _read_d23_reopen_packet(folder/_d23_reopen_filename(1),witness_key)
        prior = first["prior"]
        count = guard["guard_revision"]-prior["guard_revision"]
        require(count in (len(files),len(files)-1)
                and guard["commit_watermark"]==prior["commit_watermark"]+count)
        for step in files:
            review,_ = _read_d23_reopen_packet(folder/_d23_reopen_filename(step),witness_key)
            require(review["prior"]["guard_revision"]==prior["guard_revision"]+step-1
                    and review["prior"]["commit_watermark"]==prior["commit_watermark"]+step-1)
    require(authorize()==binding and read_guard(guard_path(folder/"workspace"))==state)
    if count==3:
        return None
    return count+1


def poll_next_owned_catalog_settlement(*, deadline):
    """Run the one pending installation-owned receipt poll; no member mutation."""
    from distrikt.app.haos_card_workspace import _authorize_haos_desktop_card_peer
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange

    def poll(link,*,peers,credential_id,witness_key,deadline):
        binding,authorize,deadline = _authorize_haos_desktop_card_peer(
            link,peers=peers,credential_id=credential_id,deadline=deadline)
        step = next_owned_catalog_settlement_step(binding=binding,authorize=authorize,witness_key=witness_key)
        if step is None:
            return None
        return settle_owned_first_claim_link(link,binding=binding,authorize=authorize,peers=peers,
            credential_id=credential_id,witness_key=witness_key,deadline=deadline,step=step)

    return _run_pending_exchange(poll,deadline=deadline)


def settle_owned_first_claim_link(link, *, binding, authorize, peers, credential_id, witness_key, deadline,
                                  step=1,shared_account=None):
    """Settle exactly the next owned or explicitly reviewed shared loan event; never send a member action."""
    import json,os
    from datetime import datetime,timezone
    from uuid import uuid4
    from desktop_outbox import canonical,digest,guard_path,read_guard
    from desktop_inbox import high
    from haos_card_offer import _read_owned_catalog_review
    from portal.card_delivery import MAX_SYNC
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_offer_ack_reconcile import (OWNED_CATALOG_CLAIM_RECEIPT,SHARED_CATALOG_CLAIM_RECEIPT,
                                                  owned_claim_poll_guard)
    from portal.haos_card_provision import read_card_slot
    from hashlib import sha256
    from portal.haos_pair_setup import DESKTOP
    from portal.access_policy import uuid
    from scripts.ltm2_fictional_pair_marker import _pointer,negotiate_congregation_card_marker

    root = DESKTOP
    folder = root/"card-journal"
    verify_review = _verify_boot_owner_review
    if shared_account is not None:
        from portal.haos_offer_expand import _shared_group_review_members

        consent = _read_owned_catalog_review(root,"catalog-shared-group-review-v1.json")
        draft = {k:v for k,v in consent.items() if k not in {"role","operator_id"}}
        account = uuid(shared_account)
        member, = (row for row in _shared_group_review_members(draft) if row[0]==account)
        verify_review = _verify_boot_shared_group_review
    else:
        draft = _read_owned_catalog_review(root,"catalog-issuance-local-consent-v1.json")["proposal"]
        account = uuid(draft["candidate"]["account_id"])
    require(draft["binding"]==vars(binding) and authorize()==binding and type(step) is int and 1<=step<=3
            and not os.path.lexists(folder/_d23_prepared_recovery_filename(step)))
    present = tuple(i for i in (1,2,3) if os.path.lexists(folder/_d23_reopen_filename(i)))
    require(present in (tuple(range(1,step)),tuple(range(1,step+1))))
    slot = read_card_slot(folder,role="desktop",binding=binding)
    require(type(witness_key) is bytes and len(witness_key)==32
            and sha256(witness_key).hexdigest()==slot["witness_key_sha256"])

    def current():
        guard = read_guard(guard_path(folder/"workspace"))
        require(guard["status"]=="committed" and guard["state"]["stream_sequence"]==11
                and guard["state"]["card_offer_catalog"]["format"]=="haos-card-offer-catalog-v3-adopted")
        return guard["state"]

    prior = current()
    original = None
    kind = ("digital.claim","digital.retain","digital.return")[step-1]
    if step>1:
        first,_ = _read_d23_reopen_packet(folder/_d23_reopen_filename(1),witness_key)
        require(prior["guard_revision"]==first["prior"]["guard_revision"]+step-1
                and prior["commit_watermark"]==first["prior"]["commit_watermark"]+step-1)
    prepared_path = folder/_d23_reopen_filename(step)
    if os.path.lexists(prepared_path):
        original,_ = _read_d23_reopen_packet(prepared_path,witness_key)
        require(original.get("prior")==prior)
        events = _verified_d23_reopen_events(original,binding=binding,credential_id=credential_id,
                                             witness_key=witness_key,slot=slot)
        require(len(events)==step and events[-1]["event_type"]==kind
                and events[0]["payload"]["account_id"]==account)
    link.settimeout(deadline-monotonic())
    link.sendall(SHARED_CATALOG_CLAIM_RECEIPT if shared_account is not None else OWNED_CATALOG_CLAIM_RECEIPT)
    _frame(link,b"U",36,deadline,account.encode("ascii"))
    _frame(link,b"N",1,deadline,str(step).encode("ascii"))
    require(_frame(link,b"Y",1,deadline)==b"1")
    marker = negotiate_congregation_card_marker("desktop",link,local_journal=current,
                                               authorize=authorize,deadline=deadline)
    raw = _frame(link,b"P",16384,deadline)
    pending_portal = json.loads(raw)
    require(canonical(pending_portal)==raw and marker._pair["portal"]==_pointer("portal",pending_portal))
    if original is not None:
        require(_same_portal_claim_checkpoint(original["portal_guard"],pending_portal))
    previous = None
    if step==1:
        view,observed = _rehydrate_v3_ack11_wire(binding=binding,marker=marker,authorize=authorize,deadline=deadline,
            credential_id=credential_id,witness_key=witness_key,pending_recovery_guard=pending_portal)
        require(observed==prior)
        with open_isolated_desktop_v3_receipt(view) as store:
            require(high(store.db)==0 and store._desktop_outbox.verify()==prior)
            verify_review(store,view)
            snapshot = _capture_v3_catalog(store._desktop_outbox,view,credential_id)
    else:
        with reopen_v3_d23_from_durable_material(binding=binding,marker=marker,authorize=authorize,deadline=deadline,
                credential_id=credential_id,witness_key=witness_key,_pending_guard=pending_portal,
                _committed_count=step-1) as (store,view,previous):
            require(high(store.db)==step-1 and store._desktop_outbox.verify()==prior)
            verify_review(store,view)
            snapshot = _capture_v3_catalog(store._desktop_outbox,view,credential_id)
    card = json.loads(view.proof.index)["pending"]
    body = dict(receive_after=dict(stream_id=pending_portal["state"]["portal_stream"],sequence=0),max_events=3)
    request = canonical(dict(installation_id=binding.desktop_id,peer_id=binding.portal_id,
                security_epoch_id=binding.epoch_id,contract_version=binding.contract_version,
                endpoint="/v1/sync/exchange",payload_sha256=digest(body),body=body,
                occurred_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                **{name:str(uuid4()) for name in ("request_id","operation_id","idempotency_key")}))
    for tag,data,limit in ((b"C",uuid(card["card_id"]).encode("ascii"),36),
            (b"G",card["generation"].to_bytes(8,"big"),8),(b"O",snapshot,MAX_SYNC),(b"Q",request,MAX_SYNC)):
        _frame(link,tag,limit,deadline,data)
    response = _frame(link,b"E",MAX_SYNC,deadline)
    guard = json.loads(_frame(link,b"P",16384,deadline))
    receipt = json.loads(_frame(link,b"R",16384,deadline))
    marker = negotiate_congregation_card_marker("desktop",link,local_journal=current,
                                               authorize=authorize,deadline=deadline)
    require(owned_claim_poll_guard(pending_portal,guard) and current()==prior)
    progress = prepare_isolated_v3_next_progress(view,prior=prior,marker=marker,portal_guard=guard,
        authorize=authorize,deadline=deadline,account_id=account,request=request,response=response,receipt=receipt,
        previous=previous)
    require(len(progress.prefix)==step-1 and len(progress.events)==1
            and json.loads(progress.events[0])["event_type"]==kind)
    if shared_account is not None:
        claim = json.loads((progress.prefix or progress.events)[0])["payload"]
        require((claim["account_id"],claim["publisher_id"])==member[:2])
    adopted,_ = import_isolated_v3_progress_evidence(progress,peers=peers,connection=link,
        credential_id=credential_id,witness_key=witness_key,_recover_prepared=original is not None)
    return adopted


_FIRST_D23_PREPARED_RECOVERY = ".catalog-v3-desktop-d23-reopen-1-recovery.json"


def _read_d23_reopen_packet(path,witness_key):
    import hmac,json,os
    from desktop_outbox import canonical
    from portal.card_delivery import MAX_SYNC
    from portal.haos_deployment import _unique
    from portal.storage import _private

    maximum = 4*MAX_SYNC+16384
    _private(path)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as source:
        raw = source.read(maximum+1)
    require(0<len(raw)<=maximum)
    try:
        packet = json.loads(raw,object_pairs_hook=_unique)
    except (ValueError,UnicodeError):
        require(False)
    require(type(packet) is dict and set(packet)=={"body","integrity"} and canonical(packet)==raw
            and type(packet["body"]) is dict and type(packet["integrity"]) is str
            and hmac.compare_digest(packet["integrity"],
                hmac.digest(witness_key,_V3_D23_REOPEN_DOMAIN+canonical(packet["body"]),"sha256").hex()))
    return packet["body"],raw


def _same_portal_claim_checkpoint(earlier,later):
    old,new = earlier["state"],later["state"]
    return (earlier["status"]==later["status"]=="committed" and new["revision"]>=old["revision"]
            and {k:v for k,v in old.items() if k not in ("revision","commit_id")}==
                {k:v for k,v in new.items() if k not in ("revision","commit_id")}
            and (later==earlier if new["revision"]==old["revision"] else new["commit_id"]!=old["commit_id"]))


def _d23_prepared_recovery_filename(step):
    return _d23_reopen_filename(step).removesuffix(".json")+"-recovery.json"


def _check_prepared_recovery(original,fresh,*,binding,credential_id,witness_key,slot):
    old = _verified_d23_reopen_events(original,binding=binding,credential_id=credential_id,
                                      witness_key=witness_key,slot=slot)
    new = _verified_d23_reopen_events(fresh,binding=binding,credential_id=credential_id,
                                      witness_key=witness_key,slot=slot)
    require(1<=len(old)<=3 and old==new and tuple(item["event_type"] for item in old)==
            ("digital.claim","digital.retain","digital.return")[:len(old)]
            and original["prior"]==fresh["prior"] and original["request"]!=fresh["request"]
            and _same_portal_claim_checkpoint(original["portal_guard"],fresh["portal_guard"])
            and fresh["portal_guard"]["state"]["revision"]>original["portal_guard"]["state"]["revision"])
