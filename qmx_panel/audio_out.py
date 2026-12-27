"""Plays the demodulated receive audio on a sound device (speakers or
headphones). The capture and the playback run on different clocks, so audio goes
through a small buffer: if it runs dry the output is silent until it has refilled;
if it grows too long the oldest audio is dropped."""
import collections
import threading

import numpy as np

from .iq import IqError, _sounddevice
from .spectrum import RATE

PREFILL_S = 0.12             # start playing when this much is buffered
MAX_S = 0.5                  # drop the oldest audio beyond this


def output_devices(sd):
    """[(index, name)] of the sound devices to offer for listening: outputs of
    the default host API, not the QMX itself (that is the radio's own audio)."""
    apis = sd.query_hostapis()
    try:
        default_api = sd.default.hostapi
    except Exception:
        default_api = 0
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_output_channels"] < 1 or "qmx" in d["name"].lower():
            continue
        if d["hostapi"] == default_api or default_api is None:
            out.append((i, d["name"]))
    return out or [(i, d["name"]) for i, d in enumerate(sd.query_devices())
                   if d["max_output_channels"] >= 1 and "qmx" not in d["name"].lower()]


def default_output(sd):
    try:
        idx = sd.default.device[1]
    except Exception:
        return None
    return idx if isinstance(idx, int) and idx >= 0 else None


class AudioOut:
    def __init__(self, sd=None, device=None, prefill_s=PREFILL_S, max_s=MAX_S):
        self._sd = sd
        self.device = device
        self.prefill_s, self.max_s = prefill_s, max_s
        self._stream = None
        self._lock = threading.Lock()
        self._chunks = collections.deque()
        self._have = 0
        self._playing = False
        self.underruns = 0
        self.dropped = 0

    @property
    def running(self):
        return self._stream is not None

    def start(self):
        if self._stream is not None:
            return
        sd = self._sd or _sounddevice()
        self._clear()
        try:
            self._stream = sd.OutputStream(samplerate=RATE, channels=2, dtype="float32",
                                           device=self.device, callback=self._callback)
            self._stream.start()
        except Exception as e:
            self._stream = None
            raise IqError(f"cannot open the audio output: {e}") from e

    def stop(self):
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        self._clear()

    def _clear(self):
        with self._lock:
            self._chunks.clear()
            self._have = 0
            self._playing = False

    def write(self, audio):
        """Queue mono float32 audio (48 ksps) for playing."""
        if self._stream is None or not len(audio):
            return
        with self._lock:
            self._chunks.append(np.asarray(audio, dtype=np.float32))
            self._have += len(audio)
            while self._have > self.max_s * RATE and len(self._chunks) > 1:
                self._have -= len(self._chunks.popleft())
                self.dropped += 1

    def queued_frames(self):
        with self._lock:
            return self._have

    def buffered_s(self):
        with self._lock:
            return self._have / RATE

    def _callback(self, outdata, frames, time_info, status):
        mono = self._take(frames)
        outdata[:, 0] = mono
        outdata[:, 1] = mono

    def _take(self, frames):
        with self._lock:
            if not self._playing:
                if self._have < self.prefill_s * RATE:
                    return np.zeros(frames, dtype=np.float32)
                self._playing = True
            out = np.zeros(frames, dtype=np.float32)
            got = 0
            while got < frames and self._chunks:
                c = self._chunks[0]
                n = min(len(c), frames - got)
                out[got:got + n] = c[:n]
                if n == len(c):
                    self._chunks.popleft()
                else:
                    self._chunks[0] = c[n:]
                got += n
            self._have -= got
            if got < frames:
                self._playing = False                  # ran dry: wait for it to refill
                self.underruns += 1
            return out
