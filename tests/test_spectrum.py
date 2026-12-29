import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qmx_panel import spectrum as sp
from qmx_panel.iq import IqCapture, IqError, find_input


def tone(baseband_hz, seconds=1.0, amp=0.5, noise=0.0):
    t = np.arange(int(sp.RATE * seconds)) / sp.RATE
    z = amp * np.exp(2j * np.pi * baseband_hz * t)
    if noise:
        rng = np.random.default_rng(1)
        z = z + noise * (rng.standard_normal(len(t)) + 1j * rng.standard_normal(len(t)))
    return z


def last_frame(iq):
    s = sp.Spectrum()
    s.feed(iq)
    frames = s.take()
    assert frames
    return frames[-1]


def peak_axis_hz(frame, view):
    lo, hi = sp.VIEWS.get(view, (sp.CAPTURE_LOW, sp.CAPTURE_HIGH))        # "Full": the whole capture
    px = sp.to_pixels(frame, lo, hi, 640)
    return sp.pixel_to_axis(int(np.argmax(px)), 640, lo, hi)


class SpectrumTests(unittest.TestCase):
    def test_a_tone_above_the_dial_shows_above_the_dial(self):
        frame = last_frame(tone(sp.DIAL_HZ + 1000))
        for view in ("24 kHz", "10 kHz", "Full"):
            self.assertAlmostEqual(peak_axis_hz(frame, view), 1000, delta=60, msg=view)

    def test_a_tone_below_the_dial_shows_below_it(self):
        frame = last_frame(tone(sp.DIAL_HZ - 2300))
        self.assertAlmostEqual(peak_axis_hz(frame, "24 kHz"), -2300, delta=60)
        self.assertAlmostEqual(peak_axis_hz(frame, "Full"), -2300, delta=120)

    def test_i_is_the_left_channel_and_q_the_right(self):
        z = tone(sp.DIAL_HZ + 1500)
        frame = last_frame(np.column_stack((z.real, z.imag)))     # (n, 2) real, as the sound card gives it
        self.assertAlmostEqual(peak_axis_hz(frame, "24 kHz"), 1500, delta=60)
        swapped = last_frame(np.column_stack((z.imag, z.real)))   # I and Q exchanged mirrors the band
        self.assertLess(peak_axis_hz(swapped, "Full"), -12000)    # 12000 - 1500 about 0: below the capture's center

    def test_level_is_in_dB_below_a_full_scale_tone(self):
        frame = last_frame(tone(sp.DIAL_HZ + 1000, amp=0.5))
        self.assertAlmostEqual(float(frame.max()), -6.0, delta=1.5)
        frame = last_frame(tone(sp.DIAL_HZ + 1000, amp=0.05))
        self.assertAlmostEqual(float(frame.max()), -26.0, delta=1.5)

    def test_frames_come_at_half_block_steps_and_take_empties_the_list(self):
        s = sp.Spectrum()
        s.feed(tone(5000, seconds=0.5))
        self.assertEqual(len(s.take()), 10)                 # 24000 samples, 4096 block, 2048 hop
        self.assertEqual(s.take(), [])

    def test_samples_arrive_in_small_blocks_too(self):
        s = sp.Spectrum()
        z = tone(sp.DIAL_HZ + 700, seconds=0.5)
        for i in range(0, len(z), 777):
            s.feed(z[i:i + 777])
        frames = s.take()
        self.assertEqual(len(frames), 10)
        self.assertAlmostEqual(peak_axis_hz(frames[-1], "24 kHz"), 700, delta=60)

    def test_wrong_shape_is_refused(self):
        with self.assertRaises(ValueError):
            sp.Spectrum().feed(np.zeros((10, 3)))

    def test_every_view_lies_inside_the_capture(self):
        frame = np.zeros(sp.NFFT, dtype=np.float32)
        for name, (lo, hi) in sp.VIEWS.items():
            self.assertEqual(len(sp.to_pixels(frame, lo, hi, 500)), 500, name)
        with self.assertRaises(ValueError):
            sp.to_pixels(frame, -5000, 13000, 500)          # above the capture
        with self.assertRaises(ValueError):
            sp.to_pixels(frame, -40000, 0, 500)             # below it

    def test_a_narrow_signal_survives_a_wide_view(self):
        """Where a pixel covers several bins the strongest wins, so a thin
        carrier does not vanish in the Full view."""
        frame = np.full(sp.NFFT, -100, dtype=np.float32)
        frame[2048 + 1024 + 3] = -20                         # one bin, about 12 kHz up
        px = sp.to_pixels(frame, -36000, 12000, 300)
        self.assertEqual(float(px.max()), -20.0)
        self.assertEqual(int((px > -100).sum()), 1)

    def test_pixel_and_axis_agree(self):
        for x in (0, 100, 639):
            axis = sp.pixel_to_axis(x, 640, -5000, 5000)
            self.assertEqual(int(sp.axis_to_pixel(axis, 640, -5000, 5000)), x)


