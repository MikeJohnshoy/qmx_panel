"""python -m qmx_panel [--port COMn] [--cache FILE]

Opens the Settings > Radio window. Shows the cached menu (or the bundled sample
from manual 1_02_000a) and can read the real menus from the radio."""
import argparse
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from .menu_model import load_tree, save_tree
from .menu_reader import read_menu
from .radio import qmx_ports
from .settings_view import RadioMenuView

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "menu_sample_1_02_000a.json"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--cache", default=str(Path.home() / ".qmx_panel" / "menu.json"))
    args = ap.parse_args()

    def read():
        port = args.port or (qmx_ports() or [None])[0]
        if not port:
            raise RuntimeError("no QMX serial port found")
        fw, root, ok = read_menu(port)
        if not ok:
            raise RuntimeError("the radio did not return to CAT mode; "
                               "restart it with its power knob")
        save_tree(args.cache, fw, root)
        return fw, root

    win = tk.Tk()
    win.title("QMX settings")
    win.geometry("560x640")
    nb = ttk.Notebook(win)
    nb.pack(fill="both", expand=True)
    view = RadioMenuView(nb, read_callback=read)
    nb.add(view, text="Radio")
    src, note = (Path(args.cache), "(cached)") if Path(args.cache).exists() else (SAMPLE, "(sample from the manual)")
    fw, root = load_tree(src)
    view.load(root, fw, note)
    win.mainloop()


if __name__ == "__main__":
    main()
