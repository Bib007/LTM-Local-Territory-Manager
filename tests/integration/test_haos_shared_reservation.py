"""Private shared commitment and current membership remain independent."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied, Freshness
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_shared_reservation import (SharedReservationBinding, checked_shared_audience,
                                             decode_shared_reservation, encode_shared_reservation)
from portal.haos_targeted_reservation import decode_recipient_binding
from portal.haos_version_gate import VersionPointer
from portal.peer_pairing import Binding


class SharedReservationTests(unittest.TestCase):
    def setUp(self):
        desk, portal, epoch, account, publisher, group, card, handover = (
            str(uuid4()) for _ in range(8)
        )
        login = Binding(desk, portal, epoch, "a" * 64, "b" * 64)
        self.pair = replace(login, contract_version="2.0.0")
        self.scope = VerifiedDesktopScope(
            account, publisher, group, 7, True, portal, epoch,
            VersionPointer("desktop", 10, "c" * 64), binding=login,
        )
        self.reservation = SharedReservationBinding(desk, portal, epoch, card, 1, handover, 4, 5, group)
        self.raw = encode_shared_reservation(self.reservation)
        self.grant = {k: getattr(self.reservation, k) for k in (
            "card_id", "generation", "handover_id", "card_revision", "projection_revision")}
        at = datetime.now(timezone.utc)
        self.freshness = Freshness(portal, epoch, at, at+timedelta(seconds=5), True, 0)
        self.args = dict(grant=self.grant, card_pair=self.pair, freshness=self.freshness,
                         witnessed_digest=sha256(self.raw).hexdigest())

    def test_exact_witness_and_grant_yield_group_audience(self):
        self.assertEqual(decode_shared_reservation(self.raw), self.reservation)
        audience = checked_shared_audience(self.raw, **self.args)
        self.assertEqual(audience.group_id, self.scope.group_id)
        self.assertEqual(audience.card_id, self.grant["card_id"])
        self.assertEqual(self.reservation.match_live_group(self.scope, card_pair=self.pair), self.reservation)
        same_group = replace(self.scope, account_id=str(uuid4()), publisher_id=str(uuid4()), revision=4)
        self.assertEqual(self.reservation.match_live_group(same_group, card_pair=self.pair), self.reservation)

    def test_binding_cannot_be_substituted_for_targeted_offer(self):
        with self.assertRaises(AccessDenied):
            decode_recipient_binding(self.raw)
        with self.assertRaises(AccessDenied):
            decode_shared_reservation(self.raw + b"\n")

    def test_mismatch_and_unwitnessed_group_change_are_denied(self):
        forged = encode_shared_reservation(replace(self.reservation, group_id=str(uuid4())))
        with self.assertRaises(AccessDenied):
            checked_shared_audience(forged, **self.args)
        for changes in (dict(grant=dict(self.grant, generation=2)), dict(witnessed_digest="0"*64),
                        dict(freshness=replace(self.freshness, verified=False)),
                        dict(card_pair=replace(self.pair, epoch_id=str(uuid4())))):
            with self.subTest(changes=changes), self.assertRaises(AccessDenied):
                checked_shared_audience(self.raw, **(self.args | changes))

    def test_current_membership_and_confirmed_peer_are_required(self):
        for scope in (replace(self.scope, group_id=str(uuid4())), replace(self.scope, enabled=False),
                      replace(self.scope, role="group_overseer"), replace(self.scope, invitation=object()),
                      replace(self.scope, binding=replace(self.scope.binding, portal_pin="d"*64))):
            with self.subTest(scope=scope), self.assertRaises(AccessDenied):
                self.reservation.match_live_group(scope, card_pair=self.pair)
