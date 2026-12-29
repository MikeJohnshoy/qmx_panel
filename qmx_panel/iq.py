"""Capture of the QMX+ USB sound card as I/Q. While the radio is in I/Q mode
(Q9 1) the left channel is I and the right channel is Q, 48 ksps. The audio
callback only copies the samples; a second thread does the spectrum work."""
import queue
import threading

import numpy as np

from .spectrum import RATE, Spectrum

BLOCK = 2048
QUEUE_BLOCKS = 200


class IqError(Exception):
    pass


def device_label(sd, index):
    """"name (host API)": how a device is shown and saved."""
    d = sd.query_devices()[index]
    return f"{d['name']} ({sd.query_hostapis()[d['hostapi']]['name']})"


def inputs(sd):
    """[(index, label)] of the QMX's recording devices, the preferred first.
    WASAPI comes first: it takes 48 kHz without resampling."""
    apis = sd.query_hostapis()
    found = []
    for i, d in enumerate(sd.query_devices()):
        if "qmx" in d["name"].lower() and d["max_input_channels"] >= 2:
            wasapi = "WASAPI" in apis[d["hostapi"]]["name"]
            found.append((not wasapi, i))
    if not found:
        raise IqError("no QMX recording device found (a 2 channel, 48000 Hz input)")
    return [(i, device_label(sd, i)) for _, i in sorted(found)]


def find_input(sd, choice=""):
    """The index of the recording device labelled choice, or else the preferred one."""
    found = inputs(sd)
    return next((i for i, label in found if label == choice), found[0][0])


_API_ORDER = ("WASAPI", "DirectSound", "MME", "WDM-KS")      # WDM-KS last: it often cannot be opened


def find_outputs(sd):
    """Indexes of the QMX's playback devices (its USB audio input), the host API
    most likely to open first."""
    apis = sd.query_hostapis()
    found = []
    for i, d in enumerate(sd.query_devices()):
        if "qmx" in d["name"].lower() and d["max_output_channels"] >= 2:
            name = apis[d["hostapi"]]["name"]
            rank = next((k for k, a in enumerate(_API_ORDER) if a in name), len(_API_ORDER))
            found.append((rank, i))
    if not found:
        raise IqError("no QMX playback device found (a 2 channel, 48000 Hz output)")
    return [i for _, i in sorted(found)]


def find_output(sd):
    """The index of the QMX's playback device, the first of find_outputs()."""
    return find_outputs(sd)[0]


def _sounddevice():
    try:
        import sounddevice
    except (ImportError, OSError) as e:           # OSError: PortAudio is missing
        raise IqError(f"the sounddevice package is not available ({e})") from e
    return sounddevice


def rescan(sd):
    """Make PortAudio list the sound devices again: it keeps the list it made when
    it started, so a radio switched on later is not in it. This closes every open
    stream, so call it only when none is open."""
    terminate, initialize = getattr(sd, "_terminate", None), getattr(sd, "_initialize", None)
    if terminate and initialize:
        terminate()
        initialize()


class IqCapture:
    """Feeds a Spectrum from the QMX's sound card. sd is the sounddevice module
    (or a stand-in with the same InputStream, query_devices and query_hostapis)."""

    def __init__(self, spectrum=None, sd=None, device=None, choice=""):
        self.spectrum = spectrum or Spectrum()
        self._sd = sd
        self._device = device
        self.choice = choice                 # a device label from the settings, "" = automatic
        self._stream = None
        self._queue = queue.Queue(QUEUE_BLOCKS)
        self._thread = None
        self._stop = threading.Event()
        self.peak = 0.0                      # the largest sample in the latest block, 0 to 1
        self.dropped = 0                     # blocks the worker was too slow to take
        self.error = ""
        self.sink = None                     # called with each block (n, 2) in the worker thread
        self.busy = lambda: False            # True while another audio stream is open

    @property
    def running(self):
        return self._stream is not None

    def start(self):
        if self._stream is not None:
            return
        self.error = ""
        sd = self._sd or _sounddevice()
        try:
            device = self._device
            if device is None:
                try:
                    device = find_input(sd, self.choice)
                except IqError:
                    if self.busy():
                        raise
                    rescan(sd)
                    device = find_input(sd, self.choice)
            self._stream = sd.InputStream(samplerate=RATE, channels=2, dtype="float32",
                                          blocksize=BLOCK, device=device, callback=self._callback)
            self._stream.start()
        except IqError:
            self._stream = None
            raise
        except Exception as e:               # PortAudioError and the like
            self._stream = None
            raise IqError(f"cannot open the QMX recording device: {e}") from e
        self._stop.clear()
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()

    def stop(self):
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def _callback(self, indata, frames, time_info, status):
        block = np.array(indata, dtype=np.float32, copy=True)
        self.peak = float(np.max(np.abs(block))) if block.size else 0.0
        try:
            self._queue.put_nowait(block)
        except queue.Full:
            self.dropped += 1

    def _work(self):
        while not self._stop.is_set():
            try:
                block = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            self.spectrum.feed(block)
            sink = self.sink
            if sink is not None:
                try:
                    sink(block)
                except Exception as e:           # a faulty sink must not end the spectrum
                    self.error = f"audio: {e}"
