"""What goes on behind the panadapter, with no screen code: the I/Q capture, the
spectrum picture, listening on the PC, the audio for TCI clients, SPOT and the
switching of the radio's I/Q mode. The window calls tick() about 16 times a
second and draws what it returns."""
import time
from dataclasses import dataclass

import numpy as np

from . import spectrum, spot
from .audio_out import AudioOut, default_output, output_devices
from .bands import format_frequency
from .demod import Demodulator
from .iq import IqCapture, IqError, _sounddevice as _sd

TICK_MS = 60
TRACE_H = 110
FALL_H = 155
WIDTH = 860                              # the starting width; the window then sets it
# Widths, heights and columns are in the window's units. The picture itself has
# "scale" times as many pixels, one for each pixel of the screen.
MIN_WIDTH, MAX_WIDTH = 400, 1800
STALE_S = 1.0                            # no frames for this long: say so
RETRY_S = 2.5                            # wait this long before asking the radio or the capture again
SPOT_HALF_HZ = (100, 250)                # SPOT searches at least and at most this far either side
SPOT_WAIT_S = 3.0                        # give up waiting for enough audio after this
SPOT_NOTE_S = 5.0


@dataclass
class Marker:
    """A vertical line over the picture, at column x."""
    x: int
    color: str                           # "tx" or "rx"
    label: str = ""
    row: int = 0                         # the label's line: 0 the first, 1 below it


def rit_of(st):
    """The RIT in use, Hz: none when off, zero or in split."""
    return st.rit_hz if st.rit_on and st.rit_hz and st.vfo != "S" else 0


