"""D21 preflight contract tests; no production authorization or mutations."""
import copy
import hashlib
import json
from pathlib import Path
import unittest
from uuid import uuid4

import rfc8785

from portal.access_policy import AccessDenied
from portal.assignment_sync import parse_request
from portal.peer_pairing import Binding

EXAMPLES = json.loads((Path(__file__).resolve().parents[2] /
                       "shared/contracts/v1/examples.json").read_text())


def digest(value):
    return hashlib.sha256(rfc8785.dumps(value)).hexdigest()


class AssignmentSyncPreflightTests(unittest.TestCase):
    def setUp(self):
        self.hello, self.exchange, self.pull, self.ack = copy.deepcopy(EXAMPLES["positive_sync"][:4])
        self.binding = Binding(self.hello["installation_id"], self.hello["peer_id"],
                               self.hello["security_epoch_id"], "1"*64, "2"*64)
        self.dstream = self.hello["body"]["state"]["outbound"]["stream_id"]
        self.pstream = self.hello["body"]["state"]["inbound"]["stream_id"]

    def parse(self, message, *, committed=0, high=0, endpoint=None):
        message["payload_sha256"] = digest(message["body"])
        return parse_request(rfc8785.dumps(message), endpoint=endpoint or message["endpoint"],
                             binding=self.binding, desktop_stream=self.dstream,
                             portal_stream=self.pstream, desktop_committed=committed, portal_high=high)

    def test_hello_exchange_pull_ack_and_exact_retry_candidate(self):
        for message in (self.hello, self.exchange, self.pull, self.ack):
            self.assertEqual(self.parse(message), message)
        # A parsed retry does not imply a durable result or ACK.
        self.assertEqual(self.parse(self.exchange, committed=1), self.exchange)

    def test_scope_and_identity_on_every_layer(self):
        for level in ("request", "batch", "event"):
            for key, value in (("installation_id", str(uuid4())), ("peer_id", str(uuid4())),
                               ("security_epoch_id", str(uuid4())), ("contract_version", "1.0.1")):
                with self.subTest(level=level, key=key):
                    message = copy.deepcopy(self.exchange)
                    batch = message["body"]["batch"]
                    target = {"request": message, "batch": batch, "event": batch["events"][0]}[level]
                    target[key] = value
                    with self.assertRaises(AccessDenied):
                        self.parse(message)
        for level in ("batch", "event"):
            with self.subTest(level=level):
                message = copy.deepcopy(self.exchange)
                batch = message["body"]["batch"]
                target = batch if level == "batch" else batch["events"][0]
                target["stream_id"] = str(uuid4())
                with self.assertRaises(AccessDenied):
                    self.parse(message)

    def test_gap_order_duplicate_and_overlap(self):
        batch = self.exchange["body"]["batch"]
        original = batch["events"][0]
        second = dict(original, event_id=str(uuid4()), stream_sequence=2)
        batch["events"].append(second)
        batch["to_sequence"] = 2
        self.parse(self.exchange)
        with self.assertRaises(AccessDenied):
            self.parse(self.exchange, committed=1)
        for altered in (dict(second, stream_sequence=3),
                        dict(second, event_id=original["event_id"])):
            batch["events"][1] = altered
            with self.assertRaises(AccessDenied):
                self.parse(self.exchange)
        batch["events"] = [dict(original, stream_sequence=3)]
        batch.update(from_sequence=3, to_sequence=3)
        with self.assertRaises(AccessDenied):
            self.parse(self.exchange)

    def test_event_hash_and_revision_relations(self):
        event = self.exchange["body"]["batch"]["events"][0]
        event["payload"]["card_revision"] += 1
        with self.assertRaises(AccessDenied):
            self.parse(self.exchange)
        event["payload_sha256"] = digest(event["payload"])
        event["card_revision"] = 1
        with self.assertRaises(AccessDenied):
            self.parse(self.exchange)
        event["card_revision"] = 2
        self.parse(self.exchange)

    def test_wrong_direction_and_out_of_scope_family(self):
        event = self.exchange["body"]["batch"]["events"][0]
        for kind in ("digital.return", "authorization.snapshot"):
            payload = next(p["payload"] for p in EXAMPLES["positive_event_payloads"]
                           if p["event_type"] == kind)
            event.update(event_type=kind, payload=payload, payload_sha256=digest(payload))
            with self.assertRaises(AccessDenied):
                self.parse(self.exchange)

    def test_ack_and_cursor_relations(self):
        ack = self.ack["body"]["ack"]
        ack["contiguous_sequence"] = 1
        with self.assertRaises(AccessDenied):
            self.parse(self.ack, high=1)
        ack["committed_watermark"] = 1
        with self.assertRaises(AccessDenied):
            self.parse(self.ack)
        self.parse(self.ack, high=1)
        ack["stream_id"] = self.dstream
        with self.assertRaises(AccessDenied):
            self.parse(self.ack, high=1)
        self.pull["body"]["receive_after"]["sequence"] = 1
        with self.assertRaises(AccessDenied):
            self.parse(self.pull)

    def test_endpoint_and_strict_json(self):
        with self.assertRaises(AccessDenied):
            self.parse(self.hello, endpoint="/v1/sync/exchange")
        raw = rfc8785.dumps(self.hello)
        for invalid in (raw[:-1] + b',"endpoint":"/v1/sync/hello"}',
                        raw.replace(b'"sequence":0', b'"sequence":NaN', 1),
                        b'{"a":1}', b''):
            with self.assertRaises(AccessDenied):
                parse_request(invalid, endpoint="/v1/sync/hello", binding=self.binding,
                              desktop_stream=self.dstream, portal_stream=self.pstream,
                              desktop_committed=0, portal_high=0)
