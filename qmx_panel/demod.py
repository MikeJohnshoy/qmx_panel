"""Receive audio from the QMX+ I/Q stream. numpy only; no audio device in here.

The I/Q baseband has the dial DIAL_HZ above its center. The demodulator shifts
the dial to zero, keeps the part of the spectrum that the mode and the filter
select, and takes the real part, which is the audio. (A signal at +f in the
selected band comes out as a tone of f Hz.)

Bands, in Hz from the shifted center, for a filter of width w:
  USB and DIGI   50 to w            LSB            -w to -50
  CW             c - w/2 to c + w/2 (c: the CW center, a signal on the dial is the CW offset above)
  CWR            the same, below    AM             -w/2 to w/2, envelope detected
The filter follows the radio's own width and CW center by default. A "free"
filter (low, high audio Hz) replaces it, for example 300 to 3000 Hz for FT8."""
import threading

import numpy as np

from .spectrum import DIAL_HZ, MODE_AM, MODE_CW, MODE_CWR, MODE_DIGI, MODE_LSB, MODE_USB, RATE

LOW_EDGE = 50                # Hz: USB, LSB and DIGI start here, away from the DC of the shifted dial
MAX_TAPS = 4095
MIN_TRANSITION = 60.0        # Hz
MODES = (MODE_LSB, MODE_USB, MODE_CW, MODE_AM, MODE_DIGI, MODE_CWR)


DIGI_BAND = (300.0, 3000.0)        # audio Hz kept in DIGI


def band_for(mode, width_hz, center_hz, free=None):
    """(low, high) in Hz of the part of the shifted baseband to keep."""
    w = float(width_hz or 0)
    c = float(center_hz or 0)
    if free is not None:
        lo, hi = float(free[0]), float(free[1])
        if mode in (MODE_LSB, MODE_CWR):
            return (-hi, -lo)
        if mode == MODE_AM:
            return (-hi, hi)
        return (lo, hi)
    if mode == MODE_LSB:
        return (-w, -LOW_EDGE)
    if mode == MODE_CW:
        return (c - w / 2, c + w / 2)
    if mode == MODE_CWR:
        return (-c - w / 2, -c + w / 2)
    if mode == MODE_AM:
        return (-w / 2, w / 2)
    if mode == MODE_DIGI:
        return DIGI_BAND                                # FT8 and the like: the same whatever the radio's width
    return (LOW_EDGE, w)                              # USB


def design(low, high, rate=RATE):
    """Complex FIR taps passing low..high Hz (Kaiser window, about 60 dB down)."""
    if not high > low:
        raise ValueError(f"the filter {low} to {high} Hz is empty")
    if max(abs(low), abs(high)) >= rate / 2:
        raise ValueError(f"the filter {low} to {high} Hz reaches the edge of the band")
    half = (high - low) / 2
    mid = (high + low) / 2
    transition = max(0.3 * (high - low), MIN_TRANSITION)
    n = min(int(3.62 * rate / transition) | 1, MAX_TAPS)
    k = np.arange(n) - (n - 1) / 2
    lp = (2 * half / rate) * np.sinc(2 * half * k / rate) * np.kaiser(n, 5.65)
    return (lp * np.exp(2j * np.pi * mid * k / rate)).astype(np.complex64)


class StreamFir:
    """A FIR filter applied to a stream in blocks of any size (overlap-save with
    the FFT). The output is delayed by (taps - 1) / 2 samples."""

    def __init__(self, taps):
        self.taps = np.asarray(taps, dtype=np.complex64)
        self.tail = np.zeros(len(self.taps) - 1, dtype=np.complex64)
        self._h = {}

    @property
    def delay(self):
        return (len(self.taps) - 1) // 2

    def process(self, x):
        x = np.asarray(x, dtype=np.complex64)
        if not len(x):
            return x
        z = np.concatenate((self.tail, x))
        nfft = 1 << int(np.ceil(np.log2(len(z) + len(self.taps))))
        h = self._h.get(nfft)
        if h is None:
            h = self._h[nfft] = np.fft.fft(self.taps, nfft).astype(np.complex64)
        y = np.fft.ifft(np.fft.fft(z, nfft) * h)
        m = len(self.taps) - 1
        self.tail = z[len(z) - m:] if m else z[:0]
        return y[m:m + len(x)].astype(np.complex64)


