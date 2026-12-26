"""The QMX menu tree, its cache, and the read-only crawler."""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from . import tx_guard
from .term import DOWN, ENTER, QUIT, UP, TermError, split_item

# Rows the crawler never enters: they transmit, sweep, calibrate or erase.
LOCKED = ("hardware tests", "factory reset", "update firmware")
ACTION_WORDS = ("reset", "calib", "update", "erase", "test", "restore", "default",
                "format", "backup", "delete", "clear", "write", "flash", "load",
                "firmware", "beacon", "sweep", "advanced", "experimental",
                "danger", "caution", "proceed", "do not")
ACTION_CHARS = "!?"                      # warnings and confirmation questions


@dataclass
class Node:
    name: str
    value: Optional[str] = None
    kind: str = "item"                    # group | submenu | item | skipped
    children: List["Node"] = field(default_factory=list)

    def to_dict(self):
        d = {"name": self.name, "value": self.value, "kind": self.kind}
        if self.children or self.kind != "item":
            d["children"] = [c.to_dict() for c in self.children]
        return d

    @classmethod
    def from_dict(cls, d):
        return cls(d["name"], d.get("value"), d.get("kind", "item"),
                   [cls.from_dict(c) for c in d.get("children", [])])

    def walk(self, depth=0):
        yield self, depth
        for c in self.children:
            yield from c.walk(depth + 1)


def save_tree(path, firmware, root):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(
        {"firmware": firmware, "root": root.to_dict()}, indent=1), encoding="utf-8")


def load_tree(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return d.get("firmware"), Node.from_dict(d["root"])



_RATE = re.compile(r"(\d+)\s*(MHz|kHz|Hz)", re.I)
_UNIT = {"mhz": 1_000_000, "khz": 1000, "hz": 1}


def enabled_tune_rates(root):
    """The VFO tune rates the radio has switched on (Configuration, VFO, VFO tune
    rates), in Hz, smallest first. An empty list if the tree does not hold them."""
    rates = set()
    for node, _depth in root.walk():
        if node.name.strip().lower() != "vfo tune rates":
            continue
        for row in node.children:
            m = _RATE.fullmatch(row.name.strip())
            if m and (row.value or "").strip().upper() == "YES":
                rates.add(int(m.group(1)) * _UNIT[m.group(2).lower()])
    return sorted(rates)


def is_denied(name):
    n = name.strip().lower()
    return (n in LOCKED or any(w in n for w in ACTION_WORDS)
            or any(c in n for c in ACTION_CHARS)
            or tx_guard.row_transmits(name) is not None)


# ---- crawling -------------------------------------------------------------
# Sends only Down, Up, Enter (on rows that show no value, which are sub-menus)
# and Ctrl-Q. Never a printable character, so no value can be edited.

MAX_LIST = 60


def _where(sess):
    lv = sess.level()
    return f"innermost menu {lv.title!r}" if lv else "no menu on screen"


def read_items(sess):
    """Every row of the list that is on screen, as (name, value), by stepping
    Down until the first row comes round again (lists wrap). Ends with the
    selection back on the first row it started on. Rows are listed from the
    top of the list when the whole list is visible at the start."""
    lv = sess.level()
    if lv is None or lv.sel is None:
        raise TermError("no selected row; screen not as expected")
    top = lv.rows[0][0] if lv.complete else None
    items = []
    for _ in range(MAX_LIST):
        lv = sess.level()
        if lv is None or lv.sel is None:
            raise TermError("lost the selected row while reading a list")
        name, value = lv.selected()
        if items and name == items[0][0]:
            break
        if value is None and lv.editable:
            value = ""                       # an empty value, which shows no text
        items.append((name, value))
        sess.key(DOWN)
    else:
        raise TermError("list did not wrap after %d rows" % MAX_LIST)
    names = [n for n, _ in items]
    start = names.index(top) if top in names else 0
    return items[start:] + items[:start]


def step_to(sess, items, pos, target):
    """Move the selection from index pos to index target; returns target."""
    n = len(items)
    d = (target - pos) % n
    key, count = (DOWN, d) if d <= n - d else (UP, n - d)
    for _ in range(count):
        sess.key(key)
    lv = sess.level()
    got = lv.selected() if lv else None
    if not got or got[0] != items[target][0]:
        raise TermError(f"selection is {got and got[0]!r}, expected {items[target][0]!r}")
    return target


def _read_box(sess, node, depth, max_depth, progress):
    """node's box is open. Fill node.children, then visit its sub-menus."""
    items = read_items(sess)
    node.children = [Node(name, val, "item" if val is not None else "submenu")
                     for name, val in items]
    if depth == 0:
        for c in node.children:
            c.kind = "group" if c.value is None else "item"
    pos = [name for name, _ in items].index(sess.level().selected()[0])
    for i, child in enumerate(node.children):
        if child.value is not None:
            continue
        if is_denied(child.name):
            child.kind, child.value = "skipped", "(not entered)"
            continue
        if depth + 1 >= max_depth:
            continue
        if progress:
            progress(child.name)
        boxes = sess.box_count()
        pos = step_to(sess, items, pos, i)
        sess.key(ENTER)
        if sess.box_count() != boxes + 1:
            raise TermError(f"Enter on {child.name!r} did not open a menu "
                            f"({sess.box_count()} boxes, expected {boxes + 1}; {_where(sess)})")
        _read_box(sess, child, depth + 1, max_depth, progress)
        sess.key(QUIT)
        if sess.box_count() != boxes:
            raise TermError(f"Ctrl-Q from {child.name!r} did not leave one level "
                            f"({sess.box_count()} boxes, expected {boxes}; {_where(sess)})")
    return node


def crawl(sess, max_depth=4, progress=None):
    """Read the Configuration menu from the terminal main menu."""
    if not sess.at_main_menu():
        raise TermError("not at the main menu")
    items = read_items(sess)
    names = [n for n, _ in items]
    if "Configuration" not in names:
        raise TermError("no Configuration entry in the main menu")
    pos = names.index(sess.level().selected()[0])
    step_to(sess, items, pos, names.index("Configuration"))
    sess.key(ENTER)
    if sess.box_count() != 2:
        raise TermError("Enter on Configuration did not open it")
    root = Node("Configuration", None, "group")
    _read_box(sess, root, 0, max_depth, progress)
    sess.key(QUIT)
    return root
