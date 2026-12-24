"""A subtitle track inside a video file is read from the file. Plex answers 501 for it."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from fastapi import HTTPException

from projectionist.connectors.plex import PlexClient
from projectionist.engine import caption_on_demand
from projectionist.engine.caption_prep import extract_text_captions
from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.source import MediaAsset
from projectionist.library.subtitles import decorate_subtitle_row

_VTT = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nFrom the file\n"

_PLEX_XML = """
<MediaContainer><Video title="[Movie title]" year="1949">
  <Media><Part file="/movies/a.mkv">
    <Stream id="11" streamType="1" index="0" codec="h264"/>
    <Stream id="13" streamType="3" index="2" codec="srt" languageCode="eng" displayTitle="English (SRT)"/>
    <Stream id="14" streamType="3" index="3" codec="srt" languageCode="eng" displayTitle="English SDH (SRT)"/>
    <Stream id="15" streamType="3" codec="srt" key="/library/streams/15" languageCode="fra" displayTitle="French"/>
  </Part></Media>
  <Media><Part file="/movies/b.mkv">
    <Stream id="23" streamType="3" index="2" codec="srt" languageCode="deu" displayTitle="German (SRT)"/>
  </Part></Media>
</Video></MediaContainer>
"""


class _Settings:
    plex_url = "http://plex.test:32400"
    plex_token = "SECRET-TOKEN"


def _client() -> PlexClient:
    return PlexClient("http://plex.test:32400", "SECRET-TOKEN")


def _asset(root: Path, *, readable: bool = True) -> MediaAsset:
    media = root / "film.mkv"
    if not media.exists():
        media.write_bytes(b"mkv")
    streams = [
        MediaStream(index=0, codec_type="video", codec="h264"),
        MediaStream(index=1, codec_type="audio", codec="aac"),
        MediaStream(index=2, codec_type="subtitle", codec="subrip", language="eng", subtitle_kind="text"),
        MediaStream(index=3, codec_type="subtitle", codec="subrip", language="eng", subtitle_kind="text"),
        MediaStream(index=4, codec_type="subtitle", codec="hdmv_pgs_subtitle", subtitle_kind="image"),
    ]
    return MediaAsset(
        rating_key="123",
        readable=readable,
        local_path=str(media) if readable else None,
        probe=ProbeResult("mkv", "matroska", 600.0, 4_000_000, media.stat().st_size, streams) if readable else None,
    )


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.addCleanup(caption_on_demand.reset)

    def read(self, asset: MediaAsset, index: int, wait_s: float = 5.0):
        return caption_on_demand.embedded_caption(asset, index, data_dir=self.root, wait_s=wait_s)


class PlexListTests(unittest.TestCase):
    def test_tracks_know_their_place_in_the_file_and_another_version_is_left_out(self) -> None:
        client = _client()
        with patch.object(client, "_request_xml", return_value=ElementTree.fromstring(_PLEX_XML)):
            rows = [stream.to_dict() for stream in client.list_subtitle_streams("123")]
        self.assertEqual([(row["id"], row["file_index"]) for row in rows], [("13", 2), ("14", 3), ("15", None)])


class ReadTrackTests(_Base):
    def test_the_chosen_track_is_read_once_and_kept(self) -> None:
        asked: list[int] = []

        def run(source, index, dest, wanted):
            asked.append(index)
            dest.write_text(_VTT, encoding="utf-8")

        with patch.object(caption_on_demand, "_run_ffmpeg", side_effect=run):
            first = self.read(_asset(self.root), 3)
            again = self.read(_asset(self.root), 3)
        self.assertEqual((first.status, again.status), ("ready", "ready"))
        self.assertIn("From the file", again.webvtt)
        self.assertEqual(asked, [3])

    def test_a_replaced_file_is_read_again(self) -> None:
        def run(source, index, dest, wanted):
            dest.write_text(_VTT.replace("the file", str(source.stat().st_size)), encoding="utf-8")

        with patch.object(caption_on_demand, "_run_ffmpeg", side_effect=run):
            self.read(_asset(self.root), 2)
            (self.root / "film.mkv").write_bytes(b"a longer film")
            found = self.read(_asset(self.root), 2)
        self.assertIn("From 13", found.webvtt)

    def test_a_track_extracted_ahead_of_play_is_used(self) -> None:
        asset = _asset(self.root)
        extract_text_captions(
            asset, data_dir=self.root, extractor=lambda source, index, dest: dest.write_text(_VTT, encoding="utf-8")
        )
        with patch.object(caption_on_demand, "_run_ffmpeg", side_effect=AssertionError("already extracted")):
            self.assertEqual(self.read(asset, 2).status, "ready")

    def test_a_slow_file_says_preparing_and_is_read_only_once(self) -> None:
        release = threading.Event()
        runs: list[int] = []

        def run(source, index, dest, wanted):
            runs.append(index)
            release.wait(5)
            dest.write_text(_VTT, encoding="utf-8")

        with patch.object(caption_on_demand, "_run_ffmpeg", side_effect=run):
            self.assertEqual(self.read(_asset(self.root), 2, wait_s=0.05).status, "preparing")
            self.assertEqual(self.read(_asset(self.root), 2, wait_s=0.05).status, "preparing")
            release.set()
            self.assertEqual(self.read(_asset(self.root), 2).status, "ready")
        self.assertEqual(runs, [2])

    def test_a_track_that_cannot_be_read_is_unavailable(self) -> None:
        with patch.object(caption_on_demand, "_run_ffmpeg", side_effect=OSError("no")):
            self.assertEqual(self.read(_asset(self.root), 2).status, "unavailable")

    def test_picture_audio_and_missing_tracks_are_never_read(self) -> None:
        with patch.object(caption_on_demand, "_run_ffmpeg", side_effect=AssertionError("must not run")):
            for index in (1, 4, 9):
                self.assertEqual(self.read(_asset(self.root), index).status, "unavailable")
            self.assertEqual(self.read(_asset(self.root, readable=False), 2).status, "unavailable")

    def test_reading_stops_when_nobody_asks_any_more(self) -> None:
        stopped = threading.Event()

        def run(source, index, dest, wanted):
            while wanted():
                time.sleep(0.01)
            stopped.set()

        with patch.object(caption_on_demand, "_run_ffmpeg", side_effect=run), patch.object(
            caption_on_demand, "ABANDONED_S", 0.1
        ):
            self.assertEqual(self.read(_asset(self.root), 2, wait_s=0.01).status, "preparing")
            self.assertTrue(stopped.wait(3))
        # Coming back starts again: it isn't told the track can't be read.
        with patch.object(
            caption_on_demand, "_run_ffmpeg", side_effect=lambda s, i, dest, w: dest.write_text(_VTT, encoding="utf-8")
        ):
            self.assertEqual(self.read(_asset(self.root), 2).status, "ready")

    def test_a_hidden_tab_that_asks_once_a_minute_keeps_its_read(self) -> None:
        self.assertGreater(caption_on_demand.ABANDONED_S, 60 + caption_on_demand.RETRY_AFTER_S)

    def test_two_reads_that_finish_together_keep_a_whole_file(self) -> None:
        kept = self.root / "prepared" / "t2-1-1.vtt"
        texts = [str(n) * 200_000 for n in range(8)]
        for _ in range(5):
            kept_ok: list[bool] = []
            threads = [
                threading.Thread(target=lambda text=text: kept_ok.append(caption_on_demand._keep(kept, 2, text)))
                for text in texts
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(kept_ok, [True] * len(texts))
            self.assertIn(kept.read_text(encoding="utf-8"), texts)
        self.assertEqual([path.name for path in kept.parent.iterdir()], [kept.name])

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_real_file_gives_the_track_that_was_asked_for(self) -> None:
        for name in ("one", "two"):
            (self.root / f"{name}.srt").write_text(
                f"1\n00:00:00,500 --> 00:00:01,500\nTrack {name}\n", encoding="utf-8"
            )
        media = self.root / "film.mkv"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=64x64:d=2", "-f", "lavfi", "-i",
             "anullsrc=d=2", "-i", str(self.root / "one.srt"), "-i", str(self.root / "two.srt"), "-map", "0", "-map",
             "1", "-map", "2", "-map", "3", "-c:v", "mpeg4", "-c:a", "aac", "-c:s", "srt", "-t", "2", str(media)],
            check=True,
        )  # fmt: skip
        with patch(
            "projectionist.library.episode_investigate.capabilities.resolve_ffmpeg",
            return_value=shutil.which("ffmpeg"),
        ):
            found = self.read(_asset(self.root), 3, wait_s=20)
        self.assertEqual(found.status, "ready")
        self.assertIn("Track two", found.webvtt)
        self.assertNotIn("Track one", found.webvtt)


class FileRouteTests(_Base):
    def _call(self, asset: MediaAsset, *, plex=RuntimeError("HTTP Error 501")):
        from projectionist.web import library_routes as library_mod

        client = _client()
        with patch.object(client, "_request_xml", return_value=ElementTree.fromstring(_PLEX_XML)):
            rows = [decorate_subtitle_row("123", stream.to_dict()) for stream in client.list_subtitle_streams("123")]
        with patch.object(library_mod, "_settings", return_value=_Settings()), patch.object(
            library_mod, "_db", return_value=None
        ), patch("projectionist.logging_config.resolve_data_dir", return_value=self.root), patch(
            "projectionist.library.subtitles.list_item_subtitles", return_value={"streams": rows}
        ), patch("projectionist.library.subtitles.plex_client_from_settings", return_value=client), patch(
            "projectionist.engine.routes.describe_title", return_value=asset
        ), patch.object(client, "fetch_subtitle_bytes", side_effect=plex):
            return library_mod.library_item_subtitle_file_endpoint("123", "14", user=None)

    def test_the_track_comes_from_the_file(self) -> None:
        def run(source, index, dest, wanted):
            dest.write_text(_VTT.replace("the file", f"track {index}"), encoding="utf-8")

        with patch.object(caption_on_demand, "_run_ffmpeg", side_effect=run):
            response = self._call(_asset(self.root))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.media_type.startswith("text/vtt"))
        self.assertIn("From track 3", response.body.decode())

    def test_a_track_still_being_read_is_202_and_not_cached(self) -> None:
        release = threading.Event()
        self.addCleanup(release.set)
        with patch.object(caption_on_demand, "WAIT_S", 0.05), patch.object(
            caption_on_demand, "_run_ffmpeg", side_effect=lambda *args: release.wait(5)
        ):
            response = self._call(_asset(self.root))
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertTrue(int(response.headers["Retry-After"]) >= 1)

    def test_an_unreadable_file_still_asks_plex(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            self._call(_asset(self.root, readable=False))
        self.assertEqual(ctx.exception.status_code, 502)
        answer = self._call(
            _asset(self.root, readable=False), plex=[b"1\n00:00:01,000 --> 00:00:02,000\nFrom Plex\n"]
        )
        self.assertIn("From Plex", answer.body.decode())


if __name__ == "__main__":
    unittest.main()
