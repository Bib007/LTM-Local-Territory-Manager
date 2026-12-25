"""Read-only proof-shape regressions; no runtime or independent witness setup."""
from dataclasses import replace
from hashlib import sha256
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.haos_offer_catalog import (
    OfferEntry, catalog_digest, checked_two_offer_frontier, legacy_single_entry, read_catalog_entry,
)
from portal.haos_shared_reservation import SharedReservationBinding, encode_shared_reservation


class NormalOfferCatalogTests(unittest.TestCase):
    def setUp(self):
        uid = lambda: str(uuid4())
        self.stream = uid()
        self.original = SharedReservationBinding(uid(),uid(),uid(),uid(),1,uid(),1,1,uid())
        self.raw = encode_shared_reservation(self.original)
        self.legacy_tail = sha256(self.raw).hexdigest()
        self.first = legacy_single_entry(self.raw,stream_sequence=5,delivery_high=5,
                                         witnessed_tail_digest=self.legacy_tail)
        self.other = replace(self.original,card_id=uid(),handover_id=uid())
        self.second = OfferEntry(self.other.card_id,self.other.generation,6,8,
                                 sha256(encode_shared_reservation(self.other)).hexdigest())

    def test_bounded_frontier_derives_ack_and_tail_instead_of_fixed_sequence(self):
        later = replace(self.second,first_sequence=9,last_sequence=11)
        for watermark,entries in ((8,(self.first,)),(11,(self.first,later))):
            pin = catalog_digest(entries,stream_id=self.stream,watermark=watermark)
            self.assertEqual(checked_two_offer_frontier(self.first,later,stream_id=self.stream,
                sequence=11,watermark=watermark,witnessed_digest=pin),entries)
            for changed in (dict(sequence=12,watermark=watermark,witnessed_digest=pin),
                            dict(sequence=11,watermark=9,witnessed_digest=pin),
                            dict(sequence=11,watermark=watermark,witnessed_digest=self.legacy_tail)):
                with self.assertRaises(AccessDenied):
                    checked_two_offer_frontier(self.first,later,stream_id=self.stream,**changed)

    def test_existing_entry_is_selectable_after_second_is_appended(self):
        entries = (self.first,self.second)
        synthetic_pin = catalog_digest(entries,stream_id=self.stream,watermark=8)
        for expected in entries:
            with self.subTest(sequence=expected.first_sequence):
                self.assertEqual(read_catalog_entry(entries,stream_id=self.stream,watermark=8,
                    witnessed_digest=synthetic_pin,card_id=expected.card_id,generation=expected.generation),expected)

    def test_changed_entry_pin_stream_generation_and_watermark_are_rejected(self):
        entries = (self.first,self.second)
        pin = catalog_digest(entries,stream_id=self.stream,watermark=8)
        for overrides in ({'entries':(replace(self.first,binding_sha256="b"*64),self.second)},
                          {'witnessed_digest':self.legacy_tail},
                          {'stream_id':str(uuid4())},{'generation':2},{'watermark':7},{'watermark':9}):
            args=dict(entries=entries,stream_id=self.stream,watermark=8,witnessed_digest=pin,
                      card_id=self.first.card_id,generation=1)
            args.update(overrides)
            with self.subTest(args=tuple(overrides)), self.assertRaises(AccessDenied):
                read_catalog_entry(**args)

    def test_invalid_span_duplicate_entry_and_mixed_legacy_form_are_rejected(self):
        for entries in ((self.second,self.first),
                        (self.first,replace(self.second,first_sequence=4,last_sequence=6)),
                        (self.first,replace(self.second,card_id=self.first.card_id))):
            with self.assertRaises(AccessDenied):
                catalog_digest(entries,stream_id=self.stream,watermark=8)
        for sequence,watermark,witness in ((5,4,self.legacy_tail),(8,8,self.legacy_tail),(5,5,self.second.binding_sha256)):
            with self.assertRaises(AccessDenied):
                legacy_single_entry(self.raw,stream_sequence=sequence,delivery_high=watermark,
                                    witnessed_tail_digest=witness)