class RadioAudio:
    def __init__(self, link, tune, tune_rx=None, capture=None, listen_device="", spot_on=False):
        self.link = link
        self.tune = tune                 # called with a dial frequency in Hz
        self.tune_rx = tune_rx           # called with a receive frequency in Hz when RIT is on
        self.capture = capture or IqCapture()
        self.width = WIDTH
        self.scale = 1.0                 # screen pixels for each of the window's units
        self.display = spectrum.Display(WIDTH, TRACE_H, FALL_H)
        self.demod = Demodulator()
        self.audio = AudioOut()
        self.tci = None                  # a TciServer, set by the window: it gets the demodulated audio
        self.on = False                  # the capture is running and the radio was asked for I/Q
        self.listening = False           # read by the capture thread
        self.agc = True
        self.volume = 0.0                # dB
        self.out_name = listen_device    # the playback device for Listen, "" = the PC's default
        self.spot_on = spot_on
        self.spot_buffer = spot.SpotBuffer()
        self.spot_at = None              # (dial, RIT, sending) the buffered audio belongs to
        self.spot_pending = None         # (axis, half, at, give up) while SPOT waits for audio
        self.spot_note, self.spot_note_until = "", 0.0
        self.msg = ""
        self.last_frame = 0.0
        self.last_retry = 0.0
        self.auto_retry = 0.0
        self._epoch = 0                  # the TCI audio_start count already looked at
        self.capture.spectrum.set_nfft(spectrum.VIEW_NFFT[self.display.view])

    # ---- switching
    def _auto_start(self, now):
        """The capture runs whenever the radio is connected. A failed start
        (no sound card) is tried again every 5 s."""
        if (not self.on and self.link.running
                and self.link.status().freq is not None and now >= self.auto_retry):
            self.auto_retry = now + 5.0
            self.turn_on()

    def _audio_busy(self):
        """An audio stream other than the capture is open: Listen or TCI transmit."""
        return self.listening or bool(self.tci and self.tci.audio.tx_active())

    def turn_on(self):
        self.capture.busy = self._audio_busy
        try:
            self.capture.start()
        except IqError as e:
            self.on = False
            self.msg = str(e)
            return
        self.on = True
        self.spot_buffer.clear()
        self.capture.sink = self._sink
        self.link.set_iq(True)
        self.display.clear()
        self.last_frame = time.monotonic()
        self.last_retry = time.monotonic()
        self.msg = "I/Q mode on"

    def leave(self):
        """The radio is being given up: the capture stops and the link, which the
        window stops next, puts the radio's USB audio back."""
        self.stop_listening()
        self.capture.sink = None
        self.capture.stop()
        self.on = False
        self.spot_pending = None
        self.msg = ""

    # ---- devices and listening
    def set_capture_device(self, label):
        """Capture I/Q from the device labelled label from now on ("" = automatic)."""
        self.capture.choice = label
        if self.on:
            self.capture.stop()
            try:
                self.capture.start()
            except IqError as e:
                self.msg = str(e)

    def set_listen_device(self, name):
        self.out_name = name
        if self.listening:
            self.set_listen(True)

    def _selected_device(self):
        """(index, note): the chosen playback device, else the PC's default."""
        sd = self.audio._sd or _sd()
        devices = output_devices(sd)
        for i, n in devices:
            if n == self.out_name:
                return i, ""
        note = f"{self.out_name} is not there: listening on the default output" if self.out_name else ""
        idx = default_output(sd)
        if idx not in dict(devices):
            idx = devices[0][0] if devices else None
        return idx, note

    def set_listen(self, on):
        """Start or stop listening on the PC. listening says how it came out."""
        self.stop_listening()
        if not on:
            return
        if not self.on:
            self.msg = "the audio comes from the I/Q stream, which is not running"
            return
        try:
            self.audio.device, note = self._selected_device()
            self.audio.start()
        except IqError as e:
            self.msg = str(e)
            return
        self.listening = True
        if note:
            self.msg = note

    def stop_listening(self):
        self.listening = False
        self.audio.stop()

    def _sink(self, block):
        """Runs on the capture thread: the demodulated audio goes to TCI clients
        as it is, and to the speakers at the volume set."""
        self.spot_buffer.add(block)
        audio = self.demod.process(block)
        tci = self.tci
        if tci is not None:
            tci.audio.push_rx(audio)
        if self.listening:
            self.audio.write(self.demod.volume(audio))

    def _tci_wants_audio(self):
        tci = self.tci
        return tci is not None and tci.audio.wants_rx()

    def _tci_start(self):
        """A TCI client started its audio: it comes from the I/Q stream, so the
        capture is started at once if it is not running."""
        tci = self.tci
        if tci is None or tci.audio.epoch == self._epoch:
            return
        self._epoch = tci.audio.epoch
        if tci.audio.wants_rx() and not self.on and self.link.running:
            self.turn_on()
            if self.on:
                self.msg = "I/Q switched on: a TCI client wants audio"

    def _configure_demod(self, st):
        self.demod.configure(mode=st.mode, width_hz=st.width_hz, center_hz=st.cw_center,
                             mute=bool(st.tx), use_agc=self.agc, gain_db=self.volume)

    # ---- the picture
    def set_view(self, name):
        self.display.set_view(name)
        self.capture.spectrum.set_nfft(spectrum.VIEW_NFFT.get(name, spectrum.NFFT))

    def resize(self, width, scale=1.0):
        """Make pictures for a space this wide, on a screen with scale pixels to
        each unit, from now on. Returns the width used."""
        self.width = min(max(width, MIN_WIDTH), MAX_WIDTH)
        self.scale = scale
        self.display.resize(round(self.width * scale), scale)
        return self.width

    def _column(self, x):
        """The picture's pixel column at x in the window."""
        return x * self.scale

    def set_peak(self, on):
        self.display.show_peak = on

    # ---- pointing at the picture
    def _axis_dial(self, x, st):
        axis = self.display.axis_at(self._column(x), st.mode, st.cw_offset)
        return spectrum.click_to_dial(st.freq, axis, st.mode, st.cw_offset)

    def hover(self, x):
        """The frequency under column x, as text."""
        st = self.link.status()
        if not self.on or st.freq is None:
            return ""
        return format_frequency(self._axis_dial(x, st))

    def click(self, x):
        st = self.link.status()
        if not self.on or st.freq is None:
            return
        self.spot_pending = None         # a new click replaces one still waiting
        if self.spot_on and st.mode in (spectrum.MODE_CW, spectrum.MODE_CWR):
            axis = self.display.axis_at(self._column(x), st.mode, st.cw_offset)
            lo, hi = spectrum.view_range(self.display.view)
            half = min(max(8 * (hi - lo) / self.width, SPOT_HALF_HZ[0]), SPOT_HALF_HZ[1])
            self.spot_pending = (axis, half, (st.freq, rit_of(st)), time.monotonic() + SPOT_WAIT_S)
            self._spot()
        else:
            self._go(self._axis_dial(x, st), st)

    def _go(self, hz, st):
        """Tune so that the signal at hz is heard."""
        if rit_of(st) and self.tune_rx is not None:
            self.tune_rx(hz)             # RIT on: listen to the signal, the transmit frequency stays
        else:
            self.tune(hz)

    def _say(self, note):
        self.spot_note, self.spot_note_until = note, time.monotonic() + SPOT_NOTE_S
        self.msg = note

    def _spot(self):
        """Find the signal near the click and tune to it, as soon as there is
        enough audio. A retune meanwhile cancels."""
        axis, half, at, give_up = self.spot_pending
        st = self.link.status()
        if not self.on or st.freq is None or (st.freq, rit_of(st)) != at:
            self.spot_pending = None
            return
        iq = self.spot_buffer.samples()
        if iq is None and time.monotonic() < give_up:
            self._say("SPOT: listening...")
            return
        self.spot_pending = None
        rit = at[1]                      # the capture is centered on the receive frequency
        tone = None if iq is None else spot.find_tone(iq, axis - rit, half)
        step = 10 if tone is None else 1
        hz = spectrum.click_to_dial(st.freq, axis if tone is None else tone + rit,
                                    st.mode, st.cw_offset, step)
        self._say("SPOT: no clear signal there, tuned to the click" if tone is None
                  else f"SPOT: {format_frequency(hz)}")
        self._go(hz, st)

    # ---- the clock
    def tick(self):
        """Look after the capture and return the new picture (an RGB array), or
        None when there is nothing to draw."""
        self._tci_start()
        self._auto_start(time.monotonic())
        if self.spot_pending:
            self._spot()
        if not self.on:
            return None
        st = self.link.status()
        if st.freq is None:
            self.msg = "waiting for the radio"
            return None
        frames = self.capture.spectrum.take()
        now = time.monotonic()
        at = (st.freq, rit_of(st), bool(st.tx))
        if at != self.spot_at or st.tx:  # the buffered audio is from somewhere else
            self.spot_at = at
            self.spot_buffer.clear()
        if self.listening or self._tci_wants_audio():
            self._configure_demod(st)
        if not st.iq:
            frames = []                  # audio mode: the channels are not I and Q
            self.msg = "waiting for the radio to switch to I/Q mode"
            if st.iq is False and now - self.last_retry > RETRY_S:
                self.last_retry = now    # the radio left I/Q mode (a menu reload does): ask again
                self.link.set_iq(True)
        elif frames:
            self.last_frame = now
            peak = self.capture.peak
            self.msg = (f"I/Q on   level {20 * np.log10(peak + 1e-9):.0f} dBFS"
                        + ("   TOO STRONG: lower the RF gain" if peak > 0.95 else "")
                        + (f"   {self.spot_note}" if now < self.spot_note_until else ""))
        elif now - self.last_frame > STALE_S:
            self.msg = "no I/Q data from the radio's sound card"
            if now - self.last_frame > 2 * STALE_S and now - self.last_retry > RETRY_S:
                self.last_retry = now    # the stream may have stopped when the radio reloaded: reopen it
                self.capture.stop()
                try:
                    self.capture.start()
                except IqError as e:
                    self.msg = str(e)
        return self.display.step(frames, st.freq, st.mode, st.width_hz, st.cw_center, st.cw_offset,
                                 rit_hz=rit_of(st))

    def ticks(self):
        """(column, label) for the frequency marks."""
        st = self.link.status()
        if st.freq is None:
            return []
        return [(x / self.scale, text) for x, text in
                self.display.ticks(st.freq, st.mode, st.cw_offset, min_px=70 * self.scale)]

    def markers(self):
        return [Marker(round(m.x / self.scale), m.color, m.label, m.row) for m in self._markers()]

    def _markers(self):
        st = self.link.status()
        if st.freq is None:
            return []
        out = []
        rit = rit_of(st)
        split = st.vfo == "S" and st.vfo_b is not None
        x = self.display.dial_column(st.mode, st.cw_offset)
        if 0 <= x <= self.display.width:
            # "tx" marks the transmit frequency. In split that is VFO B, and the dial (VFO A) only receives.
            out.append(Marker(x, "rx" if split else "tx", "RX" if split and st.vfo_b != st.freq else ""))
        if split:
            x = self.display.rx_column(st.mode, st.cw_offset, st.vfo_b - st.freq)
            if 0 <= x <= self.display.width:
                out.append(Marker(x, "tx", "TX", row=1))
        if rit:
            x = self.display.rx_column(st.mode, st.cw_offset, rit)
            if 0 <= x <= self.display.width:
                out.append(Marker(x, "rx", "RX"))
        return out
