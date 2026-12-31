"""The Qt window: the Radio, Terminal and Extensions tabs. The serial port has
one user at a time: the CAT link stops while the Terminal tab is shown."""
import argparse
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QTabWidget

from ..link import RadioLink
from ..radio import qmx_ports
from ..settings import DEVICE_KEYS, Settings
from ..startup import missing_devices
from ..tci import TciServer, qmx_tx_player
from .extensions import ExtensionsView
from .panel import PanelView
from .style import SHEET, ui
from .terminal import TerminalView

LOG_DIR = Path.home() / ".qmx_panel" / "last_read"


class Window(QMainWindow):
    def __init__(self, args):
        super().__init__()
        self.args = args
        self.closed = False
        self.setWindowTitle("QMX panel")

        def port():
            return args.port or (qmx_ports() or [None])[0]

        cat_log = LOG_DIR.parent / "cat.log"
        cat_log.parent.mkdir(parents=True, exist_ok=True)
        cat_log.write_text("", encoding="utf-8")
        self.link = RadioLink(port, log_path=cat_log)
        self.settings = Settings()
        self.devices = {k: self.settings.device_at_start(k) for k in DEVICE_KEYS}
        self.panel = PanelView(self.link, power_off=self.power_off,
                               listen_device=self.devices["listen_device"], settings=self.settings)
        self.panel.radio.capture.choice = self.devices["iq_device"]

        self.term = TerminalView(port)
        self.ext = ExtensionsView(self.settings, self.apply_device, self.apply_tci)
        tabs = QTabWidget()
        tabs.tabBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)     # arrow keys must not change tabs
        tabs.addTab(self.panel, "Radio")
        tabs.addTab(self.term, "Terminal")
        tabs.addTab(self.ext, "Extensions")
        tabs.currentChanged.connect(self.tab_changed)
        self.setCentralWidget(tabs)
        self.volume = {"connected": False, "tries": 0}
        self.volume_timer = QTimer(self)
        self.volume_timer.timeout.connect(self.watch_volume)
        self.tci_timer = QTimer(self)
        self.tci_timer.timeout.connect(self.show_tci)
        QTimer.singleShot(200, self.at_start)

    def tab_changed(self, _index):
        """Hand the serial port to the tab now shown."""
        shown = self.centralWidget().currentWidget()
        if self.closed:
            return
        if shown is self.term:
            for window in (self.panel.vfo_window, self.panel.filter_win, self.panel.save_win):
                if window is not None:
                    window.close()
            self.panel.radio.leave()
            self.link.stop()
        else:
            self.term.close_terminal("Left the Terminal tab.")
            self.link.start()
        if shown is self.ext:
            self.ext.load_devices()
            self.ext.show_volume()

    def apply_device(self, key, name):
        self.devices[key] = name
        if key == "iq_device":
            self.panel.radio.set_capture_device(name)
        elif key == "listen_device":
            self.panel.radio.set_listen_device(name)

    def apply_tci(self):
        self.args.tci_port = self.args.tci_bind = None  # the choice on the tab replaces the command line
        self.stop_tci()
        self.start_tci()
        self.show_tci()

    def show_tci(self):
        self.ext.tci_lbl.setText(self.panel.tci.describe() if self.panel.tci else self.panel.tci_text)

    def start_tci(self):
        on = self.settings["tci_enabled"] if self.args.tci_port is None else self.args.tci_port != 0
        number = self.args.tci_port or self.settings["tci_port"]
        bind = self.args.tci_bind or self.settings["tci_bind"]
        if not on:
            self.panel.tci_text = "TCI is off"
            return
        try:
            self.panel.tci = TciServer(self.link, lambda: self.panel.tx_ok, number, bind,
                                       tx_player_factory=lambda: qmx_tx_player(self.devices["tx_device"]),
                                       auto_level=lambda: self.settings["auto_level"])
            self.panel.radio.tci = self.panel.tci
        except OSError as e:
            self.panel.tci_text = f"TCI is off: {bind}:{number} could not be opened ({e})"

    def stop_tci(self):
        if self.panel.tci:
            self.panel.tci.stop()
            self.panel.tci = self.panel.radio.tci = None

    def at_start(self):
        if self.closed:
            return
        told = missing_devices(self.settings, self.ext.load_devices())
        if told:
            self.ext.note("\n".join(told))
            self.panel.note("; ".join(told))
        self.start_tci()
        self.show_tci()
        self.tci_timer.start(1000)
        self.tab_changed(None)
        self.volume_timer.start(1000)

    def watch_volume(self):
        """Check the QMX's Windows volume each time the radio connects. Its sound
        device can appear a little after its serial port, so try a few times."""
        connected = self.link.status().connected
        if connected and not self.volume["connected"]:
            self.volume["tries"] = 10
        self.volume["connected"] = connected
        if connected and self.volume["tries"]:
            done, told = self.ext.restore_saved_volume()
            self.volume["tries"] = 0 if done else self.volume["tries"] - 1
            if told and not self.volume["tries"]:
                self.ext.note(told)
                self.panel.note(told)

    def shut_down(self):
        """Stop what uses the radio."""
        if self.closed:
            return
        self.closed = True
        for timer in (self.volume_timer, self.tci_timer, self.term.timer, self.panel.timer, self.panel.panadapter.timer):
            timer.stop()
        self.panel.radio.leave()
        self.stop_tci()
        self.link.stop()
        self.term.close_terminal("Window closed.")

    def power_off(self):
        self.panel.set_allow_tx(False)
        self.stop_tci()
        self.panel.radio.leave()
        if not self.link.power_off():
            QMessageBox.warning(self, "Pwr", "The radio still answers, or did not get the command. "
                                             "Turn it off with its power knob.")
        self.close()

    def closeEvent(self, e):
        self.shut_down()
        super().closeEvent(e)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--tci-port", type=int, help="TCI port for this run (0 turns TCI off)")
    ap.add_argument("--tci-bind", help="address TCI listens on for this run")
    args = ap.parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setFont(ui())
    app.setStyleSheet(SHEET)
    window = Window(args)
    window.show()
    app.exec()
    window.shut_down()
