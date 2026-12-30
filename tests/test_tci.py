import base64
import os
import socket
import struct
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_qmx import FakeQMX
from qmx_panel import ws
from qmx_panel.link import RadioLink, Status
from qmx_panel.tci import TciCore, TciServer, split_commands


class Fake(FakeQMX):
    def __call__(self):
        return self
    port = baudrate = timeout = write_timeout = dtr = rts = None


class StubLink:
    """Just enough of RadioLink for the protocol tests."""
    def __init__(self):
        self.running = True
        self.st = Status(connected=True, freq=7_074_000, mode=2, tx=False, wpm=20)
        self.calls = []

    def status(self):
        return self.st

    def set_frequency(self, hz):
        self.calls.append(("fa", hz))

    def set_mode(self, code):
        self.calls.append(("md", code))

    def set_tx(self, on):
        self.calls.append(("tx", on))

    def set_wpm(self, wpm):
        self.calls.append(("ks", wpm))


def wait_for(cond, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class Client:
    """A bare WebSocket client."""
    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET / HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += self.sock.recv(1)
        assert b"101" in head.split(b"\r\n")[0]
        assert ws.accept_key(key).encode() in head
        self.buf = b""

    def send(self, text):
        data = text.encode()
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x81, 0x80 | n]) if n < 126 else bytes([0x81, 0x80 | 126]) + struct.pack("!H", n)
        self.sock.sendall(head + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(data)))

    def _need(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send_binary(self, data):
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x82, 0x80 | 126]) + struct.pack("!H", n) if n >= 126 else bytes([0x82, 0x80 | n])
        self.sock.sendall(head + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(data)))

    def read(self):
        """(opcode, text) for a text frame, (opcode, bytes) for a binary one."""
        b0, b1 = self._need(2)
        n = b1 & 0x7F
        if n == 126:
            n = struct.unpack("!H", self._need(2))[0]
        data = self._need(n)
        return b0 & 0x0F, data.decode() if b0 & 0x0F == 1 else data

    def until(self, wanted, limit=80):
        seen = []
        for _ in range(limit):
            op, text = self.read()
            if op != 1:
                continue                                  # binary audio frames are not messages
            seen.append(text)
            if text == wanted:
                return seen
        raise AssertionError(f"{wanted!r} not seen in {seen}")

    def binary(self, kind, limit=400):
        """The next binary frame of this TCI type, as (header dict, payload)."""
        from qmx_panel.tci_audio import parse_header
        for _ in range(limit):
            op, data = self.read()
            if op == 2:
                h = parse_header(data)
                if h and h["type"] == kind:
                    return h, data[64:]
        raise AssertionError(f"no binary frame of type {kind}")

    def close(self):
        self.sock.close()


