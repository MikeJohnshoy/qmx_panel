import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qmx_panel import filters


class FilterTableTests(unittest.TestCase):
    def test_there_are_54_filters(self):
        self.assertEqual(len(filters.pairs()), 54)

    def test_valid_pairs(self):
        self.assertTrue(filters.valid(300, 700))
        self.assertTrue(filters.valid(150, 575))
        self.assertFalse(filters.valid(150, 600))       # no 150 Hz filter on 600 Hz
        self.assertFalse(filters.valid(175, 575))

    def test_centers_stay_in_range_and_are_multiples_of_25(self):
        for p, c in filters.pairs():
            self.assertTrue(filters.CENTER_MIN <= c <= filters.CENTER_MAX)
            self.assertEqual(c % 25, 0)

    def test_a_600_hz_pitch_has_filters_for_even_passbands(self):
        self.assertEqual([p for p in filters.PASSBANDS if filters.valid(p, 600)], [100, 200, 300, 400])

    def test_every_dot_has_its_own_place_and_a_click_on_it_finds_it(self):
        seen = set()
        for p, c in filters.pairs():
            x, y = filters.dot_position(p, c)
            self.assertNotIn((x, y), seen)
            seen.add((x, y))
            self.assertTrue(0 < x < filters.WIDTH and 0 < y < filters.HEIGHT)
            self.assertEqual(filters.nearest_pair(x, y), (p, c))
            self.assertEqual(filters.nearest_pair(x + 3, y - 3), (p, c))

    def test_a_click_far_from_any_dot_finds_nothing(self):
        self.assertIsNone(filters.nearest_pair(2, 2))


if __name__ == "__main__":
    unittest.main()
