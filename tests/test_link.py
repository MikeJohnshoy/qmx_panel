import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_qmx import FakeQMX
from qmx_panel.bands import band_ft8, band_of, format_frequency, parse_frequency
from qmx_panel.link import ALLOWED, DECODED_KEEP, RadioLink


class Fake(FakeQMX):
    def __call__(self):
        return self
    port = baudrate = timeout = write_timeout = dtr = rts = None


def wait_for(cond, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def started(f, **kw):
    link = RadioLink(lambda: "COM9", factory=f, interval=0.01, **kw)
    link.start()
    return link


class BandTests(unittest.TestCase):
    def test_parse_frequency(self):
        self.assertEqual(parse_frequency("7034.7"), 7_034_700)
        self.assertEqual(parse_frequency("7.0347"), 7_034_700)
        self.assertEqual(parse_frequency("7.034.700"), 7_034_700)
        self.assertEqual(parse_frequency("7,034,700"), 7_034_700)
        self.assertEqual(parse_frequency("14074 kHz"), 14_074_000)
        self.assertEqual(parse_frequency("14.074 MHz"), 14_074_000)
        self.assertEqual(parse_frequency("7034700 Hz"), 7_034_700)

    def test_parse_frequency_refuses_nonsense_and_out_of_range(self):
        for bad in ("", "abc", "0.5", "150", "99999999999"):
            with self.assertRaises(ValueError, msg=bad):
                parse_frequency(bad)

    def test_format_and_band(self):
        self.assertEqual(format_frequency(7_034_700), "7.034.700")
        self.assertEqual(format_frequency(14_074_000), "14.074.000")
        self.assertEqual(band_of(7_034_700), "40")
        self.assertEqual(band_of(14_074_000), "20")
        self.assertIsNone(band_of(10_000_000))
        self.assertEqual(band_ft8("30"), 10_136_000)


class LinkTests(unittest.TestCase):
    def test_status_follows_the_radio(self):
        f = Fake()
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().freq == 7_041_910))
            st = link.status()
            self.assertEqual((st.mode, st.tx, st.connected), (3, False, True))
            self.assertEqual(st.sm, 123)
            self.assertIsNone(st.power_w)
        finally:
            link.stop()

    def test_frequency_mode_and_band_commands(self):
        f = Fake()
        link = started(f)
        try:
            link.set_frequency(14_074_000)
            link.set_mode(6)
            self.assertTrue(wait_for(lambda: link.status().freq == 14_074_000
                                     and link.status().mode == 6))
            self.assertIn("FA00014074000", f.cat_log)
            link.send("BU;")
            self.assertTrue(wait_for(lambda: link.status().freq == 15_074_000))
        finally:
            link.stop()

    def test_only_the_latest_frequency_request_is_sent(self):
        f = Fake()
        link = RadioLink(lambda: "COM9", factory=f, interval=0.01)
        for hz in (7_040_000, 7_041_000, 7_042_000):
            link.set_frequency(hz)
        link.start()
        try:
            self.assertTrue(wait_for(lambda: link.status().freq == 7_042_000))
            self.assertEqual([c for c in f.cat_log if c.startswith("FA") and len(c) == 13],
                             ["FA00007042000"])
        finally:
            link.stop()

    def test_transmit_shows_power_and_swr_and_stop_unkeys(self):
        f = Fake()
        link = started(f)
        try:
            link.set_tx(True)
            self.assertTrue(wait_for(lambda: link.status().tx is True
                                     and link.status().power_w == 5.6))
            self.assertEqual(link.status().swr, 1.11)
        finally:
            link.stop()
        self.assertEqual(f.state["TQ"], "0")                 # stop() unkeyed the radio

    def test_only_listed_commands_can_be_sent(self):
        link = RadioLink(lambda: "COM9", factory=Fake())
        for bad in ("Q9 2;", "Q91;", "Q9;", "TA1500;", "MD8;", "MD9;", "MD4;", "FA7030000;", "ID;",
                    "FA00007030000;\r", "FA00007030000;\n", "TX", "KY CQ;TX;", "RX;;"):
            with self.assertRaises(ValueError, msg=bad):
                link.send(bad)
        for ok in ("FA00007030000;", "MD3;", "BU;", "BD;", "TX;", "RX;", "Q9 0;", "Q9 1;"):
            self.assertTrue(ALLOWED.fullmatch(ok), ok)
        with self.assertRaises(ValueError):
            link.set_mode(8)
        with self.assertRaises(ValueError):
            link.set_frequency(500)

    def test_keyer_speed_and_filter_width_follow_the_radio(self):
        f = Fake()
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().wpm == 12))
            self.assertEqual(link.status().width_hz, 300)          # CW
            link.set_wpm(18)
            self.assertTrue(wait_for(lambda: link.status().wpm == 18))
            link.set_mode(2)
            self.assertTrue(wait_for(lambda: link.status().width_hz == 2500))
        finally:
            link.stop()
        self.assertIn("KS018", f.cat_log)
        for bad in (4, 61, 0, -1):
            with self.assertRaises(ValueError):
                link.set_wpm(bad)
        self.assertFalse(ALLOWED.fullmatch("KS18;"))
        self.assertFalse(ALLOWED.fullmatch("KS018\n;"))

    def test_cw_filter_is_read_and_set_through_mm(self):
        f = Fake()
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().cw_passband == 300))
            self.assertEqual(link.status().cw_center, 700)
            link.set_cw_filter(150, 575)
            f.mm["cw|cw passband"] = "150"
            self.assertTrue(wait_for(lambda: (link.status().cw_passband, link.status().cw_center) == (150, 575)))
            link.set_cw_filter(150, 625)
            self.assertTrue(wait_for(lambda: link.status().cw_center == 625))
        finally:
            link.stop()
        self.assertEqual(f.mm_sets, [("CW|CW passband", "150"), ("CW|CW center", "575"), ("CW|CW center", "625")])
        self.assertEqual(f.cat_log.count("MU"), 3)
        for bad in ((150, 600), (175, 575), (300, 1000), (0, 0)):
            with self.assertRaises(ValueError):
                link.set_cw_filter(*bad)

    def test_only_the_filter_rows_may_be_set_through_mm(self):
        for ok in ("MMCW|CW passband=200;", "MMCW|CW center=675;", "MU;"):
            self.assertTrue(ALLOWED.fullmatch(ok), ok)
        for bad in ("MMCW|CW passband=None;", "MMCW|CW center=67;", "MMSystem config|TCXO frequency=1;",
                    "MMCW|Auto-offset/tone=NO;", "MMCW|CW center=675;\n", "MM;", "MMCW|CW passband=2000;"):
            self.assertFalse(ALLOWED.fullmatch(bad), bad)

    def test_the_cat_log_shows_commands_and_changed_answers(self):
        import tempfile
        path = Path(tempfile.mkdtemp()) / "cat.log"
        f = Fake()
        link = RadioLink(lambda: "COM9", factory=f, interval=0.01, log_path=path)
        link.start()
        try:
            self.assertTrue(wait_for(lambda: link.status().mode == 3))
            link.set_mode(7)
            self.assertTrue(wait_for(lambda: link.status().mode == 7))
        finally:
            link.stop()
        text = path.read_text()
        self.assertIn("sent MD7;", text)
        self.assertIn("MD; -> 'MD3;'", text)
        self.assertIn("MD; -> 'MD7;'", text)
        self.assertEqual(text.count("FA; ->"), 1)              # unchanged answers are not repeated

    def test_no_port_is_reported_and_the_link_keeps_trying(self):
        link = RadioLink(lambda: None, factory=Fake(), interval=0.01)
        link.start()
        try:
            self.assertTrue(wait_for(lambda: "no QMX serial port" in link.status().message))
            self.assertFalse(link.status().connected)
        finally:
            link.stop()

    def test_nothing_with_cr_or_lf_reaches_the_radio(self):
        f = Fake()
        link = started(f)
        try:
            link.set_frequency(7_030_000)
            link.set_mode(3)
            link.set_tx(True)
            link.set_tx(False)
            self.assertTrue(wait_for(lambda: link.status().freq == 7_030_000))
        finally:
            link.stop()
        self.assertNotIn(b"\r", b"".join(f.keys))
        self.assertTrue(f.cat_log)

    def test_iq_mode_is_switched_read_back_and_restored(self):
        f = Fake()
        f.state["Q9"] = "0"
        f.mm["cw|cw offset"] = "650"
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().iq is False and link.status().cw_offset == 650))
            link.set_iq(True)
            self.assertTrue(wait_for(lambda: link.status().iq is True))
            self.assertEqual(f.state["Q9"], "1")
        finally:
            link.stop()
        self.assertEqual(f.state["Q9"], "0")                 # stop() put the radio's USB audio back

    def test_turning_iq_off_is_final_and_a_radio_already_in_iq_stays_there(self):
        f = Fake()
        f.state["Q9"] = "0"
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().iq is False))
            link.set_iq(True)
            self.assertTrue(wait_for(lambda: link.status().iq is True))
            link.set_iq(False)
            self.assertTrue(wait_for(lambda: link.status().iq is False))
            f.state["Q9"] = "1"                              # the operator switched it on at the radio
            self.assertTrue(wait_for(lambda: link.status().iq is True))
            link.set_iq(True)
        finally:
            link.stop()
        self.assertEqual(f.state["Q9"], "1")                 # it was already on before the panel's switch

    def test_a_stopped_link_leaves_iq_alone_if_the_panel_never_set_it(self):
        f = Fake()
        f.state["Q9"] = "1"
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().iq is True))
        finally:
            link.stop()
        self.assertNotIn("Q9 0", f.cat_log)


