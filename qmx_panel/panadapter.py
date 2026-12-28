"""The panadapter on the Panel tab: spectrum over waterfall from the radio's I/Q
stream. Clicking a signal tunes the radio so the signal lands where the radio
expects it (on the dial; in CW at the CW offset). The drawing is in spectrum.py;
this file is the Tk widget and the switching of the radio's I/Q mode."""
import time
import tkinter as tk
from tkinter import ttk

import numpy as np

from . import spectrum, theme
from .audio_out import AudioOut, default_output, output_devices
from .bands import format_frequency
from .demod import Demodulator
from .iq import IqCapture, IqError

TICK_MS = 60
LABEL_H = 16
WIDTH = 860                              # the starting width; the canvas then follows the window
MIN_WIDTH, MAX_WIDTH = 400, 1800
TRACE_H = 110
FALL_H = 150
def _sd():
    from .iq import _sounddevice
    return _sounddevice()


STALE_S = 1.0                            # no frames for this long: say so
RETRY_S = 2.5                            # wait this long before asking the radio or the capture again


class PanadapterView(ttk.Frame):
    def __init__(self, master, link, tune, capture=None, tune_rx=None, **kw):
        super().__init__(master, **kw)
        self.link = link
        self.tune = tune                 # called with a dial frequency in Hz
        self.tune_rx = tune_rx           # called with a receive frequency in Hz when RIT is on
        self.capture = capture or IqCapture()
        self.width = WIDTH
        self.display = spectrum.Display(WIDTH, TRACE_H, FALL_H)
        self.auto = True                     # switch I/Q on by itself whenever the link is running
        self.auto_retry = 0.0
        self.demod = Demodulator()
        self.audio = AudioOut()
        self.tci = None                      # a TciServer, set by the window: it gets the demodulated audio
        self.listening = False               # Listen as a plain value, for the capture thread
        self._epoch = 0                      # the TCI audio_start count already looked at
        self.listen = tk.BooleanVar(value=False)
        self.agc = tk.BooleanVar(value=True)
        self.volume = tk.DoubleVar(value=0.0)
        self.out_name = tk.StringVar(value="")
        self.out_devices = []                # [(index, name)]
        self.on = tk.BooleanVar(value=False)
        self.msg = tk.StringVar(value="")
        self.hover = tk.StringVar(value="")
        self.last_frame = 0.0
        self.last_retry = 0.0
        mono = theme.pick_family(theme.MONO_FAMILIES, "TkFixedFont")

        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Checkbutton(bar, text="I/Q panadapter", variable=self.on,
                        command=self._switched).pack(side="left")
        ttk.Label(bar, text="span", style="Muted.TLabel").pack(side="left", padx=(14, 4))
        self.view_btns = {}
        for name in spectrum.VIEWS:
            b = ttk.Button(bar, text=name, width=7, command=lambda n=name: self.set_view(n))
            b.pack(side="left", padx=2)
            self.view_btns[name] = b
        ttk.Label(bar, textvariable=self.hover, font=(mono, 12)).pack(side="right")

        ear = ttk.Frame(self)
        ear.pack(fill="x", pady=(4, 0))
        ttk.Checkbutton(ear, text="Listen (from I/Q)", variable=self.listen,
                        command=self._listen_changed).pack(side="left")
        ttk.Label(ear, text="volume", style="Muted.TLabel").pack(side="left", padx=(12, 2))
        ttk.Scale(ear, from_=-20, to=90, variable=self.volume, length=110).pack(side="left")
        ttk.Checkbutton(ear, text="AGC", variable=self.agc).pack(side="left", padx=8)
        self.out_box = ttk.Combobox(ear, textvariable=self.out_name, state="readonly", width=26)
        self.out_box.pack(side="left", padx=4)
        self.out_box.bind("<<ComboboxSelected>>", lambda _e: self._listen_changed())
        self.out_box.bind("<Button-1>", lambda _e: self._load_devices())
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
    def _switched(self):
        self.auto = self.on.get()            # unticking it stops the automatic switching on
        if self.on.get():
            self.turn_on()
        else:
            self.turn_off()

    def _auto_start(self, now):
        """The panadapter is on whenever the radio is connected, unless it was
        switched off here. A failed start (no sound card) is tried again every 5 s."""
        if (self.auto and not self.on.get() and self.link.running
                and self.link.status().freq is not None and now >= self.auto_retry):
            self.auto_retry = now + 5.0
            self.on.set(True)
            self.turn_on()

    def turn_on(self):
        try:
            self.capture.start()
        except IqError as e:
            self.on.set(False)
            self.msg.set(str(e))
            return
        self.capture.sink = self._sink
        self.link.set_iq(True)
        self.display.clear()
        self.last_frame = time.monotonic()
        self.last_retry = time.monotonic()
        self.msg.set("I/Q mode on")

    def turn_off(self):
        self._stop_listening()
        self.capture.sink = None
        self.capture.stop()
        if self.link.running:
            self.link.set_iq(False)
        self.on.set(False)
        self.msg.set("")
        self._blank()

    def leave(self):
        """The Panel tab is no longer shown: the capture stops and the link,
        which the window stops next, puts the radio's USB audio back."""
        self._stop_listening()
        self.capture.sink = None
        self.capture.stop()
        self.on.set(False)
        self.msg.set("")
        self._blank()

    # ---- listening
    def _load_devices(self):
        try:
            sd = self.audio._sd or _sd()
            self.out_devices = output_devices(sd)
            if not self.out_name.get():
                idx = default_output(sd)
                names = dict(self.out_devices)
                if idx in names:
                    self.out_name.set(names[idx])
                elif self.out_devices:
                    self.out_name.set(self.out_devices[0][1])
        except IqError as e:
            self.out_devices = []
            self.msg.set(str(e))
        self.out_box["values"] = [n for _i, n in self.out_devices]

    def _selected_device(self):
        for i, n in self.out_devices:
            if n == self.out_name.get():
                return i
        return None

    def _listen_changed(self):
        self._stop_listening(keep_tick=True)
        if not self.listen.get():
            return
        if not self.on.get():
            self.listen.set(False)
            self.msg.set("tick I/Q panadapter first: the audio comes from the I/Q stream")
            return
        if not self.out_devices:
            self._load_devices()
        self.audio.device = self._selected_device()
        try:
            self.audio.start()
        except IqError as e:
            self.listen.set(False)
            self.msg.set(str(e))
            return
        self.listening = True

    def _stop_listening(self, keep_tick=False):
        self.listening = False
        self.audio.stop()
        if not keep_tick:
            self.listen.set(False)

    def _sink(self, block):
        """Runs on the capture thread: the demodulated audio goes to TCI clients
        as it is, and to the speakers at the volume set."""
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
        panadapter is switched on if it is off."""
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
        return st.rit_hz if st.rit_on and st.rit_hz else 0

    def _ref(self, st):
        """The frequency the display is centered on: the radio's I/Q capture follows
        the receive frequency, which is the dial plus the RIT."""
        return st.freq + self._rit(st)

    def _axis_dial(self, x, st):
        axis = self.display.axis_at(x, st.mode, st.cw_offset)
        return spectrum.click_to_dial(self._ref(st), axis, st.mode, st.cw_offset)

    def _click(self, e):
        st = self.link.status()
        if not self.on.get() or st.freq is None or e.y < LABEL_H:
            return
        hz = self._axis_dial(e.x, st)    # the frequency of the signal clicked
        if st.rit_on and self.tune_rx is not None:
            self.tune_rx(hz)             # RIT on: listen to the signal, the transmit frequency stays
        else:
            self.tune(hz)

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
                         + ("   TOO STRONG: lower the RF gain" if peak > 0.95 else ""))
        elif now - self.last_frame > STALE_S:
            self.msg.set("no I/Q data from the radio's sound card")
            if now - self.last_frame > 2 * STALE_S and now - self.last_retry > RETRY_S:
                self.last_retry = now    # the stream may have stopped when the radio reloaded: reopen it
                self.capture.stop()
                try:
                    self.capture.start()
                except IqError as e:
                    self.msg.set(str(e))
        img = self.display.step(frames, self._ref(st), st.mode, st.width_hz, st.cw_center, st.cw_offset)
        self.photo.configure(data=spectrum.ppm(img))
        self._decorate(st)

    def _decorate(self, st):
        c = self.canvas
        c.delete("dyn")
        for x, label in self.display.ticks(self._ref(st), st.mode, st.cw_offset):
            c.create_line(x, LABEL_H - 4, x, LABEL_H + TRACE_H, fill=theme.LINE, tags="dyn")
            if 20 <= x <= self.width - 20:            # a label at the edge would be cut off
                c.create_text(x, 2, text=label, anchor="n", fill=theme.MUTED,
                              font=("TkDefaultFont", 8), tags="dyn")
        rit = self._rit(st)
        x = self.display.dial_column(st.mode, st.cw_offset, rit)
        if 0 <= x <= self.width:
            c.create_line(x, LABEL_H, x, LABEL_H + TRACE_H + FALL_H, fill=theme.AMBER, tags="dyn")
        if rit:
            x = self.display.rx_column(st.mode, st.cw_offset)
            if 0 <= x <= self.width:
                c.create_line(x, LABEL_H, x, LABEL_H + TRACE_H + FALL_H, fill=theme.RIT_GREEN, tags="dyn")
                c.create_text(min(x + 4, self.width - 24), LABEL_H + 2, text="RX", anchor="nw",
                              fill=theme.RIT_GREEN, font=("TkDefaultFont", 9, "bold"), tags="dyn")
