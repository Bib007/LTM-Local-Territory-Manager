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
from portal.fixture_proposal_delivery import VERSION, _Receiver, local_proposal_delivery
from portal.fixtures import fixture_id
from portal.publisher_proposals import SyntheticPublisherProposalQueue


class FixtureProposalDelivery(unittest.TestCase):
    def test_exact_acceptance_repeat_scope_and_signature(self):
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
        with (local_fixture_login(cfg, with_proposals=True) as auth,
              tempfile.TemporaryDirectory(prefix="ltm2-desktop-fictional-") as root,
              local_proposal_delivery(auth, Path(root)) as inbox):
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

            db.execute("BEGIN")
            queue_proposal("Rulles tilbage")
            sleep(.30)  # Allow a bridge scan while the proposal is uncommitted.
            self.assertEqual(inbox(), [])
            db.rollback()
            db.execute("BEGIN")
            queue_proposal("Leveres")
            db.commit()
            deadline = monotonic()+4
            while not inbox() and monotonic() < deadline:
                sleep(.1)
            self.assertEqual(inbox(), [{"name":"Leveres","reason":"Fiktiv grund"}])

    def test_no_bridge_for_regular_fixtures(self):
        cfg = PortalConfig(mode="test", port=18790)
        with local_fixture_login(cfg) as login, tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                with local_proposal_delivery(login, Path(root)):
                    self.fail("Default local login opened F71")