class DecodedCwTests(unittest.TestCase):
    def test_decoded_text_is_collected_in_cw_and_not_in_other_modes(self):
        f = Fake()
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().mode == 3))
            f.tb = "CQ CQ DE KB2ML"
            self.assertTrue(wait_for(lambda: link.status().decoded == "CQ CQ DE KB2ML"))
            f.tb = " K"
            self.assertTrue(wait_for(lambda: link.status().decoded == "CQ CQ DE KB2ML K"))
            link.clear_decoded()
            self.assertEqual(link.status().decoded, "")
            link.set_mode(2)
            self.assertTrue(wait_for(lambda: link.status().mode == 2))
            n = f.cat_log.count("TB")
            f.tb = "HELLO"
            time.sleep(0.5)
            self.assertEqual(link.status().decoded, "")
            self.assertEqual(f.cat_log.count("TB"), n)
        finally:
            link.stop()

    def test_a_long_stretch_keeps_only_the_newest_text(self):
        f = Fake()
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().mode == 3))
            link._set_status(decoded="x" * DECODED_KEEP)
            f.tb = "A" * 80
            self.assertTrue(wait_for(lambda: f.tb == ""))
            self.assertTrue(wait_for(lambda: link.status().decoded == "x" * (DECODED_KEEP - 80) + "A" * 80))
        finally:
            link.stop()
        self.assertFalse(ALLOWED.fullmatch("TB;"))


