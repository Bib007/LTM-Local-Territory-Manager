"""Opt-in local migration journal for the read-only HAOS offer catalog.

No CLI, route, HA option, or packaged call activates it. This adapter does
not reserve cards, create Portal auth, or authorize publication.
"""
from hashlib import sha256
import json
from time import monotonic

from portal.haos_offer_catalog import (
    OfferEntry,catalog_digest,legacy_single_entry,
)
from portal.haos_shared_reservation import decode_shared_reservation
from scripts.ltm2_fictional_pair_marker import PairMarker

from desktop_outbox import (_targeted_tail_hash, delivery_high, require, shared_group_offer)


CATALOG_V1 = "haos-card-offer-catalog-readonly-v1"
CATALOG_FIXTURE_V2 = "haos-card-offer-catalog-fixture-v2"
STATE_FIELD = "card_offer_catalog"


def _entries(db,current):
    """Use only the exact existing ACK of the guarded shared-offer adapter."""
    rows = db.execute("""SELECT r.first_sequence,r.grant_sequence,r.card_id,r.generation,r.binding
      FROM main.d20_targeted_recipients r JOIN main.d21_delivery d
        ON d.first_sequence=r.first_sequence AND d.last_sequence=r.grant_sequence
      ORDER BY r.first_sequence""").fetchall()
    followup = current.get(STATE_FIELD,{}).get("format") == CATALOG_FIXTURE_V2
    result = []
    for first,last,card,generation,raw in rows:
        kind = json.loads(raw).get("kind")
        if kind != "haos-beta-shared-reservation-1":
            continue
        scope = decode_shared_reservation(raw)
        require((card,generation)==(scope.card_id,scope.generation)
                and shared_group_offer(db,current,first,followup=followup and first==6))
        result.append(OfferEntry(card,generation,first,last,sha256(raw).hexdigest()).checked())
    # V1 is still read-only. V2 exists only after the isolated 6–8 ACK.
    require((len(result) == 2 and delivery_high(db) == 8) if followup else len(result) <= 1)
    return tuple(result)


def state_value(db,current):
    watermark = delivery_high(db)
    version = current.get(STATE_FIELD,{}).get("format",CATALOG_V1)
    require(version in (CATALOG_V1,CATALOG_FIXTURE_V2))
    return dict(format=version,watermark=watermark,
        sha256=catalog_digest(_entries(db,current),stream_id=current["stream_id"],watermark=watermark))


def _verified_marker(owner, marker, *, current, deadline):
    require(type(marker) is PairMarker and marker._writer_role == "desktop"
            and marker._pair is not None and monotonic() < deadline)
    verify = owner._fixture_marker
    require(verify is marker.participant("desktop")
            or getattr(owner,"_haos_card_marker_observation",None) == (marker,verify))
    require(verify("verify",None,dict(current)) is True and monotonic() < deadline)


def read_group_offer_catalog(store, *, marker, deadline):
    """Read the exact witnessed catalog or project its existing legacy card.

    The legacy branch returns only the one old offer. Its state dictionary
    lacks the new field; never use this as a new catalog witness value.
    """
    owner = store._desktop_outbox
    with owner.lock:
        current = owner.verify()
        _verified_marker(owner,marker,current=current,deadline=deadline)
        entries = _entries(owner.db,current)
        if STATE_FIELD not in current and entries:
            entry, = entries
            raw, = owner.db.execute("""SELECT binding FROM main.d20_targeted_recipients
                                   WHERE first_sequence=?""",(entry.first_sequence,)).fetchone()
            require(entry == legacy_single_entry(raw,stream_sequence=current["stream_sequence"],
                delivery_high=delivery_high(owner.db),witnessed_tail_digest=current["targeted_tail_sha256"]))
        require(owner.verify()==current and monotonic() < deadline)
        return current.copy(),entries


def migrate_group_offer_catalog(store, *, marker, opt_in, deadline):
    """Stage one metadata-only commit on an already acknowledged card journal."""
    from portal.haos_pair_setup import DESKTOP

    require(type(opt_in) is str and opt_in == CATALOG_V1 and store.root == DESKTOP/"card-journal"/"workspace")
    owner = store._desktop_outbox
    with owner.lock:
        current,entries = read_group_offer_catalog(store,marker=marker,deadline=deadline)
        require(current["contract_version"] == "2.0.0" and len(entries)==1
                and current["targeted_tail_sha256"] == _targeted_tail_hash(owner.db))
        if STATE_FIELD in current:
            return current
        portal_pointer = marker._pair["portal"].copy()

        with store.transaction():
            ticket = owner.active
            require(ticket is not None and ticket.phase=="domain" and ticket.previous==current
                    and not ticket.changes and not ticket.denied and monotonic() < deadline)
            ticket.catalog_readonly_migration = state_value(owner.db,current)
        after = owner.verify()
        require(after[STATE_FIELD]==state_value(owner.db,after)
                and marker._pair["portal"]==portal_pointer
                and after["stream_sequence"]==current["stream_sequence"]
                and after["domain_sha256"]==current["domain_sha256"]
                and after["journal_head_sha256"]==current["journal_head_sha256"]
                and after["guard_revision"]==current["guard_revision"]+1)
        _verified_marker(owner,marker,current=after,deadline=deadline)
        return after.copy()
