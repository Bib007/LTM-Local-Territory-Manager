"""Guarded next-group fixture operations in disposable storage only."""
from dataclasses import dataclass
from hashlib import sha256
import json
from time import monotonic
from uuid import uuid4

from desktop_outbox import (_journal_batch, delivery_high, require, shared_group_offer)
from haos_normal_desktop_issue import (
    _HeldFictionalCard, _PAPER_HOLDS_V1, _card_hold_name, _paper_fence, _read_card_sidecar,
    _snapshot, _write_card_sidecar,
)
from portal.haos_offer_catalog import OfferEntry,read_catalog_entry
from portal.haos_shared_reservation import (decode_shared_group_offer,decode_shared_reservation,
                                          encode_shared_group_offer,encode_shared_reservation)
from scripts.ltm2_fictional_pair_marker import PairMarker


_READY_ACK5_SEAL = object()


@dataclass(frozen=True, repr=False)
class _AvailableAck5:
    seal: object
    marker: PairMarker
    binding: object
    offer_sha256: str
    recheck: object


def accept_isolated_available_ack5(raw, *, store, marker, binding, credential_id, witness_key, authorize, deadline, opt_in):
    """Validate the observed Portal disposition on the current independent pair."""
    import hmac
    from desktop_outbox import canonical
    from portal.haos_card_provision import read_card_slot
    from portal.haos_offer_expand import _OPT
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import _pointer

    owner = store._desktop_outbox
    require(opt_in==_OPT and callable(authorize) and authorize()==binding
            and store.root==DESKTOP/"card-journal"/"workspace" and type(marker) is PairMarker
            and marker._writer_role=="desktop" and marker._pair is not None
            and type(raw) is bytes and 0<len(raw)<=4096)
    slot = read_card_slot(store.root.parent,role="desktop",binding=binding)
    require(type(witness_key) is bytes and len(witness_key)==32 and sha256(witness_key).hexdigest()==slot["witness_key_sha256"])
    original = owner.verify()
    offer = shared_group_offer(owner.db,original,2)
    expected = tuple(owner.db.execute("SELECT first_sequence,last_sequence,commit_id FROM main.d21_delivery ORDER BY first_sequence"))
    require(tuple(row[:2] for row in expected)==((1,1),(2,4),(5,5)))
    pair = {side:pin.copy() for side,pin in marker._pair.items()}
    value = dict(format="haos-ack5-available-predecessor-v1",pair=list(binding.identity()),
                 credential=credential_id,offer_sha256=sha256(offer).hexdigest(),pair_state=pair,
                 commit_ids=[row[2] for row in expected],disposition="digital_ready")
    received = json.loads(raw)
    require(canonical(received)==raw and type(received) is dict and received.keys()=={"proof","signature"}
            and received["proof"]==value and type(received["signature"]) is str
            and hmac.compare_digest(hmac.digest(witness_key,canonical(value),"sha256").hex(),received["signature"]))

    def recheck():
        require(monotonic()<deadline and authorize()==binding and marker._pair==pair
                and owner.verify()==original and pair["desktop"]==_pointer("desktop",original)
                and marker.participant("desktop")("verify",None,original) is True)

    recheck()
    return _AvailableAck5(_READY_ACK5_SEAL,marker,binding,value["offer_sha256"],recheck)


