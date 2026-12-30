"""An isolated proof harness for two individually scoped next-span receipts.

This is not a group-pool runtime or a way to send a real HAOS offer. It only
adopts the existing V2 targeted-receipt format on a synthetic store and its
freshly witnessed paired Portal checkpoint.
"""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import sqlite3

from desktop_outbox import (_targeted_journal_offer, delivery_high, require)
from distrikt.app.assignment_sync import (accept_synthetic_ack,prepare_targeted_synthetic_exchange)
from portal.assignment_inbox import SyntheticInbox, _mark, _read_guard
from portal.haos_targeted_reservation import decode_targeted_offer
from scripts.ltm2_fictional_pair_marker import PairMarker, _pointer


@dataclass(frozen=True, repr=False)
class _NextReceipt:
    proof: object
    marker: PairMarker
    inbox: SyntheticInbox
    before: dict
    previous_card: str
    previous_local_card: str
    previous_desktop_card: dict
    previous_desktop_loan: dict
    previous_portal_loan: tuple
    previous_portal_revision: int
    second_to_sequence: int


def _current_portal(inbox, marker, *, card):
    with closing(sqlite3.connect(inbox.path.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        mark = _read_guard(inbox.guard)
        require(mark == _mark(db) and marker._pair["portal"]==_pointer("portal",mark)
                and marker.participant("portal")("verify",None,mark) is True)
        row = db.execute("SELECT * FROM c64_loans WHERE card_id=? AND active=1",(card,)).fetchall()
        require(len(row)==1)
        db.rollback()
        return mark,tuple(row[0])


def prepare_fictional_next_receipt(store, peers, link, credential_id, raw, offer, *,
                                   witness_key, inbox, marker, previous_span):
    """Match the exact new batch to an earlier ACK and distinct held loan."""
    outbox = store._desktop_outbox
    require(type(inbox) is SyntheticInbox and not inbox._haos_fictional_slot
            and type(marker) is PairMarker and marker._writer_role is None
            and inbox._fixture_marker is marker.participant("portal")
            and outbox._fixture_marker is marker.participant("desktop")
            and type(previous_span) is int and previous_span > 0)
    with outbox.lock:
        before = outbox.verify()
        require(marker.participant("desktop")("verify",None,before) is True)
        first,history = decode_targeted_offer(_targeted_journal_offer(outbox.db,before,previous_span))
        second,next_batch = decode_targeted_offer(offer)
        prior_to = delivery_high(outbox.db)
        require(prior_to == history["to_sequence"] and next_batch["from_sequence"] == prior_to+1
                and next_batch["to_sequence"] == before["stream_sequence"] == prior_to+3
                and outbox.db.execute("""SELECT 1 FROM main.d21_delivery
                    WHERE first_sequence=? AND last_sequence=?""",(previous_span,prior_to)).fetchone() is not None
                and first.card_id != second.card_id
                and (first.desktop_id,first.installation_id,first.epoch_id,first.account_id,first.publisher_id,
                     first.group_id,first.authorization_revision)
                    == (second.desktop_id,second.installation_id,second.epoch_id,second.account_id,second.publisher_id,
                        second.group_id,second.authorization_revision))
        local_id,ownership = outbox.db.execute("SELECT local_id,ownership FROM main.d20_cards WHERE card_id=?",
                                              (first.card_id,)).fetchone()
        require(ownership == "reserved")
        previous_card = store.require("cards",local_id)
        previous_loan = store.active_loan(local_id)
        require(previous_loan is not None)
        mark,other_loan = _current_portal(inbox,marker,card=first.card_id)
        require(mark["state"]["watermark"] == prior_to)
        attempt = prepare_targeted_synthetic_exchange(store,peers,link,credential_id,raw,offer,witness_key=witness_key)
        require(outbox.verify() == before)
        return _NextReceipt(attempt,marker,inbox,before,first.card_id,local_id,previous_card,previous_loan,
                            other_loan,mark["state"]["revision"],next_batch["to_sequence"])


def adopt_fictional_next_receipt(prepared,response,receipt):
    """Use the ordinary receipt adopter on this still-current witnessed span."""
    require(type(prepared) is _NextReceipt)
    attempt = prepared.proof
    outbox = attempt.store._desktop_outbox
    marker = prepared.marker
    with outbox.lock:
        before = outbox.verify()
        require(before == prepared.before and marker.participant("desktop")("verify",None,before) is True)
        mark,portal_loan = _current_portal(prepared.inbox,marker,card=prepared.previous_card)
        require(portal_loan == prepared.previous_portal_loan
                and mark["state"]["watermark"] == prepared.second_to_sequence
                and mark["state"]["revision"] == prepared.previous_portal_revision+1)
        proof = receipt["proof"]
        require(proof["guard_revision"] == mark["state"]["revision"] and proof["guard_db_sha256"] == mark["db_sha256"]
                and proof["targeted_offer_sha256"] == sha256(attempt.targeted).hexdigest())
        ack = accept_synthetic_ack(attempt,response,receipt)
        after = outbox.verify()
        require(ack["contiguous_sequence"] == prepared.second_to_sequence == delivery_high(outbox.db)
                and after["domain_sha256"] == before["domain_sha256"]
                and after["journal_head_sha256"] == before["journal_head_sha256"]
                and attempt.store.require("cards",prepared.previous_local_card)==prepared.previous_desktop_card
                and attempt.store.active_loan(prepared.previous_local_card)==prepared.previous_desktop_loan
                and marker.participant("desktop")("verify",None,after) is True
                and _current_portal(prepared.inbox,marker,card=prepared.previous_card)==(mark,portal_loan))
        return ack
