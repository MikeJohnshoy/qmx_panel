"""The Extensions tab: settings for what the panel adds to the radio and keeps on
the PC (sound devices, the QMX volume level, the TCI server, the CW macros)."""
import os
import sys
import tkinter as tk
from tkinter import ttk

from . import macros, theme, winvolume
from .audio_out import default_output, output_devices
from .iq import IqError, _sounddevice, device_label, find_outputs, inputs

AUTOMATIC = "Automatic (the QMX)"
PC_DEFAULT = "The PC's default output"


def device_lists(sd=None):
    """{setting: [device names]} for the three sound choices; a list is empty
    when the sound system or the radio is not there."""
    try:
        sd = sd or _sounddevice()
    except IqError:
        return {"iq_device": [], "tx_device": [], "listen_device": []}

    def listed(fn):
        try:
            return fn()
        except (IqError, OSError, ValueError):
            return []
    return {"iq_device": listed(lambda: [label for _i, label in inputs(sd)]),
            "tx_device": listed(lambda: [device_label(sd, i) for i in find_outputs(sd)]),
            "listen_device": listed(lambda: [name for _i, name in output_devices(sd)])}


def missing_devices(settings, lists):
    """A sentence for each saved device that is to be restored and is not there."""
    names = {"iq_device": "I/Q input", "tx_device": "transmit audio output", "listen_device": "Listen output"}
    return [f"the saved {names[k]} \"{settings.device_at_start(k)}\" is not there: using the default"
            for k in names
            if settings.device_at_start(k) and settings.device_at_start(k) not in lists[k]]


