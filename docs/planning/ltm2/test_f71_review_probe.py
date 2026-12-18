"""Fictional inputs only. Run outside product CI before review."""
import copy
import unittest

from f71_review_probe import NeedsReview, proposed_action


class ReviewProbe(unittest.TestCase):
    def setUp(self):
        self.proposal = {"group_id": "test-a", "name": "  Fiktiv Åse  "}
        self.people = [
            {"id": "p1", "group_id": "test-a", "name": "Fiktiv Åse"},
            {"id": "p2", "group_id": "test-b", "name": "Fiktiv Ali",
             "aliases": ["Fiktiv Åse"]},
            {"id": "p3", "group_id": "test-a", "name": "Fiktiv Jytte"},
        ]

    def decide(self, **choice):
        return proposed_action(self.proposal, people=self.people,
                               current_revision=4, reviewed_revision=4, **choice)

    def test_existing_same_group_only(self):
        self.assertEqual(self.decide(selected_existing_id="p1"),
                         {"action": "link", "publisher_id": "p1", "group_id": "test-a"})
        for invalid in ("p2", "p3", "missing"):
            with self.subTest(invalid=invalid), self.assertRaises(NeedsReview):
                self.decide(selected_existing_id=invalid)

    def test_new_unique_name_with_group_from_proposal(self):
        self.assertEqual(self.decide(new_name=" Fiktiv Else "),
                         {"action": "propose_create", "name": "Fiktiv Else", "group_id": "test-a"})
        for invalid in ("FIKTIV ÅSE", "fiktiv ali", "  ", "x" * 101, "Linje\nTo"):
            with self.subTest(invalid=invalid), self.assertRaises(NeedsReview):
                self.decide(new_name=invalid)

    def test_stale_review_and_moved_target_fail_closed(self):
        with self.assertRaises(NeedsReview):
            proposed_action(self.proposal, people=self.people, current_revision=5,
                            reviewed_revision=4, selected_existing_id="p1")
        self.people[0]["group_id"] = "test-b"
        with self.assertRaises(NeedsReview):
            self.decide(selected_existing_id="p1")

    def test_ambiguous_decision_and_no_mutation(self):
        before = copy.deepcopy(self.people)
        for choice in ({}, {"selected_existing_id": "p1", "new_name": "Fiktiv Else"}):
            with self.subTest(choice=choice), self.assertRaises(NeedsReview):
                self.decide(**choice)
        self.decide(selected_existing_id="p1")
        self.decide(new_name="Fiktiv Else")
        self.assertEqual(self.people, before)


if __name__ == "__main__":
    unittest.main()
