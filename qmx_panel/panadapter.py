"""The panadapter on the Radio tab: spectrum over waterfall from the radio's I/Q
stream. Clicking a signal tunes the radio so the signal lands where the radio
expects it (on the dial; in CW at the CW offset). With SPOT ticked, a click in CW
goes to the exact frequency of the signal there (spot.py). The drawing is in spectrum.py;
this file is the Tk widget and the switching of the radio's I/Q mode."""
import time
import tkinter as tk
from tkinter import ttk

import numpy as np

from . import spectrum, spot, theme
from .audio_out import AudioOut, default_output, output_devices
from .bands import format_frequency
from .demod import Demodulator
from .iq import IqCapture, IqError, _sounddevice as _sd

TICK_MS = 60
LABEL_H = 16
WIDTH = 860                              # the starting width; the canvas then follows the window
MIN_WIDTH, MAX_WIDTH = 400, 1800
TRACE_H = 110
FALL_H = 210
STALE_S = 1.0                            # no frames for this long: say so
RETRY_S = 2.5                            # wait this long before asking the radio or the capture again
SPOT_HALF_HZ = (100, 250)                # SPOT searches at least and at most this far either side
SPOT_WAIT_S = 3.0                        # give up waiting for enough audio after this
SPOT_NOTE_S = 5.0


