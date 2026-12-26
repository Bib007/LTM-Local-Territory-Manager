from dataclasses import replace
import unittest
from unittest.mock import patch
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.beta_data_version import BetaDataVersion
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.haos_version_gate import HAOSVersionGate, VersionPointer


class HAOSVersionGateTests(unittest.TestCase):
    def setUp(self):
        self.settings = HAOSDeployment(str(uuid4()), "portal", BETA_ORIGIN,
                                        "https://version.example.test")
        self.marker = BetaDataVersion(self.settings.data_version_origin, "portal", "a" * 43)
        self.now = 1.0
        self.gate = HAOSVersionGate(self.settings, self.marker, monotonic=lambda: self.now)
        self.pair = (VersionPointer("desktop", 10, "1" * 64), VersionPointer("portal", 20, "2" * 64))

    def test_only_exact_current_pair_before_original_deadline(self):
        with patch.object(BetaDataVersion, "__call__", return_value=True) as request:
            self.gate.verify_current(lambda: self.pair, deadline=2)
            request.assert_called_once_with({"op":"verify","pair":{
                "desktop":{"revision":10,"digest":"1"*64},"portal":{"revision":20,"digest":"2"*64}}})
        for result in (False, None, 1):
            with patch.object(BetaDataVersion, "__call__", return_value=result) as request:
                with self.assertRaises(AccessDenied):
                    self.gate.verify_current(lambda: self.pair, deadline=2)
                request.assert_called_once()

        newer = (replace(self.pair[0], revision=11), self.pair[1])
        snapshots = iter((self.pair, newer))
        with patch.object(BetaDataVersion, "__call__", return_value=True), self.assertRaises(AccessDenied):
            self.gate.verify_current(lambda: next(snapshots), deadline=2)

        def timeout(_):
            self.now = 2
            return True

        with patch.object(BetaDataVersion, "__call__", side_effect=timeout), self.assertRaises(AccessDenied):
            self.gate.verify_current(lambda: self.pair, deadline=2)

    def test_wrong_role_or_origin_is_not_a_marker(self):
        for config in (replace(self.settings, role="desktop"),
                       replace(self.settings, data_version_origin="https://elsewhere.test")):
            with self.assertRaises(AccessDenied):
                HAOSVersionGate(config, self.marker)


    def test_directory_journals_compare_the_validated_installation(self):
        from portal.haos_directory_portal import PortalDirectoryProjectionJournal
        from portal.haos_directory_receipts import DesktopDirectoryReceipts
        from portal.peer_pairing import Binding

        pairing = Binding(self.settings.installation, str(uuid4()), str(uuid4()),
                          "1" * 64, "2" * 64, "2.0.0").checked()
        other_installation = replace(pairing, desktop_id=str(uuid4()))
        for role, journal, providers in (
            ("desktop", DesktopDirectoryReceipts,
             {"read_pair": lambda: self.pair[1], "recheck": lambda: pairing}),
            ("portal", PortalDirectoryProjectionJournal,
             {"read_desktop": lambda: self.pair[0], "authorize": lambda: pairing}),
        ):
            with self.subTest(role=role):
                settings = replace(self.settings, role=role)
                marker = BetaDataVersion(settings.data_version_origin, role, "b" * 43, channel="directory")
                gate = HAOSVersionGate(settings, marker, monotonic=lambda: self.now)
                self.assertIsInstance(journal(gate=gate, binding=pairing, deadline=2, **providers), journal)
                self.assertIs(gate.settings, settings)
                with self.assertRaises(AttributeError):
                    gate.settings = replace(settings, installation=str(uuid4()))
                with self.assertRaises(AccessDenied):
                    journal(gate=gate, binding=other_installation, deadline=2, **providers)