class MicGainTests(unittest.TestCase):
    def test_mic_gain_is_read_and_set_and_applied(self):
        f = Fake()
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().mic_gain == 50))
            link.set_mic_gain(53)
            self.assertTrue(wait_for(lambda: link.status().mic_gain == 53))
        finally:
            link.stop()
        self.assertIn(("SSB|Microphone|Gain", "53"), f.mm_sets)
        self.assertIn("MU", f.cat_log)

    def test_mic_gain_outside_the_range_is_not_sent(self):
        link = started(Fake())
        try:
            for bad in (-1, 81):
                with self.assertRaises(ValueError):
                    link.set_mic_gain(bad)
        finally:
            link.stop()
        self.assertFalse(ALLOWED.fullmatch("MMSSB|Microphone|Gain=81;"))
        self.assertFalse(ALLOWED.fullmatch("MMSSB|Microphone|Compression=5;"))


class KeyerModeTests(unittest.TestCase):
    def test_keyer_mode_is_read_and_set(self):
        f = Fake()
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().keyer_mode == "Ultimatic"))
            link.set_keyer_mode("iambic b")
            self.assertTrue(wait_for(lambda: link.status().keyer_mode == "IAMBIC B"))
        finally:
            link.stop()
        self.assertIn(("CW|CW Keyer|Keyer mode", "IAMBIC B"),
                      f.mm_sets)

    def test_only_the_four_keyer_modes_are_sent(self):
        link = started(Fake())
        try:
            with self.assertRaises(ValueError):
                link.set_keyer_mode("Bug")
        finally:
            link.stop()
        self.assertTrue(ALLOWED.fullmatch("MMCW|CW Keyer|Keyer mode=Straight;"))
        self.assertFalse(ALLOWED.fullmatch("MMCW|CW Keyer|Keyer mode=Bug;"))
        self.assertFalse(ALLOWED.fullmatch("MMCW|CW Keyer|Keyer swap=YES;"))


