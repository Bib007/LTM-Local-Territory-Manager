from dataclasses import replace
from uuid import uuid4

from distrikt.app.peer_binding import sign_pairing_proof
from portal.access_policy import AccessDenied
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.haos_pair_enrollment import enroll_portal_peer
import test_portal_d19_pairing as fixture


class HAOSPairEnrollmentTests(fixture.PairingTests):

    def test_local_enrollment_matches_installations_and_preserves_commit(self):
        portal = HAOSDeployment(self.binding.desktop_id, "portal", BETA_ORIGIN,
                                "https://version.example.test")
        desktop = replace(portal, role="desktop")
        approvals = []
        proofs = []

        def approve(message):
            approvals.append(message)
            return self.key.sign(message)

        def desktop_proof(challenge, code, binding):
            proofs.append(challenge)
            return sign_pairing_proof(
                key_file=self.folder / "desktop.key", challenge_id=challenge, code=code,
                desktop_id=binding.desktop_id, portal_id=binding.portal_id,
                epoch_id=binding.epoch_id, desktop_pin=binding.desktop_pin,
                portal_pin=binding.portal_pin, contract_version=binding.contract_version)

        args = dict(portal_settings=portal, desktop_settings=desktop,
                    registry=self.registry, binding=self.binding,
                    approve_locally=approve, prove_on_desktop=desktop_proof,
                    portal_key_file=self.folder / "portal.key",
                    **self.certificates(self.binding))
        with self.assertRaises(ValueError):
            enroll_portal_peer(**dict(args, desktop_settings=replace(desktop, installation=str(uuid4()))))
        with self.assertRaises(AccessDenied):
            enroll_portal_peer(**dict(args, binding=replace(self.binding, desktop_id=str(uuid4()))))
        self.assertEqual((approvals, proofs), ([], []))

        credential = enroll_portal_peer(**args)
        self.restart_portal()
        with self.assertRaises(AccessDenied):
            enroll_portal_peer(**dict(args, registry=self.registry))
        with self.registry._transaction() as db:
            self.assertEqual(self.registry._active(db, self.now),
                             [(credential, self.binding.desktop_pin, self.binding.portal_pin, None)])
        self.assertEqual(len(proofs), 1)
