"""The settings the panel keeps on the PC, because the radio cannot hold them:
sound devices, the QMX volume level, the TCI server, the CW macros and SPOT. One JSON file."""
import copy
import json
import os
from pathlib import Path

from .macros import DEFAULT_FIELDS, DEFAULT_MACROS, MACRO_COUNT, MAX_FIELDS

DEFAULT_PATH = Path.home() / ".qmx_panel" / "settings.json"

DEFAULTS = {
    "iq_device": "",                # "" = found automatically
    "tx_device": "",
    "listen_device": "",            # "" = the PC's default output
    "restore_devices": True,
    "qmx_volume": None,             # 0 to 100, None until saved
    "restore_volume": True,
    "tci_enabled": True,
    "tci_bind": "127.0.0.1",
    "tci_port": 50001,
    "auto_level": True,
    "spot": False,                  # click-to-tune finds the CW signal's exact frequency
    "macros": DEFAULT_MACROS,       # MACRO_COUNT [label, text] pairs
    "fields": DEFAULT_FIELDS,       # up to MAX_FIELDS [name, value] pairs
}
DEVICE_KEYS = ("iq_device", "tx_device", "listen_device")


def _fits(key, value):
    want = DEFAULTS[key]
    if key == "qmx_volume":
        return value is None or (type(value) is int and 0 <= value <= 100)
    if key == "tci_port":
        return type(value) is int and 1 <= value <= 65535
    if key in ("macros", "fields"):
        pairs = (isinstance(value, list)
                 and all(isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p) for p in value))
        return pairs and (len(value) == MACRO_COUNT if key == "macros" else len(value) <= MAX_FIELDS)
    return type(value) is type(want)


class Settings:
    """settings["name"] reads; set() changes and saves. A missing or damaged file,
    or a value of the wrong kind, gives the default."""

    def __init__(self, path=DEFAULT_PATH):
        self.path = Path(path) if path else None
        self.values = copy.deepcopy(DEFAULTS)
        self.error = ""
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self.values.update({k: v for k, v in data.items() if k in DEFAULTS and _fits(k, v)})
            except (OSError, ValueError, AttributeError) as e:
                self.error = f"settings could not be read, using the defaults ({e})"

    def __getitem__(self, key):
        return self.values[key]

    def device_at_start(self, key):
        """The saved device for this run, or "" when devices are not to be restored."""
        return self.values[key] if self.values["restore_devices"] else ""

    def set(self, key, value):
        if key not in DEFAULTS or not _fits(key, value):
            raise ValueError(f"{value!r} is not a value for {key}")
        self.values[key] = value
        self.save()

    def save(self):
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.values, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
            self.error = ""
        except OSError as e:
            self.error = f"settings could not be saved ({e})"
