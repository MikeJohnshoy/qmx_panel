import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qmx_panel.bands import digit_places, stepped


class DigitTests(unittest.TestCase):
    def test_places_follow_the_digits_not_the_dots(self):
        self.assertEqual(digit_places("7.074.000"), [6, None, 5, 4, 3, None, 2, 1, 0])
        self.assertEqual(digit_places("14.074.000"), [7, 6, None, 5, 4, 3, None, 2, 1, 0])
        self.assertEqual(digit_places("-.---.---"), [None] * 9)

    def test_stepping_changes_that_digit_with_carry(self):
        self.assertEqual(stepped(7_074_000, 3, 1), 7_075_000)
        self.assertEqual(stepped(7_074_000, 0, -1), 7_073_999)
        self.assertEqual(stepped(7_099_000, 3, 1), 7_100_000)          # carries into the next digits
        self.assertEqual(stepped(7_074_000, 6, -1), 6_074_000)


if __name__ == "__main__":
    unittest.main()
