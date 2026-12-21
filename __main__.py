"""python -m qmx_panel [--port COMn] [--cache FILE]

Settings window with two tabs: Terminal (the QMX's own terminal applications)
and Radio (the menus as an outline; experimental)."""
import argparse
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from . import theme
from .menu_model import load_tree, save_tree
from .menu_reader import read_menu
from .radio import qmx_ports
from .settings_view import RadioMenuView
from .terminal_view import TerminalView

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "menu_sample_1_02_000a.json"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--cache", default=str(Path.home() / ".qmx_panel" / "menu.json"))
    args = ap.parse_args()

    def port():
        return args.port or (qmx_ports() or [None])[0]

    win = tk.Tk()
    win.title("QMX panel: settings")
    win.configure(bg=theme.GROUND)
    theme.setup_style(win)
    nb = ttk.Notebook(win)
    nb.pack(fill="both", expand=True)

    term = TerminalView(nb, port)
    nb.add(term, text="Terminal")

    def read():
        if term.ctl and term.ctl.is_open:
            raise RuntimeError("close the Terminal tab first")
        p = port()
        if not p:
            raise RuntimeError("no QMX serial port found")
        fw, root, ok = read_menu(p)
        if not ok:
            raise RuntimeError("the radio did not return to CAT mode; restart it with its power knob")
        save_tree(args.cache, fw, root)
        return fw, root

    view = RadioMenuView(nb, read_callback=read)
    nb.add(view, text="Radio")
    src, note = ((Path(args.cache), "(cached)") if Path(args.cache).exists()
                 else (SAMPLE, "(sample from the manual)"))
    fw, root = load_tree(src)
    view.load(root, fw, note)

    def tab_changed(_e):
        if nb.select() != str(term):
            term.close("Left the Terminal tab.")
    nb.bind("<<NotebookTabChanged>>", tab_changed)

    def on_close():
        term.close("Window closed.")
        win.destroy()
    win.protocol("WM_DELETE_WINDOW", on_close)
    win.mainloop()


if __name__ == "__main__":
    main()
