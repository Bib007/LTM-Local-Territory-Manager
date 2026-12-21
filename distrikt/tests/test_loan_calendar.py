from datetime import date
import unittest

from loan_calendar import review_deadline


class LoanCalendarTests(unittest.TestCase):
    def test_calendar_months_clamp_at_month_end(self):
        for start, expected in (
                ("2023-10-31", date(2024, 2, 29)),
                ("2024-10-31", date(2025, 2, 28)),
                ("2026-08-31", date(2026, 12, 31)),
                ("2026-11-15", date(2027, 3, 15))):
            with self.subTest(start=start):
                self.assertEqual(review_deadline(start), expected)
