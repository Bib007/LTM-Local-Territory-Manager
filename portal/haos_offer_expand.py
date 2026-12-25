"""Unmounted next-generation catalog append proof; no release or reoffer."""
from dataclasses import dataclass
from hashlib import sha256

from .access_policy import require,uuid
from .haos_offer_catalog import OfferEntry,catalog_digest,read_catalog_entry
from .haos_shared_reservation import SharedReservationBinding,encode_shared_reservation

_OPT = "isolated-catalog-expand-v3"


@dataclass(frozen=True)
class HeldCatalogEntry:
    """Role-local verified hold for one independently projected card."""
    local_card_id: str
    remote_card_id: str
    generation: int
    handoff_id: str


def checked_catalog_expansion(*, prior,prior_holds,pending_scope,pending_hold,scope,card_pair,
                              stream_id,acknowledged,prior_digest,observed_tail,opt_in):
    """Derive pending and potential successor pins without acknowledging it.

    Callers must preverify the physical hold bytes, old independent digest,
    and their paired transport. An old card ID cannot stand in for a new
    generation; this proof does not implement retirement or reshare.
    """
    require(opt_in==_OPT and type(prior) is tuple and 1<=len(prior)<20
            and type(prior_holds) is tuple and len(prior_holds)==len(prior)
            and type(pending_scope) is SharedReservationBinding and type(pending_hold) is HeldCatalogEntry
            and type(acknowledged) is int and observed_tail==acknowledged+3)
    require(catalog_digest(prior,stream_id=stream_id,watermark=acknowledged)==prior_digest)
    pending_scope.match_live_group(scope,card_pair=card_pair)
    require((pending_hold.remote_card_id,pending_hold.generation)==(pending_scope.card_id,pending_scope.generation))
    holds = (*prior_holds,pending_hold)
    require(all(type(item) is HeldCatalogEntry and type(item.local_card_id) is str
                and 0<len(item.local_card_id)<=64 and uuid(item.handoff_id)==item.handoff_id
                for item in holds))
    require(len({item.local_card_id for item in holds})==len(holds)
            and len({item.remote_card_id for item in holds})==len(holds)
            and len({item.handoff_id for item in holds})==len(holds))
    for hold,entry in zip(prior_holds,prior,strict=True):
        require((hold.remote_card_id,hold.generation)==(entry.card_id,entry.generation)
                and read_catalog_entry(prior,stream_id=stream_id,watermark=acknowledged,witnessed_digest=prior_digest,
                                       card_id=hold.remote_card_id,generation=hold.generation)==entry)
    candidate = OfferEntry(pending_scope.card_id,pending_scope.generation,acknowledged+1,observed_tail,
                           sha256(encode_shared_reservation(pending_scope)).hexdigest())
    # No receipt has advanced here. The successor digest is only a prediction
    # for the future exact acknowledged compare.
    predicted = catalog_digest((*prior,candidate),stream_id=stream_id,watermark=observed_tail)
    return prior,candidate,predicted
