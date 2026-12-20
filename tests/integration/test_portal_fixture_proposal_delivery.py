"""Private F71 fixture bridge only; no real Desktop proposal or sync authority."""
from pathlib import Path
import tempfile
from time import monotonic, sleep
import unittest
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from portal import content_profile as p
from portal.access_policy import AccessPolicy, Session
from portal.config import PortalConfig
from portal.fixture_login import local_fixture_login
from portal.content_transport import VerifiedEnvelope
from portal.fixture_proposal_delivery import STATUS_OPERATION, VERSION, _Receiver, local_proposal_delivery
from portal.fixtures import fixture_id
from portal.publisher_proposals import SyntheticPublisherProposalQueue


class FixtureProposalDelivery(unittest.TestCase):
    def test_exact_acceptance_repeat_scope_and_signature(self):
        self.assertIsNotNone(p.OP.fullmatch(STATUS_OPERATION))
        sender, desktop = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        uid = lambda: str(uuid4())
        row = dict(version=VERSION, installation=uid(), epoch=uid(), actor=uid(),
                   auth_revision=1, group=uid(), group_revision=1, proposal=uid(),
                   request=uid(), operation=uid(), payload_sha256="a"*64,
                   name="Fiktiv person", reason="Fiktiv begrundelse")
        raw = p.canonical(row)
        scope = tuple(row[k] for k in ("installation", "epoch", "actor", "auth_revision",
                                       "group", "group_revision"))
        with tempfile.TemporaryDirectory() as root:
            receiver = _Receiver(Path(root)/"inbox", sender.public_key(), desktop, scope)
            with self.assertRaises(InvalidSignature):
                receiver.deliver(raw, desktop.sign(raw))
            self.assertEqual(receiver.inbox(), [])
            ack, signature = receiver.deliver(raw, sender.sign(raw))
            desktop.public_key().verify(signature, ack)
            self.assertEqual(p.loads(ack)["digest"], p.digest(row))
            # The same bytes get the same durable receipt, not a second row.
            self.assertEqual(receiver.deliver(raw, sender.sign(raw)), (ack, signature))
            for changes in (dict(group=uid()), dict(epoch=uid()), dict(version="2.0.0"),
                            dict(name="Fiktivt skift"), dict(auth_revision=2)):
                changed = p.canonical({**row, **changes})
                with self.assertRaises(ValueError):
                    receiver.deliver(changed, sender.sign(changed))
            self.assertEqual(receiver.inbox(), [{"name":row["name"], "reason":row["reason"]}])

    def test_only_committed_authorized_queue_rows_reach_desktop(self):
        cfg = PortalConfig(mode="test", profile="load", port=18790)
        state = {}
        with (local_fixture_login(cfg, with_proposals=True, proposal_receipt=lambda key: state["observed"](key)) as auth,
              tempfile.TemporaryDirectory(prefix="ltm2-desktop-fictional-") as root,
              local_proposal_delivery(auth, Path(root)) as delivery):
            inbox, observed = delivery.inbox, delivery.observed
            state["observed"] = observed
            transport = auth.transport
            db = transport._db
            instance = transport.descriptor()
            session = Session(auth.account_id, fixture_id("publisher", 1), instance["installation_id"],
                              instance["security_epoch_id"], 1, "authenticated")
            policy = AccessPolicy(db, transport._b11._authority)
            queue = SyntheticPublisherProposalQueue(db, synthetic_enabled=True)

            def queue_proposal(name):
                checks = []
                request = str(uuid4())
                receipt = queue.enqueue(policy, session, {"name": name, "reason": "Fiktiv grund"},
                                        request_id=request, operation_id=str(uuid4()), final_checks=checks)
                checks[0]()
                self.assertEqual(receipt["status"], "pending_desktop")
                return receipt["proposal_id"]

            db.execute("BEGIN")
            rolled_back = queue_proposal("Rulles tilbage")
            sleep(.30)  # Allow a bridge scan while the proposal is uncommitted.
            self.assertEqual(inbox(), [])
            db.rollback()
            db.execute("BEGIN")
            delivered = queue_proposal("Leveres")
            db.commit()
            deadline = monotonic()+4
            while not observed(delivered) and monotonic() < deadline:
                sleep(.1)
            self.assertEqual(inbox(), [{"name":"Leveres","reason":"Fiktiv grund"}])
            self.assertTrue(observed(delivered))
            self.assertFalse(observed(rolled_back))
            def envelope(query):
                body = p.canonical(query)
                return VerifiedEnvelope(STATUS_OPERATION, body, p.digest(query),
                                        "", "", "", "", "", instance["installation_id"],
                                        instance["security_epoch_id"], "", 1, "", "", "", "", 0, 0, "")
            route = transport._routes[STATUS_OPERATION]
            db.execute("BEGIN")
            try:
                status = route.handler(policy, session, envelope({"proposal_id": delivered}))
                self.assertEqual(status.result["status"], "stored_in_fixture_desktop")
                self.assertIsNotNone(status.final_check())
                other_account, other_group = str(uuid4()), str(uuid4())
                own_group, = db.execute("SELECT group_id FROM e69_publisher_proposals WHERE proposal_id=?",
                                        (delivered,)).fetchone()
                for actor_id, group_id in ((other_account, own_group), (auth.account_id, other_group)):
                    db.execute("""
                        INSERT INTO e69_publisher_proposals
                        SELECT ?,epoch_id,?,auth_revision,?,group_revision,?,?,payload_sha256,name,reason
                        FROM e69_publisher_proposals WHERE proposal_id=?
                    """, (str(uuid4()), actor_id, group_id, str(uuid4()), str(uuid4()), delivered))
                latest = route.handler(policy, session, envelope({"latest": True}))
                self.assertEqual(latest.result, status.result)
                self.assertIsNotNone(latest.final_check())
                with self.assertRaises(p.Denied):
                    route.handler(policy, session, envelope({"proposal_id": str(uuid4())}))
            finally:
                db.rollback()

            # Restart the actual worker and re-check the committed signed
            # receipt. The same SQLite inbox is reused, not replaced.
            delivery.restart_fixture_worker()
            deadline = monotonic()+4
            while not observed(delivered) and monotonic() < deadline:
                sleep(.1)
            self.assertTrue(observed(delivered))
            self.assertFalse(observed(rolled_back))
            self.assertEqual(inbox(), [{"name":"Leveres","reason":"Fiktiv grund"}])
            db.execute("BEGIN")
            db.execute("UPDATE accounts SET enabled=0 WHERE account_id=?", (auth.account_id,))
            db.commit()
            with self.assertRaisesRegex(ValueError, "scope is no longer active"):
                delivery.restart_fixture_worker()
            self.assertFalse(observed(delivered))
            self.assertEqual(delivery.status(delivered), "pending_desktop")
            self.assertEqual(inbox(), [{"name":"Leveres","reason":"Fiktiv grund"}])

        with self.assertRaisesRegex(RuntimeError, "fixture is closed"):
            delivery.restart_fixture_worker()


    def test_receipt_uses_the_real_encrypted_b62_exchange(self):
        from datetime import datetime, timezone
        from unittest.mock import patch
        from portal.session_security import VerifiedBinding
        from test_portal_content_encryption import Client

        cfg = PortalConfig(mode="test", profile="load", port=18790)
        observed = {}
        with (local_fixture_login(cfg, with_proposals=True,
                                  proposal_receipt=lambda key: observed["lookup"](key)) as auth,
              tempfile.TemporaryDirectory(prefix="ltm2-desktop-fictional-") as root,
              local_proposal_delivery(auth, Path(root)) as delivery):
            lookup = delivery.observed
            observed["lookup"] = lookup
            initial = auth.transport
            d = initial.descriptor()
            scenario = type("Scenario", (), {"clock": staticmethod(lambda: datetime.now(timezone.utc))})()

            def passkey_canary(ctx, evidence):
                # Only this unit uses a canary; CI runs a real browser passkey as well.
                p.require(evidence.body == p.canonical({"assertion": "SYNTHETIC_ASSERTION_CANARY"}))
                return VerifiedBinding(auth.account_id, fixture_id("publisher", 1),
                                       d["installation_id"], d["security_epoch_id"], 1,
                                       evidence.client_id)

            scenario.transport = initial
            with (patch.object(initial._b11, "_verify_passkey", passkey_canary),
                  patch.object(initial, "_auth_rate", None),
                  patch.object(initial, "_auth_finalize", None)):
                client = Client(scenario).login()
            self.assertEqual(client.send(STATUS_OPERATION, {"latest": True}),
                             {"proposal_id": None, "status": "no_proposal"})
            saved = client.send("groups.publisher.propose", {"name":"Fiktivt navn", "reason":"Fiktiv grund",
                                                          "idempotency_key":str(uuid4())})
            expected = saved["proposal_id"]
            self.assertEqual(saved["status"], "pending_desktop")
            until = monotonic()+4
            while not lookup(expected) and monotonic() < until:
                sleep(.1)
            self.assertEqual(client.send(STATUS_OPERATION, {"proposal_id":expected}),
                             {"proposal_id":expected,"status":"stored_in_fixture_desktop"})
            self.assertEqual(client.send(STATUS_OPERATION, {"latest": True}),
                             {"proposal_id":expected,"status":"stored_in_fixture_desktop"})

    def test_no_bridge_for_regular_fixtures(self):
        cfg = PortalConfig(mode="test", port=18790)
        with local_fixture_login(cfg) as login, tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                with local_proposal_delivery(login, Path(root)):
                    self.fail("Default local login opened F71")
