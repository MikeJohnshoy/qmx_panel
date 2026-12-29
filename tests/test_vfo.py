import unittest

from test_link import Fake, started, wait_for      # tests/ is on sys.path through discover
from qmx_panel.tci import TciCore


class VfoTests(unittest.TestCase):
    def setUp(self):
        self.f = Fake()
        self.link = started(self.f)
        self.addCleanup(self.link.stop)
        self.assertTrue(wait_for(lambda: self.link.status().vfo == "A" and self.link.status().vfo_b))

    def status(self):
        return self.link.status()

    def test_the_dial_is_the_receive_vfo(self):
        self.assertEqual((self.status().freq, self.status().vfo_b), (7_041_910, 7_100_000))
        self.link.set_vfo("B")
        self.assertTrue(wait_for(lambda: self.status().vfo == "B" and self.status().freq == 7_100_000))
        self.link.set_frequency(7_110_000)
        self.assertTrue(wait_for(lambda: self.f.state["FB"] == "00007110000"))
        self.assertEqual(self.f.state["FA"], "00007041910")

    def test_a_switch_and_a_tune_sent_together_go_to_the_new_vfo(self):
        self.link.set_vfo("B")
        self.link.set_frequency(14_030_000)
        self.assertTrue(wait_for(lambda: self.f.state["FB"] == "00014030000"))
        self.assertEqual(self.f.state["FA"], "00007041910")

    def test_split_receives_on_a(self):
        self.link.set_vfo("S")
        self.assertTrue(wait_for(lambda: self.status().vfo == "S"))
        self.assertEqual(self.status().freq, 7_041_910)
        self.link.set_frequency(7_020_000)
        self.assertTrue(wait_for(lambda: self.f.state["FA"] == "00007020000"))
        self.assertEqual(self.f.state["FB"], "00007100000")

    def test_copy_and_swap(self):
        self.link.copy_vfo("A")
        self.assertTrue(wait_for(lambda: self.f.state["FB"] == "00007041910"))
        self.link.set_vfo_frequency("B", 7_050_000)
        self.assertTrue(wait_for(lambda: self.status().vfo_b == 7_050_000))
        self.link.swap_vfos()
        self.assertTrue(wait_for(lambda: (self.f.state["FA"], self.f.state["FB"]) == ("00007050000", "00007041910")))
        self.link.copy_vfo("B")
        self.assertTrue(wait_for(lambda: self.f.state["FA"] == "00007041910"))

    def test_bad_requests_are_refused(self):
        for call in (lambda: self.link.set_vfo("C"), lambda: self.link.copy_vfo("S"),
                     lambda: self.link.set_vfo_frequency("S", 7_000_000),
                     lambda: self.link.set_vfo_frequency("B", 5)):
            with self.assertRaises(ValueError):
                call()

    def test_tci_clients_are_told_about_split_and_the_transmit_frequency(self):
        core = TciCore(self.link, lambda: False)
        self.assertIn("split_enable:0,false;", core.init_burst())
        self.link.set_vfo("S")
        self.assertTrue(wait_for(lambda: self.status().vfo == "S"))
        sent = core.poll()
        self.assertIn("split_enable:0,true;", sent)
        self.assertIn("vfo:0,1,7100000;", sent)
        self.assertEqual(core.handle("vfo:0,1;")[0], ["vfo:0,1,7100000;"])
        self.assertEqual(core.handle("vfo:0,0;")[0], ["vfo:0,0,7041910;"])
        self.assertEqual(core.handle("split_enable:0,false;")[1], ["split_enable:0,true;"])
        self.link.set_vfo("A")
        self.assertTrue(wait_for(lambda: self.status().vfo == "A"))
        sent = core.poll()
        self.assertIn("split_enable:0,false;", sent)
        self.assertIn("vfo:0,1,7041910;", sent)


if __name__ == "__main__":
    unittest.main()
