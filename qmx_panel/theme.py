"""The look of rigctl_panel.py (maxibitx), so the QMX panel matches it:
dark navy ground, blue accent, amber and red for warnings and TX."""
from tkinter import font as tkfont
from tkinter import ttk

GROUND = "#131722"
PANEL = "#1D2430"
TILE = "#303947"
TILE_HI = "#3A4556"
LINE = "#424B57"
TEXT = "#F8F9FA"
MUTED = "#8998AE"
DIM = "#5A687F"
ACCENT = "#3F77B3"
ACCENT_INK = "#FFFFFF"
AMBER = "#F4A93B"
INSET = "#0C0C0C"
TRACE = "#8FD3F4"
TX_RED = "#E5484D"
RIT_GREEN = "#7FE0A0"

UI_FAMILIES = ("Liberation Sans Narrow", "IBM Plex Sans Condensed", "Segoe UI", "DejaVu Sans")
MONO_FAMILIES = ("Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Liberation Mono", "Courier New")

ANSI = {"black": INSET, "red": TX_RED, "green": RIT_GREEN, "brown": AMBER,
        "yellow": AMBER, "blue": ACCENT, "magenta": "#C58AF9", "cyan": TRACE,
        "white": TEXT, "default": TEXT}


def pick_family(candidates, fallback):
    have = set(tkfont.families())
    return next((f for f in candidates if f in have), fallback)


def setup_style(root):
    ui = pick_family(UI_FAMILIES, "TkDefaultFont")
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=GROUND, foreground=TEXT, font=(ui, 11),
                bordercolor=LINE, lightcolor=TILE, darkcolor=TILE, troughcolor=PANEL,
                fieldbackground=TILE, insertcolor=TEXT, selectbackground=ACCENT,
                selectforeground=ACCENT_INK)
    s.map(".", foreground=[("disabled", DIM)])
    s.configure("TFrame", background=GROUND)
    s.configure("TLabel", background=GROUND, foreground=TEXT)
    s.configure("TLabelframe", background=GROUND, bordercolor=LINE)
    s.configure("TLabelframe.Label", background=GROUND, foreground=MUTED, font=(ui, 11, "bold"))
    s.configure("Muted.TLabel", foreground=MUTED)
    s.configure("Warn.TLabel", foreground=AMBER, font=(ui, 11, "bold"))
    s.map("TCheckbutton", background=[("disabled", GROUND)], indicatorbackground=[("disabled", PANEL)])
    s.configure("TButton", background=TILE, foreground=TEXT, padding=(10, 6),
                font=(ui, 11, "bold"), borderwidth=1, focusthickness=0)
    s.map("TButton", background=[("active", TILE_HI), ("disabled", PANEL)])
    s.configure("TCombobox", fieldbackground=TILE, background=TILE, foreground=TEXT,
                arrowcolor=TEXT, selectbackground=TILE, selectforeground=TEXT)
    s.map("TCombobox", fieldbackground=[("readonly", TILE)], foreground=[("readonly", TEXT)],
          selectbackground=[("readonly", TILE)], selectforeground=[("readonly", TEXT)])
    win_opts = s.master
    win_opts.option_add("*TCombobox*Listbox.background", PANEL)
    win_opts.option_add("*TCombobox*Listbox.foreground", TEXT)
    win_opts.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    s.configure("On.TButton", background=ACCENT, foreground=ACCENT_INK)
    s.map("On.TButton", background=[("active", ACCENT), ("disabled", PANEL)])
    s.configure("TNotebook", background=GROUND, borderwidth=0)
    s.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(14, 6),
                font=(ui, 11, "bold"))
    s.map("TNotebook.Tab", background=[("selected", ACCENT)],
          foreground=[("disabled", DIM), ("selected", ACCENT_INK)])
    s.configure("Vertical.TScrollbar", background=TILE, troughcolor=INSET, bordercolor=INSET,
                arrowcolor=TEXT, lightcolor=TILE, darkcolor=TILE)
    s.map("Vertical.TScrollbar", background=[("active", TILE_HI)])
    s.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT,
                rowheight=24, borderwidth=0)
    s.configure("Treeview.Heading", background=TILE, foreground=TEXT)
    s.map("Treeview", background=[("selected", ACCENT)])
    return ui