def stage_fictional_next_group(store,profile,accounts,journal,token,*,marker,binding,expected,publisher_id,
                               gate,portal_pointer,deadline,available_predecessor=None):
    """Use actual scoped Desktop stagers without enabling normal group delivery."""
    from dataclasses import replace
    from portal.haos_pair_setup import DESKTOP

    outbox = store._desktop_outbox
    require(type(marker) is PairMarker and marker._writer_role in (None,"desktop")
            and (outbox._fixture_marker is marker.participant("desktop")
                 or getattr(outbox,"_haos_card_marker_observation",None) == (marker,outbox._fixture_marker))
            and journal.root==DESKTOP and monotonic()<deadline)
    before = outbox.verify()
    require(before["stream_sequence"] == delivery_high(outbox.db) == 5
            and marker.participant("desktop")("verify",None,before) is True)
    manifest = before["card_offer_catalog"]
    old_offer = shared_group_offer(outbox.db,before,2)
    first,first_batch = decode_shared_group_offer(old_offer,card_pair=binding)
    first_binding = encode_shared_reservation(first)
    entry = OfferEntry(first.card_id,first.generation,first_batch["from_sequence"],
                       first_batch["to_sequence"],sha256(first_binding).hexdigest())
    require(read_catalog_entry((entry,),stream_id=before["stream_id"],watermark=manifest["watermark"],
        witnessed_digest=manifest["sha256"],card_id=first.card_id,generation=first.generation)==entry)
    keys = {"card_id","handoff_id"}
    legacy_fence = _read_card_sidecar(DESKTOP,"paper-handoff.json",keys)
    first_local, = outbox.db.execute("SELECT local_id FROM main.d20_cards WHERE card_id=?",
                                    (first.card_id,)).fetchone()
    require(legacy_fence is not None and legacy_fence["card_id"]==first_local
            and expected.card_id != first_local and expected.group_id == first.group_id
            and not _paper_fence(DESKTOP,expected.card_id))
    original_loan = store.active_loan(first_local)
    original_card = store.require("cards",first_local)
    if original_loan is None:
        require(type(available_predecessor) is _AvailableAck5 and available_predecessor.seal is _READY_ACK5_SEAL
                and available_predecessor.marker is marker and available_predecessor.binding==binding
                and available_predecessor.offer_sha256==sha256(old_offer).hexdigest()
                and legacy_fence["handoff_id"]==first.card_id and _paper_fence(DESKTOP,first_local)
                and tuple(outbox.db.execute("""SELECT card_id,ownership,card_revision,projection_revision
                    FROM main.d20_cards WHERE local_id=?""",(first_local,)).fetchone())==
                    (first.card_id,"reserved",first.card_revision,first.projection_revision))
        available_predecessor.recheck()
    else:
        require(available_predecessor is None)
    card_id = expected.card_id
    handoff_id = str(uuid4())
    with journal.checked_live_card_target(profile,accounts,token,publisher_id=publisher_id,
            gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (access,verify):
        require((access.group_id,access.account_id,access.publisher_id)==
                    (first.group_id,expected.account_id,expected.publisher_id)
                and profile.revision == expected.workspace_revision)
        verify()
        with profile.transaction():
            original,reviewed = _snapshot(profile,card_id)
            profile.put("cards",dict(original,haos_portal_hold=handoff_id))
            _write_card_sidecar(DESKTOP/_PAPER_HOLDS_V1,_card_hold_name(card_id),
                                {"card_id":card_id,"handoff_id":handoff_id})

        def recheck():
            require(monotonic()<deadline and profile.require("cards",card_id).get("haos_portal_hold")==handoff_id
                    and _paper_fence(DESKTOP,card_id) and _read_card_sidecar(DESKTOP,"paper-handoff.json",keys)==legacy_fence)

        with store.transaction():
            outbox._stage_fixture_held_followup(_HeldFictionalCard(reviewed,handoff_id,recheck),
                                               marker=marker,first_scope=first)
            store.put("cards",reviewed)
        with store.transaction():
            recheck()
            revision = outbox.db.execute("SELECT card_revision FROM main.d20_cards WHERE local_id=?",(card_id,)).fetchone()[0]
            account_revision, = outbox.db.execute("""SELECT json_extract(body,'$.payload.auth_revision')
                FROM main.d20_events WHERE json_extract(body,'$.event_type')='authorization.snapshot'
                AND json_extract(body,'$.payload.account_id')=?""",(access.account_id,)).fetchone()
            outbox.stage_reviewed_haos_assignment(store,replace(expected,workspace_revision=store.revision),
                expected_revision=revision,paper_removed=True,authorization_revision=account_revision,
                shared_group=first.group_id)
    current = outbox.verify()
    require(current["stream_sequence"]==8 and delivery_high(outbox.db)==5
            and current["card_offer_catalog"]==manifest and shared_group_offer(outbox.db,current,2)==old_offer
            and store.require("cards",first_local)==original_card and store.active_loan(first_local)==original_loan)
    raw, = outbox.db.execute("SELECT binding FROM main.d20_targeted_recipients WHERE first_sequence=6 AND grant_sequence=8").fetchone()
    scope = decode_shared_reservation(raw)
    require(scope.card_id!=first.card_id and scope.group_id==first.group_id
            and current["targeted_tail_sha256"]==sha256(raw).hexdigest()
            and marker.participant("desktop")("verify",None,current) is True)
    # It is valid committed Desktop evidence, not an available card or a
    # Portal receipt. The legacy sender/adopter intentionally refuses this span.
    return encode_shared_group_offer(scope,_journal_batch(outbox.db,current,6,8),card_pair=binding)


def capture_fictional_followup_snapshot(store, peers, connection, credential_id, *, marker):
    """The full committed witness prefix; only its acknowledged offer can be read."""
    from desktop_outbox import canonical

    outbox = store._desktop_outbox
    binding = peers.authorize_transport(connection,credential_id)
    with outbox.lock:
        current = outbox.verify()
        require(type(marker) is PairMarker and marker._writer_role in (None,"desktop")
                and (outbox._fixture_marker is marker.participant("desktop")
                 or getattr(outbox,"_haos_card_marker_observation",None) == (marker,outbox._fixture_marker))
                and current["stream_sequence"] == 8 and delivery_high(outbox.db) in (5,8)
                and (current["installation_id"],current["peer_id"],current["security_epoch_id"],current["contract_version"])
                        == (binding.desktop_id,binding.portal_id,binding.epoch_id,binding.contract_version)
                and marker.participant("desktop")("verify",None,current) is True)
        events = [json.loads(row[0]) for row in outbox.db.execute("SELECT body FROM main.d20_events ORDER BY sequence")]
        cards = [list(row) for row in outbox.db.execute(
            "SELECT card_id,ownership,card_revision,projection_revision FROM main.d20_cards ORDER BY card_id")]
        grants = [row[0] for row in outbox.db.execute("SELECT event_id FROM main.d66_directory_admin ORDER BY event_id")]
        offer_ack, = outbox.db.execute("SELECT commit_id FROM main.d21_delivery WHERE first_sequence=2 AND last_sequence=4").fetchone()
        member_ack, = outbox.db.execute("SELECT commit_id FROM main.d21_delivery WHERE first_sequence=5 AND last_sequence=5").fetchone()
        commit = outbox.db.execute("SELECT commit_id FROM main.d21_delivery WHERE first_sequence=6 AND last_sequence=8").fetchone()
        extra = {} if commit is None else {"followup_delivery_commit":commit[0]}
        require(outbox.verify()==current and peers.authorize_transport(connection,credential_id)==binding)
    return canonical(dict(state=current,events=events,cards=cards,credential_id=credential_id,
        desktop_pin=binding.desktop_pin,portal_pin=binding.portal_pin,inbound=[],ib_decisions=[],ib_updates={},
        directory_admin=grants,directory_delivery_commit=offer_ack,membership_delivery_commit=member_ack,**extra))


def open_fictional_acknowledged_group(snapshot, old_offer, pending_offer, *, inbox, live_scope, connection, deadline, second=False):
    from types import SimpleNamespace
    from portal.haos_card_provision import read_card_slot
    from portal.haos_reviewed_browser_read import _ReviewedBrowserRead
    from portal.haos_shared_browser_read import SharedCardIntake, SharedCardSource

    require(type(inbox) is SharedCardIntake and inbox._fixture_followup is True and callable(live_scope))
    initial = live_scope()
    source = SharedCardSource.from_fixture_followup(snapshot,old_offer,pending_offer,registry=inbox.registry,
        binding=inbox.binding,credential_id=inbox.credential_id,slot=read_card_slot(inbox.path.parent,
            role="portal",binding=inbox.binding),scope=initial,acknowledged_only=True,second_acknowledged=second)
    inbox.bind_shared_history(source,connection=connection,read_live_scope=live_scope,deadline=deadline)
    target = SimpleNamespace(card_id=source.group.card_id,generation=source.group.generation,
        card_revision=source.group.card_revision,projection_revision=source.group.projection_revision,
        authorization_revision=source.actor_event["payload"]["auth_revision"])
    return _ReviewedBrowserRead(inbox=inbox,source=source,target=target,connection=connection,read_scope=live_scope,
        deadline=deadline,initial=initial,front=source.batch["events"][1]["payload"]["card"])


def adopt_fictional_next_shared_receipt(store, peers, connection, credential_id, *,
        request, response, offer, receipt, witness_key, inbox, marker, recheck):
    """Adopt only the exact independently observed Portal 6–8 receipt."""
    from distrikt.app.assignment_sync import _prepare_committed_exchange
    from distrikt.app.haos_shared_group_sender import adopt_shared_group_receipt
    from portal.assignment_inbox import _read_guard
    from portal.haos_shared_card_intake import SharedCardIntake
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(inbox) is SharedCardIntake and inbox._fixture_followup
            and type(marker) is PairMarker and marker._writer_role == "desktop")
    outbox = store._desktop_outbox
    with outbox.lock:
        before = outbox.verify()
        mark = _read_guard(inbox.guard)
        proof = receipt["proof"]
        require(delivery_high(outbox.db)==5 and before["stream_sequence"]==8
                and mark["state"]["watermark"]==8 and marker._pair["portal"]==_pointer("portal",mark)
                and proof["guard_db_sha256"]==mark["db_sha256"]
                and proof["guard_revision"]==mark["state"]["revision"]
                and marker.participant("desktop")("verify",None,before) is True)
        attempt = _prepare_committed_exchange(store,peers,connection,credential_id,request,
            witness_key=witness_key,shared=offer,shared_followup=True)
        outbox._fixture_marker = marker.participant("desktop")
        ack = adopt_shared_group_receipt(attempt,response,receipt,marker=marker,recheck=recheck)
        after = outbox.verify()
        require(delivery_high(outbox.db)==ack["contiguous_sequence"]==8
                and after["card_offer_catalog"]["format"]=="haos-card-offer-catalog-fixture-v2"
                and after["domain_sha256"]==before["domain_sha256"]
                and after["journal_head_sha256"]==before["journal_head_sha256"]
                and marker.participant("desktop")("verify",None,after) is True)
        return ack


