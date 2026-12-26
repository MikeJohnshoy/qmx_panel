"""Set one value in the radio's menus through the terminal.

On the QMX a row with a value is edited where it stands: with the row selected,
Right and Left step the value (a list cycles; a number moves by that row's own
step) and the radio redraws only the value. Nothing but Up, Down, Enter (on
sub-menus), Left, Right and Ctrl-Q is sent; no character is ever typed.
"""
import re

from . import menu_model
from .term import DOWN, ENTER, LEFT, QUIT, RIGHT, TermError

EDIT_QUIET = 0.2            # seconds of silence that end one step of a value
MAX_STEPS = 400             # presses allowed for one number
MAX_CHOICES = 40            # presses allowed to cycle one list

# Never edited from the panel: settings that protect the hardware, calibrate
# it, or that this program itself depends on (the USB serial and I/Q setup).
DENIED_GROUPS = ("Protection", "Band config.", "CAT config", "GPS & Ser. ports",
                 "Advanced config!", "Experimental", "Messages")
DENIED_ROWS = ("tcxo frequency", "tcxo cal error", "band limits", "band version",
               "iq mode", "set time", "real time clock")
DENIED_WORDS = ("dtr", "ptt")            # lines that can key the transmitter


def edit_denied(path, name):
    """Reason string if this row may not be edited from the panel, else None.
    path: group names from Configuration down to the list holding the row."""
    if menu_model.is_denied(name):
        return "it is an action or calibration row"
    for g in path:
        if g in DENIED_GROUPS or menu_model.is_denied(g):
            return f"{g!r} is protected: use the Terminal tab or the radio itself"
    n = name.strip().lower()
    if n in DENIED_ROWS or any(w in n for w in DENIED_WORDS):
        return "it protects the hardware or the USB link: use the Terminal tab or the radio itself"
    return None


# ---- values
_NUM = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*[A-Za-z%/]*\s*$")


def number(text):
    m = _NUM.match(text or "")
    return float(m.group(1)) if m else None


def same(a, b):
    na, nb = number(a), number(b)
    if na is not None and nb is not None:
        return na == nb
    return (a or "").strip().lower() == (b or "").strip().lower()


# ---- moving about
def select(sess, name):
    """Down until the row called name is selected."""
    for _ in range(menu_model.MAX_LIST):
        lv = sess.level()
        if lv is None or lv.sel is None:
            raise TermError("no selected row; screen not as expected")
        if lv.selected()[0] == name:
            return lv
        sess.key(DOWN)
    raise TermError(f"no row {name!r} in {sess.level().title!r}")


def goto(sess, path):
    """From the main menu, open Configuration and then each group in path."""
    if not sess.at_main_menu():
        raise TermError("not at the main menu")
    for depth, name in enumerate(["Configuration"] + list(path)):
        if depth and menu_model.is_denied(name):
            raise TermError(f"will not open {name!r}")
        boxes = sess.box_count()
        lv = select(sess, name)
        if lv.editable:
            raise TermError(f"{name!r} is a value, not a menu")
        sess.key(ENTER)
        if sess.box_count() != boxes + 1:
            raise TermError(f"Enter on {name!r} did not open a menu")


def _value(sess, name):
    lv = sess.level()
    got = lv.selected() if lv else None
    if not got or got[0] != name or not lv.editable:
        raise TermError(f"{name!r} is not the selected value row")
    return got[1] or ""


def _press(sess, key, name):
    """One Left or Right; returns the value now shown. The radio redraws only
    the value, so wait for it, and ask again before saying nothing changed."""
    before = _value(sess, name)
    sess.key(key, quiet=EDIT_QUIET)
    now = _value(sess, name)
    for _ in range(2):
        if now != before:
            break
        sess.pump(EDIT_QUIET)
        now = _value(sess, name)
    return now


def _set_list(sess, name, target, seen):
    start = _value(sess, name)
    for _ in range(MAX_CHOICES):
        if same(_value(sess, name), target):
            return
        v = _press(sess, RIGHT, name)
        seen.append(v)
        if same(v, start):
            raise TermError(f"{target!r} is not one of the values this row offers: "
                            + ", ".join(dict.fromkeys(seen)))
    raise TermError("the list did not come round after %d presses" % MAX_CHOICES)


def _set_number(sess, name, target, seen):
    want = number(target)
    cur = number(_value(sess, name))
    if cur == want:
        return
    up = None                               # the key that raises the value
    for _ in range(MAX_STEPS):
        if up is None:
            key = RIGHT
        else:
            key = up if want > cur else (LEFT if up == RIGHT else RIGHT)
        new = number(_press(sess, key, name))
        seen.append(new)
        if new is None or new == cur:
            raise TermError(f"the value stopped changing at {cur:g}")
        if up is None:
            up = RIGHT if new > cur else LEFT
        if new == want:
            return
        if (cur < want < new) or (new < want < cur):
            _press(sess, LEFT if key == RIGHT else RIGHT, name)    # step back
            raise TermError(f"{target} falls between {cur:g} and {new:g}: this row moves "
                            f"in steps of {abs(new - cur):g}")
        cur = new
    raise TermError(f"{target} not reached in {MAX_STEPS} presses")


def _set(sess, name, target, seen):
    if number(target) is not None and number(_value(sess, name)) is not None:
        _set_number(sess, name, target, seen)
    else:
        _set_list(sess, name, target, seen)


def edit_value(sess, name, target):
    """The list holding the row is open. Select the row and step it to target.
    Returns (old, new). If it cannot be reached, the old value is put back."""
    lv = select(sess, name)
    if not lv.editable:
        raise TermError(f"{name!r} has no value to edit")
    old = _value(sess, name)
    if not old.strip():
        raise TermError(f"{name!r} is a text entry; edit it in the Terminal tab")
    seen = [old]
    try:
        _set(sess, name, target, seen)
    except TermError as e:
        problem = str(e)
    else:
        return old, _value(sess, name)
    try:
        _set(sess, name, old, [])
    except TermError as e2:
        raise TermError(f"{problem}; and putting {old!r} back failed: {e2}. "
                        "Check the value on the radio.") from None
    raise TermError(f"{problem} (the radio is back on {old})")
