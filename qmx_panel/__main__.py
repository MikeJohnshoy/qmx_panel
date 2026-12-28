"""python -m qmx_panel [--port COMn] [--cache FILE]

Three tabs: Panel (frequency, band, mode, transmit state), Terminal (the QMX's
own terminal applications) and Radio (the menus as an outline; double-click a
value to set it; greyed out until --radio-tab). Only one tab uses the serial port at a time: the Panel's CAT
link runs while its tab is shown and is stopped when another tab is chosen. A TCI
server (default port 50001, this computer only) lets Log4OM, WSJT-X Improved and
JTDX read and set the frequency and mode and key the transmitter."""
import argparse
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from . import theme
from .menu_model import enabled_tune_rates, load_tree, save_tree
from .link import RadioLink
from .menu_reader import edit_menu, read_menu
from .panel_view import PanelView
from .radio import qmx_ports
from .settings_view import RadioMenuView
from .tci import DEFAULT_PORT, TciServer
from .terminal_view import TerminalView

LOG_DIR = Path.home() / ".qmx_panel" / "last_read"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--tci-port", type=int, default=DEFAULT_PORT,
                    help="TCI port for Log4OM, WSJT-X Improved and JTDX (0 turns TCI off)")
    ap.add_argument("--tci-bind", default="127.0.0.1",
                    help="address TCI listens on (this computer only, unless you change it)")
    ap.add_argument("--radio-tab", action="store_true",
                    help="turn on the Radio tab, which is not finished and is greyed out otherwise")
    ap.add_argument("--cache", default=str(Path.home() / ".qmx_panel" / "menu.json"))
    args = ap.parse_args()

    def port():
        return args.port or (qmx_ports() or [None])[0]

    win = tk.Tk()
    win.title("QMX panel")
    win.configure(bg=theme.GROUND)
    theme.setup_style(win)
    nb = ttk.Notebook(win)
    nb.pack(fill="both", expand=True)

    cat_log = LOG_DIR.parent / "cat.log"
    cat_log.parent.mkdir(parents=True, exist_ok=True)
    cat_log.write_text("", encoding="utf-8")
    link = RadioLink(port, log_path=cat_log)
    panel = PanelView(nb, link)
    nb.add(panel, text="Panel")

    if args.tci_port:
        try:
            panel.tci = TciServer(link, lambda: panel.tx_ok, args.tci_port, args.tci_bind,
                                  auto_level=lambda: panel.tx_auto_level)
            panel.panadapter.tci = panel.tci
        except OSError as e:
            panel.tci_var.set(f"TCI is off: port {args.tci_port} could not be opened ({e})")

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
    nb.add(view, text="Radio", state="normal" if args.radio_tab else "disabled")
    if Path(args.cache).exists():
        fw, root = load_tree(args.cache)
        view.load(root, fw, "(saved from the last read)")

    def tab_changed(_e):
        if nb.select() == str(panel):
            if Path(args.cache).exists():
                try:
                    panel.set_steps(enabled_tune_rates(load_tree(args.cache)[1]))
                except (OSError, ValueError, KeyError):
                    pass
            link.start()
        else:
            panel.panadapter.leave()
            link.stop()
        if nb.select() != str(term):
            term.close("Left the Terminal tab.")
    nb.bind("<<NotebookTabChanged>>", tab_changed)

    def on_close():
        panel.panadapter.leave()
        if panel.tci:
            panel.tci.stop()
        link.stop()
        term.close("Window closed.")
        win.destroy()
    win.protocol("WM_DELETE_WINDOW", on_close)
    win.after(200, lambda: tab_changed(None))
    win.mainloop()


if __name__ == "__main__":
    main()
