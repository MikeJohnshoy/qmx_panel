"""The window that opens on a double-click of a VFO: go to a frequency, or load or
save one of the radio's frequency presets, for that VFO."""
import tkinter as tk
from tkinter import messagebox, ttk

from . import theme
from .bands import format_frequency, parse_frequency


def preset_text(n, hz):
    what = "..." if hz is None else "(empty)" if hz == 0 else format_frequency(hz)
    return f"{n:2d}  {what}"


class VfoWindow(tk.Toplevel):
    def __init__(self, panel, vfo):
        super().__init__(panel)
        self.panel, self.link, self.vfo = panel, panel.link, vfo
        self.rows = None                     # the preset lines now in the list
        self.title(f"VFO {vfo}")
        self.configure(bg=theme.GROUND, padx=12, pady=10)
        self.transient(panel.winfo_toplevel())
        self.resizable(False, False)
        mono = theme.pick_family(theme.MONO_FAMILIES, "TkFixedFont")

        ttk.Label(self, text=f"VFO {vfo}", font=(mono, 14, "bold")).pack(anchor="w")
        line = ttk.Frame(self)
        line.pack(fill="x", pady=(6, 0))
        ttk.Label(line, text="Go to", style="Muted.TLabel").pack(side="left", padx=(0, 6))
        self.goto_var = tk.StringVar()
        self.entry = ttk.Entry(line, textvariable=self.goto_var, width=12, font=(mono, 13))
        self.entry.pack(side="left")
        self.entry.bind("<Return>", lambda _e: self.go_to())
        ttk.Button(line, text="Set", width=5, command=self.go_to).pack(side="left", padx=4)
        ttk.Label(line, text="kHz or MHz", style="Muted.TLabel").pack(side="left")

        ttk.Label(self, text="Presets (double-click to load)",
                  style="Muted.TLabel").pack(anchor="w", pady=(10, 2))
        self.listbox = tk.Listbox(self, height=16, font=(mono, 12), exportselection=False,
                                  activestyle="none", bg=theme.PANEL, fg=theme.TEXT,
                                  selectbackground=theme.ACCENT, selectforeground=theme.ACCENT_INK,
                                  highlightthickness=0, borderwidth=0)
        self.listbox.pack(fill="x")
        self.listbox.bind("<Double-Button-1>", lambda _e: self.load())
        self.listbox.bind("<Return>", lambda _e: self.load())

        buttons = ttk.Frame(self)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Load", width=6, command=self.load).pack(side="left")
        ttk.Button(buttons, text=f"Save VFO {vfo} here", command=self.save).pack(side="left", padx=4)
        ttk.Button(buttons, text="Close", width=6, command=self.close).pack(side="right")
        self.message = ttk.Label(self, text="", style="Muted.TLabel", wraplength=300)
        self.message.pack(anchor="w", pady=(6, 0))

        self.bind("<Escape>", self._escape)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.show(self.link.status())
        self.link.read_memories()
        self._place(panel.vfo_disp[vfo])
        self.after(50, self._focus)

    def _place(self, over):
        """Open beside the VFO's display, not over it."""
        self.update_idletasks()
        x = over.winfo_rootx() + over.winfo_width() + 12
        y = over.winfo_rooty()
        x = min(x, max(0, self.winfo_screenwidth() - self.winfo_reqwidth() - 8))
        y = min(y, max(0, self.winfo_screenheight() - self.winfo_reqheight() - 80))
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _focus(self):
        if self.winfo_exists():
            self.entry.focus_force()

    def show(self, st):
        """Bring the preset list up to date."""
        rows = [preset_text(n, hz) for n, hz in enumerate(st.presets, 1)]
        if rows == self.rows:
            return
        self.rows = rows
        chosen, top = self.listbox.curselection(), self.listbox.yview()[0]
        self.listbox.delete(0, "end")
        self.listbox.insert("end", *rows)
        if chosen:
            self.listbox.selection_set(chosen[0])
            self.listbox.activate(chosen[0])
        self.listbox.yview_moveto(top)

    def say(self, text):
        self.message.config(text=text)

    def _chosen(self):
        chosen = self.listbox.curselection()
        return chosen[0] if chosen else None

    def go_to(self):
        try:
            hz = parse_frequency(self.goto_var.get())
        except ValueError as e:
            self.say(f"Not a frequency: {e}")
            return
        self._tune(hz)

    def load(self):
        n = self._chosen()
        hz = None if n is None else self.link.status().presets[n]
        if not hz:
            self.say("Choose a preset that holds a frequency.")
            return
        self._tune(hz)

    def _tune(self, hz):
        problem = self.panel._tune(hz, self.vfo)
        if problem:
            self.say(problem)                # stay open so it can be corrected
        else:
            self.close()

    def save(self):
        n = self._chosen()
        hz = self.panel._shown(self.vfo)
        if n is None or hz is None:
            self.say("Choose the preset to save to.")
            return
        old = self.link.status().presets[n]
        replacing = f", replacing {format_frequency(old)}" if old else ""
        if not messagebox.askyesno("Save preset", f"Save {format_frequency(hz)} to preset {n + 1} "
                                   f"in the radio{replacing}?", parent=self):
            return
        try:
            self.link.save_preset(n + 1, hz)
        except ValueError as e:
            self.say(str(e))

    def _escape(self, _e=None):
        self.link.stop_cw()                  # Escape stops CW from any of the panel's windows
        self.close()

    def close(self):
        if self.panel.vfo_window is self:
            self.panel.vfo_window = None
        self.destroy()