class PanadapterView(ttk.Frame):
    def __init__(self, master, link, tune, capture=None, tune_rx=None, listen_device="", spot_on=False,
                 spot_changed=None, **kw):
        super().__init__(master, **kw)
        self.link = link
        self.tune = tune                 # called with a dial frequency in Hz
        self.tune_rx = tune_rx           # called with a receive frequency in Hz when RIT is on
        self.capture = capture or IqCapture()
        self.width = WIDTH
        self.display = spectrum.Display(WIDTH, TRACE_H, FALL_H)
        self.auto_retry = 0.0
        self.demod = Demodulator()
        self.audio = AudioOut()
        self.tci = None                      # a TciServer, set by the window: it gets the demodulated audio
        self.listening = False               # Listen as a plain value, for the capture thread
        self._epoch = 0                      # the TCI audio_start count already looked at
        self.listen = tk.BooleanVar(value=False)
        self.agc = tk.BooleanVar(value=True)
        self.volume = tk.DoubleVar(value=0.0)
        self.out_name = listen_device        # the playback device for Listen, "" = the PC's default
        self.peak_var = tk.BooleanVar(value=True)
        self.spot_var = tk.BooleanVar(value=spot_on)
        self.spot_changed = spot_changed     # called with the new value, to remember it
        self.spot_buffer = spot.SpotBuffer()
        self.spot_at = None                  # (dial, RIT, sending) the buffered audio belongs to
        self.spot_wait = None                # the pending after() while SPOT waits for audio
        self.spot_note, self.spot_note_until = "", 0.0
        self.on = tk.BooleanVar(value=False)    # the capture is running and the radio was asked for I/Q
        self.msg = tk.StringVar(value="")
        self.hover = tk.StringVar(value="")
        self.last_frame = 0.0
        self.last_retry = 0.0
        mono = theme.pick_family(theme.MONO_FAMILIES, "TkFixedFont")

        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Label(bar, text="span", style="Muted.TLabel").pack(side="left", padx=(0, 4))
        self.view_btns = {}
        for name in spectrum.VIEWS:
            b = ttk.Button(bar, text=name, width=7, command=lambda n=name: self.set_view(n))
            b.pack(side="left", padx=2)
            self.view_btns[name] = b
        ttk.Checkbutton(bar, text="Peak", variable=self.peak_var,
                        command=self._peak_changed).pack(side="left", padx=(12, 0))
        ttk.Checkbutton(bar, text="SPOT", variable=self.spot_var,
                        command=self._spot_changed).pack(side="left", padx=(12, 0))
        ttk.Label(bar, textvariable=self.hover, font=(mono, 12), width=11,
                  anchor="e").pack(side="left", padx=(8, 0))
        ttk.Checkbutton(bar, text="AGC", variable=self.agc).pack(side="right")
        ttk.Scale(bar, from_=-20, to=90, variable=self.volume, length=130).pack(side="right", padx=8)
        ttk.Label(bar, text="volume", style="Muted.TLabel").pack(side="right")
        ttk.Checkbutton(bar, text="Listen", variable=self.listen,
                        command=self._listen_changed).pack(side="right", padx=(0, 12))
        self.above = ttk.Frame(self)         # for the panel: rows right above the spectrum
        self.above.pack(fill="x")
        self.canvas = tk.Canvas(self, width=WIDTH, height=LABEL_H + TRACE_H + FALL_H,
                                bg=theme.INSET, highlightthickness=0)
        self.canvas.pack(fill="x", expand=True, pady=(4, 0))
        self.photo = tk.PhotoImage(width=WIDTH, height=TRACE_H + FALL_H)
        self.image_id = self.canvas.create_image(0, LABEL_H, anchor="nw", image=self.photo)
        self.canvas.bind("<Configure>", self._resized)
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Motion>", self._motion)
        self.canvas.bind("<Leave>", lambda _e: self.hover.set(""))
        ttk.Label(self, textvariable=self.msg, style="Muted.TLabel").pack(anchor="w")
        self._mark_views()
        self.capture.spectrum.set_nfft(spectrum.VIEW_NFFT[self.display.view])
        self.after(TICK_MS, self._tick)

    def _resized(self, e):
        """The canvas follows the window's width; the picture is redrawn at that width."""
        width = min(max(e.width, MIN_WIDTH), MAX_WIDTH)
        if width == self.width:
            return
        self.width = width
        self.display.resize(width)
        self.photo = tk.PhotoImage(width=width, height=TRACE_H + FALL_H)
        self.canvas.itemconfig(self.image_id, image=self.photo)
        self._blank()

    # ---- switching
    def _auto_start(self, now):
        """The panadapter runs whenever the radio is connected. A failed start
        (no sound card) is tried again every 5 s."""
        if (not self.on.get() and self.link.running
                and self.link.status().freq is not None and now >= self.auto_retry):
            self.auto_retry = now + 5.0
            self.on.set(True)
            self.turn_on()

    def _audio_busy(self):
        """An audio stream other than the capture is open: Listen or TCI transmit."""
        return self.listening or bool(self.tci and self.tci.audio.tx_active())

    def turn_on(self):
        self.capture.busy = self._audio_busy
        try:
            self.capture.start()
        except IqError as e:
            self.on.set(False)
            self.msg.set(str(e))
            return
        self.spot_buffer.clear()
        self.capture.sink = self._sink
        self.link.set_iq(True)
        self.display.clear()
        self.last_frame = time.monotonic()
        self.last_retry = time.monotonic()
        self.msg.set("I/Q mode on")

    def leave(self):
        """The radio is being given up (Terminal tab, window closed): the capture
        stops and the link, which the window stops next, puts the radio's USB
        audio back."""
        self._stop_listening()
        self.capture.sink = None
        self.capture.stop()
        self.on.set(False)
        self.msg.set("")
        self._blank()

    # ---- devices and listening
    def set_capture_device(self, label):
        """Capture I/Q from the device labelled label from now on ("" = automatic)."""
        self.capture.choice = label
        if self.on.get():
            self.capture.stop()
            try:
                self.capture.start()
            except IqError as e:
                self.msg.set(str(e))

    def set_listen_device(self, name):
        self.out_name = name
        if self.listening:
            self._listen_changed()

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

    def _listen_changed(self):
        self._stop_listening(keep_tick=True)
        if not self.listen.get():
            return
        if not self.on.get():
            self.listen.set(False)
            self.msg.set("the audio comes from the I/Q stream, which is not running")
            return
        try:
            self.audio.device, note = self._selected_device()
            self.audio.start()
        except IqError as e:
            self.listen.set(False)
            self.msg.set(str(e))
            return
        self.listening = True
        if note:
            self.msg.set(note)

    def _peak_changed(self):
        self.display.show_peak = self.peak_var.get()

    def _spot_changed(self):
        self._spot_cancel()
        if self.spot_changed:
            self.spot_changed(self.spot_var.get())

    def _stop_listening(self, keep_tick=False):
        self.listening = False
        self.audio.stop()
        if not keep_tick:
            self.listen.set(False)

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
        if tci.audio.wants_rx() and not self.on.get() and self.link.running:
            self.on.set(True)
            self.turn_on()
            if self.on.get():
                self.msg.set("I/Q switched on: a TCI client wants audio")

    def _configure_demod(self, st):
        self.demod.configure(mode=st.mode, width_hz=st.width_hz, center_hz=st.cw_center,
                             mute=bool(st.tx),
                             use_agc=self.agc.get(), gain_db=self.volume.get())

    def set_view(self, name):
        self.display.set_view(name)
        self.capture.spectrum.set_nfft(spectrum.VIEW_NFFT.get(name, spectrum.NFFT))
        self._mark_views()

    def _mark_views(self):
        for name, b in self.view_btns.items():
            want = "On.TButton" if name == self.display.view else "TButton"
            if str(b.cget("style")) != want:
                b.configure(style=want)

    # ---- mouse
    @staticmethod
    def _rit(st):
        return st.rit_hz if st.rit_on and st.rit_hz and st.vfo != "S" else 0   # no RIT in split

    def _axis_dial(self, x, st):
        axis = self.display.axis_at(x, st.mode, st.cw_offset)
        return spectrum.click_to_dial(st.freq, axis, st.mode, st.cw_offset)

    def _click(self, e):
        st = self.link.status()
        if not self.on.get() or st.freq is None or e.y < LABEL_H:
            return
        self._spot_cancel()              # a new click replaces one still waiting
        if self.spot_var.get() and st.mode in (spectrum.MODE_CW, spectrum.MODE_CWR):
            axis = self.display.axis_at(e.x, st.mode, st.cw_offset)
            lo, hi = spectrum.view_range(self.display.view)
            half = min(max(8 * (hi - lo) / self.width, SPOT_HALF_HZ[0]), SPOT_HALF_HZ[1])
            self._spot(axis, half, (st.freq, self._rit(st)), time.monotonic() + SPOT_WAIT_S)
        else:
            self._go(self._axis_dial(e.x, st), st)

    def _go(self, hz, st):
        """Tune so that the signal at hz is heard."""
        if st.rit_on and st.vfo != "S" and self.tune_rx is not None:
            self.tune_rx(hz)             # RIT on: listen to the signal, the transmit frequency stays
        else:
            self.tune(hz)

    def _spot_cancel(self):
        if self.spot_wait is not None:
            self.after_cancel(self.spot_wait)
            self.spot_wait = None

    def _say(self, note):
        self.spot_note, self.spot_note_until = note, time.monotonic() + SPOT_NOTE_S
        self.msg.set(note)

    def _spot(self, axis, half, at, give_up):
        """Find the signal near axis (Hz from the dial on the display) and tune to it.
        at is the (dial, RIT) of the click: a retune meanwhile cancels."""
        self.spot_wait = None
        st = self.link.status()
        if not self.on.get() or st.freq is None or (st.freq, self._rit(st)) != at:
            return
        iq = self.spot_buffer.samples()
        if iq is None and time.monotonic() < give_up:
            self._say("SPOT: listening...")
            self.spot_wait = self.after(100, self._spot, axis, half, at, give_up)
            return
        rit = at[1]                      # the capture is centered on the receive frequency
        tone = None if iq is None else spot.find_tone(iq, axis - rit, half)
        step = 10 if tone is None else 1
        hz = spectrum.click_to_dial(st.freq, axis if tone is None else tone + rit,
                                    st.mode, st.cw_offset, step)
        self._say("SPOT: no clear signal there, tuned to the click" if tone is None
                  else f"SPOT: {format_frequency(hz)}")
        self._go(hz, st)

    def _motion(self, e):
        st = self.link.status()
        if not self.on.get() or st.freq is None:
            self.hover.set("")
            return
        self.hover.set(format_frequency(self._axis_dial(e.x, st)))

    # ---- drawing
    def _blank(self):
        self.canvas.delete("dyn")
        self.photo.put("#0C0C0C", to=(0, 0, self.width, TRACE_H + FALL_H))

    def _tick(self):
        try:
            self._tci_start()
            self._auto_start(time.monotonic())
            self._draw()
        finally:
            self.after(TICK_MS, self._tick)

    def _draw(self):
        if not self.on.get():
            return
        st = self.link.status()
        if st.freq is None:
            self.msg.set("waiting for the radio")
            return
        frames = self.capture.spectrum.take()
        now = time.monotonic()
        at = (st.freq, self._rit(st), bool(st.tx))
        if at != self.spot_at or st.tx:  # the buffered audio is from somewhere else
            self.spot_at = at
            self.spot_buffer.clear()
        if self.listening or self._tci_wants_audio():
            self._configure_demod(st)
        if not st.iq:
            frames = []                  # audio mode: the channels are not I and Q
            self.msg.set("waiting for the radio to switch to I/Q mode")
            if st.iq is False and now - self.last_retry > RETRY_S:
                self.last_retry = now    # the radio left I/Q mode (a menu reload does): ask again
                self.link.set_iq(True)
        elif frames:
            self.last_frame = now
            peak = self.capture.peak
            self.msg.set(f"I/Q on   level {20 * np.log10(peak + 1e-9):.0f} dBFS"
                         + ("   TOO STRONG: lower the RF gain" if peak > 0.95 else "")
                         + (f"   {self.spot_note}" if now < self.spot_note_until else ""))
        elif now - self.last_frame > STALE_S:
            self.msg.set("no I/Q data from the radio's sound card")
            if now - self.last_frame > 2 * STALE_S and now - self.last_retry > RETRY_S:
                self.last_retry = now    # the stream may have stopped when the radio reloaded: reopen it
                self.capture.stop()
                try:
                    self.capture.start()
                except IqError as e:
                    self.msg.set(str(e))
        img = self.display.step(frames, st.freq, st.mode, st.width_hz, st.cw_center, st.cw_offset,
                                rit_hz=self._rit(st))
        self.photo.configure(data=spectrum.ppm(img))
        self._decorate(st)

    def _decorate(self, st):
        c = self.canvas
        c.delete("dyn")
        for x, label in self.display.ticks(st.freq, st.mode, st.cw_offset):
            c.create_line(x, LABEL_H - 4, x, LABEL_H + TRACE_H, fill=theme.LINE, tags="dyn")
            if 20 <= x <= self.width - 20:            # a label at the edge would be cut off
                c.create_text(x, 2, text=label, anchor="n", fill=theme.MUTED,
                              font=("TkDefaultFont", 8), tags="dyn")
        rit = self._rit(st)
        split = st.vfo == "S" and st.vfo_b is not None
        x = self.display.dial_column(st.mode, st.cw_offset)
        if 0 <= x <= self.width:
            # Amber marks the transmit frequency. In split that is VFO B, and the dial (VFO A) only receives.
            color = theme.RIT_GREEN if split else theme.AMBER
            c.create_line(x, LABEL_H, x, LABEL_H + TRACE_H + FALL_H, fill=color, tags="dyn")
            if split and st.vfo_b != st.freq:
                c.create_text(min(x + 4, self.width - 24), LABEL_H + 2, text="RX", anchor="nw",
                              fill=color, font=("TkDefaultFont", 9, "bold"), tags="dyn")
        if split:
            x = self.display.rx_column(st.mode, st.cw_offset, st.vfo_b - st.freq)
            if 0 <= x <= self.width:
                c.create_line(x, LABEL_H, x, LABEL_H + TRACE_H + FALL_H, fill=theme.AMBER, tags="dyn")
                c.create_text(min(x + 4, self.width - 24), LABEL_H + 16, text="TX", anchor="nw",
                              fill=theme.AMBER, font=("TkDefaultFont", 9, "bold"), tags="dyn")
        if rit:
            x = self.display.rx_column(st.mode, st.cw_offset, rit)
            if 0 <= x <= self.width:
                c.create_line(x, LABEL_H, x, LABEL_H + TRACE_H + FALL_H, fill=theme.RIT_GREEN, tags="dyn")
                c.create_text(min(x + 4, self.width - 24), LABEL_H + 2, text="RX", anchor="nw",
                              fill=theme.RIT_GREEN, font=("TkDefaultFont", 9, "bold"), tags="dyn")
