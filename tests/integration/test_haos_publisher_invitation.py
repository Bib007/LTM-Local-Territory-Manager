from dataclasses import replace
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.haos_publisher_invitation import HAOSPublisherInvitations
import test_portal_invitations as fixture


class HAOSPublisherInvitationTests(fixture.Issuance):
    def test_issue_one_desktop_approved_publisher_to_beta_only(self):
        portal = HAOSDeployment(str(uuid4()), "portal", BETA_ORIGIN,
                                "https://version.example.test")
        checked = []

        def desktop(decision):
            self.assertTrue(self.db.in_transaction)
            checked.append(decision)
            return decision == self.d

        with self.assertRaises(AccessDenied):
            HAOSPublisherInvitations(replace(portal, role="desktop"), self.auth,
                                      verify_desktop_decision=desktop, clock=self.clock)
        service = HAOSPublisherInvitations(portal, self.auth, verify_desktop_decision=desktop,
                                           clock=self.clock)
        with self.assertRaises(AccessDenied):
            service.issue(replace(self.d, publisher_id=str(uuid4())))
        with self.assertRaises(AccessDenied):
            service.issue(replace(self.d, sequence=2))
        with self.assertRaises(AccessDenied):
            self.db.execute("UPDATE account_authorization SET role='group_assistant'")
            try:
                service.issue(self.d)
            finally:
                self.db.execute("UPDATE account_authorization SET role='publisher'")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM c13_invitations").fetchone(), (0,))

        draft = service.issue(self.d)
        self.assertEqual(draft.origin, BETA_ORIGIN)
        self.assertEqual(len(draft.code), 64)
        self.assertNotIn(draft.code, repr(draft))
        self.assertNotIn(draft.code.encode(), self.db.serialize())
        self.assertEqual(checked[-1], self.d)
        with self.assertRaises(AccessDenied):
            service.issue(self.d)
