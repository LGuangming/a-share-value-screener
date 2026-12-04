import unittest
from value_screener import bt05_h1_reference as h
from collections import Counter

class FullCalendarTests(unittest.TestCase):
    def test_independent_scheduled_counts_and_extension(self):
        days=h.scheduled()
        self.assertEqual(dict(Counter(d[:4] for d in days)),
                         {"2020":243,"2021":243,"2022":242,"2023":242,"2024":242,"2025":243})
        self.assertNotIn("2020-01-31",days)
        self.assertIn("2020-02-03",days)
        self.assertNotIn("2024-02-09",days)
        self.assertNotIn("2025-10-08",days)
        self.assertIn("2025-10-09",days)

if __name__=="__main__":unittest.main()
