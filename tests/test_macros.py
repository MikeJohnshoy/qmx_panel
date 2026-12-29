import tempfile
import time
import unittest
from qmx_panel.macros import cw_seconds
from pathlib import Path

from test_link import Fake, started, wait_for      # tests/ is on sys.path through discover
from qmx_panel import macros
from qmx_panel.link import ALLOWED
from qmx_panel.settings import Settings


class TextTests(unittest.TestCase):
    def test_fields_are_filled_in(self):
        fields = [["MYCALL", "KB2ML"], ["Park", "US-1234"]]
        self.assertEqual(macros.expand("DE {MYCALL} {park}", fields), "DE KB2ML US-1234")

    def test_an_empty_or_unknown_field_stops_the_macro(self):
        for text in ("{PARK}", "{NAME}"):
            with self.assertRaises(ValueError):
                macros.expand(text, [["PARK", " "]])

    def test_text_is_capitalized_and_checked(self):
        self.assertEqual(macros.cw_text("  cq  de kb2ml/p  k "), "CQ DE KB2ML/P K")
        for bad in ("A;TX", "{X}", "A" * 81):
            with self.assertRaises(ValueError):
                macros.cw_text(bad)

    def test_a_cw_command_cannot_carry_another_command_or_a_line_end(self):
        for cmd in ("KY A;TX;", "KY A\r;", "KY ;", "KY " + "A" * 81 + ";"):
            self.assertIsNone(ALLOWED.fullmatch(cmd), cmd)

    def test_macros_and_fields_are_saved(self):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(Path(d) / "s.json")
            pairs = [["A", "B"]] * macros.MACRO_COUNT
            s.set("macros", pairs)
            s.set("fields", [["MYCALL", "W2JON"]])
            t = Settings(Path(d) / "s.json")
            self.assertEqual((t["macros"], t["fields"]), (pairs, [["MYCALL", "W2JON"]]))
            with self.assertRaises(ValueError):
                t.set("macros", pairs[:3])


class SendTests(unittest.TestCase):
    def test_text_reaches_the_radio_and_stop_unkeys(self):
        f = Fake()
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().connected))
            link.send_cw("cq de")
            self.assertTrue(wait_for(lambda: "".join(f.keyed_text) == "CQ DE", 15))
            link.stop_cw()
            self.assertTrue(wait_for(lambda: "RX" in f.cat_log))
        finally:
            link.stop()

    def test_closing_after_sending_unkeys(self):
        f = Fake()
        link = started(f)
        self.assertTrue(wait_for(lambda: link.status().connected))
        link.send_cw("TEST")
        self.assertTrue(wait_for(lambda: f.keyed_text))
        link.stop()
        self.assertIn("RX", f.cat_log[f.cat_log.index("KY T"):])

    def test_only_a_little_is_in_the_radio_and_stop_drops_the_rest(self):
        f = Fake()
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().wpm))
            link.send_cw("TEST TEST TEST KB2ML")
            self.assertTrue(wait_for(lambda: f.keyed_text))
            time.sleep(0.5)
            link.stop_cw()
            time.sleep(1.5)
            sent = "".join(f.keyed_text)
            self.assertTrue("TEST TEST TEST KB2ML".startswith(sent) and len(sent) < 8, sent)
        finally:
            link.stop()

    def test_the_key_stopping_the_radio_drops_the_rest(self):
        f = Fake()
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().wpm))
            link.send_cw("TEST TEST TEST KB2ML")
            self.assertTrue(wait_for(lambda: f.keyed_text))
            f.ky_state = "2"                  # the radio has nothing left to send
            self.assertTrue(wait_for(lambda: "stopped at the radio" in link.status().event[1], 5))
            count = len(f.keyed_text)
            time.sleep(1.5)
            self.assertEqual(len(f.keyed_text), count)
        finally:
            link.stop()

    def test_how_long_text_takes(self):
        self.assertAlmostEqual(cw_seconds("PARIS ", 20), 3.0, places=2)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.f = Fake()
        self.link = started(self.f)
        self.addCleanup(self.link.stop)

    def test_presets_and_messages_are_read(self):
        self.f.mm["messages|message 3"] = "TU 73 EE"
        self.assertTrue(wait_for(lambda: None not in self.link.status().presets + self.link.status().messages, 5))
        st = self.link.status()
        self.assertEqual((st.presets[0], st.presets[1], st.messages[2], st.messages[0]),
                         (7_034_700, 0, "TU 73 EE", ""))

    def test_a_save_is_written_and_read_back(self):
        self.assertTrue(wait_for(lambda: self.link.status().connected))
        self.link.save_preset(16, 14_060_000)
        self.link.save_message(12, "cq de kb2ml")
        self.assertTrue(wait_for(lambda: self.link.status().event[0] == 2, 5))
        self.assertEqual(self.f.mm["presets|preset 16"], "14060000")
        self.assertEqual(self.link.status().messages[11], "CQ DE KB2ML")
        self.assertIn("saved", self.link.status().event[1])

    def test_bad_saves_are_refused(self):
        for call in (lambda: self.link.save_preset(17, 7_000_000), lambda: self.link.save_preset(1, 5),
                     lambda: self.link.save_message(0, "A"), lambda: self.link.save_message(1, ""),
                     lambda: self.link.save_message(1, "A" * 51), lambda: self.link.save_message(1, "A;TX")):
            with self.assertRaises(ValueError):
                call()


if __name__ == "__main__":
    unittest.main()
