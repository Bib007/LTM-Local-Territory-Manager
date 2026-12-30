"""The normal receipt validator only follows the exact approved digital loan."""
from copy import deepcopy
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied
from scripts.ltm2_fictional_a05_exchange import _verify_normal_card_progress, verify_normal_card_surrender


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

    def test_surrender_is_accepted_only_in_exact_closing_history(self):
        stream, epoch, commit = (str(uuid4()) for _ in range(3))
        self.offer["handover_id"] = str(uuid4())
        ack = dict(stream_id=stream,security_epoch_id=epoch,contiguous_sequence=3,
                   committed_watermark=3,commit_id=commit)
        history = deepcopy(self.history)
        history[-1].update(stream_id=stream,security_epoch_id=epoch)
        history.append(dict(stream_sequence=4,event_type="reservation.surrender",stream_id=stream,
            security_epoch_id=epoch,payload=dict(self.offer,closing_stream_id=stream,closing_watermark=3,
                                                 closing_commit_id=commit,tombstone=True)))
        def close(events, receipt=ack):
            return verify_normal_card_surrender(events,self.offer,actor=("account","publisher"),accepted_ack=receipt)
        with self.assertRaises(AccessDenied):
            self.check(history)
        close(history)
        for field,value in (("closing_commit_id",str(uuid4())),("closing_watermark",2),
                            ("handover_id",str(uuid4())),("generation",3),("tombstone",False)):
            with self.subTest(field=field):
                invalid=deepcopy(history)
                invalid[-1]["payload"][field]=value
                with self.assertRaises(AccessDenied):
                    close(invalid)
        for receipt in (None,dict(ack,security_epoch_id=str(uuid4())),dict(ack,committed_watermark=4)):
            with self.assertRaises(AccessDenied):
                close(history,receipt)
