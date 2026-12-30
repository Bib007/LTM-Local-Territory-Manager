"""Normal Desktop entrypoint admits renewal only on the exact expired outcome."""
from threading import RLock
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from haos_card_authorization import ExpiredFirstCardApproval
from haos_card_offer import CardOfferCandidate
from haos_normal_desktop_issue import issue_one_fictional_card


class OpeningRenewalEntryTests(unittest.TestCase):
    def issue(self):
        store=SimpleNamespace(lock=RLock(),revision="rev",require=lambda *_:{})
        return issue_one_fictional_card(store,object(),object(),"session",
            publisher_id="local",expected=CardOfferCandidate("card","account","publisher","group","rev"),
            paper_removed=True,gate=object(),portal_pointer=object(),deadline=monotonic()+10)

    def test_only_opted_in_expired_approval_uses_renewal(self):
        with (patch("haos_normal_desktop_issue._check_first_card_content"),
              patch("distrikt.app.haos_reviewed_card_sender._run_pending_exchange",
                    side_effect=ExpiredFirstCardApproval()),
              patch("haos_opening_renewal_review.issue_renewed_opening_personal",
                    return_value={"contiguous_sequence":5}) as renewed):
            with patch.dict("os.environ",{"LTM_OPENING_RENEWAL_REHEARSAL":"0"}):
                with self.assertRaises(ExpiredFirstCardApproval):
                    self.issue()
            renewed.assert_not_called()
            with patch.dict("os.environ",{"LTM_OPENING_RENEWAL_REHEARSAL":"1"}):
                self.assertEqual(self.issue(),{"contiguous_sequence":5})
            renewed.assert_called_once()

    def test_unknown_transport_result_is_not_replayed_as_renewal(self):
        with (patch.dict("os.environ",{"LTM_OPENING_RENEWAL_REHEARSAL":"1"}),
              patch("haos_normal_desktop_issue._check_first_card_content"),
              patch("distrikt.app.haos_reviewed_card_sender._run_pending_exchange",side_effect=TimeoutError),
              patch("haos_opening_renewal_review.issue_renewed_opening_personal") as renewed):
            with self.assertRaises(TimeoutError):
                self.issue()
            renewed.assert_not_called()
