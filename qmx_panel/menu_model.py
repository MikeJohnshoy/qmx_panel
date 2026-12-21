"""The QMX menu tree, its cache, and the read-only crawler."""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from .term import DOWN, ENTER, UP, TermError, clean_row

# Never entered, whatever the radio shows: they transmit, sweep or erase.
LOCKED = ("hardware tests", "factory reset", "update firmware")


@dataclass
class Node:
    name: str
    value: Optional[str] = None
    kind: str = "item"                    # group | submenu | item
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


def split_row(text):
    parts = re.split(r"\s{2,}", clean_row(text), maxsplit=1)
    return parts[0], (parts[1].strip() if len(parts) > 1 else None)


def is_locked(name):
    return name.strip().lower() in LOCKED


# ---- crawling -------------------------------------------------------------

def _current(sess):
    h = sess.highlighted()
    return h[1] if h else None


def walk_list(sess, limit=80):
    """Names and values of every row of the menu on screen, using Up/Down only."""
    seen = {sess.snapshot()}
    for _ in range(limit):                         # go to the top
        sess.key(UP)
        snap = sess.snapshot()
        if snap in seen:
            break
        seen.add(snap)
    rows, first, prev = [], sess.snapshot(), None
    for _ in range(limit):
        cur = _current(sess)
        if cur is None:
            raise TermError("no highlighted row; screen format not as assumed")
        rows.append(split_row(cur))
        prev = sess.snapshot()
        sess.key(DOWN)
        snap = sess.snapshot()
        if snap == prev or snap == first:
            break
    return rows


def goto(sess, name, limit=80):
    """Put the highlight on the row called name (Up to the top, then Down)."""
    for _ in range(limit):
        prev = sess.snapshot()
        sess.key(UP)
        if sess.snapshot() == prev:
            break
    for _ in range(limit):
        cur = _current(sess)
        if cur and split_row(cur)[0] == name:
            return
        prev = sess.snapshot()
        sess.key(DOWN)
        if sess.snapshot() == prev:
            break
    raise TermError(f"row {name!r} not found")


def to_main(sess):
    """Back to the main terminal menu one Ctrl-Q at a time, checking the screen;
    no Ctrl-Q is ever sent at the main menu."""
    if not sess.back_to_main():
        raise TermError("could not get back to the main menu")


def open_path(sess, path):
    to_main(sess)
    for name in path:
        goto(sess, name)
        sess.key(ENTER)


def _read_level(sess, node, path, depth, max_depth, progress):
    node.children = [Node(n, v, "item" if v is not None else "submenu")
                     for n, v in walk_list(sess)]
    if depth >= max_depth:
        return
    for child in node.children:
        if child.kind != "submenu" or is_locked(child.name):
            continue
        if progress:
            progress(child.name)
        sub = path + [child.name]
        open_path(sess, sub)
        _read_level(sess, child, sub, depth + 1, max_depth, progress)


def crawl(sess, max_depth=2, progress=None):
    """Read the Configuration menu. Sends only Up, Down, Enter (on the
    Configuration entry, on groups and on rows with no value, i.e. sub-menus)
    and Ctrl-Q. Locked groups are listed, never entered.
    max_depth 1 = groups and their items; 2 also enters sub-menus."""
    open_path(sess, ["Configuration"])
    root = Node("Configuration", None, "group")
    root.children = [Node(n, None, "group") for n, _ in walk_list(sess)]
    for grp in root.children:
        if is_locked(grp.name):
            continue
        if progress:
            progress(grp.name)
        path = ["Configuration", grp.name]
        open_path(sess, path)
        _read_level(sess, grp, path, 1, max_depth, progress)
    to_main(sess)
    return root
