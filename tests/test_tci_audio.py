import sys
import time
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_tci import Client, Fake, StubLink, wait_for
from qmx_panel import tci_audio as ta
from qmx_panel.iq import IqError
from qmx_panel.tci import TciServer
from qmx_panel.link import RadioLink


def tone(hz, seconds=0.5, rate=48000, amp=0.5):
    t = np.arange(int(rate * seconds)) / rate
    return (amp * np.sin(2 * np.pi * hz * t)).astype(np.float32)


class FakePlayer:
    def __init__(self):
        self.started = self.stopped = False
        self.written = []

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def write(self, x):
        self.written.append(np.asarray(x, dtype=np.float32))

    def queued_frames(self):
        return sum(len(w) for w in self.written) - self.played

    played = 0

    def audio(self):
        return np.concatenate(self.written) if self.written else np.zeros(0, dtype=np.float32)


def tx_frame(samples_left, fmt=ta.FLOAT32, rate=48000, junk=0):
    inter = np.repeat(np.asarray(samples_left, dtype=np.float32), 2)
    return ta.pack_header(rate, fmt, len(inter), ta.TX_AUDIO, 2) + ta.encode(inter, fmt) + b"\x55" * junk


class FormatTests(unittest.TestCase):
    def test_header_round_trip_and_layout(self):
        h = ta.pack_header(12000, ta.INT16, 1024, ta.RX_AUDIO, 2)
        self.assertEqual(len(h), 64)
        p = ta.parse_header(h)
        self.assertEqual((p["rate"], p["format"], p["length"], p["type"], p["channels"]),
                         (12000, 0, 1024, 1, 2))
        self.assertEqual(h[20:24], (1024).to_bytes(4, "little"))      # length at byte 20, type at 24
        self.assertEqual(h[24:28], (1).to_bytes(4, "little"))
        self.assertIsNone(ta.parse_header(b"short"))

    def test_samples_round_trip_in_every_format(self):
        x = np.array([0.0, 0.5, -0.5, 0.999, -0.999, 0.12345], dtype=np.float32)
        for fmt, tol in ((ta.INT16, 1e-4), (ta.INT24, 1e-6), (ta.INT32, 1e-6), (ta.FLOAT32, 0)):
            y = ta.decode(ta.encode(x, fmt), fmt, len(x))
            self.assertLessEqual(float(np.max(np.abs(x - y))), tol + 1e-9, ta.FORMAT_NAMES[fmt])
            self.assertEqual(len(ta.encode(x, fmt)), len(x) * ta.sample_bytes(fmt))

    def test_overrange_is_clipped_and_bad_floats_become_silence(self):
        y = ta.decode(ta.encode(np.array([2.0, -2.0], dtype=np.float32), ta.INT16), ta.INT16, 2)
        self.assertAlmostEqual(float(y[0]), 32767 / 32768, places=4)
        nan = np.array([np.nan, np.inf, 0.25], dtype="<f4").tobytes()
        self.assertEqual(list(ta.decode(nan, ta.FLOAT32, 3)), [0.0, 0.0, 0.25])

    def test_a_short_payload_gives_fewer_samples(self):
        self.assertEqual(len(ta.decode(b"\x00" * 10, ta.FLOAT32, 100)), 2)


