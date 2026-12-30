"""D21 local-only synthetic outbox and guarded receipt adapter.

No network sends or production sync activation. D19's actual
transport binding is required, but is NOT application authorization. This
helper is not called by a shipped transport or browser route.
"""
import json
import hashlib
import hmac
import time
from dataclasses import dataclass

from desktop_outbox import (DesktopOutbox, SyntheticDeliveryEvidence, canonical, digest,
                            delivery_batch, delivery_config, delivery_high, elapsed, journal_batch, require, require_shared_range)

if __package__:
    from .peer_binding import DesktopPeerStore
else:
    from peer_binding import DesktopPeerStore


def read_synthetic_prefix(store, peer_store, connection, credential_id, *, limit=100):
    """Read the initial prefix only until a durable ACK importer exists.

    Do not call authorize_sync with a test replacement: that method must
    remain quarantined. No caller-supplied cursor can skip unsent events.
    """
    require(type(peer_store) is DesktopPeerStore and type(limit) is int and 1 <= limit <= 100)
    outbox = store._desktop_outbox
    require(type(outbox) is DesktopOutbox)
    binding = peer_store.authorize_transport(connection, credential_id)
    with outbox.lock:
        require(outbox.active is None and not outbox.db.in_transaction)
        current = outbox.verify()
        require((current["installation_id"], current["peer_id"],
                 current["security_epoch_id"], current["contract_version"]) ==
                (binding.desktop_id, binding.portal_id, binding.epoch_id, binding.contract_version))
        count = min(limit, current["stream_sequence"])
        require_shared_range(outbox.db, 1, count)
        events = [json.loads(row[0]) for row in outbox.db.execute(
            "SELECT body FROM main.d20_events WHERE sequence<=? ORDER BY sequence", (count,))]
        require(len(events) == count and outbox.verify() == current)
        batch = None
        if events:
            batch = {key: current[key] for key in ("contract_version", "installation_id",
                        "peer_id", "security_epoch_id", "stream_id")}
            batch.update(from_sequence=1, to_sequence=count, events=events)
    # D19 re-reads current credential and the original certificate deadline.
    # This is outside the Store lock and never opens a new connection.
    require(peer_store.authorize_transport(connection, credential_id) == binding)
    return batch

def capture_synthetic_snapshot(store, peer_store, connection, credential_id, *, targeted=None,
                               owned_card_profile=False, pending_owned_card=False, next_targeted_span=False):
    """Out-of-band evidence for a synthetic integration fixture only.

    The caller receives a copy of the exact committed prefix and current
    ownership, never a production restore proof. No Portal imports or I/O.
    """
    require(type(peer_store) is DesktopPeerStore and type(owned_card_profile) is bool
            and type(pending_owned_card) is bool and (not pending_owned_card or owned_card_profile)
            and (not owned_card_profile or type(targeted) is bytes)
            and type(next_targeted_span) is bool
            and (not next_targeted_span or type(targeted) is bytes and not owned_card_profile))
    return _capture_snapshot(store,peer_store,connection,credential_id,targeted=targeted,
        owned_card_profile=owned_card_profile,pending_owned_card=pending_owned_card,
        next_targeted_span=next_targeted_span)


