import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_qmx import FakeQMX
from qmx_panel import tx_guard
from qmx_panel.term import DOWN, ENTER, QUIT, UP, TermSession
from qmx_panel.terminal_core import TerminalController, key_to_bytes

FAST = dict(quiet=0.0, wait=0.2)


class Fake(FakeQMX):
    def __call__(self):
        return self
    port = baudrate = timeout = write_timeout = dtr = rts = None


def ctl(f, **kw):
    return TerminalController("COM9", factory=f, term_kw=FAST, **kw)


def settle(c):
    import time
    time.sleep(0.15)


class KeyTests(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(key_to_bytes("Up", ""), UP)
        self.assertEqual(key_to_bytes("Return", "\r"), ENTER)
        self.assertEqual(key_to_bytes("BackSpace", "\x08"), b"\x7f")   # not 0x08
        self.assertEqual(key_to_bytes("q", "\x11", ctrl=True), QUIT)
        self.assertIsNone(key_to_bytes("c", "\x03", ctrl=True))        # no other Ctrl keys
        self.assertEqual(key_to_bytes("a", "a"), b"a")
        self.assertIsNone(key_to_bytes("F5", ""))

    def test_guard(self):
        for row in ("RF filter sweep", "Image sweep", "PA mod test", "Test ADC I/Q",
                    "SSB Calibration", "Beacon"):
            self.assertTrue(tx_guard.row_transmits(row), row)
        self.assertIsNone(tx_guard.row_transmits("Diagnostics"))
        self.assertIsNone(tx_guard.row_transmits("Keyer mode"))
        self.assertTrue(tx_guard.key_transmits("t", "Diagnostics screen"))
        self.assertIsNone(tx_guard.key_transmits("t", "Message 1"))


class ControllerTests(unittest.TestCase):
    def test_open_close_restores_radio(self):
        f = Fake()
        c = ctl(f)
        c.open()
        self.assertTrue(c.is_open and f.term)
        f.state["FA"] = "00001840100"                      # the menu moved the dial
        self.assertTrue(c.close())
        self.assertFalse(f.term)
        self.assertEqual(f.state["FA"], "00007041910")

    def test_enter_refused_on_transmitting_rows(self):
        f = Fake()
        c = ctl(f)
        c.open()
        c.sess.key(DOWN)                                    # Hardware tests
        self.assertEqual(c.send_key(ENTER), (True, ""))     # entering the menu itself is fine
        settle(c)
        c.sess.pump()
        for _ in range(6):
            c.sess.key(DOWN)                                # down to a sweep/PA row
            sel = c.sess.selected()
            if tx_guard.row_transmits(sel[1]):
                ok, why = c.send_key(ENTER)
                self.assertFalse(ok)
                self.assertIn("Refused", why)
        c.close()
        self.assertFalse(f.transmitted)

    def test_close_from_deep_menu(self):
        f = Fake()
        c = ctl(f)
        c.open()
        c.send_key(ENTER); settle(c)                        # into Configuration
        c.send_key(DOWN); c.send_key(ENTER); settle(c)      # into a group
        c.send_key(ENTER); settle(c)                        # into a sub-menu
        self.assertTrue(c.close())
        self.assertFalse(f.term)
        self.assertEqual(f.keys.count(QUIT) >= 1, True)

    def test_idle_closes(self):
        f = Fake()
        c = ctl(f, idle_seconds=0.05)
        c.open()
        import time
        time.sleep(0.1)
        self.assertTrue(c.check_idle())
        self.assertFalse(f.term)

    def test_resumes_radio_left_in_menus_without_sending_cr(self):
        f = Fake()
        c = ctl(f)
        c.open()
        c.send_key(ENTER); settle(c)                        # into Configuration
        c.sess.active = False                                # simulate a crash: no clean exit
        c._stop.set(); c._thread.join(); c.cat.close()
        n_cr = f.keys.count(ENTER)
        c2 = ctl(f)
        n_before = f.keys.count(ENTER)
        c2.open()                                            # CAT does not answer in menus
        self.assertTrue(c2.is_open)
        self.assertIn("already in its menus", c2.message)
        self.assertEqual(f.keys.count(ENTER), n_before)      # no blind CR was sent
        self.assertEqual(f.edits, [])                        # and nothing typed into a field
        c2.close()
        self.assertFalse(f.term)

    def test_second_open_steps_off_exit_terminal(self):
        f = Fake()
        c = ctl(f); c.open(); c.close()
        c = ctl(f); c.open()
        self.assertEqual(c.sess.selected()[1], "Configuration")
        c.close()

    def test_runs_have_reverse_selection(self):
        f = Fake()
        c = ctl(f); c.open()
        rows = c.runs()
        self.assertEqual(len(rows), 24)
        self.assertTrue(any(r[4] for row in rows for r in row if "Configuration" in r[0]))
        c.close()


if __name__ == "__main__":
    unittest.main()


class RealScreenTests(unittest.TestCase):
    """Screens captured from a QMX+ running firmware 1_04_010."""

    def frames(self):
        raw = (Path(__file__).parent / "data" / "menu_fw_1_04_010.raw").read_bytes()
        class Quiet:
            def read(self, n): return b""
        sess = TermSession(Quiet())
        for part in raw.split(b"\x1b[2J")[1:]:
            sess._feed(b"\x1b[2J" + part)
            yield sess

    def test_selection_boxes_and_firmware(self):
        seen = [(s.box_count(), (s.selected() or (0, ""))[1].split("  ")[0], s.firmware())
                for s in self.frames()]
        self.assertEqual(seen[0], (1, "Exit terminal", "1_04_010"))
        self.assertIn((1, "Configuration", "1_04_010"), seen)
        self.assertIn((2, "Factory reset", "1_04_010"), seen)
        self.assertIn((3, "CW Keyer", "1_04_010"), seen)
        self.assertEqual(max(b for b, _, _ in seen), 4)

    def test_main_menu_detected(self):
        main = [s.at_main_menu() for s in self.frames()]
        self.assertTrue(main[0])
        self.assertFalse(all(main))


class RealCrawlScreenTests(unittest.TestCase):
    """A real read of Configuration > Audio > AGC settings (firmware 1_04_010)."""

    def screens(self):
        raw = (Path(__file__).parent / "data" / "menu_crawl_fw_1_04_010.raw").read_bytes()
        class Quiet:
            def read(self, n): return b""
        sess = TermSession(Quiet())
        for part in raw.split(b"\x1b[2J")[1:]:
            sess._feed(b"\x1b[2J" + part)
            yield sess

    def test_selected_value_next_to_a_border_fragment_is_not_a_title(self):
        for s in self.screens():
            lv = s.level()
            if lv and lv.title == "AGC settings":
                self.assertEqual(s.box_count(), 4)
                self.assertEqual(lv.selected(), ("Hang time", "80"))
                self.assertEqual(len(lv.rows), 11)
                self.assertTrue(lv.complete)
                return
        self.fail("AGC settings screen not found")

    def test_boxes_audio_and_selected_values(self):
        seen = {}
        for s in self.screens():
            lv = s.level()
            if lv:
                seen.setdefault(lv.title, (s.box_count(), lv.rows[:2]))
        self.assertEqual(seen["Audio"][0], 3)
        self.assertEqual(seen["Audio"][1], [("AGC settings", None), ("Volume step", "1dB")])


class EmptyValueScreenTests(unittest.TestCase):
    """Configuration > Messages: Message 1 has an empty value, so the only sign
    that the row is selected is the radio's cursor on its value column."""

    def test_selected_row_with_an_empty_value(self):
        raw = (Path(__file__).parent / "data" / "messages_frame_fw_1_04_010.raw").read_bytes()
        class Quiet:
            def read(self, n): return b""
        sess = TermSession(Quiet())
        sess._feed(raw)
        lv = sess.level()
        self.assertEqual(lv.title, "Messages")
        self.assertEqual(lv.selected(), ("Message 1", None))
        self.assertTrue(lv.editable)
        self.assertEqual(len(lv.rows), 14)
        self.assertEqual(lv.rows[-1], ("Repeats", "0"))


class NarrowBoxScreenTests(unittest.TestCase):
    """Configuration > VFO > VFO tune rates: the box is only as wide as its
    title, so the title is followed by the corner and no dashes."""

    def test_box_title_followed_by_the_corner(self):
        raw = (Path(__file__).parent / "data" / "vfo_rates_frame_fw_1_04_010.raw").read_bytes()
        class Quiet:
            def read(self, n): return b""
        sess = TermSession(Quiet())
        sess._feed(raw)
        self.assertEqual(sess.box_count(), 4)
        lv = sess.level()
        self.assertEqual(lv.title, "VFO tune rates")
        self.assertEqual(lv.rows[0], ("10MHz", "NO"))
        self.assertEqual(len(lv.rows), 8)
        self.assertTrue(lv.complete)


class TitleAsWideAsTheBoxTests(unittest.TestCase):
    """Configuration > VFO > RIT tune rates: the title fills the box, so the
    top right corner is not drawn and the right edge comes from the bottom."""

    def test_right_edge_from_the_bottom_border(self):
        raw = (Path(__file__).parent / "data" / "rit_rates_frame_fw_1_04_010.raw").read_bytes()
        class Quiet:
            def read(self, n): return b""
        sess = TermSession(Quiet())
        sess._feed(raw)
        self.assertEqual(sess.box_count(), 4)
        lv = sess.level()
        self.assertEqual(lv.title, "RIT tune rates")
        self.assertEqual(lv.rows[0], ("1kHz", "NO"))
        self.assertEqual(len(lv.rows), 5)
        self.assertTrue(lv.complete)
