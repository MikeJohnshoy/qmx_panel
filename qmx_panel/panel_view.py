"""The Radio tab: the radio's front panel. Frequency, band, mode, power, transmit
state, panadapter and meters, driven by a RadioLink."""
import time
import tkinter as tk
from tkinter import messagebox, ttk

from . import filters, macros, theme
from .filter_map import FilterMap
from .freq_display import FreqDisplay
from .vfo_window import VfoWindow
from .meter import SegmentMeter
from .panadapter import PanadapterView
from .settings import Settings
from .bands import BANDS, band_ft8, band_of, format_frequency, stepped
from .link import KEYER_MODES, MESSAGE_MAX, MIC_GAIN_MAX, MIC_GAIN_MIN, MODES, RIT_MAX, RIT_STEPS

CW_MODES = (3, 7)                            # CW and CWR
BAND_NAMES = tuple(f"{name} m" for name, *_ in BANDS)
MODE_CODES = {name: code for code, name in MODES.items()}


def _step_text(hz):
    return f"{hz // 1000} kHz" if hz >= 1000 else f"{hz} Hz"
SWAP_MS = 300                            # how long a click on the other VFO waits for a second one
SSB_MODES = (1, 2)                       # MD: LSB, USB
SM_FULL = 80                                 # dB: the right end of the S-meter bar
POLL_MS = 150
NOTE_SECONDS = 6


