"""Exercise the administrator's local terminal step with the real D66 fixture."""
from contextlib import closing
from dataclasses import replace
from io import StringIO
import sqlite3
import unittest
from unittest.mock import patch

from desktop_inbox import OutboxQuarantined, adopt_portal_poll, pending_ib_reviews
from portal.card_assignments import _load, _pack
from profile_accounts import ProfileAccounts
from scripts.ltm2_fictional_ib_review import review_fictional_ib_case, review_fictional_ib_note


class DesktopFictionalIBReviewTests(unittest.TestCase):
    def test_missing_revision_is_not_approvable_in_terminal(self):
        item = {"kind": "ib.delete.request", "territory_number": "TEST-1",
                "affected_entry": None, "case_id": "not-printed",
                "request_event_id": "not-printed", "request_payload_sha256": "not-printed"}
        output = StringIO()
        with patch("scripts.ltm2_fictional_ib_review.pending_ib_reviews", return_value=[item]), \
                patch("scripts.ltm2_fictional_ib_review.decide_ib_case") as decision:
            self.assertFalse(review_fictional_ib_case(
                self, self, "fixture", stdin=StringIO("1\nGODKEND\n"), stdout=output))
            decision.assert_not_called()
        self.assertIn("Posten kan ikke godkendes.", output.getvalue())
        self.assertNotIn("not-printed", output.getvalue())

    def test_operator_decisions_reach_portal_after_explicit_confirmation(self):
        # Reuse the same guarded Desktop, paired link and scoped Portal case
        # fixture as the D66 integration suite, not a second fake of the API.
        from test_portal_d21_durable_sync import DurableAssignmentTests, digest, uid

        class Fixture(DurableAssignmentTests):
            pass

        self.addCleanup(Fixture.doClassCleanups)
        Fixture.setUpClass()
        paired = Fixture("test_d66_c65_r2_authoritative_updates_and_historical_delete")
        self.addCleanup(paired.doCleanups)
        paired.setUp()
        source, digital = paired.d23_claim()
        material = paired.material_evidence(source, digital)

        def submit(note):
            body = dict(_load(material.body), note=note, ib_date=paired.d23_v2_day(),
                        idempotency_key=uid())
            evidence = replace(material, operation="ib.note.requests",
                               request_id=uid(), operation_id=uid(), body=_pack(body),
                               payload_sha256=digest(body))
            return paired.domain(paired.witness(), "ib.note.requests", evidence=evidence)

        approved = submit("Fiktiv note til godkendelse")
        rejected = submit("Fiktiv note til afvisning")
        conflicted = submit("Fiktiv note med konflikt")
        adopt_portal_poll(*paired.d24_poll(paired.witness(), 0))

        accounts = ProfileAccounts(paired.root)
        accounts.bootstrap("Fiktiv IB-administrator", "Fictional test password 20!")
        token = accounts.login("Fiktiv IB-administrator", "Fictional test password 20!", "TEST-D66")
        reader_role = accounts.save_role(token, "Fiktiv læser", ["ib.view"])
        accounts.save_user(token, "Fiktiv læser", [reader_role], password="Fictional reader password 20!")
        reader = accounts.login("Fiktiv læser", "Fictional reader password 20!", "TEST-D66-reader")
        output = StringIO()
        with self.assertRaises(OutboxQuarantined):
            review_fictional_ib_note(paired.store, accounts, reader,
                                     stdin=StringIO("1\nGODKEND\n"), stdout=output)
        self.assertEqual("", output.getvalue())
        self.assertFalse(review_fictional_ib_note(paired.store, accounts, token,
                                                 stdin=StringIO("1\n\n"), stdout=output))
        self.assertEqual(len(pending_ib_reviews(paired.store, accounts, token)), 3)
        self.assertIn("Fiktiv note til godkendelse", output.getvalue())
        self.assertNotIn(approved["case_id"], output.getvalue())
        self.assertNotIn(rejected["case_id"], output.getvalue())

        for decision in ("GODKEND", "AFVIS"):
            self.assertTrue(review_fictional_ib_note(
                paired.store, accounts, token, stdin=StringIO("1\n" + decision + "\n"), stdout=output))
        # Simulate the domain finding a conflicting target after the
        # operator's preview. The guarded write and Portal import are real.
        with patch("desktop_ib_sync._apply", return_value=("conflict", None)):
            self.assertTrue(review_fictional_ib_note(
                paired.store, accounts, token, stdin=StringIO("1\nGODKEND\n"), stdout=output))
        display = output.getvalue()
        self.assertIn("Godkendt i Desktop. Portal er ikke bekræftet endnu.", display)
        self.assertIn("Afvist i Desktop. Portal er ikke bekræftet endnu.", display)
        self.assertIn("Konflikt i Desktop. IB-posten blev ikke ændret. Portal er ikke bekræftet endnu.", display)
        self.assertNotIn(conflicted["case_id"], display)
        self.assertEqual(pending_ib_reviews(paired.store, accounts, token), [])

        def portal_statuses():
            with closing(sqlite3.connect(paired.path)) as db:
                return dict(db.execute("SELECT case_id,status FROM c65_cases"))

        self.assertEqual(portal_statuses(), {approved["case_id"]: "pending_admin",
                                            rejected["case_id"]: "pending_admin",
                                            conflicted["case_id"]: "pending_admin"})
        source = paired.witness()
        current = paired.snapshot_portal()["c16_source"][0][3]
        paired.deliver(source, paired.exchange(source, current + 1, len(source.snapshot["events"])))
        self.assertEqual(portal_statuses(), {approved["case_id"]: "approved",
                                            rejected["case_id"]: "rejected",
                                            conflicted["case_id"]: "conflict"})
