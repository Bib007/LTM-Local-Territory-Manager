"""Fictional group admission through the actual C17/C64 transaction."""
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import threading
import unittest

import test_portal_card_assignments as c16
import test_portal_card_delivery as c17
from portal.access_policy import AccessDenied, AccessPolicy
from portal.account_administration import AccountCommand
from portal.fixtures import fixture_id, generate
from portal.shared_group_card_delivery import GroupReservationAudience, SharedGroupCardDelivery
from portal.storage import initialize_fresh


class GroupSetup(c17.Setup):
    def __init__(self, db):
        self.audiences = {}
        super().__init__(db)

    def service(self, db, source):
        super().service(db, source)  # Install the actual C17 test material verifier.
        return SharedGroupCardDelivery(db, self.accounts(db), authority=source,
                                       stream_id=self.pstream, clock=self.clock,
                                       audience_for=lambda *keys: self.audiences.get(keys[:2]))

    def approve(self, data, **changes):
        keys = ("card_id", "generation", "handover_id", "card_revision", "projection_revision")
        proof = GroupReservationAudience(**{k: data[k] for k in keys},
                                         group_id=self.g, freshness=self.fresh())
        self.audiences[(proof.card_id, proof.generation)] = replace(proof, **changes)
        return {k: data[k] for k in keys}


class SharedGroupCardsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "portal.sqlite3"
        self.db = self.connect()
        initialize_fresh(self.db, generate("small"))
        self.f = GroupSetup(self.db)

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=5, check_same_thread=False)
        db.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(db.close)
        return db

    def prepare(self):
        card = self.f.projection()
        self.f.ingest("card.projection.upsert", card)
        grant = self.f.approve(card)
        return card, grant

    def available(self, session, *, checks=None):
        with self.f.tx():
            policy = AccessPolicy(self.db, self.f.api, clock=self.f.clock)
            result = self.f.api.available(policy, session, final_checks=checks)
            if checks:
                for check in checks:
                    check()
            return result["cards"]

    def test_group_scope_and_minimal_listing(self):
        card, grant = self.prepare()
        self.f.ingest("reservation.grant", grant)
        listed = self.available(self.f.session(), checks=[])
        self.assertEqual([x["card_id"] for x in listed], [card["card_id"]])
        self.assertTrue({"addresses", "street_lines", "s12_front"}.isdisjoint(listed[0]))
        self.assertEqual(self.available(self.f.session(other=True)), [])
        with self.assertRaises(AccessDenied):
            self.f.claim(self.f.evidence(self.f.body(card)), other=True)
        self.assertEqual(self.f.outgoing(), [])
        proof = self.f.audiences.pop((card["card_id"], card["generation"]))
        self.assertEqual(self.available(self.f.session()), [])
        self.f.audiences[(card["card_id"], card["generation"])] = replace(proof, projection_revision=999)
        with self.assertRaises(AccessDenied):
            self.f.claim(self.f.evidence(self.f.body(card)))

    def test_grant_without_explicit_matching_group_proof_is_denied(self):
        card, grant = self.prepare()
        self.f.audiences.clear()
        with self.assertRaises(AccessDenied):
            self.f.ingest("reservation.grant", grant)
        self.assertEqual(self.available(self.f.session()), [])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM c64_reservations").fetchone()[0], 0)

    def test_scope_change_during_claim_leaves_reservation_unclaimed(self):
        card, grant = self.prepare()
        self.f.ingest("reservation.grant", grant)
        self.f.after_front = lambda: self.f.approve(card, group_id=fixture_id("group", 2))
        with self.assertRaises(AccessDenied):
            self.f.claim(self.f.evidence(self.f.body(card)))
        self.assertEqual(self.f.outgoing(), [])
        self.assertEqual(self.db.execute("SELECT state FROM c64_reservations").fetchone()[0], "digital_ready")

    def test_two_publishers_in_group_can_see_but_only_one_can_claim(self):
        card, grant = self.prepare()
        self.f.ingest("reservation.grant", grant)
        account, publisher = (fixture_id(k, 3) for k in ("account", "publisher"))
        with self.f.tx():
            self.f.api._accounts.apply(AccountCommand("create", account, publisher, 0, 1))
            self.f.api._accounts.apply(AccountCommand("snapshot", account, publisher, 1, 1,
                                                       role="publisher", group_id=self.f.g, enabled=True))
        first = self.f.session()
        second = replace(first, account_id=account, publisher_id=publisher)
        self.assertEqual(len(self.available(first)), 1)
        self.assertEqual(len(self.available(second)), 1)
        start = threading.Barrier(2)
        results, errors = [], []

        def worker(session):
            try:
                db = self.connect()
                api = self.f.service(db, c16.SyntheticAuthority(self.f, db))
                evidence = self.f.evidence(self.f.body(card))
                start.wait(timeout=3)
                try:
                    self.f.claim(evidence, db=db, api=api, session=session)
                    results.append("claimed")
                except AccessDenied:
                    results.append("denied")
            except Exception as exc:
                errors.append(exc)

        workers = [threading.Thread(target=worker, args=(session,)) for session in (first, second)]
        for thread in workers:
            thread.start()
        for thread in workers:
            thread.join(8)
        self.assertFalse(any(thread.is_alive() for thread in workers))
        self.assertEqual(errors, [])
        self.assertCountEqual(results, ["claimed", "denied"])
        self.assertEqual(len(self.f.outgoing()), 1)
        self.assertEqual(self.available(first), [])
        self.assertEqual(self.available(second), [])
