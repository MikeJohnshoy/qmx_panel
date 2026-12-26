import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qmx_panel.menu_model import Node, enabled_tune_rates, load_tree

DATA = Path(__file__).resolve().parent / "data"


class TuneRateTests(unittest.TestCase):
    def test_rates_from_a_real_menu_read(self):
        _fw, root = load_tree(DATA / "menu_cache_fw_1_04_010.json")
        self.assertEqual(enabled_tune_rates(root), [10, 100, 500, 1000])

    def test_units_and_order(self):
        rows = [Node("10MHz", "YES"), Node("100kHz", "NO"), Node("1Hz", "YES"), Node("1kHz", "yes")]
        root = Node("Configuration", None, "group",
                    [Node("VFO tune rates", None, "submenu", rows)])
        self.assertEqual(enabled_tune_rates(root), [1, 1000, 10_000_000])

    def test_no_such_menu_gives_an_empty_list(self):
        self.assertEqual(enabled_tune_rates(Node("Configuration", None, "group", [])), [])

    def test_rit_rates_are_not_vfo_rates(self):
        root = Node("Configuration", None, "group",
                    [Node("RIT tune rates", None, "submenu", [Node("100Hz", "YES")])])
        self.assertEqual(enabled_tune_rates(root), [])


if __name__ == "__main__":
    unittest.main()