class DecimatorTests(unittest.TestCase):
    def amp(self, x):
        return float(np.sqrt(2 * np.mean(x[len(x) // 2:] ** 2)))        # amplitude of a sine, from its rms

    def test_in_band_tone_passes_and_out_of_band_tone_does_not(self):
        for factor, ok_hz, bad_hz in ((4, 1000, 7000), (2, 3000, 16000), (6, 500, 5000)):
            d = ta.Decimator(factor)
            out = d.process(tone(ok_hz, 1.0, amp=0.5))
            self.assertAlmostEqual(self.amp(out), 0.5, delta=0.03, msg=factor)
            d = ta.Decimator(factor)
            self.assertLess(self.amp(d.process(tone(bad_hz, 1.0, amp=0.5))), 0.01, factor)

    def test_output_count_and_block_independence(self):
        x = tone(1000, 0.5) + tone(2500, 0.5, amp=0.2)
        a = ta.Decimator(4).process(x)
        d = ta.Decimator(4)
        b = np.concatenate([d.process(x[i:i + 777]) for i in range(0, len(x), 777)])
        self.assertEqual(len(a), len(x) // 4)
        self.assertEqual(len(b), len(a))
        self.assertLess(float(np.max(np.abs(a - b))), 1e-4)


class ClientStreamTests(unittest.TestCase):
    def test_default_frames_are_2048_samples_of_float32_stereo(self):
        s = ta.ClientStream()
        s.on = True
        frames = s.feed(tone(1000, 4096 / 48000))
        self.assertEqual(len(frames), 4)                     # 1024 mono samples each
        h = ta.parse_header(frames[0])
        self.assertEqual((h["rate"], h["format"], h["length"], h["type"], h["channels"]), (48000, 3, 2048, 1, 2))
        self.assertEqual(len(frames[0]), 64 + 2048 * 4)
        x = ta.decode(frames[0][64:], ta.FLOAT32, 2048)
        self.assertTrue(np.array_equal(x[0::2], x[1::2]))    # left and right alike

    def test_a_partial_frame_waits_for_more(self):
        s = ta.ClientStream()
        s.on = True
        self.assertEqual(s.feed(np.zeros(500, dtype=np.float32)), [])
        self.assertEqual(len(s.feed(np.zeros(600, dtype=np.float32))), 1)

    def test_other_rate_type_and_channels(self):
        s = ta.ClientStream()
        s.on = True
        s.rate, s.fmt, s.channels = 12000, ta.INT16, 1
        s.reset()
        frames = s.feed(tone(1000, 1.0))
        h = ta.parse_header(frames[0])
        self.assertEqual((h["rate"], h["format"], h["length"], h["channels"]), (12000, 0, 512, 1))
        self.assertEqual(len(frames[0]), 64 + 512 * 2)
        self.assertEqual(len(frames), 12000 // 512)
        x = ta.decode(frames[2][64:], ta.INT16, 512)
        self.assertAlmostEqual(float(np.max(np.abs(x))), 0.5, delta=0.03)

    def test_nothing_is_made_while_off(self):
        self.assertEqual(ta.ClientStream().feed(tone(1000, 0.2)), [])


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.audio = ta.TciAudio(FakePlayer)
        self.conn = object()

    def cmd(self, name, *args):
        return self.audio.command(name, list(args), self.conn)

    def test_settings_are_echoed_with_the_value_in_force(self):
        self.assertEqual(self.cmd("audio_samplerate", "12000"), ["audio_samplerate:12000;"])
        self.assertEqual(self.cmd("audio_samplerate", "44100"), ["audio_samplerate:12000;"])   # refused: shows the old one
        self.assertEqual(self.cmd("audio_stream_sample_type", "INT16"), ["audio_stream_sample_type:int16;"])
        self.assertEqual(self.cmd("audio_stream_sample_type", "float64"), ["audio_stream_sample_type:int16;"])
        self.assertEqual(self.cmd("audio_stream_channels", "1"), ["audio_stream_channels:1;"])
        self.assertEqual(self.cmd("audio_stream_channels", "5"), ["audio_stream_channels:1;"])
        self.assertEqual(self.cmd("audio_stream_samples", "256"), ["audio_stream_samples:256;"])
        self.assertEqual(self.cmd("audio_stream_samples", "x"), ["audio_stream_samples:256;"])
        self.assertEqual(self.cmd("tx_stream_audio_buffering", "100"), ["tx_stream_audio_buffering:100;"])
        self.assertEqual(self.cmd("tx_stream_audio_buffering", "9000"), ["tx_stream_audio_buffering:100;"])

    def test_default_sample_counts_follow_the_rate(self):
        self.cmd("audio_samplerate", "8000")
        self.assertEqual(self.cmd("audio_stream_samples"), ["audio_stream_samples:256;"])
        self.cmd("audio_samplerate", "48000")
        self.assertEqual(self.cmd("audio_stream_samples"), ["audio_stream_samples:2048;"])

    def test_start_and_stop(self):
        self.assertFalse(self.audio.wants_rx())
        self.assertEqual(self.cmd("audio_start", "0"), ["audio_start:0;"])
        self.assertTrue(self.audio.wants_rx())
        self.assertEqual(self.audio.epoch, 1)
        self.assertEqual(self.cmd("audio_stop", "0"), ["audio_stop:0;"])
        self.assertFalse(self.audio.wants_rx())

    def test_receive_audio_goes_only_to_clients_that_started(self):
        other = object()
        self.audio.command("audio_start", ["0"], self.conn)
        self.audio.command("audio_samplerate", ["24000"], other)
        self.audio.push_rx(tone(1000, 0.2))
        sends, dones = self.audio.service()
        self.assertTrue(sends)
        self.assertTrue(all(c is self.conn for c, _ in sends))
        self.assertEqual(dones, [])

    def test_no_audio_is_kept_when_nobody_listens(self):
        self.audio.push_rx(tone(1000, 0.2))
        self.assertEqual(self.audio.service(), ([], []))

    def test_a_client_that_left_is_forgotten(self):
        self.audio.command("audio_start", ["0"], self.conn)
        self.audio.client_gone(self.conn)
        self.assertFalse(self.audio.wants_rx())


class TransmitTests(unittest.TestCase):
    def setUp(self):
        self.players = []
        def make():
            p = FakePlayer()
            self.players.append(p)
            return p
        self.level = True
        self.audio = ta.TciAudio(make, auto_level=lambda: self.level)
        self.conn = object()

    def test_the_left_channel_is_played_and_extra_payload_ignored(self):
        self.audio.tx_begin(self.conn)
        left = tone(1500, 1024 / 48000, amp=0.2)
        frame = tx_frame(left, junk=300)                    # JTDX pads its frames
        self.audio.tx_frame(self.conn, frame)
        got = self.players[0].audio()
        self.assertEqual(len(got), 1024)
        scale = float(np.max(np.abs(got))) / 0.2
        self.assertTrue(np.allclose(got / scale, left, atol=1e-3))

    def test_auto_level_makes_the_peak_full_scale_and_keeps_one_gain(self):
        self.audio.tx_begin(self.conn)
        for _ in range(6):
            self.audio.tx_frame(self.conn, tx_frame(tone(1500, 1024 / 48000, amp=0.2)))
        got = self.players[0].audio()
        self.assertAlmostEqual(float(np.max(np.abs(got))), ta.TX_FULL_SCALE, delta=0.01)
        self.assertGreater(float(np.max(np.abs(got[-1024:]))), 0.95)

    def test_auto_level_off_leaves_the_audio_alone(self):
        self.level = False
        self.audio.tx_begin(self.conn)
        self.audio.tx_frame(self.conn, tx_frame(tone(1500, 1024 / 48000, amp=0.2)))
        self.assertAlmostEqual(float(np.max(np.abs(self.players[0].audio()))), 0.2, delta=0.002)

    def test_silence_stays_silent_under_auto_level(self):
        self.audio.tx_begin(self.conn)
        self.audio.tx_frame(self.conn, tx_frame(np.zeros(1024, dtype=np.float32)))
        self.assertEqual(float(np.max(np.abs(self.players[0].audio()))), 0.0)

    def test_other_sample_types_are_understood(self):
        self.level = False
        self.audio.tx_begin(self.conn)
        self.audio.tx_frame(self.conn, tx_frame(tone(1500, 1024 / 48000, amp=0.3), fmt=ta.INT16))
        self.assertAlmostEqual(float(np.max(np.abs(self.players[0].audio()))), 0.3, delta=0.002)

    def test_audio_from_a_client_that_does_not_hold_the_transmitter_is_ignored(self):
        self.audio.tx_begin(self.conn)
        self.audio.tx_frame(object(), tx_frame(tone(1500, 1024 / 48000)))
        self.assertEqual(len(self.players[0].audio()), 0)

    def test_audio_before_keying_and_at_another_rate_is_ignored(self):
        self.audio.tx_frame(self.conn, tx_frame(tone(1500, 1024 / 48000)))
        self.assertEqual(self.players, [])
        self.audio.tx_begin(self.conn)
        self.audio.tx_frame(self.conn, tx_frame(tone(1500, 1024 / 48000), rate=44100))
        self.assertEqual(len(self.players[0].audio()), 0)

    def test_requests_are_made_ahead_and_stop_when_answered(self):
        self.audio.tx_begin(self.conn)
        sends, _ = self.audio.service()
        self.assertEqual(len(sends), ta.CHRONOS_PER_SERVICE)
        h = ta.parse_header(sends[0][1])
        self.assertEqual((h["type"], h["length"], h["channels"], h["rate"], h["format"]),
                         (ta.TX_CHRONO, 2048, 2, 48000, ta.FLOAT32))
        self.assertTrue(all(c is self.conn for c, _ in sends))
        total = len(sends)
        for _ in range(10):
            more, _ = self.audio.service()
            total += len(more)
        want = int((ta.MIN_AHEAD_MS * 48 + ta.CHRONO_FRAMES) / ta.CHRONO_FRAMES) + 1
        self.assertLessEqual(total, want)
        self.assertGreaterEqual(total, want - 2)

    def test_an_answer_makes_room_for_the_next_request(self):
        self.audio.tx_begin(self.conn)
        for _ in range(4):
            self.audio.service()
        while self.audio.service()[0]:
            pass
        self.audio._outstanding = 3 * ta.CHRONO_FRAMES
        self.audio.tx_frame(self.conn, tx_frame(np.zeros(1024, dtype=np.float32)))
        self.assertEqual(self.audio._outstanding, 2 * ta.CHRONO_FRAMES)

    def test_unanswered_requests_are_forgotten(self):
        self.audio.tx_begin(self.conn)
        while self.audio.service()[0]:
            pass
        self.audio._last_chrono -= 1.0
        sends, _ = self.audio.service()
        self.assertTrue(sends)

    def test_the_transmitter_stays_keyed_until_the_audio_has_played(self):
        self.audio.tx_begin(self.conn)
        self.audio.tx_frame(self.conn, tx_frame(tone(1500, 1024 / 48000)))
        done = []
        self.audio.tx_finish(lambda: done.append(1))
        self.assertEqual(self.audio.service()[1], [])        # 1024 frames still queued
        self.assertTrue(self.audio.tx_active())
        self.players[0].played = 1024
        sends, dones = self.audio.service()
        self.assertEqual(sends, [])                          # no more requests while it drains
        for d in dones:
            d()
        self.assertEqual(done, [1])
        self.assertTrue(self.players[0].stopped)
        self.assertFalse(self.audio.tx_active())

    def test_a_stuck_drain_ends_at_the_timeout(self):
        self.audio.tx_begin(self.conn)
        self.audio.tx_frame(self.conn, tx_frame(tone(1500, 1024 / 48000)))
        done = []
        self.audio.tx_finish(lambda: done.append(1))
        deadline, cb = self.audio._drain
        self.audio._drain = (time.monotonic() - 0.01, cb)
        _, dones = self.audio.service()
        for d in dones:
            d()
        self.assertEqual(done, [1])

    def test_finish_without_a_transmission_calls_done_at_once(self):
        done = []
        self.audio.tx_finish(lambda: done.append(1))
        self.assertEqual(done, [1])

    def test_abort_and_client_gone_stop_the_player(self):
        self.audio.tx_begin(self.conn)
        self.audio.client_gone(self.conn)
        self.assertTrue(self.players[0].stopped)
        self.assertFalse(self.audio.tx_active())

    def test_an_output_that_cannot_open_does_not_stop_the_transmission(self):
        def broken():
            raise IqError("no QMX playback device found")
        logged = []
        audio = ta.TciAudio(broken, log=logged.append)
        audio.tx_begin(self.conn)
        audio.tx_frame(self.conn, tx_frame(tone(1500, 1024 / 48000)))     # dropped quietly
        self.assertTrue(audio.tx_active())
        self.assertTrue(any("no transmit audio" in m for m in logged))


class ServerAudioTests(unittest.TestCase):
    def setUp(self):
        self.radio = Fake()
        self.link = RadioLink(lambda: "COM9", factory=self.radio, interval=0.01)
        self.link.start()
        self.assertTrue(wait_for(lambda: self.link.status().freq is not None))
        self.players = []
        def make():
            p = FakePlayer()
            self.players.append(p)
            return p
        self.allowed = True
        self.server = TciServer(self.link, lambda: self.allowed, port=0, tx_player_factory=make)
        self.port = self.server.address[1]

    def tearDown(self):
        self.server.stop()
        self.link.stop()

    def test_receive_audio_reaches_a_client_after_audio_start(self):
        c = Client(self.port)
        c.until("ready;")
        c.send("audio_samplerate:48000;")
        c.until("audio_samplerate:48000;")
        c.send("audio_start:0;")
        c.until("audio_start:0;")
        self.server.audio.push_rx(tone(1000, 0.2))
        h, payload = c.binary(ta.RX_AUDIO)
        self.assertEqual((h["rate"], h["format"], h["length"], h["channels"]), (48000, 3, 2048, 2))
        x = ta.decode(payload, ta.FLOAT32, 2048)
        self.assertAlmostEqual(float(np.max(np.abs(x))), 0.5, delta=0.02)
        c.close()

    def test_no_audio_without_audio_start(self):
        c = Client(self.port)
        c.until("ready;")
        self.server.audio.push_rx(tone(1000, 0.2))
        self.assertFalse(self.server.audio.wants_rx())
        c.send("vfo:0,0,7074000;")
        c.until("vfo:0,0,7074000;")                          # only text arrives
        c.close()

    def test_a_transmission_over_tci(self):
        c = Client(self.port)
        c.until("ready;")
        c.send("trx:0,true,tci;")
        c.until("trx:0,true;")
        self.assertTrue(wait_for(lambda: self.radio.state["TQ"] == "1"))
        h, _ = c.binary(ta.TX_CHRONO)                       # the server asks for audio
        self.assertEqual((h["length"], h["rate"]), (2048, 48000))
        self.assertTrue(wait_for(lambda: self.players and self.players[0].started))
        for _ in range(5):
            c.send_binary(tx_frame(tone(1500, 1024 / 48000, amp=0.1)))
        self.assertTrue(wait_for(lambda: len(self.players[0].audio()) >= 5 * 1024))
        self.assertAlmostEqual(float(np.max(np.abs(self.players[0].audio()))), ta.TX_FULL_SCALE, delta=0.01)
        c.send("trx:0,false;")
        c.until("trx:0,false;")
        self.players[0].played = 10 ** 6                     # the audio has played
        self.assertTrue(wait_for(lambda: self.radio.state["TQ"] == "0"))
        self.assertTrue(self.players[0].stopped)
        c.close()

    def test_no_transmit_audio_without_allow_transmit(self):
        self.allowed = False
        c = Client(self.port)
        c.until("ready;")
        c.send("trx:0,true,tci;")
        c.until("trx:0,false;")
        time.sleep(0.3)
        self.assertEqual(self.radio.state["TQ"], "0")
        self.assertEqual(self.players, [])
        c.send_binary(tx_frame(tone(1500, 1024 / 48000)))    # audio from an unauthorised client goes nowhere
        time.sleep(0.2)
        self.assertEqual(self.players, [])
        c.close()

    def test_the_keying_client_leaving_unkeys_and_stops_the_audio(self):
        c = Client(self.port)
        c.until("ready;")
        c.send("trx:0,true,tci;")
        c.until("trx:0,true;")
        self.assertTrue(wait_for(lambda: self.radio.state["TQ"] == "1" and self.players))
        c.close()
        self.assertTrue(wait_for(lambda: self.radio.state["TQ"] == "0"))
        self.assertTrue(wait_for(lambda: self.players[0].stopped))

    def test_only_listed_commands_reach_the_radio_during_audio(self):
        c = Client(self.port)
        c.until("ready;")
        for cmd in ("audio_start:0;", "audio_samplerate:12000;", "trx:0,true,tci;"):
            c.send(cmd)
        time.sleep(0.4)
        c.send("trx:0,false;")
        time.sleep(0.2)
        self.players[0].played = 10 ** 6
        time.sleep(0.4)
        quiet = ("FA", "FB", "FR", "SP", "MD", "TQ", "SM", "KS", "FW", "PC", "SW", ";", "", "ID", "MMCW|CW passband",
                 "MMCW|CW center", "MMCW|CW offset", "MMCW|CW Keyer|Keyer mode", "MMSSB|Microphone|Gain", "TB", "Q9", "IF", "RR", "RT", "KY")
        sent = [x for x in self.radio.cat_log if x not in quiet and not (x.startswith(("MMPresets|", "MMMessages|")) and "=" not in x)]
        self.assertEqual(sorted(set(sent)), ["RX", "TX"])
        c.close()


if __name__ == "__main__":
    unittest.main()