class TuningTests(unittest.TestCase):
    def test_passbands_as_drawn(self):
        self.assertEqual(sp.passband_marker(sp.MODE_USB, 2500, 700), (0, 2500))
        self.assertEqual(sp.passband_marker(sp.MODE_DIGI, 3200, 700), (0, 3200))
        self.assertEqual(sp.passband_marker(sp.MODE_LSB, 2500, 700), (-2500, 0))
        self.assertEqual(sp.passband_marker(sp.MODE_CW, 300, 700), (550, 850))
        self.assertEqual(sp.passband_marker(sp.MODE_CWR, 300, 700), (-850, -550))
        self.assertEqual(sp.passband_marker(sp.MODE_AM, 6000, 700), (-3000, 3000))

    def test_a_click_puts_the_signal_where_the_radio_expects_it(self):
        # USB: the clicked frequency becomes the dial
        self.assertEqual(sp.click_to_dial(7_041_910, 1234, sp.MODE_USB, 700), 7_043_140)
        # CW: a station on the dial shows 700 Hz up, so a click 700 Hz up leaves the dial alone
        self.assertEqual(sp.click_to_dial(7_041_910, 700, sp.MODE_CW, 700), 7_041_910)
        self.assertEqual(sp.click_to_dial(7_041_910, 1700, sp.MODE_CW, 700), 7_042_910)
        # CWR mirrors it
        self.assertEqual(sp.click_to_dial(7_041_910, -700, sp.MODE_CWR, 700), 7_041_910)
        self.assertEqual(sp.click_to_dial(7_041_910, 3, sp.MODE_USB, 700), 7_041_910)   # rounds to 10 Hz

    def test_unknown_offset_counts_as_zero(self):
        self.assertEqual(sp.click_to_dial(7_000_000, 500, sp.MODE_CW, None), 7_000_500)

    def test_ticks_are_round_frequencies(self):
        marks = sp.ticks(7_041_910, -12000, 12000, 640)
        labels = [m[1] for m in marks]
        self.assertEqual(labels, ["7030.0", "7035.0", "7040.0", "7045.0", "7050.0"])
        xs = [m[0] for m in marks]
        self.assertEqual(xs, sorted(xs))
        zoom = sp.ticks(7_041_910, -2000, 2000, 640)
        self.assertEqual([m[1] for m in zoom], ["7040.0", "7040.5", "7041.0", "7041.5", "7042.0",
                                                 "7042.5", "7043.0", "7043.5"])


