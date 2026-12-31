"""The Extensions tab: settings for what the panel adds to the radio and keeps on
the PC (sound devices, the QMX volume level, the TCI server, the CW macros)."""
import os
import sys

from PySide6.QtWidgets import QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from .. import macros, winvolume
from ..startup import device_lists, restore_saved_volume
from .panadapter import check
from .style import set_property
from .widgets import Combo, button, label

AUTOMATIC = "Automatic (the QMX)"
PC_DEFAULT = "The PC's default output"


def entry(text, width, changed=None, returned=None):
    e = QLineEdit(text)
    e.setMinimumWidth(width)
    if changed:
        e.textEdited.connect(lambda _t: changed())
    if returned:
        e.returnPressed.connect(returned)
    return e


def note_label(text="", warn=False):
    lbl = label(text, muted=not warn)
    lbl.setWordWrap(True)
    if warn:
        set_property(lbl, "warn", True)
    return lbl


class ExtensionsView(QScrollArea):
    """apply_device(setting, name) and apply_tci() act on a change; the view
    saves it in settings first."""

    def __init__(self, settings, apply_device, apply_tci):
        super().__init__()
        self.settings = settings
        self.apply_device, self.apply_tci = apply_device, apply_tci
        self.setWidgetResizable(True)     # scrolls when the window is too small for it
        self.setFrameShape(QFrame.Shape.NoFrame)
        page = QWidget()
        self.setWidget(page)
        columns = QHBoxLayout(page)
        columns.setContentsMargins(12, 12, 12, 6)
        columns.setSpacing(12)
        left = QVBoxLayout()
        columns.addLayout(left, 1)
        self._build_sound(left)
        self._build_tci(left)
        self.msg_lbl = note_label(settings.error, warn=True)
        left.addWidget(self.msg_lbl)
        left.addStretch(1)
        self._build_macros(columns)
        self.load_devices()

    def _build_sound(self, left):
        box = QGroupBox("Windows sound")
        left.addWidget(box)
        lay = QVBoxLayout(box)
        self.device_boxes = {}
        rows = (("iq_device", "I/Q from the radio", AUTOMATIC),
                ("tx_device", "Transmit audio to the radio", AUTOMATIC),
                ("listen_device", "Listen on", PC_DEFAULT))
        for key, text, none in rows:
            lay.addWidget(label(text))
            combo = Combo([none], opening=self.load_devices)
            combo.setMinimumWidth(240)
            combo.setSizeAdjustPolicy(Combo.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            saved = self.settings.device_at_start(key)
            if saved:
                combo.addItem(saved)
                combo.setCurrentIndex(1)
            combo.textActivated.connect(lambda name, k=key, n=none: self._device_chosen(k, "" if name == n else name))
            lay.addWidget(combo)
            self.device_boxes[key] = (combo, none)
        lay.addSpacing(6)
        for key, text in (("restore_devices", "Restore these devices at startup"),
                          ("restore_volume", "Restore the QMX volume level at startup")):
            lay.addWidget(check(text, self.settings[key], lambda on, k=key: self._save(k, on)))
        self.volume_lbl = note_label("QMX playback volume: -")
        set_property(self.volume_lbl, "muted", False)
        lay.addWidget(self.volume_lbl)
        line = QHBoxLayout()
        lay.addLayout(line)
        line.addWidget(button("Save this level", self.save_volume))
        line.addWidget(button("Read again", self.show_volume))
        line.addStretch(1)
        lay.addWidget(note_label("Only the QMX audio device is changed. Keep it at 100% to transmit."))
        line = QHBoxLayout()
        lay.addLayout(line)
        line.addWidget(button("Open Windows sound settings", self.open_sound_settings))
        line.addStretch(1)

    def _build_tci(self, left):
        box = QGroupBox("TCI server (Log4OM, WSJT-X Improved, JTDX)")
        left.addWidget(box)
        lay = QVBoxLayout(box)
        self.tci_enabled = check("Run the TCI server", self.settings["tci_enabled"], lambda _on: self.tci_changed())
        lay.addWidget(self.tci_enabled)
        line = QHBoxLayout()
        lay.addLayout(line)
        line.addWidget(label("Address"))
        self.bind_entry = entry(self.settings["tci_bind"], 110, returned=self.tci_changed)
        line.addWidget(self.bind_entry, 1)
        line.addWidget(label("Port"))
        self.port_entry = entry(str(self.settings["tci_port"]), 60, returned=self.tci_changed)
        self.port_entry.setMaximumWidth(80)
        line.addWidget(self.port_entry)
        line.addWidget(button("Apply", self.tci_changed))
        lay.addWidget(check("Auto TX audio level (to full scale, as the QMX+ needs)", self.settings["auto_level"],
                            lambda on: self._save("auto_level", on)))
        lay.addWidget(note_label("No password: keep 127.0.0.1 unless another computer must connect."))
        self.tci_lbl = note_label()
        lay.addWidget(self.tci_lbl)

    def _build_macros(self, columns):
        """The ten macro buttons and the fields their texts may use. Each change is saved."""
        side = QVBoxLayout()
        columns.addLayout(side, 1)
        box = QGroupBox("CW macros")
        side.addWidget(box)
        side.addStretch(1)
        grid = QGridLayout(box)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(2, 1)
        for col, text in enumerate(("#", "Button", "Text sent")):
            grid.addWidget(label(text, muted=True), 0, col)
        self.macro_entries = []
        for i, (name, text) in enumerate(self.settings["macros"]):
            grid.addWidget(label(str(i + 1)), i + 1, 0)
            pair = (entry(name, 80, self._save_macros), entry(text, 200, self._save_macros))
            pair[0].setMaximumWidth(100)
            grid.addWidget(pair[0], i + 1, 1)
            grid.addWidget(pair[1], i + 1, 2)
            self.macro_entries.append(pair)
        row = len(self.macro_entries) + 1
        grid.addWidget(note_label("Fields: write {NAME} in a text. A macro with an empty field is not sent."),
                       row, 0, 1, 3)
        fields = QGridLayout()
        grid.addLayout(fields, row + 1, 0, 1, 3)
        saved = self.settings["fields"] + [["", ""]] * macros.MAX_FIELDS
        self.field_entries = []
        for i, (name, value) in enumerate(saved[:macros.MAX_FIELDS]):
            pair = (entry(name, 70, self._save_fields), entry(value, 90, self._save_fields))
            fields.addWidget(pair[0], i // 2, 3 * (i % 2))
            fields.addWidget(pair[1], i // 2, 3 * (i % 2) + 1)
            self.field_entries.append(pair)
        fields.setColumnMinimumWidth(2, 12)

    def _save_macros(self):
        self._save("macros", [[a.text(), b.text()] for a, b in self.macro_entries])

    def _save_fields(self):
        self._save("fields", [[a.text(), b.text()] for a, b in self.field_entries if a.text() or b.text()])

    def note(self, text):
        self.msg_lbl.setText(text)

    def _save(self, key, value):
        self.settings.set(key, value)
        if self.settings.error:
            self.note(self.settings.error)

    # ---- sound devices
    def load_devices(self):
        """Bring the three lists up to date, keeping what is chosen. Returns them."""
        lists = device_lists()
        for key, (combo, none) in self.device_boxes.items():
            chosen = combo.currentText()
            names = [none] + lists[key]
            if chosen not in names:
                names.append(chosen)      # chosen, but not there now
            combo.clear()
            combo.addItems(names)
            combo.setCurrentIndex(names.index(chosen))
        return lists

    def _device_chosen(self, key, name):
        self._save(key, name)
        self.apply_device(key, name)

    # ---- TCI
    def tci_changed(self):
        bind = self.bind_entry.text().strip()
        try:
            port = int(self.port_entry.text())
            if not bind or not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            self.note("TCI needs an address and a port from 1 to 65535")
            return
        self.note("")
        self._save("tci_enabled", self.tci_enabled.isChecked())
        self._save("tci_bind", bind)
        self._save("tci_port", port)
        self.apply_tci()

    # ---- the QMX volume
    def show_volume(self):
        saved = self.settings["qmx_volume"]
        kept = "none saved" if saved is None else f"saved: {saved}%"
        try:
            now, muted = winvolume.get_volume()
        except winvolume.VolumeError:
            self.volume_lbl.setText(f"QMX playback volume: unknown ({kept})")
            return
        self.volume_lbl.setText(f"QMX playback volume: {now}%{' (muted)' if muted else ''}   {kept}")

    def save_volume(self):
        try:
            now, _muted = winvolume.get_volume()
        except winvolume.VolumeError as e:
            self.note(str(e))
            return
        self._save("qmx_volume", now)
        self.show_volume()
        self.note(f"saved: the QMX volume is {now}%")

    def restore_saved_volume(self):
        """Put the saved volume back if asked to. Returns (done, what to tell the
        user); done is False when it is worth trying again."""
        result = restore_saved_volume(self.settings)
        self.show_volume()
        return result

    def open_sound_settings(self):
        if sys.platform != "win32":
            self.note("Windows sound settings are on Windows only")
            return
        try:
            os.startfile("ms-settings:sound")
        except OSError as e:
            self.note(f"Windows did not open the sound settings ({e})")
