import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qmx_panel.audio_out import AudioOut, MAX_S, PREFILL_S, output_devices
from qmx_panel.iq import IqError
from qmx_panel.spectrum import RATE


class FakeStream:
    def __init__(self, **kw):
        self.kw = kw
        self.closed = False

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        self.closed = True


class FakeSd:
    class default:
        hostapi = 1
        device = (0, 3)

    def __init__(self):
        self.stream = None

    def query_hostapis(self):
        return [{"name": "MME"}, {"name": "Windows WASAPI"}]

    def query_devices(self):
        return [{"name": "Mic", "max_output_channels": 0, "hostapi": 1},
                {"name": "Speakers", "max_output_channels": 2, "hostapi": 0},
                {"name": "QMX Transceiver", "max_output_channels": 2, "hostapi": 1},
                {"name": "Speakers (Realtek)", "max_output_channels": 2, "hostapi": 1},
                {"name": "DELL monitor", "max_output_channels": 2, "hostapi": 1}]

    def OutputStream(self, **kw):
        self.stream = FakeStream(**kw)
        return self.stream


def pull(out, frames):
    buf = np.zeros((frames, 2), dtype=np.float32)
    out._callback(buf, frames, None, None)
    return buf


class AudioOutTests(unittest.TestCase):
    def test_devices_offered_are_outputs_of_the_default_api_without_the_qmx(self):
        names = [n for _i, n in output_devices(FakeSd())]
        self.assertEqual(names, ["Speakers (Realtek)", "DELL monitor"])

    def test_silence_until_prefilled_then_audio_in_both_channels(self):
        sd = FakeSd()
        out = AudioOut(sd=sd)
        out.start()
        self.assertEqual(sd.stream.kw["samplerate"], 48000)
        out.write(np.full(1000, 0.5, dtype=np.float32))
        self.assertEqual(float(np.abs(pull(out, 256)).max()), 0.0)      # not enough yet
        out.write(np.full(int(PREFILL_S * RATE), 0.25, dtype=np.float32))
        buf = pull(out, 256)
        self.assertTrue((buf[:, 0] == buf[:, 1]).all())
        self.assertAlmostEqual(float(buf[0, 0]), 0.5)

    def test_samples_come_out_in_order_across_chunks(self):
        out = AudioOut(sd=FakeSd())
        out.start()
        data = np.arange(20000, dtype=np.float32) / 20000
        for i in range(0, 20000, 3000):
            out.write(data[i:i + 3000])
        got = np.concatenate([pull(out, 700)[:, 0] for _ in range(20)])[:14000]
        self.assertTrue(np.array_equal(got, data[:14000]))

    def test_running_dry_is_silence_and_waits_for_a_refill(self):
        out = AudioOut(sd=FakeSd())
        out.start()
        out.write(np.full(int(PREFILL_S * RATE), 0.5, dtype=np.float32))
        pull(out, int(PREFILL_S * RATE) + 100)                           # takes all and more
        self.assertEqual(out.underruns, 1)
        out.write(np.full(500, 0.5, dtype=np.float32))
        self.assertEqual(float(np.abs(pull(out, 100)).max()), 0.0)      # waits for the prefill again

    def test_too_much_audio_drops_the_oldest(self):
        out = AudioOut(sd=FakeSd())
        out.start()
        for _ in range(40):
            out.write(np.zeros(4096, dtype=np.float32))
        self.assertLessEqual(out.buffered_s(), MAX_S + 4096 / RATE)
        self.assertGreater(out.dropped, 0)

    def test_stop_closes_and_discards(self):
        sd = FakeSd()
        out = AudioOut(sd=sd)
        out.start()
        out.write(np.zeros(1000, dtype=np.float32))
        out.stop()
        self.assertTrue(sd.stream.closed)
        self.assertFalse(out.running)
        self.assertEqual(out.buffered_s(), 0.0)
        out.write(np.zeros(1000, dtype=np.float32))                      # ignored when stopped
        self.assertEqual(out.buffered_s(), 0.0)

    def test_an_output_that_will_not_open_is_reported(self):
        class Broken(FakeSd):
            def OutputStream(self, **kw):
                raise OSError("busy")
        with self.assertRaises(IqError):
            AudioOut(sd=Broken()).start()


if __name__ == "__main__":
    unittest.main()


class FindOutputsTests(unittest.TestCase):
    class Sd:
        def query_hostapis(self):
            return [{"name": "MME"}, {"name": "Windows WDM-KS"}, {"name": "Windows WASAPI"}, {"name": "Windows DirectSound"}]

        def query_devices(self):
            q = "Digital Audio Interface (QMX Transceiver)"
            return [{"name": "Speakers", "max_output_channels": 2, "hostapi": 0},
                    {"name": q, "max_output_channels": 2, "hostapi": 1},
                    {"name": q, "max_output_channels": 2, "hostapi": 0},
                    {"name": q, "max_output_channels": 0, "hostapi": 2},
                    {"name": q, "max_output_channels": 2, "hostapi": 2},
                    {"name": q, "max_output_channels": 2, "hostapi": 3}]

    def test_order_puts_wdm_ks_last(self):
        from qmx_panel.iq import find_outputs, find_output
        self.assertEqual(find_outputs(self.Sd()), [4, 5, 2, 1])
        self.assertEqual(find_output(self.Sd()), 4)