class DisplayTests(unittest.TestCase):
    def make(self, view="24 kHz"):
        return sp.Display(320, 60, 80, view)

    def test_image_has_the_trace_over_the_waterfall(self):
        d = self.make()
        s = sp.Spectrum()
        s.feed(tone(sp.DIAL_HZ + 2000, seconds=1.0, amp=0.1, noise=0.001))
        img = d.step(s.take(), 7_041_910, sp.MODE_USB, 2500, 700, 700)
        self.assertEqual(img.shape, (140, 320, 3))
        self.assertEqual(img.dtype, np.uint8)
        self.assertGreater(int(img[60:70].sum()), 0)                # waterfall row 0 has data

    def test_a_signal_gets_the_same_column_in_trace_and_waterfall(self):
        d = self.make()
        s = sp.Spectrum()
        s.feed(tone(sp.DIAL_HZ + 2000, seconds=1.0, amp=0.1, noise=0.001))
        d.step(s.take(), 7_041_910, sp.MODE_USB, 2500, 700, 700)
        want = int(sp.axis_to_pixel(2000, 320, -12000, 12000))
        self.assertAlmostEqual(int(np.argmax(d.fall.rows[0])), want, delta=2)
        self.assertAlmostEqual(int(np.argmax(d.trace)), want, delta=2)

    def test_the_waterfall_restarts_when_the_dial_moves_or_the_view_changes(self):
        d = self.make()
        s = sp.Spectrum()
        s.feed(tone(sp.DIAL_HZ + 2000, seconds=0.5, amp=0.1, noise=0.001))
        d.step(s.take(), 7_041_910, sp.MODE_USB, 2500, 700, 700)
        self.assertGreater(int(d.fall.rows.sum()), 0)
        d.step([], 7_042_000, sp.MODE_USB, 2500, 700, 700)
        self.assertEqual(int(d.fall.rows.sum()), 0)
        s.feed(tone(sp.DIAL_HZ + 2000, seconds=0.5, amp=0.1, noise=0.001))
        d.step(s.take(), 7_042_000, sp.MODE_USB, 2500, 700, 700)
        d.set_view("10 kHz")
        self.assertEqual(int(d.fall.rows.sum()), 0)
        with self.assertRaises(ValueError):
            d.set_view("1 MHz")

    def test_no_data_draws_an_empty_display(self):
        d = self.make()
        img = d.step([], 7_000_000, sp.MODE_CW, 300, 700, 700)
        self.assertEqual(img.shape, (140, 320, 3))

    def test_labels_read_the_signals_frequency_also_in_cw(self):
        d = self.make()
        def label_at_dial(mode):
            x = d.dial_column(mode, 700)
            return min(d.ticks(10_000_000, mode, 700), key=lambda m: abs(m[0] - x))
        self.assertEqual(label_at_dial(sp.MODE_USB)[1], "10000.0")
        x, label = label_at_dial(sp.MODE_CW)               # WWV on the dial in CW: label 10000.0 at the amber line
        self.assertEqual(label, "10000.0")
        self.assertAlmostEqual(x, d.dial_column(sp.MODE_CW, 700), delta=0.5)
        x, label = label_at_dial(sp.MODE_CWR)
        self.assertEqual(label, "10000.0")
        self.assertAlmostEqual(x, d.dial_column(sp.MODE_CWR, 700), delta=0.5)

    def test_the_view_is_centered_on_the_marker_so_signals_stay_put_between_modes(self):
        d = self.make("10 kHz")
        for mode in (sp.MODE_USB, sp.MODE_CW, sp.MODE_CWR):
            self.assertAlmostEqual(d.dial_column(mode, 700), 160, delta=0.5, msg=mode)
        # the same carrier at 10 MHz: on the dial it is 12000 Hz in the baseband in USB,
        # 700 Hz higher in CW and 700 Hz lower in CWR
        columns = {}
        for mode, base in ((sp.MODE_USB, 12000), (sp.MODE_CW, 12700), (sp.MODE_CWR, 11300)):
            s = sp.Spectrum()
            s.feed(tone(base, seconds=0.5, amp=0.1, noise=0.001))
            dd = self.make("10 kHz")
            dd.step(s.take(), 10_000_000, mode, 300, 700, 700)
            columns[mode] = int(np.argmax(dd.trace))
        self.assertEqual(len(set(columns.values())), 1, columns)
        self.assertAlmostEqual(columns[sp.MODE_USB], 160, delta=3)

    def test_a_view_stays_centered_past_the_capture_edge(self):
        d = self.make("24 kHz")
        for mode, shift in ((sp.MODE_USB, 0), (sp.MODE_CW, 700), (sp.MODE_CWR, -700)):
            self.assertEqual(d.span_for(mode, 700), (-12000 + shift, 12000 + shift))
            self.assertAlmostEqual(d.dial_column(mode, 700), 160, delta=0.5)

    def test_columns_past_the_capture_stay_empty(self):
        d = sp.Display(240, 60, 80, "24 kHz")                       # 100 Hz per column
        spec = sp.Spectrum()
        spec.feed(tone(sp.DIAL_HZ + 2000, seconds=0.5, amp=0.1, noise=0.01))
        d.step(spec.take(), 10_000_000, sp.MODE_CW, 300, 700, 700)   # 700 Hz beyond the capture on the right
        self.assertEqual(float(d.trace[-7:].max()), 0.0)
        self.assertEqual(int(d.fall.rows[0, -7:].max()), 0)
        self.assertGreater(int(d.fall.rows[0, :-7].max()), 0)

    def test_a_click_in_cw_on_the_marker_leaves_the_dial(self):
        d = self.make("10 kHz")
        axis = d.axis_at(160, sp.MODE_CW, 700)             # the center column is the marker
        self.assertAlmostEqual(axis, 700, delta=40)
        self.assertEqual(sp.click_to_dial(10_000_000, 700, sp.MODE_CW, 700), 10_000_000)

    def test_the_waterfall_restarts_when_the_mode_slides_the_view(self):
        d = self.make("10 kHz")
        s = sp.Spectrum()
        s.feed(tone(12000, seconds=0.5, amp=0.1, noise=0.001))
        d.step(s.take(), 10_000_000, sp.MODE_USB, 300, 700, 700)
        self.assertGreater(int(d.fall.rows.sum()), 0)
        d.step([], 10_000_000, sp.MODE_CW, 300, 700, 700)
        self.assertEqual(int(d.fall.rows.sum()), 0)

    def test_passband_is_shaded_in_the_trace(self):
        levels = np.zeros(100)
        img = sp.trace_rgb(levels, 20, shade=(40, 59))
        self.assertTrue((img[0, 50] == sp.SHADE).all())
        self.assertTrue((img[0, 10] == sp.BACK).all())

    def test_ppm_header_and_size(self):
        img = np.zeros((4, 6, 3), dtype=np.uint8)
        data = sp.ppm(img)
        self.assertTrue(data.startswith(b"P6\n6 4\n255\n"))
        self.assertEqual(len(data), len(b"P6\n6 4\n255\n") + 4 * 6 * 3)

    def test_levels_follow_the_noise_floor(self):
        lv = sp.AutoLevel()
        quiet = np.full(100, -100.0)
        for _ in range(200):
            out = lv.levels(quiet)
        self.assertLess(float(out.max()), 0.2)
        loud = quiet.copy()
        loud[10] = -60
        self.assertGreater(float(lv.levels(loud)[10]), 0.5)


