"""python -m qmx_panel [--port COMn] [--tci-port N] [--tci-bind ADDRESS]

Three tabs: Radio (the radio's front panel), Terminal (the QMX's own terminal
applications, where all its settings are) and Extensions (settings the radio
cannot hold, kept on the PC). The serial port has one user at a time: the CAT
link stops while the Terminal tab is shown. A TCI server (default port 50001,
this computer only) lets Log4OM, WSJT-X Improved and JTDX read and set the
frequency and mode and key the transmitter. --tci-port and --tci-bind override
the saved TCI settings for one run; --tci-port 0 turns TCI off."""
import argparse
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from . import theme
from .extensions_view import ExtensionsView, missing_devices
from .link import RadioLink
from .panel_view import PanelView
from .radio import qmx_ports
from .settings import DEVICE_KEYS, Settings
from .tci import TciServer, qmx_tx_player
from .terminal_view import TerminalView

LOG_DIR = Path.home() / ".qmx_panel" / "last_read"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--tci-port", type=int,
                    help="TCI port for this run (0 turns TCI off)")
    ap.add_argument("--tci-bind", help="address TCI listens on for this run")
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
    settings = Settings()
    devices = {k: settings.device_at_start(k) for k in DEVICE_KEYS}     # this run's choices
    panel = PanelView(nb, link, power_off=lambda: power_off(), listen_device=devices["listen_device"],
                      settings=settings)
    panel.panadapter.capture.choice = devices["iq_device"]
    nb.add(panel, text="Radio")

    def start_tci():
        """(Re)start the TCI server as the settings say."""
        if panel.tci:
            panel.tci.stop()
            panel.tci = panel.panadapter.tci = None
        on = settings["tci_enabled"] if args.tci_port is None else args.tci_port != 0
        number = args.tci_port or settings["tci_port"]
        bind = args.tci_bind or settings["tci_bind"]
        if not on:
            panel.tci_var.set("TCI is off")
        else:
            try:
                panel.tci = TciServer(link, lambda: panel.tx_ok, number, bind,
                                      tx_player_factory=lambda: qmx_tx_player(devices["tx_device"]),
                                      auto_level=lambda: settings["auto_level"])
                panel.panadapter.tci = panel.tci
            except OSError as e:
                panel.tci_var.set(f"TCI is off: {bind}:{number} could not be opened ({e})")

    def apply_device(key, name):
        devices[key] = name
        if key == "iq_device":
            panel.panadapter.set_capture_device(name)
        elif key == "listen_device":
            panel.panadapter.set_listen_device(name)

    def apply_tci():
        args.tci_port = args.tci_bind = None        # the choice on the tab replaces the command line
        start_tci()

    term = TerminalView(nb, port)
    nb.add(term, text="Terminal")
    ext = ExtensionsView(nb, settings, apply_device, apply_tci)
    nb.add(ext, text="Extensions")
    start_tci()

    def tab_changed(_e):
        if nb.select() == str(term):
            panel.panadapter.leave()
            link.stop()
        else:
            term.close("Left the Terminal tab.")
            link.start()
        if nb.select() == str(ext):
            ext.load_devices()
            ext.show_volume()
    nb.bind("<<NotebookTabChanged>>", tab_changed)

    def shut_down():
        """Stop what uses the radio, then close the window."""
        panel.panadapter.leave()
        if panel.tci:
            panel.tci.stop()
            panel.tci = panel.panadapter.tci = None
        link.stop()
        term.close("Window closed.")
        win.destroy()

    def power_off():
        panel.allow_tx.set(False)
        panel._allow_changed()
        if panel.tci:
            panel.tci.stop()
            panel.tci = panel.panadapter.tci = None
        panel.panadapter.leave()
        if not link.power_off():
            messagebox.showwarning("Pwr", "The radio still answers, or did not get the command. "
                                   "Turn it off with its power knob.", parent=win)
        shut_down()
    win.protocol("WM_DELETE_WINDOW", shut_down)

    def show_tci():
        ext.tci_var.set(panel.tci.describe() if panel.tci else panel.tci_var.get())
        win.after(1000, show_tci)

    volume = {"connected": False, "tries": 0}

    def watch_volume():
        """Check the QMX's Windows volume each time the radio connects. Its sound
        device can appear a little after its serial port, so try a few times."""
        connected = link.status().connected
        if connected and not volume["connected"]:
            volume["tries"] = 10
        volume["connected"] = connected
        if connected and volume["tries"]:
            done, told = ext.restore_saved_volume()
            volume["tries"] = 0 if done else volume["tries"] - 1
            if told and not volume["tries"]:
                ext.note(told)
                panel.note(told)
        win.after(1000, watch_volume)

    def at_start():
        told = missing_devices(settings, ext.load_devices())
        if told:
            ext.note("\n".join(told))
            panel.note("; ".join(told))
        tab_changed(None)
        show_tci()
        watch_volume()
    win.after(200, at_start)
    win.mainloop()


if __name__ == "__main__":
    main()
