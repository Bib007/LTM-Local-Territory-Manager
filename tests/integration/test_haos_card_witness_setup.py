"""Normal app configuration and the explicit operator-only first version write."""
import json
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from portal import haos_pair_setup as setup
from portal.access_policy import AccessDenied
from portal.beta_data_version import BetaDataVersion
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from scripts import provision_haos_card_witness as operator
from uuid import uuid4


class CardWitnessSetupTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.env = self.enterContext(patch.object(setup, "isolated_owned_login_image", return_value=False))
        self.config = HAOSDeployment(str(uuid4()), "desktop", BETA_ORIGIN, "https://" + operator.HOST)
        self.account_token, self.card_token, self.admin_token = "a"*43, "b"*43, "c"*43
        self.pair = {role: {"revision": 1, "digest": digit*64}
                     for role, digit in (("desktop", "d"), ("portal", "e"))}

    def file(self, file, value):
        path = self.home / file
        path.write_text(value)
        path.chmod(0o600)
        return path

    def test_role_config_never_uses_login_token_and_never_replaces_existing_token(self):
        with patch("portal.beta_data_version.HTTPSConnection") as remote:
            with self.assertRaises(AccessDenied):
                setup._install_card_marker(self.home,self.config,self.card_token)
            setup._install_marker(self.home,self.config,self.account_token)
            with self.assertRaises(AccessDenied):
                setup._install_card_marker(self.home,self.config,self.account_token)
            setup._install_card_marker(self.home,self.config,self.card_token)
            setup._install_card_marker(self.home,self.config,self.card_token)
            path = self.home / "beta-card-data-version.json"
            original = path.read_bytes()
            with self.assertRaises(AccessDenied):
                setup._install_card_marker(self.home,self.config,self.admin_token)
            self.assertEqual(path.read_bytes(),original)
            self.assertEqual(BetaDataVersion.from_haos_file(self.home,role="desktop")._token,self.account_token)
            remote.assert_not_called()

    def test_invalid_card_option_does_not_abort_account_pairing(self):
        setup._install_marker(self.home,self.config,self.account_token)
        with patch("builtins.print") as status:
            self.assertIsNone(setup._prepare_card_marker_option(
                self.home, self.config, {"card_version_token": self.account_token}))
        self.assertNotIn(self.account_token,str(status.call_args))
        self.assertIsNone(BetaDataVersion.from_haos_file(self.home,role="desktop",channel="cards"))

    def test_operator_sends_one_fixed_card_endpoint_and_only_version_metadata(self):
        token = self.file("operator-token", self.admin_token + "\n")
        pair = self.file("card-pointers.json", json.dumps(self.pair))
        with patch.object(operator,"HTTPSConnection") as https:
            response = https.return_value.getresponse.return_value.__enter__.return_value
            response.status = 201
            response.getheader.return_value = "application/json"
            response.read.return_value = b'{"state":"provisioned"}'
            operator.provision(token,pair)
            self.assertEqual(https.call_args.args,(operator.HOST,443))
            self.assertEqual(https.call_args.kwargs["context"].verify_mode,ssl.CERT_REQUIRED)
            req = https.return_value.request
            self.assertEqual(req.call_args.args,("POST","/v1/card-marker"))
            self.assertEqual(json.loads(req.call_args.kwargs["body"]), {"op":"provision","pair":self.pair})
            response.status = 409
            with self.assertRaises(ValueError):
                operator.provision(token,pair)
            self.assertEqual(req.call_count,2)

    def test_rejects_noninitial_or_extra_payload_before_connecting(self):
        token = self.file("operator-token", self.admin_token)
        with patch.object(operator,"HTTPSConnection") as https:
            for pair in (
                {**self.pair, "card": "must not leave the app"},
                {**self.pair, "portal": {"revision": 2, "digest": "e"*64}},
            ):
                with self.assertRaises(ValueError):
                    operator.provision(token,self.file("pointers",json.dumps(pair)))
            https.assert_not_called()


if __name__ == "__main__":
    unittest.main()
