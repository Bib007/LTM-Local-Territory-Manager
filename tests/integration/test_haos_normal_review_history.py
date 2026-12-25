"""The normal receipt validator only follows the exact approved digital loan."""
from copy import deepcopy
import unittest

from portal.access_policy import AccessDenied
from scripts.ltm2_fictional_a05_exchange import _verify_normal_card_progress


class VerifiedNormalCardHistoryTests(unittest.TestCase):
    def setUp(self):
        self.offer = {"card_id": "card", "generation": 2}
        borrowed = dict(self.offer,loan_id="loan")
        self.history = [
            {"stream_sequence":1,"event_type":"digital.claim",
             "payload":dict(borrowed,account_id="account",publisher_id="publisher",loan_revision=1,cycle_revision=1)},
            {"stream_sequence":2,"event_type":"digital.retain",
             "payload":dict(borrowed,expected_loan_revision=1,expected_cycle_revision=1,next_cycle_revision=2)},
            {"stream_sequence":3,"event_type":"digital.return",
             "payload":dict(borrowed,expected_loan_revision=2,expected_cycle_revision=2)},
        ]

    def check(self, history, *, actor=("account","publisher")):
        _verify_normal_card_progress(history,self.offer,actor=actor)

    def test_retained_open_loan_and_final_return(self):
        self.check(self.history[:2])
        self.check(self.history)

    def test_foreign_actor_generation_loan_and_discontinuous_revision(self):
        with self.assertRaises(AccessDenied):
            self.check(self.history,actor=("another","publisher"))
        for key,value in (("loan_id","different"),("generation",3),("card_id","different"),
                          ("next_cycle_revision",3),("expected_loan_revision",0)):
            with self.subTest(key=key):
                history=deepcopy(self.history)
                history[1]["payload"][key]=value
                with self.assertRaises(AccessDenied):
                    self.check(history)

    def test_return_cannot_precede_another_action(self):
        history=deepcopy(self.history)
        history[1]["event_type"]="digital.return"
        with self.assertRaises(AccessDenied):
            self.check(history)
