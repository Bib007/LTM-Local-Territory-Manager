"""One unmounted expansion proof, deliberately not evidence of publication."""
from dataclasses import replace
from hashlib import sha256
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.haos_offer_catalog import OfferEntry,catalog_digest
from portal.haos_offer_expand import HeldCatalogEntry,checked_catalog_expansion,_shared_group_review_members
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

    def test_shared_winner_is_the_exact_current_recipient_not_the_issuer(self):
        from portal.haos_offer_expand import bind_shared_catalog_winner

        audience = self.args["pending_scope"]
        second = replace(self.scope,account_id=str(uuid4()),publisher_id=str(uuid4()),revision=2)
        actor = {"event_type":"authorization.snapshot","payload":{
            "enabled":True,"role":"publisher","group_id":second.group_id,"account_id":second.account_id,
            "publisher_id":second.publisher_id,"auth_revision":7}}
        claim = {"event_type":"digital.claim","stream_sequence":1,"payload":{
            "card_id":audience.card_id,"generation":audience.generation,"account_id":second.account_id,
            "publisher_id":second.publisher_id,"loan_id":str(uuid4()),"loan_revision":1,"cycle_revision":1}}
        args = dict(audience=audience,card_pair=self.pair,actual_scope=second,
                    reviewed_group=self.scope.group_id,actor_event=actor)
        winner = bind_shared_catalog_winner([claim],**args)
        self.assertEqual((winner.group_id,winner.account_id,winner.publisher_id,
                          winner.live_account_revision,winner.witnessed_authorization_revision),
                         (second.group_id,second.account_id,second.publisher_id,2,7))
        for bad in (dict(actual_scope=self.scope),dict(actor_event=dict(actor,payload=dict(actor["payload"],auth_revision=0))),
                    dict(actual_scope=replace(second,group_id=str(uuid4()))),dict(reviewed_group=str(uuid4()))):
            with self.subTest(fields=tuple(bad)),self.assertRaises(AccessDenied):
                bind_shared_catalog_winner([claim],**dict(args,**bad))
        with self.assertRaises(AccessDenied):
            bind_shared_catalog_winner([dict(claim,stream_sequence=2)],**args)

    def test_desktop_shared_review_cannot_inherit_private_or_foreign_scope(self):
        from time import monotonic
        from haos_card_offer import (CardOfferCandidate,CatalogSetupOperatorPreview,
                                     _SETUP_REVIEW_SEAL,bind_shared_catalog_group_review)
        from portal.card_assignments import _pack

        audience = self.args["pending_scope"]
        first = CardOfferCandidate(audience.card_id,self.scope.account_id,self.scope.publisher_id,
                                   self.scope.group_id,"same-revision")
        second = replace(first,account_id=str(uuid4()),publisher_id=str(uuid4()))
        def review(candidate, **changes):
            proof = dict(binding=vars(self.pair),approval_revision=2,desktop_ack8={"digest":"a"*64,"revision":8},
                         portal_ack8={"digest":"b"*64,"revision":8},
                         portal_admin_sha256="c"*64,candidate=vars(candidate))
            return CatalogSetupOperatorPreview(_SETUP_REVIEW_SEAL,candidate,"c"*64,
                                               _pack(dict(proof,**changes)),monotonic()+3)
        valid = bind_shared_catalog_group_review((review(first),review(second)))
        self.assertEqual(valid["phase"],"review-only")
        self.assertEqual(valid["group_id"],first.group_id)
        self.assertEqual({row["candidate"]["account_id"] for row in valid["checked_members"]},{first.account_id,second.account_id})
        self.assertEqual({row[0] for row in _shared_group_review_members(valid)},{first.account_id,second.account_id})
        with self.assertRaises(AccessDenied):
            _shared_group_review_members(dict(valid,phase="allowed"))
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from haos_card_offer import verify_paired_shared_catalog_group_review

        key = Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes_raw()
        proposal = dict(valid,portal_admin_sha256=sha256(public).hexdigest())
        digest = sha256(_pack(proposal)).hexdigest()
        signed = dict(kind="haos-portal-shared-catalog-review-v1",role="portal",phase="review-only",
                      desktop_proposal_sha256=digest,proposal=proposal)
        receipt = dict(body=signed,signature=key.sign(_pack(signed)).hex())
        result = dict(status="recorded",proposal_sha256=digest,shared_review_receipt=receipt,
                      portal_admin_public=public.hex())
        self.assertEqual(verify_paired_shared_catalog_group_review(proposal,result)["phase"],"review-only")
        from portal.haos_offer_expand import check_shared_group_publication_scope,owned_catalog_offer_ids

        remote_card,handover = owned_catalog_offer_ids(digest)
        reviewed_audience = replace(audience,card_id=remote_card,handover_id=handover)
        p1 = replace(self.scope,revision=2)
        p2 = replace(p1,account_id=second.account_id,publisher_id=second.publisher_id)
        check = dict(portal_admin=key.public_key(),binding=self.pair,audience=reviewed_audience)
        for actor in (p1,p2):
            self.assertEqual(check_shared_group_publication_scope(receipt,actual_scope=actor,**check),reviewed_audience)
        for actor in (replace(p1,account_id=str(uuid4())),replace(p2,group_id=str(uuid4())),
                      replace(p2,role="group_staff"),replace(p1,revision=3),replace(p2,enabled=False)):
            with self.assertRaises(AccessDenied):
                check_shared_group_publication_scope(receipt,actual_scope=actor,**check)
        with self.assertRaises(AccessDenied):
            check_shared_group_publication_scope(receipt,actual_scope=p1,**dict(check,audience=audience))

        for bad in (dict(result,portal_admin_public="1"*64),dict(result,proposal_sha256="0"*64),
                    dict(result,shared_review_receipt=dict(receipt,signature="0"*128)),
                    dict(result,shared_review_receipt=dict(receipt,body=dict(signed,phase="allowed")))):
            with self.assertRaises(AccessDenied):
                verify_paired_shared_catalog_group_review(proposal,bad)
        for wrong in (review(first),review(replace(second,group_id=str(uuid4()))),
                      review(replace(second,card_id=str(uuid4()))),
                      review(second,portal_ack8={"digest":"d"*64}),
                      replace(review(second),expires=monotonic()-1),
                      replace(review(second),seal=object())):
            with self.assertRaises(AccessDenied):
                bind_shared_catalog_group_review((review(first),wrong))
