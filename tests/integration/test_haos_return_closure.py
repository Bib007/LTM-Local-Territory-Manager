"""Closing receipts stay bound to the exact paired journal and returned card."""
from dataclasses import replace
from hashlib import sha256
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.card_assignments import _pack
from portal.haos_return_closure import seal_addressed_return_receipt, verify_addressed_return_receipt
from portal.haos_targeted_reservation import TargetedReservationBinding


def uid():
    return str(uuid4())


class AddressedReturnReceiptTests(unittest.TestCase):
    def setUp(self):
        self.key = b'k'*32
        self.target = TargetedReservationBinding(uid(),uid(),uid(),uid(),1,uid(),1,1,uid(),uid(),uid(),1)
        self.desktop = dict(revision=75,digest='c'*64)
        self.challenge = uid()
        self.ack = dict(stream_id=uid(),security_epoch_id=self.target.epoch_id,
                        contiguous_sequence=3,committed_watermark=3,commit_id=uid())
        self.returned = dict(stream_id=self.ack['stream_id'],security_epoch_id=self.target.epoch_id,
            stream_sequence=3,event_type='digital.return',payload=dict(card_id=self.target.card_id,
            generation=1,loan_id=uid(),note='private return note not included in the receipt'))

    def seal(self, **overrides):
        return seal_addressed_return_receipt(**(dict(key=self.key,target=self.target,desktop=self.desktop,
            challenge=self.challenge,return_event_digest=sha256(_pack(self.returned)).hexdigest(),
            ack=self.ack)|overrides))

    def verify(self, wire, **overrides):
        return verify_addressed_return_receipt(wire,**(dict(key=self.key,target=self.target,desktop=self.desktop,
            challenge=self.challenge,returned=self.returned)|overrides))

    def test_exact_ack_and_no_original_content(self):
        wire = self.seal()
        self.assertNotIn(b'private return note',wire)
        self.assertNotIn(self.returned['payload']['loan_id'].encode(),wire)
        self.assertEqual(self.verify(wire),self.ack)

    def test_previous_connection_other_generation_or_changed_receipt_denied(self):
        wire = self.seal()
        for fields in (dict(challenge=uid()),dict(desktop=dict(self.desktop,revision=76)),
            dict(target=replace(self.target,generation=2)),dict(key=b'n'*32),
            dict(returned=dict(self.returned,stream_sequence=2)),
            dict(returned=dict(self.returned,payload=dict(self.returned['payload'],note='changed')))):
            with self.subTest(field=next(iter(fields))),self.assertRaises(AccessDenied):
                self.verify(wire,**fields)
        with self.assertRaises(AccessDenied):
            self.seal(ack=dict(self.ack,committed_watermark=True))
        with self.assertRaises(AccessDenied):
            self.verify(wire.replace(self.ack['commit_id'].encode(),uid().encode()))

    def test_normal_intake_never_accepts_generic_ack(self):
        from contextvars import ContextVar
        from unittest.mock import patch
        from portal.assignment_inbox import SyntheticInbox
        from portal.haos_targeted_intake import _CongregationIntake

        inbox = object.__new__(_CongregationIntake)
        inbox._closing_ack = ContextVar("test_closing", default=None)
        inbox._return_check = ContextVar("test_recheck", default=None)
        original_socket, original_source = object(), object()
        with patch.object(SyntheticInbox,"receive",return_value=b"bound") as receive:
            with self.assertRaises(AccessDenied):
                inbox.receive(b"ack",endpoint="/v1/sync/ack",connection=original_socket,source=original_source)
            inbox._closing_ack.set((original_source,original_socket,self.ack,self.target))
            with self.assertRaises(AccessDenied):
                inbox.receive(b"ack",endpoint="/v1/sync/ack",connection=original_socket,source=original_source)
            inbox._return_check.set(lambda: None)
            for wrong_socket,wrong_source in ((object(),original_source),(original_socket,object())):
                with self.assertRaises(AccessDenied):
                    inbox.receive(b"ack",endpoint="/v1/sync/ack",connection=wrong_socket,source=wrong_source)
            receive.assert_not_called()
            self.assertEqual(inbox.receive(b"ack",endpoint="/v1/sync/ack",connection=original_socket,
                                           source=original_source),b"bound")
            receive.assert_called_once()

    def test_owner_reconciliation_only_closes_existing_return_once(self):
        from time import monotonic
        from unittest.mock import patch
        from haos_reviewed_card_return import reconcile_return_for_group
        from portal.haos_peer_transport import GroupIntentQuery, ReviewedGroupWake

        expected=(self.target.account_id,self.target.publisher_id,self.target.group_id)
        wake=ReviewedGroupWake(expected[0],GroupIntentQuery(expected[1],expected[2],1,uid()),2)
        fields=dict(wake=wake,root='unused',recheck=lambda: None,deadline=monotonic()+2)
        calls=[]
        def operation(stage,result):
            def run(**kwargs):
                self.assertEqual(kwargs['expected'],expected)
                calls.append(stage)
                return result
            return run

        with patch('haos_normal_desktop_issue._portal_publication_state',return_value=('card','personal')), \
             patch('haos_normal_desktop_issue._portal_progress_state',return_value={'state':'retained'}) as progress, \
             patch('haos_reviewed_card_return.acknowledge_reviewed_card_return',side_effect=operation('ack',True)), \
             patch('haos_reviewed_card_return.fetch_reviewed_card_surrender',side_effect=operation('surrender',{'contiguous_sequence':4})), \
             patch('haos_reviewed_card_return.deliver_reviewed_card_release',side_effect=operation('release',True)):
            self.assertFalse(reconcile_return_for_group(**fields))
            self.assertEqual(calls,[])
            progress.return_value={'state':'returned'}
            self.assertTrue(reconcile_return_for_group(**fields))
            self.assertEqual(calls,['ack','surrender','release'])

    def test_return_closure_opcodes_fit_dispatched_frame(self):
        from portal import haos_card_startup as startup

        commands=(startup._REVIEWED_RETURN,startup._REVIEWED_CLOSING_ACK,
                  startup._REVIEWED_SURRENDER,startup._REVIEWED_RELEASE)
        self.assertEqual(len(set(commands)),len(commands))
        self.assertEqual({len(opcode) for opcode in commands},{len(startup._REQUEST)})
