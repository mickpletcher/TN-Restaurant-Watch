import unittest
from datetime import date
from periods import backfill_months, closed_months

class Windows(unittest.TestCase):
    def test_new_year_and_late_posting_recheck(self):
        self.assertEqual(list(closed_months(date(2027, 1, 1))), [
            (date(2026, 12, 1), date(2027, 1, 1)),
            (date(2026, 11, 1), date(2026, 12, 1)),
        ])

    def test_leap_year_backfill(self):
        self.assertEqual(list(backfill_months(date(2024, 2, 1), date(2024, 4, 1))), [
            (date(2024, 2, 1), date(2024, 3, 1)),
            (date(2024, 3, 1), date(2024, 4, 1)),
        ])

    def test_unverified_partial_window_not_a_month(self):
        with self.assertRaises(ValueError):
            list(backfill_months(date(2024, 2, 15), date(2024, 4, 1)))
