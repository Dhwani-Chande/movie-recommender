import unittest

from scripts.serving.check_service import percentile


class PercentileTests(unittest.TestCase):
    def test_nearest_rank(self):
        self.assertEqual(percentile([4, 1, 3, 2], 50), 2)
        self.assertEqual(percentile([4, 1, 3, 2], 95), 4)
        self.assertEqual(percentile([7], 99), 7)