def read_fictional_catalog_list(readers, session, evidence):
    """One protected list read under one acknowledged catalog guard."""
    from portal.content_transport import ProtectedResult
    from portal.haos_reviewed_browser_read import _ReviewedBrowserRead

    require(type(readers) is tuple and len(readers)==2
            and all(type(r) is _ReviewedBrowserRead for r in readers)
            and evidence.body==b"{}")
    first,second = readers
    base,partner = first._source,second._source
    require(first._inbox is second._inbox and first._connection is second._connection
            and first._initial == second._initial and base._fixture_followup_commit is not None
            and base._fixture_followup_commit == partner._fixture_followup_commit
            and base.snapshot == partner.snapshot and base.actor_event == partner.actor_event
            and base.group.card_id != partner.group.card_id
            and first._inbox._fixture_partner.get() is None)
    allowed = ("cards.available","cards.mine")
    paired,check_first = first._authorize_browser(session,evidence,operations=allowed)
    second_paired,check_second = second._authorize_browser(session,evidence,operations=allowed)
    require(paired == second_paired)
    op = "available" if evidence.operation=="cards.available" else "mine"
    key = "cards" if op=="available" else "assignments"
    fields = ("card_id","generation","card_revision","projection_revision")
    identities = {tuple(getattr(r._target,k) for k in fields) for r in readers}

    def recheck():
        return min(check_first(),check_second())

    def read():
        recheck()
        context = first._inbox._fixture_partner
        require(context.get() is None)
        token = context.set(partner)
        try:
            rows = first._inbox.publisher_card_action(op,connection=first._connection,
                source=base,session=paired,evidence=None,recheck=recheck)[key]
        finally:
            context.reset(token)
        found = [tuple(row[k] for k in fields) for row in rows]
        require(set(found)<=identities and len(found)==len(set(found)))
        if op=="mine":
            require(all(row["loan_type"]=="digital" and row["auth_revision"]==paired.auth_revision for row in rows))
            rows = [dict(row,auth_revision=session.auth_revision) for row in rows]
        return {key:rows}

    result = read()

    def final():
        require(result==read())
        return recheck()

    return ProtectedResult(result,final)
