import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_qmx import FakeQMX
from qmx_panel.menu_model import Node, crawl, load_tree, save_tree, split_row
from qmx_panel.menu_reader import read_menu
from qmx_panel.term import TermSession

FAST = dict(quiet=0.0, wait=0.2)


class Fake(FakeQMX):
    """FakeQMX as a serial.Serial replacement for Cat.open."""
    def __call__(self):
        return self
    port = baudrate = timeout = write_timeout = dtr = rts = None


class MenuTests(unittest.TestCase):
    def test_split_row(self):
        self.assertEqual(split_row("Keyer mode          Iambic A"), ("Keyer mode", "Iambic A"))
        self.assertEqual(split_row("CW Keyer"), ("CW Keyer", None))

    def test_crawl_reads_whole_tree(self):
        f = Fake()
        sess = TermSession(f, **FAST)
        sess.enter()
        self.assertEqual(sess.firmware(), "1_04_004")
        root = crawl(sess, max_depth=2)
        truth = json.loads(Path("data/menu_sample_1_02_000a.json").read_text())["root"]
        got = {n.name: n for n in root.children}
        self.assertEqual([c["name"] for c in truth["children"]], [n.name for n in root.children])
        cw = got["CW"]
        keyer = next(c for c in cw.children if c.name == "CW Keyer")
        self.assertEqual(dict((c.name, c.value) for c in keyer.children)["Keyer mode"], "Iambic A")
        ssb = got["SSB"]
        self.assertEqual(len(ssb.children), 25)             # longer than one screen
        self.assertEqual(ssb.children[-1].name, "PTT to TX delay")

    def test_crawl_is_read_only_and_never_enters_locked_groups(self):
        f = Fake()
        sess = TermSession(f, **FAST)
        sess.enter()
        crawl(sess, max_depth=2)
        allowed = {b"\x1b[A", b"\x1b[B", b"\r", b"\x11"}
        self.assertTrue(set(f.keys) <= allowed)             # no typed characters
        for path in f.entered:
            self.assertEqual(path[0], "Configuration")
            self.assertNotIn(path[-1], ("Hardware tests", "Factory reset", "Update firmware"))

    def test_read_menu_restores_radio_and_leaves_terminal(self):
        f = Fake()
        fw, root, ok = read_menu("COM9", factory=f, **FAST)
        self.assertTrue(ok)
        self.assertFalse(f.term)
        self.assertEqual(f.state, {"FA": "00007041910", "MD": "3", "Q9": "1"})
        self.assertEqual(fw, "1_04_004")
        self.assertTrue(root.children)

    def test_leave_after_error_deep_in_menu(self):
        f = Fake()
        sess = TermSession(f, **FAST)
        sess.enter()
        sess.key(b"\x1b[B"); sess.key(b"\x1b[B"); sess.key(b"\r")   # into Hardware tests
        sess.key(b"\r")                                              # into its first row (sweep)? no: guarded elsewhere
        self.assertTrue(sess.leave())
        self.assertFalse(f.term)

    def test_restores_and_leaves_even_when_crawl_fails(self):
        import qmx_panel.menu_reader as mr
        f = Fake()
        real = mr.crawl
        def boom(sess, *a, **k):
            sess.key(b"\x1b[B"); sess.key(b"\x1b[B"); sess.key(b"\r")
            raise RuntimeError("screen not as assumed")
        mr.crawl = boom
        try:
            with self.assertRaises(RuntimeError):
                read_menu("COM9", factory=f, **FAST)
        finally:
            mr.crawl = real
        self.assertFalse(f.term)
        self.assertEqual(f.state["FA"], "00007041910")

    def test_cache_roundtrip(self):
        root = Node("Configuration", None, "group", [Node("A", None, "group", [Node("x", "1")])])
        p = Path("/tmp/qmx_cache_test/menu.json")
        save_tree(p, "1_04_004", root)
        fw, back = load_tree(p)
        self.assertEqual(fw, "1_04_004")
        self.assertEqual(back.to_dict(), root.to_dict())


if __name__ == "__main__":
    unittest.main()
