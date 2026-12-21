"""The Terminal tab: the QMX's own terminal applications in a Tk window."""
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import theme
from .term import QUIT, TermError
from .terminal_core import TerminalController, key_to_bytes

WARNING = ("This opens the QMX's terminal applications. CAT stops answering while it is "
           "open, so WSJT-X, Log4OM and TCI pause.\n\n"
           "The Hardware tests transmit and sweep; use a dummy load. Factory reset and "
           "Update firmware are also here. Leaving this tab, closing the window, or two "
           "minutes without a keystroke closes the terminal.\n\nOpen it?")


class TerminalView(ttk.Frame):
    def __init__(self, master, port_getter, **kw):
        super().__init__(master, **kw)
        self.port_getter = port_getter            # () -> COM port name
        self.ctl = None
        mono = theme.pick_family(theme.MONO_FAMILIES, "TkFixedFont")

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=6, pady=6)
        self.open_btn = ttk.Button(bar, text="Open terminal", command=self.open)
        self.open_btn.pack(side="left")
        self.close_btn = ttk.Button(bar, text="Close terminal", command=lambda: self.close())
        self.close_btn.pack(side="left", padx=4)
        self.back_btn = ttk.Button(bar, text="Back (Ctrl-Q)", command=self.back)
        self.back_btn.pack(side="left")
        self.save_btn = ttk.Button(bar, text="Save transcript", command=self.save)
        self.save_btn.pack(side="right")
        self.status = tk.StringVar(value="Terminal closed. CAT is available.")
        ttk.Label(self, textvariable=self.status, style="Warn.TLabel",
                  wraplength=700, justify="left").pack(anchor="w", padx=6)

        self.text = tk.Text(self, width=80, height=24, wrap="none", font=(mono, 12),
                            bg=theme.INSET, fg=theme.TEXT, insertwidth=0, bd=0,
                            highlightthickness=1, highlightbackground=theme.LINE,
                            highlightcolor=theme.ACCENT, cursor="arrow")
        self.text.pack(padx=6, pady=6)
        self.text.bind("<Key>", self.on_key)
        self.text.bind("<Button-1>", lambda e: (self.text.focus_set(), "break")[1])
        for ev in ("<B1-Motion>", "<Double-Button-1>", "<Triple-Button-1>", "<<Paste>>", "<<Cut>>"):
            self.text.bind(ev, lambda e: "break")
        self._tags = set()
        self._sync_buttons()
        self.after(60, self.tick)

    # ---- state
    def _sync_buttons(self):
        up = bool(self.ctl and self.ctl.is_open)
        for b, on in ((self.open_btn, not up), (self.close_btn, up), (self.back_btn, up),
                      (self.save_btn, up)):
            b.state(["!disabled" if on else "disabled"])

    def open(self):
        if self.ctl and self.ctl.is_open:
            return
        port = self.port_getter()
        if not port:
            self.status.set("No QMX serial port found.")
            return
        if not messagebox.askokcancel("Open terminal", WARNING, parent=self):
            return
        self.ctl = TerminalController(port)
        try:
            self.ctl.open()
        except Exception as e:
            self.status.set(f"Could not open: {e}")
            self.ctl = None
        else:
            self.status.set(self.ctl.message + ". CAT is paused.")
            self.text.focus_set()
        self._sync_buttons()

    def close(self, reason=""):
        if self.ctl and self.ctl.is_open:
            self.ctl.close(reason)
            self.status.set(self.ctl.message)
            self.render()
        self._sync_buttons()

    def back(self):
        if self.ctl and self.ctl.is_open and self.ctl.sess.box_count() > 1:
            self.ctl.send_key(QUIT)               # never at the main menu

    def save(self):
        if not (self.ctl and self.ctl.is_open):
            return
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".txt",
                                            initialfile=time.strftime("qmx_terminal_%Y%m%d_%H%M%S.txt"))
        if path:
            self.ctl.save_transcript(path)
            self.status.set(f"Saved {path} and {path}.raw")

    # ---- keys and drawing
    def on_key(self, e):
        if self.ctl and self.ctl.is_open:
            data = key_to_bytes(e.keysym, e.char, ctrl=bool(e.state & 0x4))
            if data:
                ok, why = self.ctl.send_key(data)
                if not ok:
                    self.status.set(why)
        return "break"

    def tick(self):
        if self.ctl and self.ctl.is_open:
            if self.ctl.check_idle():
                self.status.set(self.ctl.message)
                self.render()
                self._sync_buttons()
            elif self.ctl.dirty:
                self.render()
        self.after(60, self.tick)

    def _tag(self, fg, bg, bold, rev):
        def col(name, default):
            if name == "default":
                return default
            return theme.ANSI.get(name, "#" + name if len(name) == 6 else default)
        f, b = col(fg, theme.TEXT), col(bg, theme.INSET)
        if rev:
            f, b = b, f
        name = f"t{f}{b}{int(bold)}"
        if name not in self._tags:
            self.text.tag_configure(name, foreground=f, background=b)
            self._tags.add(name)
        return name

    def render(self):
        rows = self.ctl.runs() if self.ctl else []
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        for y, row in enumerate(rows):
            for data, fg, bg, bold, rev in row:
                self.text.insert("end", data, self._tag(fg, bg, bold, rev))
            if y < len(rows) - 1:
                self.text.insert("end", "\n")
        self.text.configure(state="disabled")
