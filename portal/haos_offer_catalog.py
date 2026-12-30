"""Read-only candidate format for a future witnessed multi-card HAOS adapter.

Not routed, packaged, or authority to publish. The existing card witness does
not commit this new format. A later adapter must supply the independently
verified catalog digest from the corresponding witnessed Desktop state.
"""
from dataclasses import dataclass
from hashlib import sha256
import re

from .access_policy import require, uuid
from .card_assignments import _pack
from .haos_shared_reservation import decode_shared_reservation


_FORMAT = "haos-card-offer-catalog-1"
_MAX_ENTRIES = 20  # Same bounded inventory as the private Desktop staging list.
_MAX_INTEGER = 2**53-1
_DIGEST = re.compile(r"[a-f0-9]{64}")


@dataclass(frozen=True)
class OfferEntry:
    card_id: str
    generation: int
    first_sequence: int
    last_sequence: int
    binding_sha256: str

    def checked(self):
        require(uuid(self.card_id) == self.card_id and type(self.generation) is int
                and 0 < self.generation <= _MAX_INTEGER
                and type(self.first_sequence) is int and type(self.last_sequence) is int
                and 0 < self.first_sequence <= _MAX_INTEGER-2
                and self.last_sequence == self.first_sequence+2
                and type(self.binding_sha256) is str and _DIGEST.fullmatch(self.binding_sha256))
        return self

    def value(self):
        self.checked()
        return dict(card_id=self.card_id,generation=self.generation,first_sequence=self.first_sequence,
                    last_sequence=self.last_sequence,binding_sha256=self.binding_sha256)


def catalog_digest(entries, *, stream_id, watermark):
    """Commit a strictly ordered, acknowledged, non-overlapping catalog."""
    require(type(entries) is tuple and len(entries) <= _MAX_ENTRIES
            and uuid(stream_id) == stream_id and type(watermark) is int
            and 0 <= watermark <= _MAX_INTEGER)
    previous = 0
    identities = set()
    for entry in entries:
        require(type(entry) is OfferEntry and entry.checked() is entry
                and previous < entry.first_sequence <= entry.last_sequence <= watermark
                and (entry.card_id,entry.generation) not in identities)
        previous = entry.last_sequence
        identities.add((entry.card_id,entry.generation))
    return sha256(_pack(dict(format=_FORMAT,stream_id=stream_id,watermark=watermark,
                             entries=[entry.value() for entry in entries]))).hexdigest()


def read_catalog_entry(entries, *, stream_id, watermark, witnessed_digest, card_id, generation):
    """Select a binding digest only after verifying the entire catalog pin."""
    require(type(witnessed_digest) is str and _DIGEST.fullmatch(witnessed_digest)
            and catalog_digest(entries,stream_id=stream_id,watermark=watermark) == witnessed_digest
            and uuid(card_id) == card_id and type(generation) is int and 0 < generation <= _MAX_INTEGER)
    matches = tuple(entry for entry in entries if (entry.card_id,entry.generation) == (card_id,generation))
    require(len(matches) == 1)
    return matches[0]


def legacy_single_entry(raw_binding, *, stream_sequence, delivery_high, witnessed_tail_digest):
    """Project legacy one-card metadata; never infer a past entry from the tail.

    The caller must pass the matching validated one-card offer/receipt and
    the existing independently witnessed tail digest. This function doesn't
    mint a new catalog witness value or approve delivery.
    """
    require(type(raw_binding) is bytes and type(stream_sequence) is int and stream_sequence in (4,5)
            and type(delivery_high) is int and delivery_high == stream_sequence
            and type(witnessed_tail_digest) is str and _DIGEST.fullmatch(witnessed_tail_digest)
            and sha256(raw_binding).hexdigest() == witnessed_tail_digest)
    binding = decode_shared_reservation(raw_binding)
    return OfferEntry(binding.card_id,binding.generation,2,4,witnessed_tail_digest).checked()


def checked_two_offer_frontier(first, second, *, stream_id, sequence, watermark, witnessed_digest):
    """Match both exact bindings against a bounded acknowledged frontier.

    Return the proven acknowledged entries, not the pending one. The
    second offer must be the current journal tail and start immediately
    after the last acknowledged prefix unless already acknowledged.
    """
    require(type(first) is OfferEntry and type(second) is OfferEntry
            and first.checked() is first and second.checked() is second
            and first.card_id != second.card_id and type(sequence) is int
            and type(watermark) is int and sequence == second.last_sequence
            and first.last_sequence < second.first_sequence
            and watermark in (second.first_sequence-1,sequence))
    entries = (first,second) if watermark==sequence else (first,)
    require(read_catalog_entry(entries,stream_id=stream_id,watermark=watermark,
                witnessed_digest=witnessed_digest,card_id=first.card_id,generation=first.generation)==first)
    return entries
