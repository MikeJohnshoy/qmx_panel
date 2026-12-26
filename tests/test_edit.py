import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_qmx import FakeQMX
from qmx_panel import menu_edit
from qmx_panel.menu_reader import edit_menu
from qmx_panel.term import TermError, TermSession

FAST = dict(quiet=0.0, wait=0.2)
ALLOWED = {b"\x1b[A", b"\x1b[B", b"\x1b[C", b"\x1b[D", b"\r", b"\x11"}


class Fake(FakeQMX):
    def __call__(self):
        return self
    port = baudrate = timeout = write_timeout = dtr = rts = None


def value(f, path, name):
    n = f.tree
    for p in path:
        n = next(c for c in n["children"] if c["name"] == p)
    return next(c for c in n["children"] if c["name"] == name)["value"]


def run(f, path, name, target):
    import qmx_panel.menu_edit as me
    old = me.EDIT_QUIET
    me.EDIT_QUIET = 0.0
    try:
        return edit_menu("COM9", path, name, target, factory=f, **FAST)
    finally:
        me.EDIT_QUIET = old


class EditTests(unittest.TestCase):
    def test_a_list_value_is_set_and_read_back(self):
        f = Fake()
        r = run(f, ["CW", "CW Keyer"], "Keyer mode", "Straight")
        self.assertEqual(r, ("Ultimatic", "Straight", "Straight", True))
        self.assertEqual(value(f, ["CW", "CW Keyer"], "Keyer mode"), "Straight")
        self.assertFalse(f.term)

    def test_list_matching_ignores_case_and_goes_round(self):
        f = Fake()
        r = run(f, ["CW", "CW Keyer"], "Keyer mode", "iambic a")
        self.assertEqual(r[1:3], ("IAMBIC A", "IAMBIC A"))

    def test_yes_no_value(self):
        f = Fake()
        r = run(f, ["CW", "CW Keyer"], "Keyer swap", "YES")
        self.assertEqual(r[:3], ("NO", "YES", "YES"))

    def test_a_number_is_stepped_down_and_up(self):
        f = Fake()
        self.assertEqual(run(f, ["CW"], "CW center", "600")[:3], ("700", "600", "600"))
        self.assertEqual(run(f, ["CW"], "CW center", "700")[:3], ("600", "700", "700"))

    def test_a_number_that_the_row_cannot_land_on_is_put_back(self):
        f = Fake()
        with self.assertRaises(TermError) as cm:
            run(f, ["CW"], "CW center", "725")
        self.assertIn("steps of 50", str(cm.exception))
        self.assertEqual(value(f, ["CW"], "CW center"), "700")
        self.assertFalse(f.term)

    def test_a_list_value_the_row_does_not_offer_is_put_back(self):
        f = Fake()
        with self.assertRaises(TermError) as cm:
            run(f, ["CW", "CW Keyer"], "Keyer mode", "Bug")
        self.assertIn("Straight", str(cm.exception))            # the choices are listed
        self.assertEqual(value(f, ["CW", "CW Keyer"], "Keyer mode"), "Ultimatic")
        self.assertFalse(f.term)

    def test_only_arrows_enter_and_ctrl_q_are_sent_and_nothing_typed(self):
        f = Fake()
        run(f, ["CW"], "CW center", "600")
        self.assertTrue(set(f.keys) <= ALLOWED)
        self.assertEqual(f.edits, [])
        self.assertFalse(f.transmitted)

    def test_radio_state_is_restored(self):
        f = Fake()
        run(f, ["CW"], "CW center", "600")
        self.assertEqual({k: f.state[k] for k in ("FA", "MD", "Q9")}, {"FA": "00007041910", "MD": "3", "Q9": "1"})

    def test_protected_rows_are_refused_before_the_port_is_opened(self):
        opened = []

        def factory(*a, **k):
            opened.append(1)
            raise AssertionError("port opened")
        for path, name in ((["Protection"], "Max. PA voltage"),
                           (["Band config."], "Transmit"),
                           (["System config"], "TCXO frequency"),
                           (["System config", "CAT config"], "Timeout"),
                           (["System config"], "IQ Mode"),
                           (["CW", "CW Keyer"], "Key from USB DTR"),
                           (["SSB", "USB Audio"], "PTT from DTR"),
                           (["Messages"], "Message 1"),
                           (["System config"], "Advanced config!")):
            with self.assertRaises(PermissionError, msg=name):
                edit_menu("COM9", path, name, "x", factory=factory)
        self.assertEqual(opened, [])

    def test_a_text_entry_is_not_edited(self):
        f = Fake()
        sess = TermSession(f, **FAST)
        sess.enter()
        menu_edit.goto(sess, ["Messages"])
        with self.assertRaises(TermError):
            menu_edit.edit_value(sess, "Message 1", "CQ")

    def test_ordinary_rows_are_allowed(self):
        for path, name in ((["CW"], "CW center"), (["CW", "CW Keyer"], "Keyer mode"),
                           (["System config"], "RX outside band"),
                           (["SSB", "Microphone", "Parametric EQ"], "Use EQ"),
                           (["Audio"], "Volume step")):
            self.assertIsNone(menu_edit.edit_denied(path, name), name)


class RealScreenTests(unittest.TestCase):
    def test_edits_in_a_real_capture_are_read_as_the_selected_value(self):
        """The radio redraws only the value when Right or Left is pressed. The
        capture is a real QMX+ (1_04_010): Keyer mode Ultimatic > Straight,
        CW center 700 > 600 (and back), Keyer mode round the list."""
        import re
        raw = (Path(__file__).parent / "data" / "edit_keyer_cw_center_fw_1_04_010.raw").read_bytes()
        sess = TermSession(None, **FAST)
        seen = set()
        for chunk in re.split(rb"(?<=\x1b\[\?25h)|(?=\x1b\[\d+;2[78]H\x1b\[7m\w)", raw):
            sess._feed(chunk)
            lv = sess.level()
            if lv and lv.editable and lv.title in ("CW Keyer", "CW"):
                name, val = lv.selected()
                if name in ("Keyer mode", "CW center"):
                    seen.add((name, val))
        self.assertTrue({("Keyer mode", "Ultimatic"), ("Keyer mode", "Straight"),
                         ("Keyer mode", "IAMBIC A"), ("Keyer mode", "IAMBIC B"),
                         ("CW center", "700"), ("CW center", "750"),
                         ("CW center", "650"), ("CW center", "600")} <= seen, seen)


if __name__ == "__main__":
    unittest.main()