class FakeStream:
    def __init__(self, **kw):
        self.kw = kw
        self.started = self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        pass

    def close(self):
        self.closed = True


class FakeSd:
    def __init__(self, names=(("Microphone", 1, 0), ("QMX Transceiver", 2, 0), ("QMX Transceiver", 2, 1))):
        self.names = names
        self.stream = None

    def query_hostapis(self):
        return [{"name": "MME"}, {"name": "Windows WASAPI"}]

    def query_devices(self):
        return [{"name": n, "max_input_channels": ch, "hostapi": api} for n, ch, api in self.names]

    def InputStream(self, **kw):
        self.stream = FakeStream(**kw)
        return self.stream


class CaptureTests(unittest.TestCase):
    def test_finds_the_qmx_input_and_prefers_wasapi(self):
        self.assertEqual(find_input(FakeSd()), 2)

    def test_no_qmx_device_is_an_error(self):
        with self.assertRaises(IqError):
            find_input(FakeSd(names=(("Microphone", 1, 0),)))
        with self.assertRaises(IqError):
            find_input(FakeSd(names=(("QMX Transceiver", 0, 0),)))      # output only

    def test_samples_reach_the_spectrum(self):
        sd = FakeSd()
        cap = IqCapture(sd=sd)
        cap.start()
        self.assertTrue(cap.running)
        self.assertEqual(sd.stream.kw["samplerate"], 48000)
        self.assertEqual(sd.stream.kw["channels"], 2)
        z = tone(sp.DIAL_HZ + 1000, seconds=0.5)
        data = np.column_stack((z.real, z.imag)).astype("float32")
        for i in range(0, len(data), 2048):
            sd.stream.kw["callback"](data[i:i + 2048], 2048, None, None)
        import time
        end = time.monotonic() + 3
        frames = []
        while time.monotonic() < end and len(frames) < 5:
            frames += cap.spectrum.take()
            time.sleep(0.01)
        cap.stop()
        self.assertGreaterEqual(len(frames), 5)
        self.assertFalse(cap.running)
        self.assertTrue(sd.stream.closed)
        self.assertAlmostEqual(cap.peak, 0.5, delta=0.01)
        self.assertAlmostEqual(peak_axis_hz(frames[-1], "24 kHz"), 1000, delta=60)

    def test_a_device_that_will_not_open_is_reported(self):
        class Broken(FakeSd):
            def InputStream(self, **kw):
                raise OSError("device busy")
        cap = IqCapture(sd=Broken())
        with self.assertRaises(IqError):
            cap.start()
        self.assertFalse(cap.running)


