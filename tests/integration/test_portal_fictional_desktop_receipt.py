"""The operator report consumes evidence from real guarded Desktop adoption."""
import unittest

from desktop_inbox import OutboxQuarantined, adopt_portal_poll
from scripts.ltm2_fictional_desktop_receipt import summarize_desktop_receipt


class FictionalDesktopReceiptTests(unittest.TestCase):
    def test_idle_claim_only_and_full_guarded_desktop_receipts(self):
        from test_portal_d21_durable_sync import DurableAssignmentTests, uid

        class Fixture(DurableAssignmentTests):
            pass

        self.addCleanup(Fixture.doClassCleanups)
        Fixture.setUpClass()
        paired = Fixture("test_d66_c65_r2_authoritative_updates_and_historical_delete")
        self.addCleanup(paired.doCleanups)
        paired.setUp()

        source, digital = paired.d23_claim()
        paired.domain(source, "retain", evidence=paired.d22_action_evidence(
            source, digital, "loans.retain", completion_date=paired.d23_v2_day()))
        paired.domain(source, "return", evidence=paired.d22_action_evidence(
            source, digital, "loans.return", complete=False, loan_revision=2, cycle_revision=2))

        def summary(receipt):
            return summarize_desktop_receipt(paired.store, receipt)

        idle = {"state": "no_receipt", "actions": {"claims": 0, "reviews_kept": 0, "returns": 0}}
        self.assertEqual(summary(None), idle)
        first = adopt_portal_poll(*paired.d24_poll(source, 0, maximum=1))
        self.assertEqual(summary(first), {
            "state": "committed", "committed_through": 1,
            "actions": {"claims": 1, "reviews_kept": 0, "returns": 0},
        })
        full = adopt_portal_poll(*paired.d24_poll(source, 0))
        report = {"state": "committed", "committed_through": 3,
                  "actions": {"claims": 1, "reviews_kept": 1, "returns": 1}}
        self.assertEqual(summary(full), report)
        self.assertEqual(summary(None), idle)
        for receipt in (first, dict(full, commit_id=uid()), dict(full, stream_id=uid()),
                        dict(full, security_epoch_id=uid()), dict(full, committed_watermark=2),
                        dict(full, contiguous_sequence=0, committed_watermark=0)):
            with self.assertRaises(OutboxQuarantined):
                summary(receipt)
        paired.d24_r1_reopen()
        self.assertEqual(summary(full), report)
