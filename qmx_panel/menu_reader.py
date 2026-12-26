"""Read the radio's menus. CAT is unavailable while the terminal is open; the
radio's frequency, mode and I/Q setting are saved first and restored afterwards."""
from pathlib import Path

import serial

from . import menu_edit
from .menu_model import crawl
from .radio import Cat, RadioState
from .term import TermError, TermSession

KEY_NAMES = {b"\x1b[A": "UP", b"\x1b[B": "DOWN", b"\x1b[C": "RIGHT", b"\x1b[D": "LEFT",
             b"\r": "ENTER", b"\x11": "CTRL-Q"}


def write_log(sess, log_dir, root=None):
    """screens.txt (the screen after every key), raw.bin and tree.json."""
    d = Path(log_dir)
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "screens.txt", "w", encoding="utf-8") as f:
        for key, lines in sess.log:
            f.write(f"===== after {KEY_NAMES.get(key, key)}\n" + "\n".join(lines) + "\n")
    (d / "raw.bin").write_bytes(bytes(sess.raw))
    if root is not None:
        import json
        (d / "tree.json").write_text(json.dumps(root.to_dict(), indent=1), encoding="utf-8")


def read_menu(port, factory=serial.Serial, max_depth=4, progress=None,
              log_dir=None, **term_kw):
    """Returns (firmware, root, restored_ok). With log_dir, the screens seen are
    saved there even when the read fails."""
    cat = Cat.open(port, factory)
    sess = TermSession(cat.ser, **term_kw)
    state = RadioState(None, None, None)
    root = fw = None
    try:
        live = sess.probe()                       # before any CAT query
        if not live:
            state = cat.save_state()
        sess.enter(live)
        fw = sess.firmware()
        root = crawl(sess, max_depth, progress)
    finally:
        ok = False
        try:
            ok = sess.leave()
        finally:
            if log_dir:
                write_log(sess, log_dir, root)
            if ok:
                cat.restore_state(state)
            cat.close()
    return fw, root, ok


def edit_menu(port, path, name, target, factory=serial.Serial, log_dir=None, **term_kw):
    """Set one value. path: group names from Configuration down to the list
    holding the row. Returns (old, shown_after_edit, read_back, restored_ok);
    read_back is the value after leaving the list and opening it again."""
    why = menu_edit.edit_denied(path, name)
    if why:
        raise PermissionError(f"{name!r} is not edited from the panel: {why}")
    cat = Cat.open(port, factory)
    sess = TermSession(cat.ser, **term_kw)
    state = RadioState(None, None, None)
    out = None
    try:
        live = sess.probe()
        if not live:
            state = cat.save_state()
        sess.enter(live)
        menu_edit.goto(sess, path)
        old, new = menu_edit.edit_value(sess, name, target)
        if not sess.back_to_main():
            raise TermError("could not get back to the main menu after the edit")
        menu_edit.goto(sess, path)
        lv = menu_edit.select(sess, name)
        out = (old, new, lv.selected()[1] or "")
    finally:
        ok = False
        try:
            ok = sess.leave()
        finally:
            if log_dir:
                write_log(sess, log_dir)
            if ok:
                cat.restore_state(state)
            cat.close()
    return out + (ok,)