class FinerBinsTests(unittest.TestCase):
    def test_the_block_size_can_change_and_the_hop_stays(self):
        spec = sp.Spectrum()
        n = 8192
        spec.feed(np.zeros(n, dtype=np.complex64) + 0j)
        frames = spec.take()
        self.assertTrue(all(len(f) == 4096 for f in frames))
        spec.set_nfft(16384)
        self.assertEqual(spec.take(), [])                      # frames of the old size are dropped
        spec.feed(np.zeros(16384 + 2048, dtype=np.complex64))
        frames = spec.take()
        self.assertEqual([len(f) for f in frames], [16384, 16384])
        self.assertEqual(spec.hop, 2048)

    def test_narrow_views_use_finer_bins(self):
        self.assertEqual(sp.VIEW_NFFT["5 kHz"], 16384)
        self.assertEqual(sp.VIEW_NFFT["10 kHz"], 8192)
        self.assertEqual(set(sp.VIEW_NFFT), set(sp.VIEWS))
        spec = sp.Spectrum(nfft=16384, hop=2048)
        t = np.arange(16384 * 2) / sp.RATE
        spec.feed(np.exp(2j * np.pi * (sp.DIAL_HZ + 300) * t).astype(np.complex64))
        px = sp.to_pixels(spec.take()[-1], -2500, 2500, 1000)
        self.assertAlmostEqual((int(np.argmax(px)) + 0.5) * 5 - 2500, 300, delta=8)

    def test_the_display_can_change_width(self):
        d = sp.Display(640, 50, 40)
        d.resize(1000)
        img = d.step([], 7_074_000, sp.MODE_DIGI, 3200, 700, 700)
        self.assertEqual(img.shape[1], 1000)
        self.assertEqual(d.fall.rows.shape, (40, 1000))


class PeakTests(unittest.TestCase):
    def test_a_peak_stays_after_the_signal_and_falls_quickly(self):
        d = sp.Display(240, 60, 80, "24 kHz")
        col = 140                                              # 2000 Hz above the dial
        loud = sp.Spectrum()
        loud.feed(tone(sp.DIAL_HZ + 2050, seconds=0.2, amp=0.1, noise=0.001))
        d.step(loud.take(), 10_000_000, sp.MODE_DIGI, 3200, 700, 700)
        first = float(d.peak[col])
        self.assertGreater(first, 0.8)
        quiet = sp.Spectrum()
        quiet.feed(tone(sp.DIAL_HZ - 5000, seconds=0.3, amp=0.001, noise=0.001))
        frames = quiet.take()
        d.step(frames[:4], 10_000_000, sp.MODE_DIGI, 3200, 700, 700)
        self.assertAlmostEqual(float(d.peak[col]), first - 4 * sp.PEAK_FALL, delta=1e-6)
        for _ in range(12):
            d.step(frames[:4], 10_000_000, sp.MODE_DIGI, 3200, 700, 700)
        self.assertLess(float(d.peak[col]), 0.4)

    def test_the_peak_line_can_be_hidden_and_restarts_on_retune(self):
        d = sp.Display(240, 60, 80, "24 kHz")
        spec = sp.Spectrum()
        spec.feed(tone(sp.DIAL_HZ + 2000, seconds=0.2, amp=0.1, noise=0.001))
        frames = spec.take()
        d.step(frames, 10_000_000, sp.MODE_DIGI, 3200, 700, 700)
        for _ in range(6):
            img = d.step(frames[:0], 10_000_000, sp.MODE_DIGI, 3200, 700, 700)
        d.trace = np.zeros(240)                                 # the signal gone: only the peak is left
        img = d.step([], 10_000_000, sp.MODE_DIGI, 3200, 700, 700)
        self.assertTrue((img[:60] == np.array(sp.PEAK)).all(axis=2).any())
        d.show_peak = False
        img = d.step([], 10_000_000, sp.MODE_DIGI, 3200, 700, 700)
        self.assertFalse((img[:60] == np.array(sp.PEAK)).all(axis=2).any())
        d.step([], 10_000_100, sp.MODE_DIGI, 3200, 700, 700)
        self.assertIsNone(d.peak)


