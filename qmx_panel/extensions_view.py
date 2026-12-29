"""The Extensions tab: settings for what the panel adds to the radio and keeps on
the PC (sound devices, the QMX volume level, the TCI server)."""
import os
import sys
import tkinter as tk
from tkinter import ttk

from . import theme, winvolume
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

        sound = ttk.LabelFrame(self, text="Windows sound", padding=10)
        sound.pack(fill="x", padx=12, pady=(12, 6))
        sound.columnconfigure(1, weight=1)
        self.device_vars, self.device_boxes = {}, {}
        rows = (("iq_device", "I/Q from the radio", AUTOMATIC),
                ("tx_device", "Transmit audio to the radio", AUTOMATIC),
                ("listen_device", "Listen on", PC_DEFAULT))
        for r, (key, text, none) in enumerate(rows):
            ttk.Label(sound, text=text).grid(row=r, column=0, sticky="w", pady=2)
            var = tk.StringVar(value=settings.device_at_start(key) or none)
            box = ttk.Combobox(sound, textvariable=var, state="readonly", width=60, postcommand=self.load_devices)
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

        tci = ttk.LabelFrame(self, text="TCI server (Log4OM, WSJT-X Improved, JTDX)", padding=10)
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
        ttk.Label(self, textvariable=self.msg_var, style="Warn.TLabel").pack(anchor="w", padx=12, pady=6)
        self.load_devices()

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