def _capture_snapshot(store, peer_store, connection, credential_id, *, targeted=None, shared_group=None,
                      owned_card_profile=False, pending_owned_card=False, terminal_return=False, shared_member=False,
                      next_targeted_span=False, addressed_release=False, congregation=None, congregation_member=False,
                      renewed_personal_admitted=False, renewed_return_ack=False):
    require(type(renewed_return_ack) is bool and (not renewed_return_ack or renewed_personal_admitted))
    require(type(renewed_personal_admitted) is bool and (not renewed_personal_admitted or
            type(targeted) is bytes and not any((owned_card_profile,pending_owned_card,terminal_return,
                shared_group,shared_member,next_targeted_span,congregation,congregation_member))))
    require(type(terminal_return) is bool and (not terminal_return or (owned_card_profile and not pending_owned_card)))
    require(type(addressed_release) is bool and (not addressed_release or
            ((terminal_return or (renewed_personal_admitted and renewed_return_ack))
             and type(targeted) is bytes and shared_group is None and not next_targeted_span)))
    require(type(shared_member) is bool and (not shared_member or
            (shared_group is not None and terminal_return and not pending_owned_card)))
    require(shared_group is None or (type(shared_group) is bytes and targeted is None
            and owned_card_profile and pending_owned_card != terminal_return))
    require(type(congregation_member) is bool and (not congregation_member or congregation is not None
            and pending_owned_card is False))
    require(congregation is None or (type(congregation) is bytes and targeted is shared_group is None
            and owned_card_profile is True and type(pending_owned_card) is bool
            and not any((terminal_return,shared_member,next_targeted_span,addressed_release))))
    outbox = store._desktop_outbox
    require(type(outbox) is DesktopOutbox)
    binding = peer_store.authorize_transport(connection, credential_id)
    with outbox.lock:
        require(outbox.active is None and not outbox.db.in_transaction)
        current = outbox.verify()
        require((current["installation_id"],current["peer_id"],current["security_epoch_id"],
                 current["contract_version"]) ==
                (binding.desktop_id,binding.portal_id,binding.epoch_id,binding.contract_version))
        group_scope = None
        extended_history = False
        legacy = None
        if congregation is not None:
            from desktop_outbox import _common_append_predecessor,_congregation_journal_offer
            from portal.haos_congregation_member import MAX_COMMON_SEQUENCE
            from portal.haos_congregation_reservation import decode_congregation_offer

            _,common_batch = decode_congregation_offer(congregation)
            common_first,common_last = common_batch["from_sequence"],common_batch["to_sequence"]
            high = delivery_high(outbox.db)
            require((common_first,common_last) in ((2,4),(3,5),(5,7)))
            if common_first == 5:
                require(not congregation_member and (current["stream_sequence"],high) ==
                        (7,4 if pending_owned_card else 7))
                _,_,legacy = _common_append_predecessor(outbox.db,current)
            else:
                require((current["stream_sequence"],high) == ((high+1,high) if congregation_member else
                         (common_last,common_first-1) if pending_owned_card else (high,high))
                        and (pending_owned_card or common_last <= high <= MAX_COMMON_SEQUENCE)
                        and current["stream_sequence"] <= MAX_COMMON_SEQUENCE)
                extended_history = high > common_last
            require(congregation == _congregation_journal_offer(outbox.db,current,common_first,pending=pending_owned_card))
            if not pending_owned_card:
                require(outbox.db.execute("""SELECT 1 FROM main.d21_delivery
                    WHERE first_sequence=? AND last_sequence=? AND batch_sha256=?""",
                    (common_first,common_last,hashlib.sha256(congregation).hexdigest())).fetchone() is not None)
            require_shared_range(outbox.db,1,1)
        elif shared_group is not None:
            from portal.haos_shared_reservation import decode_shared_group_offer, encode_shared_reservation

            from portal.peer_pairing import Binding

            card_pair = Binding(*(getattr(binding,k) for k in Binding.__dataclass_fields__)).checked()
            group_scope,batch = decode_shared_group_offer(shared_group,card_pair=card_pair)
            if pending_owned_card:
                require(outbox.pending_shared_group_batch(card_pair) ==
                        (encode_shared_reservation(group_scope),batch))
            else:
                high = delivery_high(outbox.db)
                if shared_member:
                    require(high == 4 and current["stream_sequence"] == 5)
                else:
                    require(high == current["stream_sequence"] and high in (4,5))
                    extended_history = high == 5
                saved,scope_digest = delivery_batch(outbox.db,current,2,4,None,shared=shared_group)
                require(saved == batch and outbox.db.execute("""SELECT 1 FROM main.d21_delivery
                    WHERE first_sequence=2 AND last_sequence=4 AND batch_sha256=?""",
                    (scope_digest,)).fetchone() is not None)
            require_shared_range(outbox.db,1,1)
        elif targeted is None:
            require_shared_range(outbox.db, 1, current["stream_sequence"])
        elif owned_card_profile:
            from portal.haos_targeted_reservation import decode_targeted_offer

            # One acknowledged D66 account snapshot followed by exactly one
            # targeted grant. Legacy callers retain the first-event-only rule.
            recipient,batch = decode_targeted_offer(targeted)
            require((batch["from_sequence"],batch["to_sequence"],current["stream_sequence"],delivery_high(outbox.db))
                    == (2,4,5 if addressed_release else 4,1 if pending_owned_card else 4))
            delivery_batch(outbox.db,current,2,4,targeted)
            require_shared_range(outbox.db,1,1)
        elif renewed_personal_admitted:
            from portal.haos_targeted_reservation import decode_targeted_offer

            target,batch=decode_targeted_offer(targeted)
            require((batch["from_sequence"],batch["to_sequence"],current["stream_sequence"],
                     delivery_high(outbox.db),target.authorization_revision)==(3,5,5+int(addressed_release),5,3))
            delivery_batch(outbox.db,current,3,5,targeted)
        elif next_targeted_span:
            # Isolated targeted-receipt harness only. A past or partial span
            # never stands in for the one exact next unacknowledged offer.
            from portal.haos_targeted_reservation import decode_targeted_offer

            _,batch = decode_targeted_offer(targeted)
            first,last = batch["from_sequence"],batch["to_sequence"]
            require(first > 1 and first == delivery_high(outbox.db)+1 and last == current["stream_sequence"])
            delivery_batch(outbox.db,current,first,last,targeted)
        else:
            delivery_batch(outbox.db,current,1,current["stream_sequence"],targeted)
        events = [json.loads(row[0]) for row in outbox.db.execute(
            "SELECT body FROM main.d20_events ORDER BY sequence")]
        cards = [list(row) for row in outbox.db.execute(
            "SELECT card_id,ownership,card_revision,projection_revision FROM main.d20_cards ORDER BY card_id")]
        inbound = ([list(r) for r in outbox.db.execute("SELECT sequence,envelope,commit_id FROM main.d23_inbox ORDER BY sequence")]
                   if outbox.db.execute("SELECT 1 FROM sqlite_master WHERE name='d23_inbox'").fetchone() else [])
        from desktop_inbox import ib_enabled
        decisions = ([tuple(row) for row in outbox.db.execute("""
            SELECT d.result_event_id,i.envelope_sha256,d.actor_id FROM main.d66_ib_cases d
            JOIN main.d23_inbox i ON i.sequence=d.sequence WHERE d.result_event_id IS NOT NULL
            ORDER BY d.result_event_id
        """)] if ib_enabled(outbox.db) else [])
        import desktop_ib_sync as ib
        updates = (dict(outbox.db.execute("SELECT event_id,body FROM main.d66_ib_updates"))
                   if ib.enabled(outbox.db) else {})
        from desktop_directory import enabled as directory_enabled
        directory_admin = ([row[0] for row in outbox.db.execute("SELECT event_id FROM main.d66_directory_admin ORDER BY event_id")]
                           if directory_enabled(outbox.db) else [])
        owned = None
        if renewed_personal_admitted:
            ack=outbox.db.execute("SELECT commit_id FROM d21_delivery WHERE first_sequence=3 AND last_sequence=5").fetchone()
            require(ack is not None and not any((decisions,updates))
                    and cards==[[target.card_id,"desktop" if addressed_release else "reserved",
                                 target.card_revision,target.projection_revision]])
            if renewed_return_ack:
                from scripts.ltm2_fictional_a05_exchange import _verify_normal_card_progress
                history=[json.loads(row[1]) for row in inbound]
                require([row[0] for row in inbound]==list(range(1,len(history)+1)))
                projection=batch["events"][1]["payload"]
                actor=(target.account_id,target.publisher_id)
                if addressed_release:
                    from scripts.ltm2_fictional_a05_exchange import verify_normal_card_surrender

                    require(len(history)>=3 and len(events)==6 and events[-1]["event_type"]=="reservation.release")
                    returned,surrender=history[-2:]
                    sequence,_,commit=inbound[-2]
                    accepted_ack=dict(stream_id=returned["stream_id"],security_epoch_id=returned["security_epoch_id"],
                                      contiguous_sequence=sequence,committed_watermark=sequence,commit_id=commit)
                    verify_normal_card_surrender(history,projection,actor=actor,accepted_ack=accepted_ack)
                    seq,_,commit=inbound[-1]
                    release=events[-1]["payload"]
                    require((release["card_id"],release["generation"],release["handover_id"])
                            ==(target.card_id,target.generation,target.handover_id)
                            and release["target"]=="in_box" and release["proof_kind"]=="surrender"
                            and (release["proof_event_id"],release["closing_stream_id"],release["closing_watermark"],
                                 release["closing_commit_id"])==(surrender["event_id"],surrender["stream_id"],seq,commit))
                else:
                    require(len(history)>=2 and history[-1]["event_type"]=="digital.return")
                    _verify_normal_card_progress(history,projection,actor=actor)
                inbound=[]
            else:
                require(not inbound)
            owned={"directory_delivery_commit":ack[0]}
        if owned_card_profile:
            from datetime import datetime, timezone
            if terminal_return:
                from portal.card_delivery import NORMAL_CARD_HISTORY_LIMIT

                require(len(inbound) <= NORMAL_CARD_HISTORY_LIMIT)
                for index,(seq,raw,_) in enumerate(inbound,1):
                    saved = json.loads(raw)
                    kind = saved["event_type"]
                    terminal = len(inbound)-int(addressed_release)
                    # An ordinary poll can repeat after a retain but before a
                    # return. Only the addressed release requires a closed prefix.
                    valid = (kind == "digital.claim" if seq == 1 else
                             kind == "digital.retain" if seq < terminal else
                             (kind == "digital.return" or
                              (not addressed_release and kind == "digital.retain")) if seq == terminal else
                             addressed_release and seq == len(inbound) and kind == "reservation.surrender")
                    require(seq == index and valid
                            and (saved["payload"]["card_id"],saved["payload"]["generation"])
                                == ((group_scope or recipient).card_id,(group_scope or recipient).generation))
                if addressed_release:
                    require(len(inbound)>=3 and len(events)==5 and events[-1]["event_type"]=="reservation.release")
                    seq,raw,commit=inbound[-1]
                    surrender=json.loads(raw)
                    release=events[-1]["payload"]
                    require((release["card_id"],release["generation"],release["handover_id"])
                            ==(recipient.card_id,recipient.generation,recipient.handover_id)
                            and release["target"]=="in_box" and release["proof_kind"]=="surrender"
                            and (release["proof_event_id"],release["closing_stream_id"],release["closing_watermark"],
                                 release["closing_commit_id"])==(surrender["event_id"],surrender["stream_id"],seq,commit))
                # This exchange proves only the outbound prefix. Never send
                # imported Portal loan or completion records back to Portal.
                inbound = []

            if congregation is not None and inbound:
                from portal.haos_congregation_claim_progress import check_common_claim_events

                if legacy is not None:
                    require(len(inbound) in ((1,) if pending_owned_card else (1,2))
                            and inbound[0][0] == 1 and json.loads(inbound[0][1]) == legacy["claim"])
                    inbound = inbound[1:]
                if inbound:
                    require(not pending_owned_card and not congregation_member and len(inbound) == 1)
                    audience,_ = decode_congregation_offer(congregation)
                    seq,raw,_ = inbound[0]
                    claim = json.loads(raw)
                    payload = claim["payload"]
                    require(seq == (2 if legacy else 1) and outbox.db.execute("""SELECT 1 FROM main.d20_accounts
                        WHERE publisher_id=? AND account_id=?""",(payload["publisher_id"],payload["account_id"])).fetchone())
                    check_common_claim_events([claim],audience=audience,account_id=payload["account_id"],
                                              publisher_id=payload["publisher_id"],stream=delivery_config(outbox.db)[0],
                                              sequence=seq)
                inbound = []

            replacement=congregation is not None and common_first==3
            event=events[1 if replacement else 0]
            body = event["payload"]
            admin = [event["event_id"]]
            wanted_accounts = [(body["account_id"],body["publisher_id"])]
            if replacement:
                from desktop_outbox import _new_common_sponsor_prefix

                predecessor,_= _new_common_sponsor_prefix(outbox.db,current)
                admin.append(predecessor["event_id"])
                wanted_accounts.append(tuple(predecessor["payload"][k] for k in ("account_id","publisher_id")))
            if congregation is not None:
                for index,extra in enumerate(events[common_last:],start=common_last+1):
                    extra_body = extra["payload"]
                    require(extra["event_type"] == "authorization.snapshot" and extra["stream_sequence"] == index
                            and extra_body["enabled"] is True and extra_body["role"] == "publisher"
                            and all(extra_body["account_id"] != a and extra_body["publisher_id"] != p
                                    for a,p in wanted_accounts))
                    admin.append(extra["event_id"])
                    wanted_accounts.append((extra_body["account_id"],extra_body["publisher_id"]))
            elif shared_member or extended_history:
                extra = events[-1]
                extra_body = extra["payload"]
                require(extra["event_type"] == "authorization.snapshot" and extra["stream_sequence"] == 5
                        and extra_body["enabled"] is True and extra_body["role"] == "publisher"
                        and (congregation is not None or extra_body["group_id"] == group_scope.group_id)
                        and extra_body["account_id"] != body["account_id"]
                        and extra_body["publisher_id"] != body["publisher_id"])
                admin.append(extra["event_id"])
                wanted_accounts.append((extra_body["account_id"],extra_body["publisher_id"]))
            require(event["event_type"] == "authorization.snapshot" and sorted(directory_admin) == sorted(admin)
                    and body["enabled"] is True and body["role"] == "publisher"
                    and not any((inbound,decisions,updates)))
            if congregation is not None:
                require(len(cards) == (2 if legacy is not None else 1) and all(c[1] == "reserved" for c in cards))
            elif group_scope is None:
                require((body["account_id"],body["publisher_id"],body["group_id"],body["auth_revision"])
                        == (recipient.account_id,recipient.publisher_id,recipient.group_id,recipient.authorization_revision))
            else:
                require(body["group_id"] == group_scope.group_id)
            mappings = [tuple(row) for row in outbox.db.execute(
                "SELECT account_id,publisher_id FROM main.d20_accounts LIMIT ?",(len(wanted_accounts)+1,))]
            require(sorted(mappings) == sorted(wanted_accounts))
            prior = outbox.db.execute("SELECT commit_id FROM main.d21_delivery WHERE first_sequence=? AND last_sequence=?",
                                      (2,2) if replacement else (1,1)).fetchone()
            span = (common_first,common_last) if congregation is not None else (2,4)
            commit = outbox.db.execute("SELECT commit_id FROM main.d21_delivery WHERE first_sequence=? AND last_sequence=?",
                                       span).fetchone()
            require(prior is not None and (commit is None if pending_owned_card else commit is not None))
            now = datetime.now(timezone.utc)
            issued, expires = (datetime.fromisoformat(body[k]) for k in ("issued_at","expires_at"))
            require(issued <= now and issued < expires)
            if not terminal_return and congregation is None:
                require(now < expires)  # First delivery still needs the original live D66 proof.
            # The terminal/normal browser exchange carries an already acknowledged
            # prefix as history. Portal requires a separate current account check.
            owned = {"directory_delivery_commit":(prior if pending_owned_card else commit)[0]}
            if legacy is not None:
                owned["legacy_predecessor"] = legacy
                owned["directory_delivery_commit"] = prior[0]
                if not pending_owned_card:
                    owned["common_delivery_commit"] = commit[0]
            elif congregation is not None and extended_history:
                delivered_members = outbox.db.execute("""SELECT first_sequence,last_sequence,commit_id
                    FROM main.d21_delivery WHERE first_sequence BETWEEN 5 AND ? ORDER BY first_sequence""",(high,)).fetchall()
                require([(a,b) for a,b,_ in delivered_members] == [(n,n) for n in range(5,high+1)])
                owned["common_member_commits"] = [c for _,_,c in delivered_members]
            elif extended_history:
                delivered_member = outbox.db.execute("""SELECT commit_id FROM main.d21_delivery
                    WHERE first_sequence=5 AND last_sequence=5""").fetchone()
                require(delivered_member is not None)
                owned["membership_delivery_commit"] = delivered_member[0]
        require(len(events) == current["stream_sequence"] and outbox.verify() == current)
    require(peer_store.authorize_transport(connection, credential_id) == binding)
    return dict(state=current, events=events, cards=cards, credential_id=credential_id,
                desktop_pin=binding.desktop_pin, portal_pin=binding.portal_pin,
                inbound=inbound, ib_decisions=decisions, ib_updates=updates,directory_admin=directory_admin,
                **(owned or {}))

