import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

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


if __name__ == "__main__":
    unittest.main()
