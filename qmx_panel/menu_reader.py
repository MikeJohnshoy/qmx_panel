"""Read the radio's menus. CAT is unavailable while the terminal is open; the
radio's frequency, mode and I/Q setting are saved first and restored afterwards."""
import serial

from .menu_model import crawl
from .radio import Cat, RadioState
from .term import TermSession


def read_menu(port, factory=serial.Serial, max_depth=2, progress=None, **term_kw):
    """Returns (firmware, root, restored_ok)."""
    cat = Cat.open(port, factory)
    sess = TermSession(cat.ser, **term_kw)
    state = RadioState(None, None, None)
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
            if ok:
                cat.restore_state(state)
            cat.close()
    return fw, root, ok