@dataclass(frozen=True, repr=False)
class _SyntheticAttempt:
    store: object
    peer_store: object
    connection: object
    binding: object
    request: bytes
    wall: float
    mono: float
    window: object
    portal_stream: str
    witness_key: bytes
    targeted: bytes | None
    shared: bytes | None = None
    shared_followup: bool = False
    congregation: bytes | None = None


def read_synthetic_batch(store,peer_store,connection,credential_id,*,limit=100):
    """Only the next unacknowledged contiguous range of the guarded D21 fixture."""
    require(type(peer_store) is DesktopPeerStore and type(limit) is int and 1 <= limit <= 100)
    binding = peer_store.authorize_transport(connection,credential_id)
    outbox = store._desktop_outbox
    require(type(outbox) is DesktopOutbox)
    with outbox.lock:
        current = outbox.verify()
        require((current["installation_id"],current["peer_id"],current["security_epoch_id"],
                 current["contract_version"]) == (binding.desktop_id,binding.portal_id,binding.epoch_id,binding.contract_version))
        first = delivery_high(outbox.db)+1
        last = min(first+limit-1,current["stream_sequence"])
        batch = journal_batch(outbox.db,current,first,last) if first <= last else None
        require(outbox.verify() == current)
    require(peer_store.authorize_transport(connection,credential_id) == binding)
    return batch


