"""python -m qmx_panel [--port COMn] [--cache FILE]

Settings window with two tabs: Terminal (the QMX's own terminal applications)
and Radio (the menus as an outline; double-click a value to set it)."""
import argparse
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from . import theme
from .menu_model import load_tree, save_tree
from .menu_reader import edit_menu, read_menu
from .radio import qmx_ports
from .settings_view import RadioMenuView
from .terminal_view import TerminalView

LOG_DIR = Path.home() / ".qmx_panel" / "last_read"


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

    def read(progress):
        if term.ctl and term.ctl.is_open:
            raise RuntimeError("close the Terminal tab first")
        p = port()
        if not p:
            raise RuntimeError("no QMX serial port found")
        fw, root, ok = read_menu(p, progress=progress, log_dir=LOG_DIR)
        save_tree(args.cache, fw, root)
        if not ok:
            raise RuntimeError("the radio did not return to CAT mode; restart it with its power knob")
        return fw, root

    def edit(path, name, target):
        if term.ctl and term.ctl.is_open:
            raise RuntimeError("close the Terminal tab first")
        p = port()
        if not p:
            raise RuntimeError("no QMX serial port found")
        old, new, back, ok = edit_menu(p, path, name, target, log_dir=LOG_DIR.parent / "last_edit")
        if not ok:
            raise RuntimeError(f"{name} reads {back} but the radio did not return to CAT mode; "
                               "restart it with its power knob")
        return old, new, back

    def save_cache():
        if view.root_node:
            save_tree(args.cache, view.firmware, view.root_node)

    view = RadioMenuView(nb, read_callback=read, edit_callback=edit, saved_callback=save_cache)
    nb.add(view, text="Radio")
    if Path(args.cache).exists():
        fw, root = load_tree(args.cache)
        view.load(root, fw, "(saved from the last read)")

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
