"""What is done with the saved settings at startup, with no screen code: the sound
devices to use and the QMX's Windows volume."""
from . import winvolume
from .audio_out import output_devices
from .iq import IqError, _sounddevice, device_label, find_outputs, inputs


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


def restore_saved_volume(settings):
    """Put the saved volume back if asked to. Returns (done, what to tell the
    user); done is False when it is worth trying again."""
    saved = settings["qmx_volume"]
    if saved is None or not settings["restore_volume"]:
        return True, ""
    try:
        return True, winvolume.restore(saved)
    except winvolume.VolumeError as e:
        return False, str(e)
