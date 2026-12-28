"""The Panel tab: frequency, band, mode, transmit state and meters, driven by a
RadioLink."""
import time
import tkinter as tk
from tkinter import ttk

from . import filters, theme
from .filter_map import FilterMap
from .freq_display import FreqDisplay
from .panadapter import PanadapterView
from .bands import BANDS, band_ft8, band_of, format_frequency, parse_frequency, stepped
from .link import KEYER_MODES, MODES, RIT_MAX, RIT_STEPS

CW_MODES = (3, 7)                            # CW and CWR
BAND_NAMES = tuple(f"{name} m" for name, *_ in BANDS)
MODE_CODES = {name: code for code, name in MODES.items()}


def _step_text(hz):
    return f"{hz // 1000} kHz" if hz >= 1000 else f"{hz} Hz"

STEPS = (10, 100, 500, 1000)                 # Hz per tuning click until the radio's own list is known
SM_FULL = 80                                 # dB: the right end of the S-meter bar
POLL_MS = 150
NOTE_SECONDS = 6


class PanelView(ttk.Frame):
    def __init__(self, master, link, **kw):
        super().__init__(master, **kw)
        self.link = link
        self.step = tk.IntVar(value=100)
        self.allow_tx = tk.BooleanVar(value=False)
        self.tx_ok = False                   # allow_tx as a plain value, for other threads
        self.auto_level = tk.BooleanVar(value=True)
        self.tx_auto_level = True            # auto_level as a plain value, for other threads
        self.filter_check = None             # (clicked pair, deadline) until the radio shows it
        self.tci = None                      # a TciServer, set by the window
        self.goto_var = tk.StringVar()
        self.msg_var = tk.StringVar()
        self.note_until = 0.0
        self.last_in_band = {}               # band name -> last frequency used there
        self.freq = None                     # the radio's frequency as last read
        self.target = None                   # a requested frequency the radio has not shown yet
        mono = theme.pick_family(theme.MONO_FAMILIES, "TkFixedFont")

        top = ttk.Frame(self)
        top.pack(fill="x", padx=12, pady=(12, 4))
        self.freq_disp = FreqDisplay(top, self.digit_tune, font=(mono, 54, "bold"))
        self.freq_disp.pack(side="left")
        side = ttk.Frame(top)
        side.pack(side="left", padx=14, anchor="n")
        self.band_var = tk.StringVar()
        self.band_box = ttk.Combobox(side, textvariable=self.band_var, values=BAND_NAMES,
                                     state="readonly", width=7, font=(mono, 16, "bold"))
        self.band_box.pack(anchor="w")
        self.band_box.bind("<<ComboboxSelected>>", self._band_chosen)
        self.mode_var = tk.StringVar()
        self.mode_box = ttk.Combobox(side, textvariable=self.mode_var, values=tuple(MODES.values()),
                                     state="readonly", width=7, font=(mono, 16, "bold"))
        self.mode_box.pack(anchor="w", pady=(4, 0))
        self.mode_box.bind("<<ComboboxSelected>>", self._mode_chosen)
        self.state_lbl = tk.Label(side, text="", font=(mono, 18, "bold"), width=6,
                                  bg=theme.GROUND, fg=theme.MUTED)
        self.state_lbl.pack(anchor="w", pady=(6, 0))

        tune = ttk.Frame(self)
        tune.pack(fill="x", padx=12, pady=4)
        ttk.Label(tune, text="Tune").pack(side="left")
        ttk.Button(tune, text="-", width=3, command=lambda: self.nudge(-1)).pack(side="left", padx=(8, 2))
        ttk.Button(tune, text="+", width=3, command=lambda: self.nudge(1)).pack(side="left", padx=2)
        ttk.Label(tune, text="step", style="Muted.TLabel").pack(side="left", padx=(12, 4))
        self.step_box = ttk.Frame(tune)
        self.step_box.pack(side="left")
        self.step_btns = {}
        self.set_steps(STEPS)
        ttk.Label(tune, text="Go to", style="Muted.TLabel").pack(side="left", padx=(18, 4))
        e = ttk.Entry(tune, textvariable=self.goto_var, width=12)
        e.pack(side="left")
        e.bind("<Return>", lambda _e: self.go_to())
        ttk.Button(tune, text="Set", command=self.go_to).pack(side="left", padx=4)
        ttk.Label(tune, text="kHz or MHz", style="Muted.TLabel").pack(side="left")

        rit = ttk.Frame(self)
        rit.pack(fill="x", padx=12, pady=(2, 4))
        ttk.Label(rit, text="RX").pack(side="left")
        self.rx_disp = FreqDisplay(rit, self.rit_digit_tune, font=(mono, 22, "bold"), padx=8, pady=1)
        self.rx_disp.pack(side="left", padx=(6, 18))
        ttk.Label(rit, text="TX").pack(side="left")
        self.tx_disp = FreqDisplay(rit, self.digit_tune, font=(mono, 22, "bold"), padx=8, pady=1)
        self.tx_disp.pack(side="left", padx=(6, 18))
        self.rit_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(rit, text="RIT", variable=self.rit_var, command=self._rit_toggled).pack(side="left")
        ttk.Button(rit, text="Clear", width=6, command=self.link.clear_rit).pack(side="left", padx=(6, 2))
        ttk.Label(rit, text="RIT", style="Muted.TLabel").pack(side="left", padx=(14, 2))
        ttk.Button(rit, text="-", width=3, command=lambda: self.rit_step(-1)).pack(side="left", padx=(4, 2))
        ttk.Button(rit, text="+", width=3, command=lambda: self.rit_step(1)).pack(side="left", padx=2)
        ttk.Label(rit, text="step", style="Muted.TLabel").pack(side="left", padx=(8, 2))
        self.rit_step_var = tk.StringVar(value="100 Hz")
        self.rit_step_box = ttk.Combobox(rit, textvariable=self.rit_step_var, state="readonly", width=7,
                                         values=[_step_text(h) for h in RIT_STEPS.values()])
        self.rit_step_box.pack(side="left")
        self.rit_step_box.bind("<<ComboboxSelected>>", self._rit_step_chosen)
        self.rit_target = None                   # (offset, deadline): a RIT request the radio has not shown yet

        row = ttk.Frame(self)
        row.pack(fill="x", padx=12, pady=6)
        self.cw_box = ttk.Frame(row)
        self.cw_box.grid(row=0, column=0, sticky="w")
        ttk.Label(self.cw_box, text="Keyer speed").pack(side="left")
        ttk.Button(self.cw_box, text="-", width=3, command=lambda: self.wpm_step(-1)).pack(side="left", padx=(8, 2))
        self.wpm_lbl = ttk.Label(self.cw_box, text="- WPM", width=8, anchor="center", font=(mono, 13))
        self.wpm_lbl.pack(side="left")
        ttk.Button(self.cw_box, text="+", width=3, command=lambda: self.wpm_step(1)).pack(side="left", padx=2)
        ttk.Label(self.cw_box, text="Keyer", style="Muted.TLabel").pack(side="left", padx=(24, 6))
        self.keyer_var = tk.StringVar(value="-")
        self.keyer_box = ttk.Combobox(self.cw_box, textvariable=self.keyer_var, state="readonly", width=10,
                                      values=list(KEYER_MODES))
        self.keyer_box.pack(side="left")
        self.keyer_box.bind("<<ComboboxSelected>>", self._keyer_chosen)
        self.keyer_target = None                 # (mode, deadline): a request the radio has not shown yet
        self.filter_btn = ttk.Button(self.cw_box, text="CW filter...", command=self.open_filter_popup)
        self.filter_btn.pack(side="left", padx=(24, 8))
        ttk.Label(row, text="Filter", style="Muted.TLabel").grid(row=0, column=1, padx=(24, 6))
        self.filter_lbl = ttk.Label(row, text="-", font=(mono, 13))
        self.filter_lbl.grid(row=0, column=2, sticky="w")
        self.filter_map = None                   # made when the pop-up is open
        self.filter_win = None

        self.panadapter = PanadapterView(self, link, self._tune, tune_rx=self._rx_to)
        self.panadapter.pack(fill="x", padx=12, pady=4)

        self.decode_box = ttk.Frame(self)           # the radio's CW decoder, in CW and CWR
        ttk.Label(self.decode_box, text="CW decode", style="Muted.TLabel").pack(side="left", anchor="n")
        self.decode_txt = tk.Text(self.decode_box, height=3, wrap="word", state="disabled", bg=theme.INSET,
                                  fg=theme.TRACE, relief="flat", highlightthickness=0, font=(mono, 12))
        self.decode_txt.pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(self.decode_box, text="Clear", width=6, command=self._decode_clear).pack(side="left", anchor="n")
        self.decode_shown = ""

        meters = ttk.Frame(self)
        meters.pack(fill="x", padx=12, pady=8)
        row = ttk.Frame(meters)
        row.pack(fill="x")
        ttk.Label(row, text="S-meter").pack(side="left")
        self.sm_bar = ttk.Progressbar(row, maximum=SM_FULL, length=320,
                                      style="Meter.Horizontal.TProgressbar")
        self.sm_bar.pack(side="left", padx=8)
        self.sm_lbl = ttk.Label(row, text="-", width=10, font=(mono, 13))
        self.sm_lbl.pack(side="left")
        ttk.Label(row, text="the radio's SM reading in dB", style="Muted.TLabel").pack(side="left", padx=8)
        self.tx_lbl = ttk.Label(meters, text="", font=(mono, 13))
        self.tx_lbl.pack(anchor="w", pady=(4, 0))

        ptt = ttk.Frame(self)
        ptt.pack(fill="x", padx=12, pady=8)
        ttk.Checkbutton(ptt, text="Allow transmit", variable=self.allow_tx,
                        command=self._allow_changed).pack(side="left")
        self.ptt_btn = ttk.Button(ptt, text="TX", width=8, command=self.toggle_tx)
        self.ptt_btn.pack(side="left", padx=10)
        self.ptt_btn.state(["disabled"])
        ttk.Label(ptt, text="Keys the transmitter. Use a dummy load for tests.",
                  style="Muted.TLabel").pack(side="left")
        ttk.Checkbutton(ptt, text="Auto TX audio level", variable=self.auto_level,
                        command=self._level_changed).pack(side="left", padx=(18, 4))
        ttk.Label(ptt, text="(TCI transmit audio to full scale, as the QMX+ needs)",
                  style="Muted.TLabel").pack(side="left")

        ttk.Label(self, textvariable=self.msg_var, style="Muted.TLabel").pack(anchor="w", padx=12, pady=(8, 0))
        self.tci_var = tk.StringVar()
        ttk.Label(self, textvariable=self.tci_var, style="Muted.TLabel").pack(anchor="w", padx=12, pady=(2, 8))
        self._mark_step()
        self.after(POLL_MS, self.refresh)

    # ---- actions
    def note(self, text):
        self.msg_var.set(text)
        self.note_until = time.monotonic() + NOTE_SECONDS

    def set_steps(self, rates):
        """Offer these tuning steps (Hz): the radio's enabled VFO tune rates."""
        rates = tuple(rates) or STEPS
        if tuple(self.step_btns) == rates:
            return
        for b in self.step_btns.values():
            b.destroy()
        self.step_btns = {}
        for st in rates:
            text = (f"{st // 1_000_000} MHz" if st >= 1_000_000 else
                    f"{st // 1000} kHz" if st >= 1000 else f"{st} Hz")
            b = ttk.Button(self.step_box, text=text, command=lambda s=st: self.set_step(s))
            b.pack(side="left", padx=2)
            self.step_btns[st] = b
        if self.step.get() not in self.step_btns:
            self.step.set(100 if 100 in self.step_btns else rates[0])
        self._mark_step()

    def set_step(self, hz):
        self.step.set(hz)
        self._mark_step()

    @staticmethod
    def _mark(button, on):
        """Show a button as the chosen one by its style. (The 'pressed' state is
        the button's own click state: setting it from a timer cancels clicks.)"""
        want = "On.TButton" if on else "TButton"
        if str(button.cget("style")) != want:
            button.configure(style=want)

    def _mark_step(self):
        for st, b in self.step_btns.items():
            self._mark(b, st == self.step.get())

    def nudge(self, direction):
        base = self.target if self.target is not None else self.freq
        if base is None:
            return
        self._tune(base + direction * self.step.get())

    def _tune(self, hz):
        try:
            self.link.set_frequency(hz)
        except ValueError as e:
            self.note(str(e))
            return
        self.target = hz
        self.freq_disp.set(hz)

    def digit_tune(self, place, direction):
        """A digit of the frequency display was turned: tune by that digit's place value."""
        base = self.target if self.target is not None else self.freq
        if base is None:
            return
        self._tune(stepped(base, place, direction))

    # ---- RIT: the RX display tunes the offset, the TX display tunes the VFO
    def _rit_now(self):
        """(offset, on) as the panel shows them: a request not yet confirmed counts."""
        st = self.link.status()
        if self.rit_target and time.monotonic() < self.rit_target[1]:
            return self.rit_target[0], True
        self.rit_target = None
        return st.rit_hz or 0, bool(st.rit_on)

    def _set_rit(self, hz):
        try:
            self.link.set_rit(hz)
        except ValueError as e:
            self.note(str(e))
            return
        self.rit_target = (hz, time.monotonic() + 1.5)

    def rit_digit_tune(self, place, direction):
        base = self.target if self.target is not None else self.freq
        if base is None or self.link.status().rit_hz is None:
            return
        offset, _on = self._rit_now()
        rx = stepped(base + offset, place, direction)
        self._rx_to(rx)

    def _rx_to(self, rx_hz):
        """Listen at this frequency: the RIT offset from the VFO (the VFO stays where it is)."""
        base = self.target if self.target is not None else self.freq
        if base is None:
            return
        offset = rx_hz - base
        if abs(offset) > RIT_MAX:
            self.note(f"RIT reaches {RIT_MAX} Hz either way: tune the VFO instead")
            return
        self._set_rit(offset)

    def rit_step(self, direction):
        offset, _on = self._rit_now()
        step = self.rit_step_hz
        self._set_rit(max(-RIT_MAX, min(RIT_MAX, offset + direction * step)))

    @property
    def rit_step_hz(self):
        for h in RIT_STEPS.values():
            if _step_text(h) == self.rit_step_var.get():
                return h
        return 100

    def _rit_step_chosen(self, _e):
        try:
            self.link.set_rit_step(self.rit_step_hz)
        except ValueError as e:
            self.note(str(e))

    def _rit_toggled(self):
        self.link.set_rit_on(self.rit_var.get())

    def _band_chosen(self, _e):
        self.jump(self.band_var.get().split()[0])

    def _mode_chosen(self, _e):
        code = MODE_CODES.get(self.mode_var.get())
        if code is not None:
            self.link.set_mode(code)

    def open_filter_popup(self):
        """The CW filter map in a small window; choosing a filter closes it."""
        if self.filter_win is not None:
            self.filter_win.lift()
            return
        win = tk.Toplevel(self)
        win.title("CW filter")
        win.configure(bg=theme.GROUND)
        win.transient(self.winfo_toplevel())
        win.resizable(False, False)
        ttk.Label(win, text="Click a dot: passband (Hz) down, center (Hz) across").pack(anchor="w", padx=10, pady=(10, 2))
        mono = theme.pick_family(theme.MONO_FAMILIES, "TkFixedFont")
        self.filter_map = FilterMap(win, self._popup_pick, font=(mono, 9))
        self.filter_map.pack(padx=10, pady=(2, 10))
        st = self.link.status()
        self.filter_map.set_current(st.cw_passband, st.cw_center)
        self.filter_win = win
        win.bind("<Escape>", lambda _e: self._close_filter_popup())
        win.protocol("WM_DELETE_WINDOW", self._close_filter_popup)
        x = self.filter_btn.winfo_rootx()
        y = self.filter_btn.winfo_rooty() + self.filter_btn.winfo_height() + 4
        win.geometry(f"+{x}+{y}")

    def _popup_pick(self, passband, center):
        self.pick_filter(passband, center)
        self.after(250, self._close_filter_popup)

    def _close_filter_popup(self):
        win, self.filter_win, self.filter_map = self.filter_win, None, None
        if win is not None:
            win.destroy()

    def pick_filter(self, passband, center):
        try:
            self.link.set_cw_filter(passband, center)
        except ValueError as e:
            self.note(str(e))
            return
        self.filter_check = ((passband, center), time.monotonic() + 3.0)

    def _check_filter(self, st):
        """Say so if the radio did not end up on the filter that was clicked."""
        if not self.filter_check:
            return
        wanted, deadline = self.filter_check
        shown = (st.cw_passband, st.cw_center)
        if shown == wanted:
            self.filter_check = None
        elif time.monotonic() >= deadline and None not in shown:
            self.filter_check = None
            self.note(f"the radio shows {shown[0]} Hz centered on {shown[1]} Hz, not {wanted[0]} Hz on {wanted[1]} Hz")

    def _decode_clear(self):
        self.link.clear_decoded()
        self._show_decoded("")

    def _show_decoded(self, text):
        if text == self.decode_shown:
            return
        self.decode_shown = text
        self.decode_txt.config(state="normal")
        self.decode_txt.delete("1.0", "end")
        self.decode_txt.insert("end", text)
        self.decode_txt.see("end")
        self.decode_txt.config(state="disabled")

    def _keyer_chosen(self, _event=None):
        mode = self.keyer_var.get()
        try:
            self.link.set_keyer_mode(mode)
        except ValueError as e:
            self.note(str(e))
            return
        self.keyer_target = (mode, time.monotonic() + 3.0)

    def _show_keyer(self, st):
        """The radio's keyer mode, except for 3 s after a choice, until the radio shows it."""
        if self.keyer_target is not None:
            mode, deadline = self.keyer_target
            if st.keyer_mode == mode:
                self.keyer_target = None
            elif time.monotonic() < deadline:
                return
            else:
                self.keyer_target = None
                if st.keyer_mode is not None:
                    self.note(f"the radio shows keyer mode {st.keyer_mode}, not {mode}")
        self.keyer_var.set("-" if st.keyer_mode is None else st.keyer_mode)

    def wpm_step(self, delta):
        wpm = self.link.status().wpm
        if wpm is None:
            return
        try:
            self.link.set_wpm(wpm + delta)
        except ValueError as e:
            self.note(str(e))

    def go_to(self):
        try:
            hz = parse_frequency(self.goto_var.get())
        except ValueError as e:
            self.note(f"Not a frequency: {e}")
            return
        self.goto_var.set("")
        self._tune(hz)

    def jump(self, band):
        self._tune(self.last_in_band.get(band) or band_ft8(band))

    def _allow_changed(self):
        on = self.allow_tx.get()
        self.tx_ok = on
        self.ptt_btn.state(["!disabled"] if on else ["disabled"])
        if not on and self.link.status().tx:
            self.link.set_tx(False)

    def _level_changed(self):
        self.tx_auto_level = self.auto_level.get()

    def toggle_tx(self):
        if not self.allow_tx.get():
            return
        self.link.set_tx(not bool(self.link.status().tx))

    # ---- display
    @staticmethod
    def _set_combo(var, box, text):
        """Show text in a drop-down (setting the same text again is skipped)."""
        if var.get() != text:
            var.set(text)

    def _show_rit(self, st):
        offset, on = self._rit_now()
        base = st.freq if self.target is None else self.target
        self.tx_disp.set(base)
        self.rx_disp.set(None if base is None else base + (offset if on else 0))
        self.rx_disp.set_dim(not on)
        if self.rit_var.get() != on:
            self.rit_var.set(on)
        if st.rit_step is not None and _step_text(st.rit_step) != self.rit_step_var.get():
            self.rit_step_var.set(_step_text(st.rit_step))

    def refresh(self):
        st = self.link.status()
        band = band_of(st.freq) if st.freq else None
        if st.freq is not None:
            self.freq = st.freq
            if self.target == st.freq:
                self.target = None
            if self.target is None:
                self.freq_disp.set(st.freq)
            if band:
                self.last_in_band[band] = st.freq
        else:
            self.freq_disp.set(None)
        self._show_rit(st)
        self._set_combo(self.band_var, self.band_box, f"{band} m" if band else "")
        self._set_combo(self.mode_var, self.mode_box, MODES.get(st.mode, ""))
        if st.mode in CW_MODES:
            self.cw_box.grid()
        else:
            self.cw_box.grid_remove()
        if self.filter_map is not None:
            self.filter_map.set_current(st.cw_passband, st.cw_center)
        self._check_filter(st)
        if st.mode in CW_MODES:
            self.filter_lbl.config(text="-" if not (st.cw_passband and st.cw_center)
                                   else f"{st.cw_passband} Hz centered on {st.cw_center} Hz")
        else:
            self.filter_lbl.config(text="-" if st.width_hz is None else f"{st.width_hz} Hz wide (the radio's own)")
        self.wpm_lbl.config(text="- WPM" if st.wpm is None else f"{st.wpm} WPM")
        self._show_keyer(st)
        if st.mode in CW_MODES:
            if not self.decode_box.winfo_manager():
                self.decode_box.pack(fill="x", padx=12, pady=(0, 4), after=self.panadapter)
            self._show_decoded(st.decoded)
        elif self.decode_box.winfo_manager():
            self.decode_box.pack_forget()
        self.state_lbl.config(text="TX" if st.tx else "RX" if st.tx is not None else "",
                              fg=theme.TX_RED if st.tx else theme.RIT_GREEN)
        self.ptt_btn.config(text="Unkey" if st.tx else "TX")
        self.sm_bar["value"] = min(max(st.sm or 0, 0), SM_FULL)
        self.sm_lbl.config(text="-" if st.sm is None else f"{st.sm} dB")
        if st.tx:
            p = "-" if st.power_w is None else f"{st.power_w:.1f} W"
            r = "-" if st.swr is None else f"{st.swr:.2f}"
            self.tx_lbl.config(text=f"Power {p}   SWR {r}", foreground=theme.TX_RED)
        else:
            self.tx_lbl.config(text="", foreground=theme.TEXT)
        if self.tci:
            self.tci_var.set(self.tci.describe())
        if time.monotonic() >= self.note_until:
            self.msg_var.set(st.message)
        self.after(POLL_MS, self.refresh)
