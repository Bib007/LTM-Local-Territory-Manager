"""Proven committed tips, not trusted wire fields, correlate one D19 exchange."""
import copy
import json
import unittest
from uuid import uuid4

from portal.access_policy import AccessDenied
from portal.assignment_inbox import _pack
from scripts.ltm2_fictional_attempt_proof import begin, observe, require_claim
import test_portal_d21_durable_sync as paired


class ExactAttemptProofTests(unittest.TestCase):
    def test_exact_commit_response_and_both_transport_ends_are_required(self):
        fixture_type = type("ProofPairedFixture", (paired.DurableAssignmentTests,), {})
        self.addCleanup(fixture_type.doClassCleanups)
        fixture_type.setUpClass()
        fixture = fixture_type("test_d24_r1_three_returns_shared_ack_lost_reply_and_restart")
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.stage(fixture.digital, digital=True)
        source = fixture.witness()
        message = fixture.exchange(source, 1, 3)
        portal_socket = fixture.server
        attempt = begin(fixture.store, fixture.desktop, fixture.client, fixture.credential,
                        _pack(message), witness_key=fixture.witness_key)
        response = fixture.deliver(source, message)
        proof = observe(attempt, fixture.inbox, portal_socket, response)
        self.assertIs(proof["authorization"], False)
        self.assertEqual(proof["operation"], message["operation_id"])
        self.assertEqual(proof["portal"]["commit"], json.loads(response)["result"]["ack"]["commit_id"])
        require_claim(attempt, fixture.inbox, portal_socket, response, proof)
        for side in ("portal", "desktop"):
            forged = copy.deepcopy(proof)
            forged[side]["journal"] = "0"*64 if proof[side]["journal"] != "0"*64 else "1"*64
            with self.assertRaises(AccessDenied):
                require_claim(attempt, fixture.inbox, portal_socket, response, forged)
        fake = json.loads(response)
        fake["result"]["ack"]["commit_id"] = str(uuid4())
        with self.assertRaises(AccessDenied):
            observe(attempt, fixture.inbox, portal_socket, _pack(fake))
        fixture.connect_desktop()
        with self.assertRaises(AccessDenied):
            observe(attempt, fixture.inbox, fixture.server, response)
