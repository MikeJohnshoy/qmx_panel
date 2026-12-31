import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qmx_panel.engine import MAX_WIDTH, MIN_WIDTH, RadioAudio, rit_of


def status(**kw):
    base = dict(freq=7_030_000, mode=3, cw_offset=700, width_hz=300, cw_center=700, vfo="A",
                vfo_a=7_030_000, vfo_b=7_032_000, rit_hz=0, rit_on=False, tx=False, iq=True)
    base.update(kw)
    return SimpleNamespace(**base)


class Link:
    running = True

    def __init__(self, **kw):
        self.st = status(**kw)

    def status(self):
        return self.st


def radio(**kw):
    tuned, listened = [], []
    r = RadioAudio(Link(**kw), tuned.append, tune_rx=listened.append)
    r.on = True
    return r, tuned, listened


class EngineTests(unittest.TestCase):
    def test_no_rit_when_off_zero_or_in_split(self):
        self.assertEqual(rit_of(status(rit_hz=100, rit_on=True)), 100)
        self.assertEqual(rit_of(status(rit_hz=100, rit_on=False)), 0)
        self.assertEqual(rit_of(status(rit_hz=100, rit_on=True, vfo="S")), 0)

    def test_a_click_tunes_the_vfo_and_with_rit_only_the_receiver(self):
        r, tuned, listened = radio()
        r.click(r.width // 2 + 100)
        self.assertEqual((len(tuned), len(listened)), (1, 0))
        self.assertGreater(tuned[0], 7_030_000)
        r, tuned, listened = radio(rit_hz=100, rit_on=True)
        r.click(r.width // 2 + 100)
        self.assertEqual((len(tuned), len(listened)), (0, 1))

    def test_split_marks_both_frequencies(self):
        r, _tuned, _listened = radio(vfo="S")
        self.assertEqual([(m.color, m.label) for m in r.markers()], [("rx", "RX"), ("tx", "TX")])

    def test_the_width_stays_in_range(self):
        r, _tuned, _listened = radio()
        self.assertEqual(r.resize(10), MIN_WIDTH)
        self.assertEqual(r.resize(100_000), MAX_WIDTH)

    def test_on_a_scaled_screen_the_picture_has_every_pixel(self):
        r, tuned, _listened = radio()
        r.resize(800)
        r.click(500)
        r.resize(800, 1.5)
        r.click(500)
        self.assertLessEqual(abs(tuned[1] - tuned[0]), 10)       # the same place, the same frequency
        image = r.display.step([], 7_030_000, 3, 300, 700, 700)
        self.assertEqual(image.shape, (165 + 232, 1200, 3))
        self.assertTrue(all(0 <= m.x <= 800 for m in r.markers()))
        self.assertEqual(r.markers()[0].x, 400)

    def test_the_waterfall_keeps_its_speed_on_a_scaled_screen(self):
        r, _tuned, _listened = radio()
        r.resize(800, 1.5)
        frame = np.full(8192, -60.0)
        for _ in range(10):
            r.display.step([frame], 7_030_000, 3, 300, 700, 700)
        self.assertEqual(r.display.row_due, 0.0)
        self.assertEqual(r.display.rows_per_frame, 1.5)


if __name__ == "__main__":
    unittest.main()
