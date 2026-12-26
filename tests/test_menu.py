import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_qmx import FakeQMX
from qmx_panel.menu_model import Node, crawl, load_tree, save_tree
from qmx_panel.menu_reader import read_menu
from qmx_panel.term import TermSession, split_item

FAST = dict(quiet=0.0, wait=0.2)


class Fake(FakeQMX):
    """FakeQMX as a serial.Serial replacement for Cat.open."""
    def __call__(self):
        return self
    port = baudrate = timeout = write_timeout = dtr = rts = None


class MenuTests(unittest.TestCase):
    def test_split_item(self):
        self.assertEqual(split_item("Keyer mode          Iambic A"), ("Keyer mode", "Iambic A"))
        self.assertEqual(split_item("CW Keyer"), ("CW Keyer", None))

    def test_crawl_reads_whole_tree(self):
        f = Fake()
        sess = TermSession(f, **FAST)
        sess.enter()
        self.assertEqual(sess.firmware(), "1_04_010")
        root = crawl(sess)
        truth = json.loads((Path(__file__).parent / "data" / "fake_menu_1_04_010.json").read_text())["root"]
        self.assertEqual([c["name"] for c in truth["children"]], [n.name for n in root.children])
        got = {n.name: n for n in root.children}
        keyer = next(c for c in got["CW"].children if c.name == "CW Keyer")
        self.assertEqual(dict((c.name, c.value) for c in keyer.children)["Keyer mode"], "Ultimatic")
        self.assertEqual([c.name for c in keyer.children][:3], ["Keyer mode", "Keyer swap", "Keyer weight"])
        self.assertEqual(len(got["SSB"].children), 25)             # longer than one screen
        self.assertEqual(got["SSB"].children[-1].name, "PTT to TX delay")
        self.assertEqual(got["Factory reset"].kind, "skipped")

    def test_crawl_reads_a_long_list_that_has_no_bottom_border(self):
        f = Fake()
        f.clip_long_lists = True
        sess = TermSession(f, **FAST)
        sess.enter()
        root = crawl(sess)
        ssb = next(n for n in root.children if n.name == "SSB")
        self.assertEqual(len(ssb.children), 25)
        self.assertEqual(ssb.children[0].name, "Use EQ")
        self.assertTrue(sess.at_main_menu())

    def test_crawl_is_read_only_and_never_enters_locked_groups(self):
        f = Fake()
        sess = TermSession(f, **FAST)
        sess.enter()
        crawl(sess)
        allowed = {b"\x1b[A", b"\x1b[B", b"\r", b"\x11"}
        self.assertTrue(set(f.keys) <= allowed)             # no typed characters
        self.assertEqual(f.edits, [])
        self.assertFalse(f.transmitted)
        for path in f.entered:
            self.assertEqual(path[0], "Configuration")
            self.assertNotIn(path[-1], ("Hardware tests", "Factory reset", "Update firmware"))
        self.assertEqual(f.path, [])
        self.assertTrue(sess.at_main_menu())

    def test_warning_and_experimental_rows_are_listed_but_never_entered(self):
        f = Fake()
        sess = TermSession(f, **FAST)
        sess.enter()
        root = crawl(sess)
        sysc = next(n for n in root.children if n.name == "System config")
        skipped = {c.name for c in sysc.children if c.kind == "skipped"}
        self.assertEqual(skipped, {"Advanced config!", "Experimental"})
        for path in f.entered:
            self.assertFalse(any("Advanced" in n or "Danger" in n or "Experimental" in n for n in path))

    def test_rows_with_an_empty_value_are_items_not_sub_menus(self):
        f = Fake()
        sess = TermSession(f, **FAST)
        sess.enter()
        root = crawl(sess)
        messages = next(n for n in root.children if n.name == "Messages")
        self.assertEqual([(c.name, c.kind) for c in messages.children][:2],
                         [("Message 1", "item"), ("Message 2", "item")])
        for path in f.entered:
            self.assertNotIn("Message 1", path)

    def test_crawl_when_the_lists_start_on_a_remembered_row(self):
        f = Fake()
        f.sel[()] = 1                                        # main menu remembered on Hardware tests
        f.sel[("Configuration",)] = 4                        # Configuration remembered on Presets
        sess = TermSession(f, **FAST)
        sess.enter()
        root = crawl(sess)
        self.assertEqual(root.children[0].name, "Audio")
        self.assertEqual(root.children[1].name, "CW")

    def test_read_menu_restores_radio_and_leaves_terminal(self):
        f = Fake()
        fw, root, ok = read_menu("COM9", factory=f, **FAST)
        self.assertTrue(ok)
        self.assertFalse(f.term)
        self.assertEqual({k: f.state[k] for k in ("FA", "MD", "Q9")}, {"FA": "00007041910", "MD": "3", "Q9": "1"})
        self.assertEqual(fw, "1_04_010")
        self.assertTrue(root.children)

    def test_leave_after_error_deep_in_menu(self):
        f = Fake()
        sess = TermSession(f, **FAST)
        sess.enter()
        sess.key(b"\x1b[B"); sess.key(b"\r")                          # into Hardware tests
        self.assertTrue(sess.leave())
        self.assertFalse(f.term)

    def test_restores_and_leaves_even_when_crawl_fails(self):
        import qmx_panel.menu_reader as mr
        f = Fake()
        real = mr.crawl
        def boom(sess, *a, **k):
            sess.key(b"\x1b[B"); sess.key(b"\r")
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
        save_tree(p, "1_04_010", root)
        fw, back = load_tree(p)
        self.assertEqual(fw, "1_04_010")
        self.assertEqual(back.to_dict(), root.to_dict())


if __name__ == "__main__":
    unittest.main()
