"""One independently witnessed reservation must match one live account."""
from dataclasses import replace
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_targeted_reservation import TargetedReservationBinding
from portal.haos_version_gate import VersionPointer
from portal.peer_pairing import Binding


class TargetedLiveScopeTests(unittest.TestCase):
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
        self.reservation = TargetedReservationBinding(
            desk, portal, epoch, card, 1, handover, 4, 5, account, publisher, group, 19,
        )

    def test_exact_live_scope_with_separate_card_revision(self):
        self.assertIs(
            self.reservation.match_current_scope(
                self.scope, card_pair=self.pair, witnessed_card_revision=19,
            ),
            self.reservation,
        )

    def test_denies_changed_account_group_installation_or_pairing(self):
        for scope in (
            replace(self.scope, account_id=str(uuid4())),
            replace(self.scope, publisher_id=str(uuid4())),
            replace(self.scope, group_id=str(uuid4())),
            replace(self.scope, installation_id=str(uuid4())),
            replace(self.scope, epoch_id=str(uuid4())),
            replace(self.scope, enabled=False),
            replace(self.scope, invitation=object()),
            replace(self.scope, binding=replace(self.scope.binding, portal_pin="d" * 64)),
        ):
            with self.subTest(scope=scope), self.assertRaises(AccessDenied):
                self.reservation.match_current_scope(
                    scope, card_pair=self.pair, witnessed_card_revision=19,
                )

    def test_browser_revision_cannot_substitute_for_committed_card_revision(self):
        for revision in (None, True, 18, self.scope.revision):
            with self.subTest(revision=revision), self.assertRaises(AccessDenied):
                self.reservation.match_current_scope(
                    self.scope, card_pair=self.pair, witnessed_card_revision=revision,
                )


if __name__ == "__main__":
    unittest.main()