class ExtensionsView(ttk.Frame):
    """apply_device(setting, name) and apply_tci() act on a change; the view
    saves it in settings first."""

    def __init__(self, master, settings, apply_device, apply_tci, **kw):
        super().__init__(master, **kw)
        self.settings = settings
        self.apply_device, self.apply_tci = apply_device, apply_tci

        left = ttk.Frame(self)
        left.pack(side="left", anchor="n", fill="y")
        self._build_macros()
        sound = ttk.LabelFrame(left, text="Windows sound", padding=10)
        sound.pack(fill="x", padx=12, pady=(12, 6))
        sound.columnconfigure(1, weight=1)
        self.device_vars, self.device_boxes = {}, {}
        rows = (("iq_device", "I/Q from the radio", AUTOMATIC),
                ("tx_device", "Transmit audio to the radio", AUTOMATIC),
                ("listen_device", "Listen on", PC_DEFAULT))
        for r, (key, text, none) in enumerate(rows):
            ttk.Label(sound, text=text).grid(row=r, column=0, sticky="w", pady=2)
            var = tk.StringVar(value=settings.device_at_start(key) or none)
            box = ttk.Combobox(sound, textvariable=var, state="readonly", width=44, postcommand=self.load_devices)
            box.grid(row=r, column=1, sticky="w", padx=8)
            box.bind("<<ComboboxSelected>>", lambda _e, k=key, n=none: self._device_chosen(k, n))
            self.device_vars[key], self.device_boxes[key] = var, (box, none)

        self.restore_devices = tk.BooleanVar(value=settings["restore_devices"])
        ttk.Checkbutton(sound, text="Restore these devices at startup", variable=self.restore_devices,
                        command=lambda: self._save("restore_devices", self.restore_devices.get())
                        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 2))
        self.restore_volume = tk.BooleanVar(value=settings["restore_volume"])
        ttk.Checkbutton(sound, text="Restore the QMX volume level at startup", variable=self.restore_volume,
                        command=lambda: self._save("restore_volume", self.restore_volume.get())
                        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=2)
        vol = ttk.Frame(sound)
        vol.grid(row=5, column=0, columnspan=2, sticky="w", pady=4)
        self.volume_var = tk.StringVar(value="QMX playback volume: -")
        ttk.Label(vol, textvariable=self.volume_var).pack(side="left")
        ttk.Button(vol, text="Save this level", command=self.save_volume).pack(side="left", padx=10)
        ttk.Button(vol, text="Read again", command=self.show_volume).pack(side="left")
        ttk.Label(sound, text="Only the QMX audio device is changed. Keep it at 100% to transmit.",
                  style="Muted.TLabel").grid(row=6, column=0, columnspan=2, sticky="w")
        ttk.Button(sound, text="Open Windows sound settings", command=self.open_sound_settings
                   ).grid(row=7, column=0, sticky="w", pady=(8, 0))

        tci = ttk.LabelFrame(left, text="TCI server (Log4OM, WSJT-X Improved, JTDX)", padding=10)
        tci.pack(fill="x", padx=12, pady=6)
        self.tci_enabled = tk.BooleanVar(value=settings["tci_enabled"])
        ttk.Checkbutton(tci, text="Run the TCI server", variable=self.tci_enabled,
                        command=self.tci_changed).grid(row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(tci, text="Address").grid(row=1, column=0, sticky="w", pady=4)
        self.bind_var = tk.StringVar(value=settings["tci_bind"])
        self.port_var = tk.StringVar(value=str(settings["tci_port"]))
        a = ttk.Entry(tci, textvariable=self.bind_var, width=18)
        a.grid(row=1, column=1, sticky="w", padx=8)
        ttk.Label(tci, text="Port").grid(row=1, column=2, sticky="w")
        p = ttk.Entry(tci, textvariable=self.port_var, width=8)
        p.grid(row=1, column=3, sticky="w", padx=8)
        for entry in (a, p):
            entry.bind("<Return>", lambda _e: self.tci_changed())
        ttk.Button(tci, text="Apply", command=self.tci_changed).grid(row=1, column=4, padx=4)
        self.auto_level = tk.BooleanVar(value=settings["auto_level"])
        ttk.Checkbutton(tci, text="Auto TX audio level (TCI transmit audio to full scale, as the QMX+ needs)",
                        variable=self.auto_level,
                        command=lambda: self._save("auto_level", self.auto_level.get())
                        ).grid(row=2, column=0, columnspan=5, sticky="w", pady=2)
        ttk.Label(tci, text="No password: keep 127.0.0.1 unless another computer must connect.",
                  style="Muted.TLabel").grid(row=3, column=0, columnspan=5, sticky="w")
        self.tci_var = tk.StringVar()
        ttk.Label(tci, textvariable=self.tci_var, style="Muted.TLabel").grid(row=4, column=0, columnspan=5,
                                                                            sticky="w", pady=(6, 0))

        self.msg_var = tk.StringVar(value=settings.error)
        ttk.Label(left, textvariable=self.msg_var, style="Warn.TLabel", wraplength=600).pack(anchor="w", padx=12, pady=6)
        self.load_devices()

    def _build_macros(self):
        """The ten macro buttons and the fields their texts may use. Each change is saved."""
        box = ttk.LabelFrame(self, text="CW macros", padding=10)
        box.pack(side="left", anchor="n", fill="x", expand=True, padx=(0, 12), pady=(12, 6))
        box.columnconfigure(2, weight=1)
        for c, text in enumerate(("#", "Button", "Text sent")):
            ttk.Label(box, text=text, style="Muted.TLabel").grid(row=0, column=c, sticky="w", padx=4)
        self.macro_vars = []
        for i, (label, text) in enumerate(self.settings["macros"]):
            ttk.Label(box, text=str(i + 1)).grid(row=i + 1, column=0, sticky="w", padx=4)
            pair = (tk.StringVar(value=label), tk.StringVar(value=text))
            ttk.Entry(box, textvariable=pair[0], width=10).grid(row=i + 1, column=1, padx=4, pady=1)
            ttk.Entry(box, textvariable=pair[1], width=34).grid(row=i + 1, column=2, padx=4, pady=1, sticky="ew")
            self.macro_vars.append(pair)
        ttk.Label(box, text="Fields: write {NAME} in a text. A macro with an empty field is not sent.",
                  style="Muted.TLabel", wraplength=420).grid(row=12, column=0, columnspan=3, sticky="w", pady=(10, 4))
        fields = ttk.Frame(box)
        fields.grid(row=13, column=0, columnspan=3, sticky="w")
        saved = self.settings["fields"] + [["", ""]] * macros.MAX_FIELDS
        self.field_vars = []
        for i, (name, value) in enumerate(saved[:macros.MAX_FIELDS]):
            pair = (tk.StringVar(value=name), tk.StringVar(value=value))
            ttk.Entry(fields, textvariable=pair[0], width=10).grid(row=i // 2, column=2 * (i % 2), padx=(0, 4), pady=1)
            ttk.Entry(fields, textvariable=pair[1], width=14).grid(row=i // 2, column=2 * (i % 2) + 1,
                                                                   padx=(0, 16), pady=1)
            self.field_vars.append(pair)
        for var in [v for pair in self.macro_vars for v in pair]:
            var.trace_add("write", lambda *_a: self._save_macros())
        for var in [v for pair in self.field_vars for v in pair]:
            var.trace_add("write", lambda *_a: self._save_fields())

    def _save_macros(self):
        self.settings.set("macros", [[a.get(), b.get()] for a, b in self.macro_vars])

    def _save_fields(self):
        self.settings.set("fields", [[a.get(), b.get()] for a, b in self.field_vars if a.get() or b.get()])

    def note(self, text):
        self.msg_var.set(text)

    def _save(self, key, value):
        self.settings.set(key, value)
        if self.settings.error:
            self.note(self.settings.error)

    def load_devices(self):
        lists = device_lists()
        for key, (box, none) in self.device_boxes.items():
            box.config(values=[none] + lists[key])
        return lists

    def _device_chosen(self, key, none):
        name = self.device_vars[key].get()
        name = "" if name == none else name
        self._save(key, name)
        self.apply_device(key, name)

    def tci_changed(self):
        bind = self.bind_var.get().strip()
        try:
            port = int(self.port_var.get())
            if not bind or not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            self.note("TCI needs an address and a port from 1 to 65535")
            return
        self.note("")
        self._save("tci_enabled", self.tci_enabled.get())
        self._save("tci_bind", bind)
        self._save("tci_port", port)
        self.apply_tci()

    # ---- the QMX volume
    def show_volume(self):
        saved = self.settings["qmx_volume"]
        kept = "none saved" if saved is None else f"saved: {saved}%"
        try:
            now, muted = winvolume.get_volume()
        except winvolume.VolumeError as e:
            self.volume_var.set(f"QMX playback volume: unknown ({kept})")
            return str(e)
        self.volume_var.set(f"QMX playback volume: {now}%{' (muted)' if muted else ''}   {kept}")
        return ""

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
        done, told = True, ""
        saved = self.settings["qmx_volume"]
        if saved is not None and self.settings["restore_volume"]:
            try:
                told = winvolume.restore(saved)
            except winvolume.VolumeError as e:
                done, told = False, str(e)
        self.show_volume()
        return done, told

    def open_sound_settings(self):
        if sys.platform != "win32":
            self.note("Windows sound settings are on Windows only")
            return
        try:
            os.startfile("ms-settings:sound")
        except OSError as e:
            self.note(f"Windows did not open the sound settings ({e})")