def read_targeted_synthetic_offer(store, peer_store, connection, credential_id):
    """Capture a single combined offer from the committed fixture journal.

    As with read_synthetic_batch, this is only an export; the negotiated
    sender must still obtain its separate independent version check and
    verify Portal's durable receipt before marking anything delivered.
    """
    return _read_targeted_offer(store,peer_store,connection,credential_id,acknowledged=False)


def read_acknowledged_targeted_fixture(store, peer_store, connection, credential_id):
    """The first isolated card's live evidence after an exact delivery ACK."""
    return _read_targeted_offer(store,peer_store,connection,credential_id,acknowledged=True)


def read_acknowledged_owned_card_fixture(store, peer_store, connection, credential_id):
    """Read the isolated owned profile's reservation after the D66 and card ACKs."""
    return _read_targeted_offer(store,peer_store,connection,credential_id,
                                acknowledged=True,owned_card_profile=True)


def _read_targeted_offer(store,peer_store,connection,credential_id,*,acknowledged,owned_card_profile=False):
    from desktop_outbox import _targeted_journal_offer, targeted_offer
    from portal.haos_targeted_reservation import decode_targeted_offer

    require(type(peer_store) is DesktopPeerStore)
    outbox = store._desktop_outbox
    require(type(outbox) is DesktopOutbox)
    binding = peer_store.authorize_transport(connection, credential_id)
    with outbox.lock:
        require(outbox.active is None and not outbox.db.in_transaction)
        current = outbox.verify()
        require((current["installation_id"], current["peer_id"],
                 current["security_epoch_id"], current["contract_version"])
                == (binding.desktop_id, binding.portal_id, binding.epoch_id, binding.contract_version))
        if acknowledged:
            first = 2 if owned_card_profile else 1
            require(current["stream_sequence"] == delivery_high(outbox.db) == first+2)
            offer = _targeted_journal_offer(outbox.db,current,first)
            target,_ = decode_targeted_offer(offer)
            row = outbox.db.execute("""SELECT ownership,card_revision,projection_revision FROM main.d20_cards
                WHERE card_id=?""",(target.card_id,)).fetchone()
            require(row is not None and tuple(row) == ("reserved",target.card_revision,target.projection_revision))
        else:
            offer = targeted_offer(outbox.db,current,delivery_high(outbox.db)+1)
        require(outbox.verify() == current)
    require(peer_store.authorize_transport(connection, credential_id) == binding)
    return offer


