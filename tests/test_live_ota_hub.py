"""Stream hub: fan-out, shared encoders, caps, idle stop, remote budget, tokens."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from typing import Iterator, List
from unittest.mock import patch

from projectionist.live_channels.sources import source_for_channel
from projectionist.live_ota.antenna import is_home_address
from projectionist.live_ota.hub import (
    TS_PACKET,
    DeviceBusy,
    HttpSourceReader,
    NoSignal,
    NoSignalError,
    RemoteLimit,
    StreamHub,
    StreamNotFound,
    StreamNotReady,
    StreamsBusy,
    TunerOffline,
    TunerCandidate,
    TunersBusy,
    encoder_args,
    QUALITIES,
)


class FakeReader:
    def __init__(self, url: str) -> None:
        self.url = url
        self.closed = False

    def chunks(self) -> Iterator[bytes]:
        return iter(())

    def close(self) -> None:
        self.closed = True


class FakeEncoder:
    def __init__(self, args: List[str], out_dir: Path) -> None:
        self.args = args
        self.out_dir = out_dir
        self.written = b""
        self.running = True
        (out_dir / "index.m3u8").write_text("#EXTM3U\n#EXTINF:2,\nseg000000.m4s\n")
        (out_dir / "init.mp4").write_bytes(b"init")
        (out_dir / "seg000000.m4s").write_bytes(b"seg")

    def write(self, data: bytes) -> None:
        self.written += data

    def alive(self) -> bool:
        return self.running

    def stop(self) -> None:
        self.running = False

    def stderr_tail(self) -> List[str]:
        return []


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def cand(tuner: str = "t1", slots: int = 2, signal=None) -> TunerCandidate:
    return TunerCandidate(tuner, slots, "6.1", f"http://192.0.2.1:5004/auto/v6.1?{tuner}", signal)


class HubTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.readers: List[FakeReader] = []
        self.encoders: List[FakeEncoder] = []
        self.busy_urls: set = set()
        self.dead_urls: set = set()

        def open_source(url: str) -> FakeReader:
            if url in self.busy_urls:
                raise DeviceBusy("805")
            if url in self.dead_urls:
                raise NoSignal("807 No Video Data")
            reader = FakeReader(url)
            self.readers.append(reader)
            return reader

        def spawn(args, out_dir):
            enc = FakeEncoder(args, out_dir)
            self.encoders.append(enc)
            return enc

        self.hub = StreamHub(
            Path(self.tmp.name),
            open_source=open_source,
            spawn_encoder=spawn,
            clock=self.clock,
            sleep=lambda s: None,
            start_threads=False,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_second_viewer_shares_read_and_encoder(self) -> None:
        a = self.hub.tune("ota:6-1-a", [cand()], user_id="u1")
        b = self.hub.tune("ota:6-1-a", [cand()], user_id="u2")
        self.assertFalse(a.joined_existing)
        self.assertTrue(b.joined_existing)
        self.assertEqual(a.stream_id, b.stream_id)
        self.assertNotEqual(a.token, b.token)
        self.assertEqual(len(self.readers), 1)
        self.assertEqual(len(self.encoders), 1)

    def test_new_quality_adds_encoder_on_same_read(self) -> None:
        self.hub.tune("ota:6-1-a", [cand()], user_id="u1", quality="high")
        self.hub.tune("ota:6-1-a", [cand()], user_id="u2", quality="low")
        self.assertEqual(len(self.readers), 1)
        self.assertEqual(self.hub.encoder_count(), 2)

    def test_encoder_cap_returns_streams_busy_with_on_now(self) -> None:
        self.hub.limits.max_encoders = 1
        self.hub.tune("ota:6-1-a", [cand()], user_id="u1")
        with self.assertRaises(StreamsBusy) as ctx:
            self.hub.tune("ota:10-1-b", [cand()], user_id="u2")
        self.assertEqual(ctx.exception.on_now, ["ota:6-1-a"])
        with self.assertRaises(StreamsBusy):
            self.hub.tune("ota:6-1-a", [cand()], user_id="u3", quality="low")

    def test_watching_counts_viewers_per_channel_on(self) -> None:
        self.hub.tune("ota:6-1-a", [cand()], user_id="u1")
        self.hub.tune("ota:6-1-a", [cand()], user_id="u2")
        self.hub.tune("ota:10-1-b", [cand()], user_id="u3")
        self.assertEqual(self.hub.watching_counts(), {"ota:6-1-a": 2, "ota:10-1-b": 1})

    def test_tuner_slots_and_805_retry(self) -> None:
        self.hub.limits.max_encoders = 8
        self.hub.tune("ota:a", [cand(slots=1)], user_id="u1")
        with self.assertRaises(TunersBusy):
            self.hub.tune("ota:b", [cand(slots=1)], user_id="u1")
        busy = cand("t2", slots=2)
        self.busy_urls.add(busy.url)
        with self.assertRaises(TunersBusy):
            self.hub.tune("ota:c", [busy], user_id="u1")

    def _race(self, first_error: Exception | None = None) -> tuple[list, list]:
        """Two tunes of one channel overlap while the device has one free tuner."""
        entered, release = threading.Event(), threading.Event()
        opened: List[str] = []

        def open_source(url: str) -> FakeReader:
            opened.append(url)
            if len(opened) == 1:
                entered.set()
                release.wait(5)
                if first_error is not None:
                    raise first_error
            elif not release.is_set():
                raise DeviceBusy("805")
            return FakeReader(url)

        self.hub._open_source = open_source
        results: list = []

        def tune(user: str) -> None:
            try:
                results.append(self.hub.tune("ota:a", [cand()], user_id=user))
            except Exception as error:  # noqa: BLE001
                results.append(error)

        threads = [threading.Thread(target=tune, args=(user,)) for user in ("u1", "u2")]
        threads[0].start()
        self.assertTrue(entered.wait(5))
        threads[1].start()
        threads[1].join(0.3)  # time to reach the device, if it is going to
        release.set()
        for thread in threads:
            thread.join(5)
        return results, opened

    def test_overlapping_tunes_of_one_channel_share_one_tuner(self) -> None:
        results, opened = self._race()
        self.assertEqual([r for r in results if isinstance(r, Exception)], [])
        self.assertEqual(len({r.stream_id for r in results}), 1)
        self.assertEqual(len(opened), 1)

    def test_a_waiting_tune_tries_for_itself_when_the_first_fails(self) -> None:
        results, opened = self._race(NoSignal("807 No Video Data"))
        self.assertEqual(sum(isinstance(r, NoSignalError) for r in results), 1)
        self.assertEqual(sum(not isinstance(r, Exception) for r in results), 1)
        self.assertEqual(len(opened), 2)

    def test_no_signal_is_not_busy(self) -> None:
        dead = cand("t1")
        self.dead_urls.add(dead.url)
        with self.assertRaises(NoSignalError):
            self.hub.tune("ota:a", [dead], user_id="u1")
        other = cand("t2")
        self.assertEqual(self.hub.tune("ota:a", [dead, other], user_id="u1").tuner_id, "t2")

    def _tune_without_a_picture(self, *, signal=None, received: int = 0) -> tuple[Exception, list]:
        """A tune whose encoder never lists a piece. Returns the error and the hub's events."""
        events: list = []
        self.hub.on_event = lambda event, info: events.append((event, info))
        if signal is not None:
            self.hub.read_signal = lambda tuner_id, number: signal
        spawn = self.hub._spawn_encoder

        def silent(args, out_dir):
            encoder = spawn(args, out_dir)
            (out_dir / "index.m3u8").unlink()
            self.hub._streams[out_dir.parent.name].bytes_in = received
            return encoder

        self.hub._spawn_encoder = silent

        def sleep(seconds: float) -> None:
            self.clock.t += 1

        self.hub._sleep = sleep
        with self.assertRaises((NoSignalError, StreamNotReady)) as ctx:
            self.hub.tune("ota:a", [cand()], user_id="u1")
        return ctx.exception, events

    def test_a_weak_signal_blames_the_channel_and_says_why(self) -> None:
        signal = {"signal_strength": 71, "signal_quality": 42, "symbol_quality": 0}
        error, events = self._tune_without_a_picture(signal=signal, received=900)
        self.assertEqual(error.code, "no_signal")
        self.assertIn("6.1 isn't available right now. Its signal is too weak.", error.message)
        self.assertEqual(events, [("no_signal", {"tuner_id": "t1", "guide_number": "6.1", "signal": signal})])
        self.assertEqual(self.hub.tuner_in_use("t1"), 0)

    def test_nothing_received_blames_the_channel_without_figures(self) -> None:
        error, _ = self._tune_without_a_picture()
        self.assertEqual(error.code, "no_signal")
        self.assertIn("No signal is coming in for it.", error.message)

    def test_a_good_signal_with_no_picture_is_only_slow(self) -> None:
        good = {"signal_strength": 90, "signal_quality": 88, "symbol_quality": 100}
        error, events = self._tune_without_a_picture(signal=good, received=900_000)
        self.assertIsInstance(error, StreamNotReady)
        self.assertEqual(events, [])

    def test_only_a_tuner_that_does_not_answer_is_called_offline(self) -> None:
        def refuse(url: str):
            raise ConnectionError("refused")

        self.hub._open_source = refuse
        with self.assertRaises(TunerOffline) as ctx:
            self.hub.tune("ota:a", [cand()], user_id="u1")
        self.assertEqual(ctx.exception.code, "tuner_offline")

    def test_a_tuner_that_takes_the_request_and_sends_nothing_has_no_signal(self) -> None:
        import httpx

        with patch.object(httpx.Client, "send", side_effect=httpx.ReadTimeout("silence")):
            with self.assertRaises(NoSignal):
                HttpSourceReader("http://192.0.2.1:5004/auto/v6.1")

    def test_strongest_signal_first_and_fallback(self) -> None:
        weak, strong = cand("weak", signal=40), cand("strong", signal=90)
        ticket = self.hub.tune("ota:a", [weak, strong], user_id="u1")
        self.assertEqual(ticket.tuner_id, "strong")
        self.hub.stop_stream(ticket.stream_id)
        self.busy_urls.add(strong.url)
        ticket = self.hub.tune("ota:a", [weak, strong], user_id="u1")
        self.assertEqual(ticket.tuner_id, "weak")

    def test_tokens_guard_files(self) -> None:
        t = self.hub.tune("ota:a", [cand()], user_id="u1")
        self.assertTrue(self.hub.resolve_file(t.stream_id, t.token, "index.m3u8").is_file())
        self.assertTrue(self.hub.resolve_file(t.stream_id, t.token, "seg000000.m4s").is_file())
        for name in ("../index.m3u8", "x.ts", ".hidden", "seg/../a.m4s"):
            with self.assertRaises(StreamNotFound):
                self.hub.resolve_file(t.stream_id, t.token, name)
        with self.assertRaises(StreamNotFound):
            self.hub.resolve_file(t.stream_id, "wrong", "index.m3u8")

    def test_leave_and_idle_stop_free_the_tuner(self) -> None:
        a = self.hub.tune("ota:a", [cand()], user_id="u1")
        b = self.hub.tune("ota:a", [cand()], user_id="u2")
        self.assertTrue(self.hub.leave(a.stream_id, a.token))
        self.assertFalse(self.readers[0].closed)
        self.clock.t += 31
        self.hub.reap()
        self.assertTrue(self.readers[0].closed)
        self.assertEqual(self.hub.tuner_in_use("t1"), 0)
        self.assertFalse(Path(self.tmp.name, a.stream_id).exists())
        self.assertFalse(self.hub.leave(b.stream_id, b.token))

    def test_fetch_keeps_viewer_alive(self) -> None:
        a = self.hub.tune("ota:a", [cand()], user_id="u1")
        for _ in range(3):
            self.clock.t += 20
            self.hub.resolve_file(a.stream_id, a.token, "index.m3u8")
            self.hub.reap()
        self.assertEqual(self.hub.channels_on(), ["ota:a"])

    def test_fan_out_whole_packets(self) -> None:
        self.hub.tune("ota:a", [cand()], user_id="u1", quality="high")
        t = self.hub.tune("ota:a", [cand()], user_id="u2", quality="low")
        stream = self.hub._streams[t.stream_id]
        rest = self.hub.feed(stream, b"\x47" * (TS_PACKET + 10))
        self.assertEqual(len(rest), 10)
        rest = self.hub.feed(stream, b"\x47" * (TS_PACKET - 10), rest)
        self.assertEqual(rest, b"")
        for enc in self.encoders:
            self.assertEqual(len(enc.written), TS_PACKET * 2)

    def test_remote_budget_steps_down_then_refuses(self) -> None:
        self.hub.limits.max_encoders = 8
        self.hub.limits.remote_budget_mbps = 7
        a = self.hub.tune("ota:a", [cand(slots=8)], user_id="u1", quality="high", remote=True)
        self.assertEqual(a.quality, "high")
        b = self.hub.tune("ota:b", [cand(slots=8)], user_id="u2", quality="medium", remote=True)
        self.assertEqual(b.quality, "low")
        self.assertTrue(b.stepped_down)
        with self.assertRaises(RemoteLimit):
            self.hub.tune("ota:c", [cand(slots=8)], user_id="u3", quality="low", remote=True)
        home = self.hub.tune("ota:c", [cand(slots=8)], user_id="u3", quality="high")
        self.assertEqual(home.quality, "high")

    def test_remote_streams_per_member(self) -> None:
        self.hub.limits.max_encoders = 8
        self.hub.limits.remote_budget_mbps = 100
        self.hub.limits.remote_streams_per_member = 1
        self.hub.tune("ota:a", [cand()], user_id="u1", quality="low", remote=True)
        with self.assertRaises(RemoteLimit):
            self.hub.tune("ota:b", [cand()], user_id="u1", quality="low", remote=True)

    def test_sweep_reservation_and_pre_emption(self) -> None:
        event = self.hub.begin_sweep("t1")
        self.assertIsNotNone(event)
        self.assertIsNone(self.hub.begin_sweep("t2"), "one sweep at a time")
        self.hub.tune("ota:a", [cand()], user_id="u1")
        self.assertTrue(event.is_set(), "a viewer's tune cancels the sweep")
        self.hub.end_sweep("t1")
        self.assertIsNone(self.hub.begin_sweep("t1"), "no sweep while anyone watches")

    def test_stop_for_tuner(self) -> None:
        self.hub.tune("ota:a", [cand("t1")], user_id="u1")
        self.assertEqual(self.hub.stop_for_tuner("t1"), 1)
        self.assertEqual(self.hub.channels_on(), [])


class EncoderArgsTests(unittest.TestCase):
    def test_balanced_and_full_motion(self) -> None:
        bal = encoder_args(QUALITIES["high"])
        self.assertIn("-a53cc", bal)
        self.assertEqual(bal[bal.index("-fpsmax") + 1], "30")
        self.assertEqual(bal[bal.index("-g") + 1], "60")
        self.assertIn("fmp4", bal)
        full = encoder_args(QUALITIES["low"], profile="full_motion")
        self.assertEqual(full[full.index("-fpsmax") + 1], "60")
        self.assertIn("send_field", full[full.index("-vf") + 1])


class RoutingTests(unittest.TestCase):
    def test_source_facade(self) -> None:
        self.assertEqual(source_for_channel("ota:6-1-x"), "ota")
        self.assertEqual(source_for_channel("12"), "projectionist")
        self.assertEqual(source_for_channel(None), "projectionist")

    def test_home_address(self) -> None:
        self.assertTrue(is_home_address("192.168.1.10"))
        self.assertFalse(is_home_address("203.0.113.5"))
        self.assertTrue(is_home_address("203.0.113.5", ["203.0.113.0/24"]))
        self.assertFalse(is_home_address("unknown"))


if __name__ == "__main__":
    unittest.main()
