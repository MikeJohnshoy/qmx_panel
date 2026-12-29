import unittest

import numpy as np

from qmx_panel.spectrum import DIAL_HZ, RATE
from qmx_panel.spot import SAMPLES, SETTLE, SpotBuffer, find_tone

rng = np.random.default_rng(1)


def tone(hz, amplitude=0.1, keyed=True):
    """A CW signal hz from the dial, keyed in 60 ms dots."""
    t = np.arange(SAMPLES) / RATE
    x = amplitude * np.exp(2j * np.pi * (DIAL_HZ + hz) * t)
    return x * ((t // 0.06) % 2 == 0) if keyed else x


def noise(level=0.01):
    return level * (rng.standard_normal(SAMPLES) + 1j * rng.standard_normal(SAMPLES))


class FindTests(unittest.TestCase):
    def test_a_keyed_signal_near_the_click_is_found_within_a_hertz(self):
        for hz in (712.3, -1833.7, 4.4, -12010.0):
            found = find_tone(tone(hz) + noise(), hz + 60, 100)
            self.assertIsNotNone(found, hz)
            self.assertAlmostEqual(found, hz, delta=1.0)

    def test_noise_alone_gives_nothing(self):
        self.assertIsNone(find_tone(noise(), 700, 100))

    def test_a_strong_signal_just_outside_gives_nothing(self):
        self.assertIsNone(find_tone(tone(900) + tone(700, 0.001) + noise(0.0005), 700, 100))


class BufferTests(unittest.TestCase):
    def test_it_holds_the_newest_samples_after_the_settling_time(self):
        buf = SpotBuffer()
        buf.clear()
        block = np.ones((1024, 2), dtype=np.float32)
        for _ in range(SETTLE // 1024 + 1):
            buf.add(block)
        self.assertIsNone(buf.samples())
        for i in range(SAMPLES // 1024 + 5):
            buf.add(block * i)
        got = buf.samples()
        self.assertEqual(len(got), SAMPLES)
        self.assertEqual(got[-1], (SAMPLES // 1024 + 4) * (1 + 1j))


if __name__ == "__main__":
    unittest.main()