def prepare_synthetic_exchange(store,peer_store,connection,credential_id,raw,*,witness_key):
    """Capture original local deadline and exact outbound bytes BEFORE send."""
    return _prepare_exchange(store,peer_store,connection,credential_id,raw,witness_key=witness_key)


def prepare_targeted_synthetic_exchange(store,peer_store,connection,credential_id,raw,offer,*,witness_key):
    require(type(offer) is bytes)
    return _prepare_exchange(store,peer_store,connection,credential_id,raw,witness_key=witness_key,targeted=offer)


def _prepare_exchange(store,peer_store,connection,credential_id,raw,*,witness_key,targeted=None):
    require(type(peer_store) is DesktopPeerStore and type(raw) is bytes)
    return _prepare_committed_exchange(store,peer_store,connection,credential_id,raw,
                                       witness_key=witness_key,targeted=targeted)


def _prepare_committed_exchange(store,peer_store,connection,credential_id,raw,*,witness_key,targeted=None,shared=None,shared_followup=False,congregation=None):
    require(type(raw) is bytes and type(shared_followup) is bool
            and (not shared_followup or targeted is None and type(shared) is bytes))
    wall,mono = time.time(),elapsed()
    start = peer_store.clock()
    window = peer_store.deadlines.capture(start,int(start)+60)
    binding = peer_store.authorize_transport(connection,credential_id)
    outbox = store._desktop_outbox
    require(type(outbox) is DesktopOutbox)
    message = json.loads(raw)
    require(canonical(message) == raw and outbox.contracts.request.is_valid(message)
            and message["endpoint"] == "/v1/sync/exchange"
            and message["payload_sha256"] == digest(message["body"]) and "ack" not in message["body"])
    batch = message["body"]["batch"]
    with outbox.lock:
        current = outbox.verify()
        require((message["installation_id"],message["peer_id"],message["security_epoch_id"],message["contract_version"]) ==
                (binding.desktop_id,binding.portal_id,binding.epoch_id,binding.contract_version))
        require(all(message[k] == current[k] for k in ("installation_id","peer_id","security_epoch_id","contract_version")))
        first,last = batch["from_sequence"],batch["to_sequence"]
        saved_batch,delivery_hash = delivery_batch(outbox.db,current,first,last,targeted,shared=shared,shared_followup=shared_followup,
                                                   congregation=congregation)
        require(batch == saved_batch)
        portal_stream,key_hash = delivery_config(outbox.db)
        require(type(witness_key) is bytes and len(witness_key) == 32
                and hashlib.sha256(witness_key).hexdigest() == key_hash
                and message["body"]["receive_after"] == {"stream_id":portal_stream,
                    "sequence":int(congregation is not None and first == 5)})
        high = delivery_high(outbox.db)
        if first == high+1:
            if targeted is not None:
                from desktop_outbox import targeted_offer
                require(targeted == targeted_offer(outbox.db,current,first))
            if shared is not None:
                from desktop_outbox import shared_group_offer
                require(shared == shared_group_offer(outbox.db,current,first,pending=True,followup=shared_followup))
            if congregation is not None:
                from desktop_outbox import _congregation_journal_offer

                require(congregation == _congregation_journal_offer(outbox.db,current,first))
        else:
            require(outbox.db.execute("""SELECT 1 FROM main.d21_delivery
                WHERE first_sequence=? AND last_sequence=? AND batch_sha256=?""",
                (first,last,delivery_hash)).fetchone() is not None)
    peer_store.deadlines.check(window,peer_store.clock())
    return _SyntheticAttempt(store,peer_store,connection,binding,raw,wall,mono,window,portal_stream,witness_key,targeted,shared,shared_followup,congregation)