class RitTests(unittest.TestCase):
    def check(self, relative):
        f = Fake()
        f.rit_relative = relative
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().rit_hz is not None))
            st = link.status()
            self.assertEqual((st.rit_on, st.rit_hz, st.rit_step), (False, 0, 100))
            link.set_rit(250)                                      # turns RIT on
            self.assertTrue(wait_for(lambda: link.status().rit_hz == 250 and link.status().rit_on))
            link.set_rit(-1200)
            self.assertTrue(wait_for(lambda: link.status().rit_hz == -1200))
            link.set_rit(-1190)
            self.assertTrue(wait_for(lambda: link.status().rit_hz == -1190))
            link.set_rit(0)
            self.assertTrue(wait_for(lambda: link.status().rit_hz == 0))
            self.assertTrue(link.status().rit_on)
            self.assertEqual(link._rit_relative, relative)
            for c in f.cat_log:                                    # only allowed commands, no CR or LF
                if c[:2] in ("RU", "RD", "RT", "RC", "RR") and len(c) > 2:
                    self.assertTrue(ALLOWED.fullmatch(c + ";"), c)
        finally:
            link.stop()
        return f

    def test_when_ru_and_rd_set_the_offset(self):
        self.check(False)

    def test_when_ru_and_rd_move_the_offset(self):
        self.check(True)

    def test_clear_rit_and_the_step(self):
        f = Fake()
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().rit_hz is not None))
            link.set_rit(300)
            self.assertTrue(wait_for(lambda: link.status().rit_hz == 300))
            link.clear_rit()
            self.assertTrue(wait_for(lambda: link.status().rit_hz == 0 and link.status().rit_on is False))
            link.set_rit_step(10)
            self.assertTrue(wait_for(lambda: link.status().rit_step == 10))
            self.assertEqual(f.state["RR"], "7")
            link.set_rit_on(True)
            self.assertTrue(wait_for(lambda: link.status().rit_on is True))
            with self.assertRaises(ValueError):
                link.set_rit_step(7)
            with self.assertRaises(ValueError):
                link.set_rit(10000)
        finally:
            link.stop()

    def test_an_if_reply_that_is_not_understood_leaves_rit_unknown(self):
        f = Fake()
        f.if_format = False
        f.rit_on = True
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().rit_on is True))
            self.assertIsNone(link.status().rit_hz)
            link.set_rit(100)
            self.assertTrue(wait_for(lambda: "not understood" in link.status().message))
            self.assertEqual(f.rit, 0)                             # nothing was sent
        finally:
            link.stop()

    def test_the_rit_commands_are_allowed_and_junk_is_not(self):
        for c in ("RT1;", "RT0;", "RC;", "RR8;", "RU005;", "RD1200;"):
            self.assertTrue(ALLOWED.fullmatch(c), c)
        for c in ("RR9;", "RU5;", "RU12345;", "RX;1", "RU-200;", "RT2;"):
            self.assertFalse(ALLOWED.fullmatch(c), c)


class PowerOffTests(unittest.TestCase):
    def test_power_off_unkeys_restores_iq_and_switches_off_in_that_order(self):
        f = Fake()
        f.state["Q9"] = "0"
        link = started(f)
        try:
            self.assertTrue(wait_for(lambda: link.status().connected and link.status().freq))
            link.set_iq(True)
            link.set_tx(True)
            self.assertTrue(wait_for(lambda: link.status().tx))
            self.assertTrue(link.power_off())
        finally:
            link.stop()
        log = f.cat_log
        off = log.index("PS0")
        self.assertLess(log.index("RX"), off)
        self.assertLess(len(log) - 1 - log[::-1].index("Q9 0"), off)
        self.assertEqual(f.state["TQ"], "0")
        self.assertFalse(f.power)
        self.assertFalse(link.running)

    def test_power_off_without_a_radio_reports_failure(self):
        self.assertFalse(RadioLink(lambda: None).power_off())


if __name__ == "__main__":
    unittest.main()