class WebSocketTests(unittest.TestCase):
    def test_accept_key_from_rfc_6455(self):
        self.assertEqual(ws.accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_frame_lengths(self):
        self.assertEqual(ws.frame(1, b"hi"), b"\x81\x02hi")
        self.assertEqual(ws.frame(1, b"x" * 200)[:4], b"\x81\x7e\x00\xc8")


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.link = StubLink()
        self.allowed = True
        self.log = []
        self.core = TciCore(self.link, lambda: self.allowed, self.log.append)

    def test_split(self):
        self.assertEqual(split_commands("VFO:0,0,7074000;trx:0;;START;"),
                         [("vfo", ["0", "0", "7074000"]), ("trx", ["0"]), ("start", [])])

    def test_burst_follows_the_rules_clients_depend_on(self):
        burst = self.core.init_burst()
        self.assertEqual(burst[0], "protocol:ExpertSDR3,2.0;")
        self.assertEqual(burst[-2:], ["start;", "ready;"])
        self.assertLess(len(burst), 100)
        for m in burst:
            keyword = m.split(":")[0].rstrip(";")
            self.assertEqual(keyword, keyword.lower())
            self.assertEqual(m.count(";"), 1)
            self.assertTrue(m.endswith(";"))
        self.assertIn("vfo:0,0,7074000;", burst)
        self.assertIn("modulation:0,usb;", burst)
        self.assertIn("drive:0,100;", burst)
        self.assertIn("modulations_list:LSB,USB,CW,AM,DIGU,CWR;", burst)

    def test_vfo_set_is_sent_to_the_radio_and_echoed_whole(self):
        self.core.init_burst()
        mine, everyone = self.core.handle("VFO:0,0,14074000;")
        self.assertEqual(self.link.calls, [("fa", 14_074_000)])
        self.assertIn("vfo:0,0,14074000;", everyone)
        self.assertEqual(mine, [])
        # until the radio shows it, the requested value is the one reported
        self.assertEqual(self.core.poll(), [])
        self.link.st = Status(connected=True, freq=14_074_000, mode=2, tx=False, wpm=20)
        self.assertEqual(self.core.poll(), [])

    def test_vfo_read_goes_to_the_asker_only(self):
        mine, everyone = self.core.handle("vfo:0,0;")
        self.assertEqual((mine, everyone), (["vfo:0,0,7074000;"], []))

    def test_channel_b_reads_as_a_and_cannot_be_set(self):
        mine, _ = self.core.handle("vfo:0,1,3573000;")
        self.assertEqual(mine, ["vfo:0,1,7074000;"])
        self.assertEqual(self.link.calls, [])

    def test_out_of_range_frequency_is_not_sent(self):
        mine, everyone = self.core.handle("vfo:0,0,100;vfo:0,0,99999999999;")
        self.assertEqual(self.link.calls, [])
        self.assertIn("vfo:0,0,7074000;", everyone)          # the value in force

    def test_modulation(self):
        _, everyone = self.core.handle("modulation:0,DIGU;")
        self.assertEqual(self.link.calls, [("md", 6)])
        self.assertEqual(everyone, ["modulation:0,digu;"])
        self.core.handle("modulation:0,nfm;")
        self.assertEqual(self.link.calls, [("md", 6)])           # unknown name: nothing sent

    def test_the_radio_changing_is_pushed(self):
        self.core.init_burst()
        self.link.st = Status(connected=True, freq=7_030_000, mode=3, tx=True, wpm=25)
        out = self.core.poll()
        self.assertIn("vfo:0,0,7030000;", out)
        self.assertIn("modulation:0,cw;", out)
        self.assertIn("trx:0,true;", out)
        self.assertIn("cw_keyer_speed:25;", out)
        self.assertEqual(self.core.poll(), [])

    def test_ptt_needs_allow_transmit(self):
        self.allowed = False
        _, everyone = self.core.handle("trx:0,true,tci;", client="a")
        self.assertEqual(self.link.calls, [])
        self.assertEqual(everyone, ["trx:0,false;"])
        self.allowed = True
        self.core.handle("trx:0,true,tci;", client="a")
        self.assertEqual(self.link.calls, [("tx", True)])

    def test_another_client_cannot_unkey_the_holder(self):
        self.core.handle("trx:0,true;", client="a")
        self.link.st = Status(connected=True, freq=7_074_000, mode=2, tx=True, wpm=20)
        self.core.poll()
        _, everyone = self.core.handle("trx:0,false;", client="b")
        self.assertEqual(self.link.calls, [("tx", True)])
        self.assertEqual(everyone, ["trx:0,true;"])
        self.core.handle("trx:0,false;", client="a")
        self.assertEqual(self.link.calls[-1], ("tx", False))

    def test_the_holder_leaving_unkeys(self):
        self.core.handle("trx:0,true;", client="a")
        self.core.client_gone("b")
        self.assertEqual(self.link.calls, [("tx", True)])
        self.core.client_gone("a")
        self.assertEqual(self.link.calls[-1], ("tx", False))

    def test_nothing_is_sent_while_the_link_is_stopped(self):
        self.link.running = False
        _, everyone = self.core.handle("vfo:0,0,14074000;trx:0,true;modulation:0,cw;")
        self.assertEqual(self.link.calls, [])
        self.assertIn("vfo:0,0,7074000;", everyone)           # the value in force

    def test_split_and_unsupported_features_read_off(self):
        self.assertEqual(self.core.handle("split_enable:false;")[1], ["split_enable:0,false;"])
        self.assertEqual(self.core.handle("split_enable:0,true;")[1], ["split_enable:0,false;"])
        self.assertEqual(self.core.handle("rx_nb_enable:0;")[0], ["rx_nb_enable:0,false;"])
        self.assertEqual(self.core.handle("rit_enable:0,true;")[1], ["rit_enable:0,false;"])
        self.assertEqual(self.core.handle("drive:0,40;")[1], ["drive:0,100;"])

    def test_keyer_speed(self):
        _, everyone = self.core.handle("cw_keyer_speed:30;")
        self.assertEqual(self.link.calls, [("ks", 30)])
        self.assertIn("cw_keyer_speed:30;", everyone)
        self.core.handle("cw_keyer_speed:99;")
        self.assertEqual(len(self.link.calls), 1)

    def test_audio_is_ignored_and_logged(self):
        self.assertEqual(self.core.handle("audio_start:0;"), ([], []))
        self.assertTrue(any("audio_start" in m for m in self.log))


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.radio = Fake()
        self.link = RadioLink(lambda: "COM9", factory=self.radio, interval=0.01)
        self.link.start()
        self.assertTrue(wait_for(lambda: self.link.status().freq is not None))
        self.allowed = False
        self.server = TciServer(self.link, lambda: self.allowed, port=0)
        self.port = self.server.address[1]

    def tearDown(self):
        self.server.stop()
        self.link.stop()

    def test_connect_set_frequency_and_see_the_radio_follow(self):
        c = Client(self.port)
        burst = c.until("ready;")
        self.assertEqual(burst[0], "protocol:ExpertSDR3,2.0;")
        self.assertLess(burst.index("start;"), burst.index("ready;"))
        self.assertIn("vfo:0,0,7041910;", burst)
        c.send("vfo:0,0,14074000;")
        c.until("vfo:0,0,14074000;")
        self.assertTrue(wait_for(lambda: self.radio.state["FA"] == "00014074000"))
        c.send("modulation:0,cwr;")
        c.until("modulation:0,cwr;")
        self.assertTrue(wait_for(lambda: self.radio.state["MD"] == "7"))
        c.close()

    def test_a_change_at_the_radio_reaches_every_client(self):
        a, b = Client(self.port), Client(self.port)
        a.until("ready;")
        b.until("ready;")
        self.radio.state["FA"] = "00010136000"
        a.until("vfo:0,0,10136000;")
        b.until("vfo:0,0,10136000;")
        a.close()
        b.close()

    def test_ptt_is_refused_until_allowed_and_unkeys_on_disconnect(self):
        c = Client(self.port)
        c.until("ready;")
        c.send("trx:0,true,tci;")
        c.until("trx:0,false;")
        self.assertEqual(self.radio.state["TQ"], "0")
        self.allowed = True
        c.send("trx:0,true,tci;")
        c.until("trx:0,true;")
        self.assertTrue(wait_for(lambda: self.radio.state["TQ"] == "1"))
        c.close()
        self.assertTrue(wait_for(lambda: self.radio.state["TQ"] == "0"))

    def test_only_listed_commands_reach_the_radio(self):
        c = Client(self.port)
        c.until("ready;")
        for cmd in ("vfo:0,0,14074000;", "modulation:0,usb;", "trx:0,false;", "cw_keyer_speed:22;",
                    "audio_start:0;", "iq_start:0;", "tune:0,true;", "FA14074000;", "Q9 1;"):
            c.send(cmd)
        time.sleep(0.5)
        sent = [x for x in self.radio.cat_log if x not in ("FA", "FB", "FR", "SP", "MD", "TQ", "SM", "KS", "FW", "PC", "SW", ";", "", "ID", "MMCW|CW passband", "MMCW|CW center", "MMCW|CW offset", "MMCW|CW Keyer|Keyer mode", "MMSSB|Microphone|Gain", "TB", "Q9", "IF", "RR", "RT", "KY") and not (x.startswith(("MMPresets|", "MMMessages|")) and "=" not in x)]
        for x in sent:
            self.assertRegex(x, r"^(FA\d{11}|MD[123567]|KS\d{3}|TX|RX)$")
        c.close()

    def test_plain_http_is_refused(self):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=3)
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        self.assertIn(b"400", s.recv(100))
        s.close()


if __name__ == "__main__":
    unittest.main()