def accept_synthetic_ack(attempt,response_raw,receipt):
    """Adopt only a correlated response plus separate verified fixture receipt.

    witness is supplied out-of-band by the exclusive synthetic harness after
    reading the actual committed Portal guard and inbox. It is not a wire
    field, not a G41 verifier, and cannot activate a product installation.
    """
    require(type(attempt) is _SyntheticAttempt and type(response_raw) is bytes and type(receipt) is dict and receipt.keys() == {"proof","signature"})
    return _accept_committed_ack(attempt,response_raw,receipt)


def _accept_committed_ack(attempt,response_raw,receipt,*,recheck=None):
    require(type(attempt) is _SyntheticAttempt and type(response_raw) is bytes
            and type(receipt) is dict and receipt.keys() == {"proof","signature"})
    witness,signature = receipt["proof"],receipt["signature"]
    require(type(witness) is dict and type(signature) is str
            and hmac.compare_digest(hmac.digest(attempt.witness_key,canonical(witness),"sha256").hex(),signature))
    store,peers,socket,binding = attempt.store,attempt.peer_store,attempt.connection,attempt.binding
    outbox = store._desktop_outbox
    require(type(outbox) is DesktopOutbox)
    def final_check():
        if recheck is not None:
            recheck()
        peers.deadlines.check(attempt.window,peers.clock())
        require(peers.authorize_transport(socket,binding.credential_id) == binding)
        peers.deadlines.check(attempt.window,peers.clock())
    final_check()
    request,response = json.loads(attempt.request),json.loads(response_raw)
    require(canonical(response) == response_raw and outbox.contracts.sync_response.is_valid(response)
            and response["status"] == "committed"
            and all(response[k] == request[k] for k in ("contract_version","request_id","operation_id","endpoint")))
    batch = request["body"]["batch"]
    ack = response["result"]["ack"]
    require(response["result"]["state"]["outbound"]["stream_id"] == attempt.portal_stream
            and response["result"]["state"]["inbound"]["stream_id"] == batch["stream_id"]
            and response["result"]["state"]["inbound"]["sequence"] >= batch["to_sequence"])
    fields = {"desktop_id","portal_id","epoch_id","contract_version","credential_id",
            "desktop_pin","portal_pin","request_sha256","response_sha256","batch_sha256","ack",
            "guard_db_sha256","guard_revision"}
    if attempt.targeted is not None:
        fields.add("targeted_offer_sha256")
        require(witness.get("targeted_offer_sha256") == hashlib.sha256(attempt.targeted).hexdigest())
    if attempt.shared is not None:
        require(callable(recheck))
        fields.add("shared_offer_sha256")
        require(witness.get("shared_offer_sha256") == hashlib.sha256(attempt.shared).hexdigest())
    if attempt.congregation is not None:
        require(callable(recheck))
        fields.add("congregation_offer_sha256")
        require(witness.get("congregation_offer_sha256") == hashlib.sha256(attempt.congregation).hexdigest())
    require(witness.keys() == fields
            and (witness["desktop_id"],witness["portal_id"],witness["epoch_id"],witness["contract_version"],
                 witness["credential_id"],witness["desktop_pin"],witness["portal_pin"]) ==
                (binding.desktop_id,binding.portal_id,binding.epoch_id,binding.contract_version,
                 binding.credential_id,binding.desktop_pin,binding.portal_pin)
            and witness["request_sha256"] == digest(request) and witness["response_sha256"] == digest(response)
            and witness["batch_sha256"] == digest(batch) and witness["ack"] == ack
            and type(witness["guard_revision"]) is int and witness["guard_revision"] > 0
            and type(witness["guard_db_sha256"]) is str and len(witness["guard_db_sha256"]) == 64
            and all(c in "0123456789abcdef" for c in witness["guard_db_sha256"]))
    evidence = SyntheticDeliveryEvidence(attempt.request,response_raw,canonical(witness),signature,attempt.witness_key,
                                         attempt.wall,attempt.mono,final_check,attempt.targeted,attempt.shared,attempt.shared_followup,
                                         attempt.congregation)
    with store.transaction():
        outbox.stage_delivery(evidence)
    final_check()
    return ack