class PanelView(ttk.Frame):
    def __init__(self, master, link, power_off=None, listen_device="", settings=None, **kw):
        super().__init__(master, **kw)
        self.link = link
        self.settings = settings or Settings(path=None)
        self.cw_var = tk.StringVar()
        self.power_off = power_off           # called by the Pwr button, after the question
        self.allow_tx = tk.BooleanVar(value=False)
        self.tx_ok = False                   # allow_tx as a plain value, for other threads
        self.filter_check = None             # (clicked pair, deadline) until the radio shows it
        self.tci = None                      # a TciServer, set by the window
        self.vfo_window = None               # the VfoWindow, while it is open
        self.msg_var = tk.StringVar()
        self.note_until = 0.0
        self.last_in_band = {}               # band name -> last frequency used there
        self.freq = None                     # the receive VFO's frequency as last read
        self.targets = {}                    # "A"/"B" -> (Hz, deadline): a request the radio has not shown yet
        self.vfo_target = None               # ("A", "B" or "S", deadline), likewise
        mono = theme.pick_family(theme.MONO_FAMILIES, "TkFixedFont")

        top = ttk.Frame(self)
        top.pack(fill="x", padx=12, pady=(6, 4))
        side = ttk.Frame(top)
        side.pack(side="left", anchor="n")
        self.band_var = tk.StringVar()
        self.band_box = ttk.Combobox(side, textvariable=self.band_var, values=BAND_NAMES,
                                     state="readonly", width=7, font=(mono, 16, "bold"))
        self.band_box.pack(anchor="w")
        self.band_box.bind("<<ComboboxSelected>>", self._band_chosen)
        self.mode_var = tk.StringVar()
        self.mode_box = ttk.Combobox(side, textvariable=self.mode_var, values=tuple(MODES.values()),
                                     state="readonly", width=7, font=(mono, 16, "bold"))
        self.mode_box.pack(anchor="w", pady=(6, 0))
        self.mode_box.bind("<<ComboboxSelected>>", self._mode_chosen)
        middle = ttk.Frame(top)
        middle.pack(side="left", padx=14, anchor="n")
        head = ttk.Frame(middle)             # the large display: the VFO received on
        head.grid(row=0, column=0, sticky="nw", padx=(0, 6))
        self.vfo_name = ttk.Label(head, text="VFO A", font=(mono, 11, "bold"))
        self.vfo_name.pack(anchor="e")
        self.vfo_use = ttk.Label(head, text="", style="Muted.TLabel", font=(mono, 11))
        self.vfo_use.pack(anchor="e")
        self.big_disp = FreqDisplay(middle, lambda place, d: self.digit_tune(self._rx_vfo(), place, d),
                                    font=(mono, 48, "bold"), on_open=lambda: self.open_vfo(self._rx_vfo()))
        self.big_disp.grid(row=0, column=1, sticky="w")
        for w in (self.vfo_name, self.vfo_use):
            w.bind("<Double-Button-1>", lambda _e: self.open_vfo(self._rx_vfo()))

        self.other_line = tk.Frame(middle, bg=theme.INSET, highlightthickness=1, cursor="hand2",
                                   highlightbackground=theme.LINE, highlightcolor=theme.LINE)
        self.other_line.grid(row=1, column=0, columnspan=2, sticky="new", pady=(4, 0))
        self.other_name = tk.Label(self.other_line, text="B", width=5, font=(mono, 11, "bold"),
                                   bg=theme.INSET, fg=theme.MUTED)
        self.other_name.pack(side="left")
        self.other_disp = FreqDisplay(self.other_line,
                                      lambda place, d: self.digit_tune(self._other_vfo(), place, d),
                                      font=(mono, 18, "bold"), on_click=self._other_clicked,
                                      on_open=self._other_opened)
        self.other_disp.pack(side="left")
        for w in (self.other_line, self.other_name):
            w.bind("<Button-1>", lambda _e: self._other_clicked())
            w.bind("<Double-Button-1>", lambda _e: self._other_opened())
        self.swap_wait = None                # the pending switch after a click on the small line
        self.clicked_vfo = None              # (the VFO that line showed, the one before) at the click

        right = ttk.Frame(middle)
        right.grid(row=0, column=2, rowspan=3, sticky="nw", padx=(12, 0))
        keys = ttk.Frame(right)
        keys.pack(anchor="w")
        self.vfo_btns = {}
        for c, (key, text) in enumerate((("A", "VFO A"), ("B", "VFO B"), ("S", "Split"))):
            b = ttk.Button(keys, text=text, width=7, command=lambda v=key: self.choose_vfo(v))
            b.grid(row=0, column=c, padx=2, pady=(0, 4), sticky="ew")
            self.vfo_btns[key] = b
        for c, (text, action) in enumerate((("A \u2192 B", lambda: self.link.copy_vfo("A")),
                                            ("B \u2192 A", lambda: self.link.copy_vfo("B")),
                                            ("Swap", self.link.swap_vfos))):
            ttk.Button(keys, text=text, width=7, command=action).grid(row=1, column=c, padx=2, sticky="ew")

        rit = ttk.Frame(middle)              # under the two frequencies
        rit.grid(row=2, column=0, columnspan=2, pady=(6, 0))
        ttk.Label(rit, text="RIT", style="Muted.TLabel").pack(side="left")
        minus = ttk.Button(rit, text="-", width=3, command=lambda: self.rit_step(-1))
        minus.pack(side="left", padx=(8, 2))
        self.rit_lbl = tk.Label(rit, cursor="hand2", text="-", font=(mono, 18, "bold"), width=8, anchor="center",
                                bg=theme.INSET, fg=theme.DIM, padx=6)
        self.rit_lbl.pack(side="left", padx=2)
        self.rit_lbl.bind("<Button-1>", lambda _e: self.rit_clear())
        for wheel, direction in (("<Button-4>", 1), ("<Button-5>", -1)):
            self.rit_lbl.bind(wheel, lambda _e, d=direction: self.rit_step(d))
        self.rit_lbl.bind("<MouseWheel>", lambda e: self.rit_step(1 if e.delta > 0 else -1))
        plus = ttk.Button(rit, text="+", width=3, command=lambda: self.rit_step(1))
        plus.pack(side="left", padx=2)
        self.rit_step_var = tk.StringVar(value="100 Hz")
        self.rit_step_box = ttk.Combobox(rit, textvariable=self.rit_step_var, state="readonly", width=7,
                                         values=[_step_text(h) for h in RIT_STEPS.values()])
        self.rit_step_box.pack(side="left", padx=(4, 0))
        self.rit_step_box.bind("<<ComboboxSelected>>", self._rit_step_chosen)
        self.rit_buttons = (minus, plus)
        self.rit_target = None                   # (offset, deadline): a RIT request the radio has not shown yet

        power = ttk.Frame(top)
        power.pack(side="right", anchor="n")
        self.pwr_btn = tk.Button(power, text="\u25cf Pwr", font=(mono, 14, "bold"), width=6,
                                 bg=theme.TILE, fg=theme.DIM, activebackground=theme.TILE_HI,
                                 relief="flat", borderwidth=0, highlightthickness=0, command=self.ask_power_off)
        self.pwr_btn.pack()
        self.state_lbl = tk.Label(power, text="", font=(mono, 18, "bold"), width=6,
                                  bg=theme.GROUND, fg=theme.MUTED)
        self.state_lbl.pack(pady=(6, 0))
        self.tx_lbl = tk.Label(power, text="", font=(mono, 13), width=9, height=2,   # while transmitting
                               bg=theme.GROUND, fg=theme.TX_RED)
        self.tx_lbl.pack()

        self.event_seen = 0                  # the last event from the link that was shown
        self.winfo_toplevel().bind("<Escape>", self._escape, add="+")

        self.panadapter = PanadapterView(self, link, self._tune, tune_rx=self._rx_to,
                                         listen_device=listen_device,
                                         spot_on=self.settings["spot"],
                                         spot_changed=lambda on: self.settings.set("spot", on))
        self.panadapter.pack(fill="x", padx=12, pady=4)

        row = ttk.Frame(self.panadapter.above)      # S-meter and filter, right above the spectrum
        row.pack(fill="x", pady=(4, 0))
        ttk.Label(row, text="S-meter").pack(side="left")
        self.sm_bar = SegmentMeter(row, SM_FULL)
        self.sm_bar.pack(side="left", padx=8)
        self.sm_lbl = ttk.Label(row, text="-", width=10, font=(mono, 13))
        self.sm_lbl.pack(side="left")
        self.filter_lbl = ttk.Label(row, text="-", font=(mono, 13))
        self.filter_lbl.pack(side="right")
        ttk.Label(row, text="Filter", style="Muted.TLabel").pack(side="right", padx=(16, 6))
        self.filter_btn = ttk.Button(row, text="CW filter...", command=self.open_filter_popup)
        self.filter_btn.pack(side="right")
        self.filter_map = None                   # made when the pop-up is open
        self.filter_win = None

        self.send_box = ttk.Frame(self)             # CW text and macros, in CW and CWR
        line = ttk.Frame(self.send_box)
        line.pack(fill="x")
        ttk.Label(line, text="CW send", style="Muted.TLabel").pack(side="left")
        self.message_box = ttk.Combobox(line, state="readonly", width=24, height=12,
                                        postcommand=self.link.read_memories)
        self.message_box.pack(side="left", padx=(8, 0))
        self.message_box.bind("<<ComboboxSelected>>", self._message_chosen)
        entry = ttk.Entry(line, textvariable=self.cw_var, font=(mono, 12))
        entry.pack(side="left", fill="x", expand=True, padx=8)
        entry.bind("<Return>", lambda _e: self.send_cw(self.cw_var.get()))
        send = ttk.Button(line, text="Send", width=6, command=lambda: self.send_cw(self.cw_var.get()))
        send.pack(side="left", padx=2)
        ttk.Button(line, text="Stop", width=6, command=self.link.stop_cw).pack(side="left", padx=2)
        self.save_msg_btn = ttk.Button(line, text="Save to radio...", command=self.open_save_message)
        self.save_msg_btn.pack(side="left", padx=2)
        self.save_win = None
        keys = ttk.Frame(self.send_box)
        keys.pack(fill="x", pady=(4, 0))
        self.macro_btns = []
        for i in range(macros.MACRO_COUNT):
            b = ttk.Button(keys, text="", width=8, command=lambda n=i: self.send_macro(n))
            b.grid(row=0, column=i, padx=2, sticky="ew")
            keys.columnconfigure(i, weight=1)
            self.macro_btns.append(b)
        self.send_btns = [send] + self.macro_btns

        self.decode_box = ttk.Frame(self)           # the radio's CW decoder, in CW and CWR
        ttk.Label(self.decode_box, text="CW decode", style="Muted.TLabel").pack(side="left", anchor="n")
        self.decode_txt = tk.Text(self.decode_box, height=3, wrap="word", state="disabled", bg=theme.INSET,
                                  fg=theme.TRACE, relief="flat", highlightthickness=0, font=(mono, 12))
        self.decode_txt.pack(side="left", fill="x", expand=True, padx=(8, 0))
        scroll = ttk.Scrollbar(self.decode_box, orient="vertical", command=self.decode_txt.yview)
        scroll.pack(side="left", fill="y", padx=(0, 8))
        self.decode_txt.config(yscrollcommand=scroll.set)
        ttk.Button(self.decode_box, text="Clear", width=6, command=self._decode_clear).pack(side="left", anchor="n")
        self.decode_shown = ""

        ptt = ttk.Frame(self)                       # keyer on the left, transmit on the right
        ptt.pack(fill="x", padx=12, pady=4)
        self.cw_box = ttk.Frame(ptt)
        self.cw_box.pack(side="left")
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
        self.mic_box = ttk.Frame(ptt)                # USB and LSB only, where the keyer is in CW
        ttk.Label(self.mic_box, text="Mic gain").pack(side="left")
        minus = ttk.Button(self.mic_box, text="-", width=3, command=lambda: self.mic_step(-1))
        minus.pack(side="left", padx=(8, 2))
        self.mic_lbl = ttk.Label(self.mic_box, text="- dB", width=8, anchor="center", font=(mono, 13))
        self.mic_lbl.pack(side="left")
        plus = ttk.Button(self.mic_box, text="+", width=3, command=lambda: self.mic_step(1))
        plus.pack(side="left", padx=2)
        for w in (self.mic_lbl,):
            w.bind("<MouseWheel>", lambda e: self.mic_step(1 if e.delta > 0 else -1))
            w.bind("<Button-4>", lambda _e: self.mic_step(1))
            w.bind("<Button-5>", lambda _e: self.mic_step(-1))
        self.mic_buttons = (minus, plus)
        self.mic_target = None                       # (dB, deadline): a request the radio has not shown yet
        self.ptt_btn = ttk.Button(ptt, text="TX", width=8, command=self.toggle_tx)
        self.ptt_btn.pack(side="right")
        self.ptt_btn.state(["disabled"])
        ttk.Checkbutton(ptt, text="Allow transmit", variable=self.allow_tx,
                        command=self._allow_changed).pack(side="right", padx=10)

        ttk.Label(self, textvariable=self.msg_var, style="Muted.TLabel").pack(anchor="w", padx=12, pady=(2, 0))
        self.tci_var = tk.StringVar()
        ttk.Label(self, textvariable=self.tci_var, style="Muted.TLabel").pack(anchor="w", padx=12, pady=(2, 8))
        self.after(POLL_MS, self.refresh)

    # ---- actions
    def note(self, text):
        self.msg_var.set(text)
        self.note_until = time.monotonic() + NOTE_SECONDS

    def ask_power_off(self):
        if self.power_off is None or not self.link.status().connected:
            self.note("the radio is not connected: there is nothing to turn off")
            return
        if messagebox.askyesno("Pwr", "Turn the radio off and close the panel?",
                               parent=self.winfo_toplevel()):
            self.power_off()

    @staticmethod
    def _mark(button, on):
        """Show a button as the chosen one by its style. (The 'pressed' state is
        the button's own click state: setting it from a timer cancels clicks.)"""
        want = "On.TButton" if on else "TButton"
        if str(button.cget("style")) != want:
            button.configure(style=want)

    # ---- VFOs
    def _vfo_now(self):
        """"A", "B" or "S" as the panel shows it: a request not yet confirmed counts."""
        if self.vfo_target and time.monotonic() < self.vfo_target[1]:
            return self.vfo_target[0]
        self.vfo_target = None
        return self.link.status().vfo or "A"

    def _rx_vfo(self):
        return "B" if self._vfo_now() == "B" else "A"

    def _other_vfo(self):
        return "A" if self._rx_vfo() == "B" else "B"

    def _disp(self, vfo):
        """The display now showing this VFO."""
        return self.big_disp if vfo == self._rx_vfo() else self.other_disp

    def _other_clicked(self):
        """A click on the small line receives on that VFO. It waits a moment, so
        that a double-click opens the window without switching. In split it does
        nothing: that line is the transmit frequency."""
        if self.swap_wait is not None:
            return
        self.clicked_vfo = (self._other_vfo(), self._vfo_now(), time.monotonic())
        if self._vfo_now() != "S":
            self.swap_wait = self.after(SWAP_MS, self._swap_to, self.clicked_vfo[0])

    def _swap_to(self, vfo):
        self.swap_wait = None
        self.choose_vfo(vfo)

    def _other_opened(self):
        """A double-click: the window for the VFO the line showed at the first click."""
        vfo, before, when = self.clicked_vfo or (self._other_vfo(), self._vfo_now(), 0.0)
        if self.swap_wait is not None:
            self.after_cancel(self.swap_wait)
            self.swap_wait = None
        elif time.monotonic() - when < 1.0 and self._vfo_now() != before:
            self.choose_vfo(before)          # a slow double-click had switched already
        self.open_vfo(vfo)

    def _shown(self, vfo):
        """A VFO's frequency as the panel shows it, or None."""
        if vfo in self.targets and time.monotonic() < self.targets[vfo][1]:
            return self.targets[vfo][0]
        self.targets.pop(vfo, None)
        st = self.link.status()
        return st.vfo_a if vfo == "A" else st.vfo_b

    def choose_vfo(self, vfo):
        self.link.set_vfo(vfo)
        self.vfo_target = (vfo, time.monotonic() + 1.5)

    def open_vfo(self, vfo):
        """Go to and the presets, for this VFO."""
        if self.vfo_window is not None:
            self.vfo_window.close()
        self.vfo_window = VfoWindow(self, vfo)

    def _tune(self, hz, vfo=None):
        """Tune a VFO, by default the one being received on. Returns why not, or None."""
        vfo = vfo or self._rx_vfo()
        try:
            self.link.set_vfo_frequency(vfo, hz)
        except ValueError as e:
            self.note(str(e))
            return str(e)
        self.targets[vfo] = (hz, time.monotonic() + 1.5)
        self._disp(vfo).set(hz)

    def digit_tune(self, vfo, place, direction):
        """A digit of a VFO's display was turned: tune by that digit's place value."""
        base = self._shown(vfo)
        if base is None:
            return
        self._tune(stepped(base, place, direction), vfo)

    # ---- RIT
    def _rit_now(self):
        """(offset, on) as the panel shows them: a request not yet confirmed counts.
        RIT is on only with an offset other than zero."""
        st = self.link.status()
        if self.rit_target and time.monotonic() < self.rit_target[1]:
            return self.rit_target[0], self.rit_target[0] != 0
        self.rit_target = None
        offset = st.rit_hz or 0
        return offset, bool(st.rit_on) and offset != 0

    def _set_rit(self, hz):
        try:
            if hz:
                self.link.set_rit(hz)
            else:
                self.link.clear_rit()
        except ValueError as e:
            self.note(str(e))
            return
        self.rit_target = (hz, time.monotonic() + 1.5)

    def rit_clear(self):
        """A click on the RIT value: zero, which is RIT off."""
        if self._vfo_now() != "S":
            self._set_rit(0)

    def _rx_to(self, rx_hz):
        """Listen at this frequency: the RIT offset from the VFO (the VFO stays where it is)."""
        base = self._shown(self._rx_vfo())
        if base is None:
            return
        offset = rx_hz - base
        if abs(offset) > RIT_MAX:
            self.note(f"RIT reaches {RIT_MAX} Hz either way: tune the VFO instead")
            return
        self._set_rit(offset)

    def rit_step(self, direction):
        if self._vfo_now() == "S":
            return                               # the radio ignores RIT in split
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
        win.update_idletasks()
        x = max(0, self.filter_btn.winfo_rootx() + self.filter_btn.winfo_width() - win.winfo_reqwidth())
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

    def send_cw(self, text):
        """Send text as CW, if Allow transmit is ticked."""
        if not self.allow_tx.get():
            self.note("tick Allow transmit to send CW")
            return
        if self.link.status().mode not in CW_MODES:
            self.note("CW text is sent in CW or CWR mode")
            return
        try:
            self.link.send_cw(text)
        except ValueError as e:
            self.note(str(e))

    def send_macro(self, i):
        try:
            text = macros.expand(self.settings["macros"][i][1], self.settings["fields"])
        except ValueError as e:
            self.note(str(e))
            return
        self.send_cw(text)

    def _show_send(self):
        for b, (label, _text) in zip(self.macro_btns, self.settings["macros"]):
            if b.cget("text") != label:
                b.config(text=label)
        for b in self.send_btns:
            b.state(["!disabled"] if self.allow_tx.get() else ["disabled"])

    def _escape(self, _e=None):
        """Escape on the Radio tab is the CW Stop button."""
        if self.winfo_ismapped():
            self.link.stop_cw()

    # ---- the radio's presets and messages
    @staticmethod
    def _message_text(n, text):
        return f"{n:2d}  " + ("..." if text is None else text or "(empty)")

    def _show_memories(self, st):
        values = tuple(self._message_text(n, v) for n, v in enumerate(st.messages, 1))
        box = self.message_box
        if tuple(box.cget("values")) != values:
            chosen = box.current()
            box.config(values=values)
            if chosen >= 0:
                box.current(chosen)
        if self.vfo_window is not None:
            self.vfo_window.show(st)
        number, note = st.event
        if number != self.event_seen:
            self.event_seen = number
            if note:
                self.note(note)
                if self.vfo_window is not None:
                    self.vfo_window.say(note)

    def _message_chosen(self, _e=None):
        """Put the chosen message in the text box, ready to send."""
        n = self.message_box.current()
        text = self.link.status().messages[n] if n >= 0 else None
        if text:
            self.cw_var.set(text)

    def open_save_message(self):
        """A small window listing the radio's messages: click the one to replace."""
        try:
            text = macros.cw_text(self.cw_var.get())
        except ValueError as e:
            self.note(str(e))
            return
        if not 1 <= len(text) <= MESSAGE_MAX:
            self.note(f"type a message of 1 to {MESSAGE_MAX} characters first ({len(text)} now)")
            return
        if self.save_win is not None:
            self.save_win.destroy()
        win = self.save_win = tk.Toplevel(self)
        win.title("Save to radio")
        win.configure(bg=theme.GROUND)
        win.transient(self.winfo_toplevel())
        win.resizable(False, False)
        ttk.Label(win, text=f"Save \"{text}\" as which message?").pack(anchor="w", padx=10, pady=(10, 6))
        for n, held in enumerate(self.link.status().messages, 1):
            ttk.Button(win, text=self._message_text(n, held),
                       command=lambda n=n: self._save_message(n, text)).pack(fill="x", padx=10, pady=1)
        ttk.Button(win, text="Cancel", command=self._close_save).pack(anchor="e", padx=10, pady=10)
        win.bind("<Escape>", lambda _e: self._close_save())
        win.protocol("WM_DELETE_WINDOW", self._close_save)
        win.update_idletasks()               # open just above the button that asked
        b = self.save_msg_btn
        x = b.winfo_rootx() + b.winfo_width() - win.winfo_reqwidth()
        y = b.winfo_rooty() - win.winfo_reqheight() - 40
        win.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _close_save(self):
        win, self.save_win = self.save_win, None
        if win is not None:
            win.destroy()

    def _save_message(self, n, text):
        old = self.link.status().messages[n - 1]
        if old and old != text and not messagebox.askyesno(
                "Save message", f"Replace message {n}, \"{old}\"?", parent=self.save_win):
            return
        try:
            self.link.save_message(n, text)
        except ValueError as e:
            self.note(str(e))
        self._close_save()

    def _decode_clear(self):
        self.link.clear_decoded()
        self._show_decoded("")

    def _show_decoded(self, text):
        """Add what is new and drop what the link no longer keeps. The view follows
        the newest text unless the operator has scrolled back."""
        shown = self.decode_shown
        if text == shown:
            return
        self.decode_shown = text
        dropped = next(k for k in range(len(shown) + 1) if text.startswith(shown[k:]))
        following = self.decode_txt.yview()[1] >= 0.999
        self.decode_txt.config(state="normal")
        if dropped:
            self.decode_txt.delete("1.0", f"1.0+{dropped}c")
        self.decode_txt.insert("end-1c", text[len(shown) - dropped:])
        if following:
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

    def _mic_now(self):
        """The radio's mic gain, or the one just asked for until the radio shows it."""
        gain = self.link.status().mic_gain
        if self.mic_target is not None:
            value, deadline = self.mic_target
            if gain != value and time.monotonic() < deadline:
                return value
            self.mic_target = None
        return gain

    def mic_step(self, delta):
        gain = self._mic_now()
        if gain is None or self.link.status().tx:
            return
        value = max(MIC_GAIN_MIN, min(MIC_GAIN_MAX, gain + delta))
        if value == gain:
            return
        try:
            self.link.set_mic_gain(value)
        except ValueError as e:
            self.note(str(e))
            return
        self.mic_target = (value, time.monotonic() + 3.0)

    def _show_mic(self, st):
        if st.mode in SSB_MODES:
            if not self.mic_box.winfo_manager():
                self.mic_box.pack(side="left")
        elif self.mic_box.winfo_manager():
            self.mic_box.pack_forget()
        gain = self._mic_now()
        self.mic_lbl.config(text="- dB" if gain is None else f"{gain} dB")
        usable = gain is not None and not st.tx
        for b in self.mic_buttons:
            b.state(["!disabled" if usable else "disabled"])

    def jump(self, band):
        self._tune(self.last_in_band.get(band) or band_ft8(band))

    def _allow_changed(self):
        on = self.allow_tx.get()
        self.tx_ok = on
        self.ptt_btn.state(["!disabled"] if on else ["disabled"])
        if not on:
            if self.link.running:
                self.link.stop_cw()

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
        split = self._vfo_now() == "S"
        for w in self.rit_buttons:
            w.state(["disabled"] if split else ["!disabled"])
        self.rit_step_box.state(["disabled"] if split else ["!disabled", "readonly"])
        self.rit_lbl.config(text="-" if st.rit_hz is None else f"{offset:+d} Hz",
                            fg=theme.RIT_GREEN if on and not split else theme.DIM)
        if st.rit_step is not None and _step_text(st.rit_step) != self.rit_step_var.get():
            self.rit_step_var.set(_step_text(st.rit_step))

    def _show_vfos(self, st):
        """The VFO received on, large; the other on the line under it, which in
        split is the transmit frequency."""
        if self.vfo_target and st.vfo == self.vfo_target[0]:
            self.vfo_target = None
        mode = self._vfo_now()
        rx, other = self._rx_vfo(), self._other_vfo()
        split = mode == "S"
        for name, read in (("A", st.vfo_a), ("B", st.vfo_b)):
            if name in self.targets and self.targets[name][0] == read:
                del self.targets[name]
        self.big_disp.set(self._shown(rx))
        self.other_disp.set(self._shown(other))
        self.vfo_name.config(text=f"VFO {rx}")
        self.vfo_use.config(text="RX" if split else "RX TX")
        self.other_name.config(text=f"TX {other}" if split else other,
                               fg=theme.AMBER if split else theme.MUTED)
        self.other_disp.set_color(theme.AMBER if split else theme.MUTED)
        edge = theme.AMBER if split else theme.LINE
        if self.other_line.cget("highlightbackground") != edge:
            self.other_line.config(highlightbackground=edge, highlightcolor=edge)
        self.other_disp.hint_text = (("transmit frequency: wheel to adjust" if split else
                                      "click: switch to this VFO") + "\ndouble-click: go to, presets")
        for key, b in self.vfo_btns.items():
            self._mark(b, st.vfo is not None and key == mode)

    def refresh(self):
        st = self.link.status()
        band = band_of(st.freq) if st.freq else None
        self.freq = st.freq
        if st.freq is not None and band:
            self.last_in_band[band] = st.freq
        self._show_vfos(st)
        self._show_memories(st)
        self._show_rit(st)
        self._set_combo(self.band_var, self.band_box, f"{band} m" if band else "")
        self._set_combo(self.mode_var, self.mode_box, MODES.get(st.mode, ""))
        if st.mode in CW_MODES:
            if not self.cw_box.winfo_manager():
                self.cw_box.pack(side="left")
                self.filter_btn.pack(side="right")
        elif self.cw_box.winfo_manager():
            self.cw_box.pack_forget()
            self.filter_btn.pack_forget()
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
        self._show_mic(st)
        if st.mode in CW_MODES:
            if not self.decode_box.winfo_manager():
                self.decode_box.pack(fill="x", padx=12, pady=(0, 4), after=self.panadapter)
                self.send_box.pack(fill="x", padx=12, pady=(0, 4), after=self.decode_box)
            self._show_decoded(st.decoded)
            self._show_send()
        elif self.decode_box.winfo_manager():
            self.decode_box.pack_forget()
            self.send_box.pack_forget()
        self.pwr_btn.config(fg=theme.RIT_GREEN if st.connected else theme.DIM)
        self.state_lbl.config(text="TX" if st.tx else "RX" if st.tx is not None else "",
                              fg=theme.TX_RED if st.tx else theme.RIT_GREEN)
        self.ptt_btn.config(text="Unkey" if st.tx else "TX")
        self.sm_bar.set(st.sm)
        self.sm_lbl.config(text="-" if st.sm is None else f"{st.sm} dB")
        if st.tx:
            p = "-" if st.power_w is None else f"{st.power_w:.1f} W"
            r = "-" if st.swr is None else f"{st.swr:.2f}"
            self.tx_lbl.config(text=f"{p}\nSWR {r}")
        else:
            self.tx_lbl.config(text="")
        if self.tci:
            self.tci_var.set(self.tci.describe())
        if time.monotonic() >= self.note_until:
            self.msg_var.set(st.message)
        self.after(POLL_MS, self.refresh)
