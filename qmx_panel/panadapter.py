"""The panadapter on the Panel tab: spectrum over waterfall from the radio's I/Q
stream. Clicking a signal tunes the radio so the signal lands where the radio
expects it (on the dial; in CW at the CW offset). The drawing is in spectrum.py;
this file is the Tk widget and the switching of the radio's I/Q mode."""
import time
import tkinter as tk
from tkinter import ttk

import numpy as np

from . import spectrum, theme
from .bands import format_frequency
from .iq import IqCapture, IqError

TICK_MS = 60
LABEL_H = 16
WIDTH = 640
TRACE_H = 110
FALL_H = 150
STALE_S = 1.0                            # no frames for this long: say so
RETRY_S = 2.5                            # wait this long before asking the radio or the capture again


class PanadapterView(ttk.Frame):
    def __init__(self, master, link, tune, capture=None, **kw):
        super().__init__(master, **kw)
        self.link = link
        self.tune = tune                 # called with a dial frequency in Hz
        self.capture = capture or IqCapture()
        self.display = spectrum.Display(WIDTH, TRACE_H, FALL_H)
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

        self.canvas = tk.Canvas(self, width=WIDTH, height=LABEL_H + TRACE_H + FALL_H,
                                bg=theme.INSET, highlightthickness=0)
        self.canvas.pack(pady=(4, 0))
        self.photo = tk.PhotoImage(width=WIDTH, height=TRACE_H + FALL_H)
        self.canvas.create_image(0, LABEL_H, anchor="nw", image=self.photo)
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Motion>", self._motion)
        self.canvas.bind("<Leave>", lambda _e: self.hover.set(""))
        ttk.Label(self, textvariable=self.msg, style="Muted.TLabel").pack(anchor="w")
        self._mark_views()
        self.after(TICK_MS, self._tick)

    # ---- switching
    def _switched(self):
        if self.on.get():
            self.turn_on()
        else:
            self.turn_off()

    def turn_on(self):
        try:
            self.capture.start()
        except IqError as e:
            self.on.set(False)
            self.msg.set(str(e))
            return
        self.link.set_iq(True)
        self.display.clear()
        self.last_frame = time.monotonic()
        self.last_retry = time.monotonic()
        self.msg.set("I/Q mode on")

    def turn_off(self):
        self.capture.stop()
        if self.link.running:
            self.link.set_iq(False)
        self.on.set(False)
        self.msg.set("")
        self._blank()

    def leave(self):
        """The Panel tab is no longer shown: the capture stops and the link,
        which the window stops next, puts the radio's USB audio back."""
        self.capture.stop()
        self.on.set(False)
        self.msg.set("")
        self._blank()

    def set_view(self, name):
        self.display.set_view(name)
        self._mark_views()

    def _mark_views(self):
        for name, b in self.view_btns.items():
            want = "On.TButton" if name == self.display.view else "TButton"
            if str(b.cget("style")) != want:
                b.configure(style=want)

    # ---- mouse
    def _axis_dial(self, x, st):
        axis = self.display.axis_at(x, st.mode, st.cw_offset)
        return spectrum.click_to_dial(st.freq, axis, st.mode, st.cw_offset)

    def _click(self, e):
        st = self.link.status()
        if not self.on.get() or st.freq is None or e.y < LABEL_H:
            return
        self.tune(self._axis_dial(e.x, st))

    def _motion(self, e):
        st = self.link.status()
        if not self.on.get() or st.freq is None:
            self.hover.set("")
            return
        self.hover.set(format_frequency(self._axis_dial(e.x, st)))

    # ---- drawing
    def _blank(self):
        self.canvas.delete("dyn")
        self.photo.put("#0C0C0C", to=(0, 0, WIDTH, TRACE_H + FALL_H))

    def _tick(self):
        try:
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
        img = self.display.step(frames, st.freq, st.mode, st.width_hz, st.cw_center, st.cw_offset)
        self.photo.configure(data=spectrum.ppm(img))
        self._decorate(st)

    def _decorate(self, st):
        c = self.canvas
        c.delete("dyn")
        for x, label in self.display.ticks(st.freq, st.mode, st.cw_offset):
            c.create_line(x, LABEL_H - 4, x, LABEL_H + TRACE_H, fill=theme.LINE, tags="dyn")
            if 20 <= x <= WIDTH - 20:            # a label at the edge would be cut off
                c.create_text(x, 2, text=label, anchor="n", fill=theme.MUTED,
                              font=("TkDefaultFont", 8), tags="dyn")
        x = self.display.dial_column(st.mode, st.cw_offset)
        if 0 <= x <= WIDTH:
            c.create_line(x, LABEL_H, x, LABEL_H + TRACE_H + FALL_H, fill=theme.AMBER, tags="dyn")
