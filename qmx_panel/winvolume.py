"""The Windows playback volume of the QMX's sound device, through pycaw. Only a
device with QMX in its name is read or changed. Call from the window's thread."""


class VolumeError(Exception):
    pass


def _qmx_endpoints():
    """[(name, endpoint volume)] of the active QMX playback devices."""
    try:
        from pycaw.constants import DEVICE_STATE, EDataFlow
        from pycaw.pycaw import AudioUtilities
    except (ImportError, OSError) as e:
        raise VolumeError("the Windows volume needs the pycaw package: "
                          "py -m pip install -r requirements.txt") from e
    try:
        devices = AudioUtilities.GetAllDevices(EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value)
        found = [(d.FriendlyName, d.EndpointVolume) for d in devices
                 if d.FriendlyName and "qmx" in d.FriendlyName.lower()]
    except Exception as e:                  # COM errors come in several types
        raise VolumeError(f"Windows did not give the sound devices ({e})") from e
    if not found:
        raise VolumeError("no QMX playback device found")
    return found


def get_volume(endpoints=_qmx_endpoints):
    """(percent, muted) of the QMX playback device."""
    _name, vol = endpoints()[0]
    try:
        return round(vol.GetMasterVolumeLevelScalar() * 100), bool(vol.GetMute())
    except Exception as e:
        raise VolumeError(f"the volume could not be read ({e})") from e


def set_volume(percent, endpoints=_qmx_endpoints):
    """Set every QMX playback device to percent and unmute it."""
    if not 0 <= percent <= 100:
        raise VolumeError(f"{percent}% is not a volume")
    for _name, vol in endpoints():
        try:
            vol.SetMasterVolumeLevelScalar(percent / 100, None)
            vol.SetMute(0, None)
        except Exception as e:
            raise VolumeError(f"the volume could not be set ({e})") from e


def restore(percent, endpoints=_qmx_endpoints):
    """Bring the QMX volume to percent. Returns what was done, or "" if it was
    already there."""
    now, muted = get_volume(endpoints)
    if now == percent and not muted:
        return ""
    set_volume(percent, endpoints)
    return f"QMX volume restored to {percent}% (it was {now}%{', muted' if muted else ''})"
