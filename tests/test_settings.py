import json
import tempfile
import unittest
from pathlib import Path

from qmx_panel import winvolume
from qmx_panel.iq import IqCapture, IqError
from qmx_panel.settings import DEFAULTS, Settings


class FakeVolume:
    def __init__(self, level, muted=0):
        self.level, self.muted = level, muted

    def GetMasterVolumeLevelScalar(self):
        return self.level

    def SetMasterVolumeLevelScalar(self, v, _ctx):
        self.level = v

    def GetMute(self):
        return self.muted

    def SetMute(self, v, _ctx):
        self.muted = v


class SettingsTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "sub" / "settings.json"

    def test_a_missing_file_gives_the_defaults(self):
        s = Settings(self.path)
        self.assertEqual(s.values, DEFAULTS)
        self.assertEqual(s.error, "")

    def test_what_is_set_is_read_back(self):
        s = Settings(self.path)
        s.set("iq_device", "Digital Audio Interface (WASAPI)")
        s.set("qmx_volume", 100)
        s.set("tci_port", 40001)
        t = Settings(self.path)
        self.assertEqual(t["iq_device"], "Digital Audio Interface (WASAPI)")
        self.assertEqual((t["qmx_volume"], t["tci_port"]), (100, 40001))

    def test_values_of_the_wrong_kind_are_left_at_the_default(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({"qmx_volume": 250, "tci_port": "50001",
                                         "auto_level": False, "other": 1}))
        s = Settings(self.path)
        self.assertEqual((s["qmx_volume"], s["tci_port"], s["auto_level"]), (None, 50001, False))
        with self.assertRaises(ValueError):
            s.set("tci_port", 0)

    def test_a_damaged_file_gives_the_defaults_and_says_so(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json")
        s = Settings(self.path)
        self.assertEqual(s.values, DEFAULTS)
        self.assertIn("could not be read", s.error)

    def test_devices_are_restored_only_when_asked(self):
        s = Settings(self.path)
        s.set("listen_device", "Headphones")
        self.assertEqual(s.device_at_start("listen_device"), "Headphones")
        s.set("restore_devices", False)
        self.assertEqual(s.device_at_start("listen_device"), "")


class VolumeTests(unittest.TestCase):
    def test_the_saved_level_is_put_back(self):
        vol = FakeVolume(0.25, muted=1)
        told = winvolume.restore(100, lambda: [("QMX", vol)])
        self.assertEqual((vol.level, vol.muted), (1.0, 0))
        self.assertIn("100%", told)
        self.assertIn("25%", told)

    def test_nothing_is_changed_when_it_is_already_there(self):
        vol = FakeVolume(1.0)
        self.assertEqual(winvolume.restore(100, lambda: [("QMX", vol)]), "")

    def test_a_level_outside_0_to_100_is_refused(self):
        with self.assertRaises(winvolume.VolumeError):
            winvolume.set_volume(120, lambda: [("QMX", FakeVolume(1.0))])


class LateRadio:
    """A sounddevice stand-in that lists the QMX only after it is initialized again."""

    def __init__(self):
        self.scans, self.opened = 0, None

    def _terminate(self):
        pass

    def _initialize(self):
        self.scans += 1

    def query_hostapis(self):
        return [{"name": "Windows WASAPI"}]

    def query_devices(self):
        return [{"name": "QMX" if self.scans else "Speakers", "hostapi": 0, "max_input_channels": 2}]

    def InputStream(self, **kw):
        self.opened = kw["device"]
        return self

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass


class LateRadioTests(unittest.TestCase):
    def test_a_radio_switched_on_after_the_panel_is_found(self):
        sd = LateRadio()
        cap = IqCapture(sd=sd)
        cap.start()
        cap.stop()
        self.assertEqual((sd.scans, sd.opened), (1, 0))

    def test_no_rescan_while_another_stream_is_open(self):
        sd = LateRadio()
        cap = IqCapture(sd=sd)
        cap.busy = lambda: True
        with self.assertRaises(IqError):
            cap.start()
        self.assertEqual(sd.scans, 0)


if __name__ == "__main__":
    unittest.main()
