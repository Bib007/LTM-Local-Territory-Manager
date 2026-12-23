"""Functional tests for isolated HAOS apps' common dataversion client."""
import json
import ssl
import unittest
from unittest.mock import patch, MagicMock

from portal.beta_data_version import BetaDataVersion


PAIR = {"desktop": {"revision": 2, "digest": "a" * 64},
        "portal": {"revision": 1, "digest": "b" * 64}}


class BetaDataVersionTests(unittest.TestCase):
    def setUp(self):
        self.key = "T" * 43
        self.client = BetaDataVersion("https://witness.example.test", "desktop", self.key)
        self.connection = self.enterContext(patch("portal.beta_data_version.HTTPSConnection"))
        self.instance = self.connection.return_value
        self.response = MagicMock()
        self.instance.getresponse.return_value.__enter__.return_value = self.response
        self.response.status = 200
        self.response.getheader.return_value = "application/json"

    def test_compare_and_advance_send_only_metadata_to_one_https_origin(self):
        for op, state in (("verify", "verified"), ("prepare", "held"), ("finish", "committed")):
            with self.subTest(op=op):
                fields = dict(op=op, pair=PAIR, **({"ticket": "c" * 32, "side": "desktop"} if op != "verify" else {}))
                self.response.read.return_value = json.dumps({"state": state}).encode()
                self.assertTrue(self.client(fields))
                args, options = self.instance.request.call_args
                self.assertEqual(args, ("POST", "/v1/marker"))
                self.assertEqual(json.loads(options["body"]), fields)
                self.assertEqual(options["headers"]["Authorization"], "Bearer " + self.key)
        args, kwargs = self.connection.call_args
        self.assertEqual(args, ("witness.example.test", 443))
        self.assertTrue(kwargs["context"].check_hostname)
        self.assertEqual(kwargs["context"].verify_mode, ssl.CERT_REQUIRED)
        self.assertNotIn(self.key, repr(self.client))

    def test_unavailable_or_nonmatching_reply_stops_without_a_retry(self):
        fields = dict(op="verify", pair=PAIR)
        self.response.status = 307  # A configured marker never changes URL.
        self.assertFalse(self.client(fields))
        self.instance.request.assert_called_once()
        self.response.read.assert_not_called()
        self.response.status = 200
        self.response.read.return_value = b'{"state":"verified","extra":false}'
        self.assertFalse(self.client(fields))
        self.instance.getresponse.side_effect = TimeoutError
        self.assertFalse(self.client(fields))
        self.assertEqual(self.instance.request.call_count, 3)

    def test_runtime_resume_uses_observed_revisions_and_does_not_provision(self):
        from portal.access_policy import AccessDenied
        from scripts.ltm2_fictional_pair_marker import resume_haos_beta_marker

        desktop = {"guard_revision": 8, "kind": "desktop"}
        portal = {"state": {"revision": 4}, "kind": "portal"}
        approved = dict(desktop=desktop, portal=portal)
        self.response.read.return_value = b'{"state":"verified"}'
        marker = resume_haos_beta_marker(self.client, **approved)
        self.assertTrue(marker.participant("desktop")("verify", None, desktop))
        for call in self.instance.request.call_args_list:
            payload = json.loads(call.kwargs["body"])
            self.assertEqual(payload["op"], "verify")
            self.assertEqual([payload["pair"][role]["revision"] for role in ("desktop", "portal")], [8, 4])
        self.response.status = 409
        with self.assertRaises(AccessDenied):
            resume_haos_beta_marker(self.client, **approved)
        self.assertEqual(self.instance.request.call_count, 3)

    def test_marker_credentials_stay_local_for_unrelated_operations(self):
        self.assertFalse(self.client(dict(op="provision", pair=PAIR)))
        self.assertFalse(self.client(dict(op="prepare", pair=PAIR, side="portal", ticket="a" * 32)))
        self.assertFalse(self.client(dict(op="verify", pair=PAIR, card="TEST-001")))
        self.connection.assert_not_called()
        with self.assertRaises(ValueError):
            BetaDataVersion("http://witness.example.test", "desktop", self.key)