class RitDisplayTests(unittest.TestCase):
    def test_the_dial_marker_stays_and_the_rx_marker_moves(self):
        d = sp.Display(1000, 50, 40, view="10 kHz")                 # 10 Hz per column, the dial in the middle
        dial = d.dial_column(sp.MODE_DIGI, 700)
        self.assertAlmostEqual(dial, 500.0, places=3)
        for rit in (300, -250, 2000):
            self.assertAlmostEqual(d.dial_column(sp.MODE_DIGI, 700), dial, places=3)
            self.assertAlmostEqual(d.rx_column(sp.MODE_DIGI, 700, rit) - dial, rit / 10, places=3)
        self.assertAlmostEqual(d.rx_column(sp.MODE_CW, 700, 300) - d.dial_column(sp.MODE_CW, 700), 30.0, places=3)

    def test_a_carrier_on_the_dial_stays_centered_when_the_rit_changes(self):
        # WWV on 15 MHz, dial 15.000 MHz. The radio's capture is centered on the receive frequency
        # (dial plus RIT), so with RIT +2000 the carrier is 2000 Hz below the baseband's dial position.
        for rit in (0, 2000, -1500):
            d = sp.Display(1000, 50, 40, view="10 kHz")
            spec = sp.Spectrum()
            t = np.arange(8192) / sp.RATE
            spec.feed((0.001 * np.exp(2j * np.pi * (sp.DIAL_HZ - rit) * t)).astype(np.complex64))
            d.step(spec.take(), 15_000_000, sp.MODE_DIGI, 3200, 700, 700, rit_hz=rit)
            top = np.where(d.trace > 0.99)[0]
            peak = (top.min() + top.max()) / 2                     # the middle of the strongest columns
            self.assertAlmostEqual(peak, 500, delta=3, msg=rit)

    def test_negative_rit_leaves_the_right_edge_empty_and_the_view_in_place(self):
        d = sp.Display(240, 60, 80, "24 kHz")
        spec = sp.Spectrum()
        spec.feed(tone(sp.DIAL_HZ, seconds=0.5, amp=0.1, noise=0.01))
        d.step(spec.take(), 10_000_000, sp.MODE_DIGI, 3200, 700, 700, rit_hz=-3000)
        self.assertEqual(d.span_for(sp.MODE_DIGI, 700), (-12000, 12000))
        self.assertEqual(float(d.trace[-30:].max()), 0.0)

    def test_labels_and_clicks_are_relative_to_the_dial(self):
        d = sp.Display(1000, 50, 40, view="10 kHz")
        x = d.dial_column(sp.MODE_DIGI, 700) - 200           # 2000 Hz left of the dial marker
        axis = d.axis_at(x, sp.MODE_DIGI, 700)
        self.assertEqual(sp.click_to_dial(15_000_000, axis, sp.MODE_DIGI, 700), 14_998_000)
        self.assertIn("15000.0", [t for _c, t in d.ticks(15_000_000, sp.MODE_DIGI, 700)])

    def test_the_passband_shade_follows_the_receive_frequency(self):
        d = sp.Display(1000, 50, 40, view="10 kHz")
        shade = np.array(sp.SHADE)
        def span(img):
            cols = np.where((img[5] == shade).all(axis=1))[0]
            return cols.min(), cols.max()
        a = span(d.step([], 7_074_000, sp.MODE_USB, 2000, 700, 700))
        b = span(d.step([], 7_074_000, sp.MODE_USB, 2000, 700, 700, rit_hz=500))
        self.assertAlmostEqual(b[0] - a[0], 50, delta=1)
        self.assertAlmostEqual(b[1] - a[1], 50, delta=1)
