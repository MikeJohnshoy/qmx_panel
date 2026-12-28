import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qmx_panel import demod
from qmx_panel.spectrum import (DIAL_HZ, MODE_AM, MODE_CW, MODE_CWR, MODE_DIGI, MODE_LSB, MODE_USB, RATE)


def carrier(baseband_hz, seconds=1.0, amp=0.1):
    t = np.arange(int(RATE * seconds)) / RATE
    return amp * np.exp(2j * np.pi * baseband_hz * t)


def run(d, iq, block=2048):
    out = [d.process(iq[i:i + block]) for i in range(0, len(iq), block)]
    return np.concatenate(out)


def spectrum_peak(audio):
    """(frequency in Hz, amplitude) of the strongest component, ignoring the filter's start-up."""
    a = audio[len(audio) // 2:]
    spec = np.abs(np.fft.rfft(a * np.hanning(len(a)))) / (len(a) / 4)
    i = int(np.argmax(spec))
    return i * RATE / len(a), float(spec[i])


def level(audio):
    a = audio[len(audio) // 2:]
    return float(np.sqrt(np.mean(a ** 2)))


def make(mode, width, center=700, **kw):
    d = demod.Demodulator()
    d.configure(mode=mode, width_hz=width, center_hz=center, use_agc=False, **kw)
    return d


class BandTests(unittest.TestCase):
    def test_bands(self):
        self.assertEqual(demod.band_for(MODE_USB, 2500, 700), (50, 2500))
        self.assertEqual(demod.band_for(MODE_DIGI, 3200, 700), (300, 3000))
        self.assertEqual(demod.band_for(MODE_DIGI, 0, 700), (300, 3000))
        self.assertEqual(demod.band_for(MODE_LSB, 2500, 700), (-2500, -50))
        self.assertEqual(demod.band_for(MODE_CW, 300, 700), (550, 850))
        self.assertEqual(demod.band_for(MODE_CWR, 300, 700), (-850, -550))
        self.assertEqual(demod.band_for(MODE_AM, 6000, 700), (-3000, 3000))

    def test_a_free_filter_replaces_the_radios(self):
        self.assertEqual(demod.band_for(MODE_USB, 2500, 700, free=(300, 3000)), (300, 3000))
        self.assertEqual(demod.band_for(MODE_LSB, 2500, 700, free=(300, 3000)), (-3000, -300))
        self.assertEqual(demod.band_for(MODE_CWR, 300, 700, free=(400, 900)), (-900, -400))
        self.assertEqual(demod.band_for(MODE_CW, 300, 700, free=(400, 900)), (400, 900))

    def test_a_bad_filter_is_refused(self):
        with self.assertRaises(ValueError):
            demod.design(500, 400)
        with self.assertRaises(ValueError):
            demod.design(100, 30000)


class SidebandTests(unittest.TestCase):
    def test_usb_gives_the_offset_from_the_dial_as_the_tone(self):
        out = run(make(MODE_USB, 2500), carrier(DIAL_HZ + 1000))
        hz, amp = spectrum_peak(out)
        self.assertAlmostEqual(hz, 1000, delta=3)
        self.assertAlmostEqual(amp, 0.1, delta=0.01)

    def test_usb_rejects_the_other_sideband(self):
        d = make(MODE_USB, 2500)
        wanted = level(run(d, carrier(DIAL_HZ + 1000)))
        unwanted = level(run(make(MODE_USB, 2500), carrier(DIAL_HZ - 1000)))
        self.assertLess(unwanted, wanted / 300)                 # more than 50 dB down

    def test_lsb_takes_the_lower_sideband(self):
        out = run(make(MODE_LSB, 2500), carrier(DIAL_HZ - 1500))
        self.assertAlmostEqual(spectrum_peak(out)[0], 1500, delta=3)
        unwanted = level(run(make(MODE_LSB, 2500), carrier(DIAL_HZ + 1500)))
        self.assertLess(unwanted, level(out) / 300)

    def test_digi_keeps_300_to_3000_whatever_the_radios_width(self):
        out = run(make(MODE_DIGI, 3200), carrier(DIAL_HZ + 2800))
        self.assertAlmostEqual(spectrum_peak(out)[0], 2800, delta=3)
        self.assertGreater(level(out), 0.05)
        for hz, ratio in ((50, 8), (3500, 50)):                 # the low edge is soft, the high edge steep
            self.assertLess(level(run(make(MODE_DIGI, 3200), carrier(DIAL_HZ + hz))), level(out) / ratio, hz)

    def test_usb_stops_above_its_width(self):
        wanted = level(run(make(MODE_USB, 2500), carrier(DIAL_HZ + 2000)))
        above = level(run(make(MODE_USB, 2500), carrier(DIAL_HZ + 3500)))
        self.assertLess(above, wanted / 300)


class CwTests(unittest.TestCase):
    def test_a_carrier_on_the_dial_comes_out_at_the_cw_offset(self):
        # the radio puts a carrier on the dial 700 Hz above the dial's place in the I/Q band
        out = run(make(MODE_CW, 300, 700), carrier(DIAL_HZ + 700))
        hz, amp = spectrum_peak(out)
        self.assertAlmostEqual(hz, 700, delta=3)
        self.assertAlmostEqual(amp, 0.1, delta=0.01)

    def test_cwr_mirrors_it(self):
        out = run(make(MODE_CWR, 300, 700), carrier(DIAL_HZ - 700))
        self.assertAlmostEqual(spectrum_peak(out)[0], 700, delta=3)
        self.assertGreater(level(out), 0.05)

    def test_the_filter_rejects_a_neighbour(self):
        wanted = level(run(make(MODE_CW, 300, 700), carrier(DIAL_HZ + 700)))
        near = level(run(make(MODE_CW, 300, 700), carrier(DIAL_HZ + 700 + 400)))
        self.assertLess(near, wanted / 100)

    def test_narrower_passbands_are_narrower(self):
        for width, off, rejected in ((50, 100, True), (500, 100, False)):
            wanted = level(run(make(MODE_CW, width, 700), carrier(DIAL_HZ + 700)))
            other = level(run(make(MODE_CW, width, 700), carrier(DIAL_HZ + 700 + off)))
            self.assertEqual(other < wanted / 10, rejected, (width, off, other / wanted))

    def test_the_cw_center_moves_the_filter(self):
        a = level(run(make(MODE_CW, 100, 600), carrier(DIAL_HZ + 600)))
        b = level(run(make(MODE_CW, 100, 800), carrier(DIAL_HZ + 600)))
        self.assertGreater(a, 0.07)
        self.assertLess(b, a / 100)


class AmTests(unittest.TestCase):
    def test_am_gives_the_modulation_without_the_carrier(self):
        t = np.arange(RATE) / RATE
        iq = (0.2 * (1 + 0.5 * np.cos(2 * np.pi * 1000 * t))).astype(np.complex64)   # on the dial: baseband 12000 Hz
        iq = iq * np.exp(2j * np.pi * DIAL_HZ * t)
        out = run(make(MODE_AM, 6000), iq)
        hz, amp = spectrum_peak(out)
        self.assertAlmostEqual(hz, 1000, delta=3)
        self.assertAlmostEqual(amp, 0.1, delta=0.015)
        self.assertLess(abs(float(np.mean(out[RATE // 2:]))), 0.01)


class StreamTests(unittest.TestCase):
    def test_block_size_does_not_change_the_audio(self):
        iq = carrier(DIAL_HZ + 1200, seconds=0.6) + 0.01 * np.random.default_rng(2).standard_normal(int(RATE * 0.6))
        a = run(make(MODE_USB, 2500), iq, block=4096)
        b = run(make(MODE_USB, 2500), iq, block=777)
        n = min(len(a), len(b))
        self.assertLess(float(np.max(np.abs(a[:n] - b[:n]))), 1e-3)

    def test_a_tuned_filter_is_rebuilt_when_the_width_changes(self):
        d = make(MODE_USB, 2500)
        run(d, carrier(DIAL_HZ + 2000, seconds=0.5))
        d.configure(width_hz=1000)
        out = run(d, carrier(DIAL_HZ + 2000, seconds=1.0))
        self.assertLess(level(out), 0.001)

    def test_an_unknown_width_gives_silence(self):
        d = demod.Demodulator()
        d.configure(mode=MODE_USB)                              # no width yet
        out = d.process(carrier(DIAL_HZ + 1000, seconds=0.1))
        self.assertEqual(float(np.max(np.abs(out))), 0.0)

    def test_mute_gives_silence(self):
        d = make(MODE_USB, 2500, mute=True)
        out = run(d, carrier(DIAL_HZ + 1000, seconds=0.3))
        self.assertEqual(float(np.max(np.abs(out))), 0.0)

    def test_free_filter(self):
        d = make(MODE_USB, 2500, free=(300, 4500))
        out = run(d, carrier(DIAL_HZ + 3600))
        self.assertGreater(level(out), 0.06)                    # outside the radio's 2500, inside the free filter
        d.configure(free=None)
        self.assertLess(level(run(d, carrier(DIAL_HZ + 3600))), 0.001)

    def test_iq_as_two_columns(self):
        z = carrier(DIAL_HZ + 1000, seconds=0.3)
        d = make(MODE_USB, 2500)
        a = d.process(np.column_stack((z.real, z.imag)).astype(np.float32))
        self.assertEqual(a.dtype, np.float32)
        self.assertEqual(len(a), len(z))

    def test_volume_is_applied_separately(self):
        d = make(MODE_USB, 2500, gain_db=20)
        d.configure(use_agc=True)
        d.agc.gain = 1.0
        d.agc.process = lambda a: a                          # the AGC left out of this check
        raw = run(d, carrier(DIAL_HZ + 1000))
        loud = d.volume(raw)
        self.assertAlmostEqual(level(loud) / level(raw), 10.0, delta=0.2)    # the audio TCI clients get is the raw one

    def test_with_the_agc_off_the_volume_is_the_gain_for_every_listener(self):
        quiet = carrier(DIAL_HZ + 1000) * 0.001
        d = make(MODE_USB, 2500, gain_db=40)
        d.configure(use_agc=False)
        out = run(d, quiet)
        self.assertAlmostEqual(level(out) / level(run(make(MODE_USB, 2500, gain_db=0), quiet)), 100.0, delta=2.0)
        self.assertEqual(float(np.max(np.abs(d.volume(out) - out))), 0.0)   # the speakers add no second gain

    def test_output_never_clips_past_full_scale(self):
        d = make(MODE_USB, 2500, gain_db=60)
        out = d.volume(run(d, carrier(DIAL_HZ + 1000)))
        self.assertLessEqual(float(np.max(np.abs(out))), 1.0)


class AgcTests(unittest.TestCase):
    def test_levels_come_out_alike(self):
        outs = []
        for amp in (0.0005, 0.01, 0.2):
            d = demod.Demodulator()
            d.configure(mode=MODE_USB, width_hz=2500, center_hz=700, use_agc=True)
            outs.append(level(run(d, carrier(DIAL_HZ + 1000, seconds=3.0, amp=amp))))
        self.assertLess(max(outs) / min(outs), 1.6)
        self.assertAlmostEqual(outs[1], 0.25 / np.sqrt(2), delta=0.06)

    def test_a_loud_burst_is_pulled_down_quickly(self):
        agc = demod.Agc()
        quiet = np.full(2048, 0.001, dtype=np.float32)
        for _ in range(30):
            agc.process(quiet)
        before = agc.gain
        agc.process(np.full(2048, 0.5, dtype=np.float32))
        self.assertLess(agc.gain, before / 2)


if __name__ == "__main__":
    unittest.main()