class Agc:
    """A simple automatic gain control on the audio: fast attack, slow decay,
    the gain changing smoothly inside each block."""

    def __init__(self, rate=RATE, target=0.25, attack_s=0.005, decay_s=0.4, max_gain_db=70.0):
        self.rate, self.target = rate, target
        self.attack_s, self.decay_s = attack_s, decay_s
        self.max_gain = 10 ** (max_gain_db / 20)
        self.gain = 1.0

    def process(self, audio):
        if not len(audio):
            return audio
        peak = float(np.max(np.abs(audio))) + 1e-9
        want = min(self.target / peak, self.max_gain)
        tau = self.attack_s if want < self.gain else self.decay_s
        step = 1 - np.exp(-len(audio) / (tau * self.rate))
        new = self.gain + step * (want - self.gain)
        out = audio * np.linspace(self.gain, new, len(audio), dtype=np.float32)
        self.gain = new
        return out


class Demodulator:
    """process(iq block) -> audio block of the same length, float32, 48 ksps (after
    the AGC, before the volume). configure() may be called from another thread."""

    def __init__(self, rate=RATE):
        self.rate = rate
        self._lock = threading.Lock()
        self._key = None
        self._fir = None
        self._phase = 0
        self.mode = MODE_USB
        self.mute = False
        self.agc = Agc(rate)
        self.use_agc = True
        self.gain_db = 0.0
        self.free = None                    # (low, high) audio Hz, or None to follow the radio
        self._width = 0
        self._center = 0
        self._dc = None                     # the average of the AM envelope

    def configure(self, mode=None, width_hz=None, center_hz=None, free="keep", mute=None,
                  use_agc=None, gain_db=None):
        with self._lock:
            if mode is not None:
                self.mode = mode
            if width_hz is not None:
                self._width = width_hz
            if center_hz is not None:
                self._center = center_hz
            if free != "keep":
                self.free = None if free is None else (float(free[0]), float(free[1]))
            if mute is not None:
                self.mute = bool(mute)
            if use_agc is not None:
                self.use_agc = bool(use_agc)
            if gain_db is not None:
                self.gain_db = float(gain_db)

    def band(self):
        with self._lock:
            return band_for(self.mode, self._width, self._center, self.free)

    def _filter(self, mode, band):
        key = (mode, band)
        if key != self._key:
            try:
                self._fir = StreamFir(design(*band, rate=self.rate))
            except ValueError:
                self._fir = None                      # no usable filter yet (width unknown)
            self._key = key
        return self._fir

    def process(self, iq):
        """iq: complex samples, or a (n, 2) array with I and Q."""
        iq = np.asarray(iq)
        if not np.iscomplexobj(iq):
            iq = iq[:, 0] + 1j * iq[:, 1]
        n = len(iq)
        with self._lock:
            mode, mute, use_agc, gain_db = self.mode, self.mute, self.use_agc, self.gain_db
            band = band_for(mode, self._width, self._center, self.free)
        # The dial to zero; DIAL_HZ / RATE is a quarter turn per sample, so the phase is exact.
        k = (self._phase + np.arange(n)) % self.rate
        self._phase = (self._phase + n) % self.rate
        x = iq.astype(np.complex64) * np.exp(-2j * np.pi * DIAL_HZ * k / self.rate).astype(np.complex64)
        fir = self._filter(mode, band)
        if fir is None or mute:
            return np.zeros(n, dtype=np.float32)
        y = fir.process(x)
        if mode == MODE_AM:
            audio = np.abs(y).astype(np.float32)
            mean = float(np.mean(audio))
            self._dc = mean if self._dc is None else self._dc + (1 - np.exp(-n / (0.5 * self.rate))) * (mean - self._dc)
            audio = audio - np.float32(self._dc)
        else:
            audio = y.real.astype(np.float32)
        if use_agc:
            audio = self.agc.process(audio)
        else:
            audio = audio * np.float32(10 ** (gain_db / 20))      # the volume is then the gain for every listener
        return np.clip(audio, -1.0, 1.0)

    def volume(self, audio):
        """The audio at the volume setting, for the speakers. With the AGC on,
        TCI clients get the audio before this; with the AGC off the volume is
        already in the audio, so nothing more is applied."""
        with self._lock:
            gain_db = self.gain_db if self.use_agc else 0.0
        return np.clip(audio * np.float32(10 ** (gain_db / 20)), -1.0, 1.0)
