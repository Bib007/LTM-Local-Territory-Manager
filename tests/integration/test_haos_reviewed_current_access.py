"""The immutable D66 event is history, not a carried-forward account grant."""
from datetime import datetime, timedelta, timezone
from time import monotonic
from types import SimpleNamespace
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied, Freshness
from portal.haos_card_source import ReviewedCardSource
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_targeted_reservation import TargetedReservationBinding
from portal.haos_version_gate import VersionPointer
from portal.peer_pairing import Binding


class ReviewedCurrentAccessTests(unittest.TestCase):
    def test_expired_history_needs_a_new_exact_scope_and_committed_receipt(self):
        desk, portal, epoch, account, publisher, group, card, hold = (str(uuid4()) for _ in range(8))
        binding = Binding(desk, portal, epoch, "1"*64, "2"*64, "2.0.0")
        login_binding = Binding(desk, portal, epoch, "1"*64, "2"*64, "1.0.0")
        target = TargetedReservationBinding(desk, portal, epoch, card, 1, hold, 1, 1,
                                             account, publisher, group, 2)
        tick = datetime.now(timezone.utc)
        record = {"account_id":account,"publisher_id":publisher,"group_id":group,
                  "auth_revision":2,"role":"publisher","enabled":True,
                  "issued_at":(tick-timedelta(minutes=2)).isoformat(),
                  "expires_at":(tick-timedelta(minutes=1)).isoformat()}
        scope = VerifiedDesktopScope(account, publisher, group, 3, True, portal, epoch,
                                     VersionPointer("desktop", 1, "b"*64), binding=login_binding)
        source = ReviewedCardSource.__new__(ReviewedCardSource)
        source.binding = binding
        source.snapshot = {"events": [{"payload": record}]}
        expiry = tick + timedelta(seconds=5)
        source.freshness = Freshness(portal, epoch, tick, expiry, True, 0)
        source.check = lambda: expiry
        state = SimpleNamespace(account_id=account, publisher_id=publisher, group_id=group,
                                revision=2, role="publisher", enabled=True, local_deny=False)

        self.assertIsNone(source.current_account_freshness(state, portal, epoch))
        with self.assertRaises(AccessDenied):
            source.bind_current_access(target=target, read_live_scope=lambda: scope,
                deadline=monotonic()+2, verify_history=lambda check: False)
        live = [scope]

        def exact_history(check):
            check(record)
            return True

        source.bind_current_access(target=target, read_live_scope=lambda: live[0],
            deadline=monotonic()+2, verify_history=exact_history)
        self.assertEqual(source.current_account_freshness(state, portal, epoch).expires_at, expiry)
        self.assertLess(datetime.fromisoformat(record["expires_at"]), tick)
        state.group_id = str(uuid4())
        self.assertIsNone(source.current_account_freshness(state, portal, epoch))
        state.group_id = group
        live[0] = None
        with self.assertRaises(AccessDenied):
            source.current_account_freshness(state, portal, epoch)
