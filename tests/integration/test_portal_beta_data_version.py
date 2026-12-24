"""Functional tests for isolated HAOS apps' common dataversion client."""
import json
from pathlib import Path
import ssl
import tempfile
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

    def test_operator_config_is_private_local_role_specific_and_cannot_trigger_requests(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            config = folder / "beta-data-version.json"
            self.assertIsNone(BetaDataVersion.from_haos_file(folder, role="desktop"))
            config.write_text(json.dumps({"origin": self.client.origin,
                                          "role": self.client.role, "token": self.key}))
            config.chmod(0o600)
            client = BetaDataVersion.from_haos_file(folder, role="desktop")
            self.assertEqual((client.origin, client.role), (self.client.origin, "desktop"))
            with self.assertRaises(ValueError):
                BetaDataVersion.from_haos_file(folder, role="portal")
            config.chmod(0o644)
            with self.assertRaises(ValueError):
                BetaDataVersion.from_haos_file(folder, role="desktop")
            self.connection.assert_not_called()

    def test_card_channel_never_falls_back_to_account_file_or_endpoint(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            account = folder / "beta-data-version.json"
            account.write_text(json.dumps({"origin": self.client.origin,
                                           "role": self.client.role, "token": self.key}))
            account.chmod(0o600)
            self.assertIsNone(BetaDataVersion.from_haos_file(folder, role="desktop", channel="cards"))
            config = folder / "beta-card-data-version.json"
            config.write_text(json.dumps({"origin": self.client.origin,
                                          "role": self.client.role, "token": "C" * 43}))
            config.chmod(0o600)
            client = BetaDataVersion.from_haos_file(folder, role="desktop", channel="cards")
            self.connection.assert_not_called()
            self.response.read.return_value = b'{"state":"verified"}'
            request = dict(op="verify", pair=PAIR)
            self.assertTrue(client(request))
            args, options = self.instance.request.call_args
            self.assertEqual(args, ("POST", "/v1/card-marker"))
            self.assertEqual(json.loads(options["body"]), request)
            self.assertEqual(options["headers"]["Authorization"], "Bearer " + "C" * 43)
            with self.assertRaises(ValueError):
                BetaDataVersion.from_haos_file(folder, role="desktop", channel="/other")

    def test_a_wrong_role_write_never_disturbs_the_current_marker(self):
        from portal.access_policy import AccessDenied
        from scripts.ltm2_fictional_pair_marker import resume_haos_beta_marker

        desktop = {"guard_revision": 8, "kind": "desktop"}
        portal = {"state": {"revision": 4}, "kind": "portal"}
        self.response.read.return_value = b'{"state":"verified"}'
        marker = resume_haos_beta_marker(self.client, desktop=desktop, portal=portal)
        with self.assertRaises(AccessDenied):
            marker.participant("portal")("prepare", "1" * 32, portal)
        self.instance.request.assert_called_once()
        self.assertTrue(marker.participant("desktop")("verify", None, desktop))

    def test_negotiation_verifies_live_revision_pointers_without_sending_journal(self):
        from portal.card_assignments import _pack
        from scripts.ltm2_fictional_pair_marker import negotiate_haos_beta_marker, _pointer

        desktop = {"guard_revision": 8, "kind": "desktop", "private": "TEST-PRIVATE-CARD"}
        portal = {"state": {"revision": 4}, "kind": "portal"}
        record = _pack({"purpose": "haos-beta-data-version", "side": "portal",
                        "pointer": _pointer("portal", portal)})
        stream = bytearray(b"LTMG41\x01" + len(record).to_bytes(2, "big") + record)
        connection, authorize = MagicMock(), MagicMock()

        def read(max_bytes):
            take = min(max_bytes, 3)
            part = bytes(stream[:take])
            del stream[:take]
            return part

        connection.recv.side_effect = read
        self.response.read.return_value = b'{"state":"verified"}'
        with patch.dict("os.environ", {"LTM_PRIVATE_PAIR_CANDIDATE": "1"}), \
                patch.object(BetaDataVersion, "from_haos_file", return_value=self.client):
            marker = negotiate_haos_beta_marker(
                "desktop", connection, local_journal=lambda: desktop, authorize=authorize)
        authorize.assert_called()
        self.assertEqual(authorize.call_count, 3)
        self.assertNotIn(b"TEST-PRIVATE-CARD", connection.sendall.call_args.args[0])
        self.assertEqual(json.loads(self.instance.request.call_args.kwargs["body"]), {
            "op": "verify", "pair": {"desktop": _pointer("desktop", desktop),
                                      "portal": _pointer("portal", portal)}})
        self.assertTrue(marker.participant("desktop")("verify", None, desktop))

    def test_negotiation_rejects_an_oversized_peer_frame_before_requesting_the_marker(self):
        from portal.access_policy import AccessDenied
        from scripts.ltm2_fictional_pair_marker import negotiate_haos_beta_marker

        connection = MagicMock()
        connection.recv.side_effect = [b"LTMG41\x01", (257).to_bytes(2, "big")]
        with patch.dict("os.environ", {"LTM_PRIVATE_PAIR_CANDIDATE": "1"}), \
                patch.object(BetaDataVersion, "from_haos_file", return_value=self.client):
            with self.assertRaises(AccessDenied):
                negotiate_haos_beta_marker("desktop", connection,
                    local_journal=lambda: {"guard_revision": 1}, authorize=MagicMock())
        self.connection.assert_not_called()
