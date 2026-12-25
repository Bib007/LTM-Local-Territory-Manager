"""One unmounted expansion proof, deliberately not evidence of publication."""
from dataclasses import replace
from hashlib import sha256
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.haos_offer_catalog import OfferEntry,catalog_digest
from portal.haos_offer_expand import HeldCatalogEntry,checked_catalog_expansion
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_shared_reservation import SharedReservationBinding,encode_shared_reservation
from portal.haos_version_gate import VersionPointer
from portal.peer_pairing import Binding


class CatalogExpansionTests(unittest.TestCase):
    def setUp(self):
        uid = lambda:str(uuid4())
        self.stream = uid()
        self.pair = Binding(uid(),uid(),uid(),"a"*64,"b"*64,"2.0.0").checked()
        self.scope = VerifiedDesktopScope(uid(),uid(),uid(),1,True,self.pair.portal_id,self.pair.epoch_id,
            VersionPointer("desktop",1,"c"*64),binding=replace(self.pair,contract_version="1.0.0"))
        bindings = tuple(SharedReservationBinding(*self.pair.identity()[:3],uid(),1,uid(),1,1,self.scope.group_id)
                         for _ in range(3))
        self.old = tuple(OfferEntry(scope.card_id,scope.generation,first,first+2,
                                    sha256(encode_shared_reservation(scope)).hexdigest())
                         for scope,first in zip(bindings,(2,6)))
        holds = tuple(HeldCatalogEntry(uid(),scope.card_id,scope.generation,uid()) for scope in bindings)
        self.args = dict(prior=self.old,prior_holds=holds[:2],pending_scope=bindings[2],pending_hold=holds[2],
            scope=self.scope,card_pair=self.pair,stream_id=self.stream,acknowledged=8,
            prior_digest=catalog_digest(self.old,stream_id=self.stream,watermark=8),observed_tail=11,
            opt_in="isolated-catalog-expand-v3")

    def test_third_proposed_card_does_not_change_acknowledged_catalog_or_holds(self):
        old,candidate,prediction = checked_catalog_expansion(**self.args)
        self.assertEqual(old,self.old)
        self.assertEqual((candidate.first_sequence,candidate.last_sequence),(9,11))
        self.assertEqual(prediction,catalog_digest((*old,candidate),stream_id=self.stream,watermark=11))
        with self.assertRaises(AccessDenied):
            catalog_digest((*old,candidate),stream_id=self.stream,watermark=8)

    def test_cannot_reuse_old_card_or_fence_or_admit_a_different_group(self):
        candidate = self.args["pending_scope"]
        hold = self.args["pending_hold"]
        variants = (
            dict(opt_in=None),dict(observed_tail=12),dict(prior_digest="0"*64),
            dict(pending_hold=replace(hold,generation=2)),
            dict(pending_hold=replace(hold,local_card_id=self.args["prior_holds"][0].local_card_id)),
            dict(pending_hold=replace(hold,handoff_id=self.args["prior_holds"][1].handoff_id)),
            dict(pending_scope=replace(candidate,group_id=str(uuid4()))),
            dict(pending_scope=replace(candidate,card_id=self.old[0].card_id,generation=2),
                 pending_hold=replace(hold,remote_card_id=self.old[0].card_id,generation=2)),
        )
        for changes in variants:
            with self.subTest(values=tuple(changes)),self.assertRaises(AccessDenied):
                checked_catalog_expansion(**dict(self.args,**changes))
