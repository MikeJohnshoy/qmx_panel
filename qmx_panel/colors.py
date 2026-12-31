"""The panel's colors: a dark navy ground, blue accent, amber and red for
warnings and TX. They match rigctl_panel.py (maxibitx)."""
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

# the radio's terminal colors
ANSI = {"black": INSET, "red": TX_RED, "green": RIT_GREEN, "brown": AMBER,
        "yellow": AMBER, "blue": ACCENT, "magenta": "#C58AF9", "cyan": TRACE,
        "white": TEXT, "default": TEXT}
