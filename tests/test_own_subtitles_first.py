"""A film's own subtitles come before a download, and never lose to one picked by hand."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

from projectionist.config_store import Settings
from projectionist.engine import own_captions
from projectionist.engine.caption_prep import (
    enqueue_caption_prep,
    extract_text_captions,
    has_unprepared_text,
    prepared_tracks,
    tracks_to_prepare,
)
from projectionist.engine.captions import prepare_webvtt_renditions
from projectionist.engine.own_captions import PICKING_BEGAN, has_own_text, own_stream
from projectionist.engine.probe import MediaStream, ProbeResult, parse_ffprobe
from projectionist.engine.source import MediaAsset
from projectionist.library import subtitle_state
from projectionist.library.db import Database
from projectionist.library.subtitle_cache import (
    cache_meta_path,
    cache_path,
    ensure_household_subtitle,
    read_cached_meta,
    write_cached,
)
from projectionist.scheduler.tasks import subtitle_enrichment

KEY = "161755"


def cues(word: str, count: int) -> str:
    return "\n".join(
        f"{i + 1}\n00:{i // 60:02d}:{i % 60:02d},000 --> 00:{i // 60:02d}:{i % 60:02d},900\n{word} {i}\n" for i in range(count)
    )


def vtt(word: str, count: int) -> str:
    # ffmpeg leaves the hour out below one hour.
    return "WEBVTT\n\n" + "\n".join(
        f"{i // 60:02d}:{i % 60:02d}.000 --> {i // 60:02d}:{i % 60:02d}.900\n{word} &amp; {i}\n" for i in range(count)
    )


def text(index: int, **kw: Any) -> MediaStream:
    values: dict[str, Any] = {"codec": "subrip", "language": "eng", "subtitle_kind": "text", **kw}
    return MediaStream(index=index, codec_type="subtitle", **values)


class OwnSubtitlesFirst(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = Database(self.root / "library.db")
        self.settings = Settings(opensubtitles_api_key="k")
        (self.root / "film.mkv").write_bytes(b"mkv")
        self.bodies = {2: vtt("own", 600)}
        self.reads: list[int] = []

    def asset(self, *streams: MediaStream) -> MediaAsset:
        rows = [MediaStream(index=0, codec_type="video", codec="h264"), *(streams or (text(2),))]
        return MediaAsset(
            rating_key=KEY,
            readable=True,
            local_path=str(self.root / "film.mkv"),
            probe=ProbeResult("mkv", "matroska", 6000.0, 4_000_000, 3, rows),
        )

    def prep(self, asset: MediaAsset) -> str:
        def extract(_source: Path, index: int, dest: Path) -> None:
            self.reads.append(index)
            dest.write_text(self.bodies.get(index, ""), encoding="utf-8")

        return extract_text_captions(asset, data_dir=self.root, extractor=extract, household=["en"])

    def saved(self) -> str:
        path = cache_path(KEY, "en", data_dir=self.root)
        assert path is not None
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def download(self, count: int = 600, **kw: Any) -> None:
        write_cached(KEY, "en", cues("download", count), data_dir=self.root, source="opensubtitles", **kw)

    # --- when a film arrives or is opened

    def test_own_track_becomes_the_household_file(self) -> None:
        self.assertEqual(self.prep(self.asset()), "ready")
        self.assertIn("1\n00:00:00,000 --> 00:00:00,900\nown & 0\n", self.saved())
        self.assertEqual(read_cached_meta(KEY, "en", data_dir=self.root)["source"], "embedded")

    def test_own_track_replaces_an_automatic_download_and_is_what_plays(self) -> None:
        self.download()
        self.prep(self.asset())
        tracks = prepare_webvtt_renditions(
            self.asset(), title_language="en", settings=self.settings, data_dir=self.root
        )
        self.assertEqual([(t.language, t.source) for t in tracks], [("en", "embedded")])
        self.assertIn("own &amp; 0", tracks[0].webvtt)

    def test_a_title_prepared_before_this_change_is_read_once_more(self) -> None:
        self.download()
        manifest = self.root / "subtitles" / KEY / "prepared.json"
        self.prep(self.asset())
        self.download()
        old = json.loads(manifest.read_text())
        old.pop("own_first")
        old.update(tracks=[], covered_languages=["en"])
        manifest.write_text(json.dumps(old))
        self.reads.clear()

        self.assertEqual(enqueue_caption_prep([KEY], data_dir=self.root, reason="title"), [KEY])
        self.prep(self.asset())
        self.assertIn("own", self.saved())
        self.prep(self.asset())
        self.assertEqual(self.reads, [2])

    def test_a_copy_being_made_leaves_the_household_file_to_caption_prep(self) -> None:
        def extract(_source: Path, index: int, dest: Path) -> None:
            self.reads.append(index)
            dest.write_text(self.bodies[index], encoding="utf-8")

        # Copies don't know the household's languages.
        extract_text_captions(self.asset(), data_dir=self.root, extractor=extract)
        self.assertEqual(self.saved(), "")
        self.assertEqual(enqueue_caption_prep([KEY], data_dir=self.root, reason="title"), [KEY])
        self.prep(self.asset())
        self.assertIn("own", self.saved())
        self.assertEqual(self.reads, [2])  # the text already read is used again

    def test_a_copy_being_made_reads_the_track_a_download_covers(self) -> None:
        self.download()
        self.assertEqual([s.index for s in tracks_to_prepare(self.asset(), data_dir=self.root)], [2])
        self.prep(self.asset())
        self.assertEqual(tracks_to_prepare(self.asset(), data_dir=self.root), [])

    def test_a_file_picked_by_hand_stays(self) -> None:
        self.download(chosen=True)
        self.prep(self.asset())
        self.assertIn("download 0", self.saved())

    def test_a_file_picked_before_picks_were_marked_stays(self) -> None:
        for when, stays in ((PICKING_BEGAN + 60, True), (PICKING_BEGAN - 60, False)):
            with self.subTest(stays=stays):
                (self.root / "subtitles" / KEY / "prepared.json").unlink(missing_ok=True)
                self.download()
                meta = cache_meta_path(KEY, "en", data_dir=self.root)
                path = cache_path(KEY, "en", data_dir=self.root)
                assert meta is not None and path is not None
                meta.write_text(json.dumps({"source": "opensubtitles", "hash_match": True, "fps_adjusted": None}))
                os.utime(path, (when, when))
                self.prep(self.asset())
                self.assertEqual("download 0" in self.saved(), stays)

    def test_a_file_picked_while_the_track_is_read_stays(self) -> None:
        self.download()
        real = own_captions._cue_count

        def pick_now(body: str) -> int:
            write_cached(KEY, "en", cues("picked", 600), data_dir=self.root, source="opensubtitles", chosen=True)
            return real(body)

        with patch.object(own_captions, "_cue_count", side_effect=pick_now):
            self.prep(self.asset())
        self.assertIn("picked 0", self.saved())

    def test_a_track_read_earlier_stays_on_offer(self) -> None:
        def extract(_source: Path, index: int, dest: Path) -> None:
            dest.write_text(self.bodies[index], encoding="utf-8")

        self.bodies[3] = vtt("autre", 600)
        film = self.asset(text(2), text(3, language="fre"))
        extract_text_captions(film, data_dir=self.root, extractor=extract)
        write_cached(KEY, "fr", cues("choisi", 600), data_dir=self.root, source="opensubtitles", chosen=True)
        self.prep(film)
        self.assertEqual(sorted(t.index for t in prepared_tracks(film, data_dir=self.root)), [2, 3])

    def test_a_track_that_could_not_be_read_is_tried_again(self) -> None:
        self.download()
        body = self.bodies.pop(2)
        self.prep(self.asset())
        self.assertFalse(has_own_text(self.asset(), ["en"], data_dir=self.root))  # a download may still help
        self.bodies[2] = body
        self.assertEqual(enqueue_caption_prep([KEY], data_dir=self.root, reason="title"), [KEY])
        self.prep(self.asset())
        self.assertIn("own", self.saved())
        self.assertTrue(has_own_text(self.asset(), ["en"], data_dir=self.root))

    def test_a_track_that_never_reads_is_left_alone_after_three_tries(self) -> None:
        self.download()
        self.bodies.clear()
        for _ in range(5):
            if enqueue_caption_prep([KEY], data_dir=self.root, reason="play"):
                self.prep(self.asset())
                (self.root / "caption-prep.json").unlink(missing_ok=True)
        self.assertEqual(self.reads, [2, 2, 2])
        self.assertIn("download 0", self.saved())

    def test_play_does_not_read_a_track_it_gave_up_on(self) -> None:
        # No download to fall back on, and a second language that reads fine.
        self.bodies.pop(2)
        self.bodies[3] = vtt("autre", 600)
        film = self.asset(text(2), text(3, language="fre"))
        for _ in range(5):
            force = has_unprepared_text(film, data_dir=self.root)
            if enqueue_caption_prep([KEY], data_dir=self.root, reason="play", force=force):
                self.prep(film)
                (self.root / "caption-prep.json").unlink(missing_ok=True)
        self.assertEqual(self.reads.count(2), 3)
        self.assertEqual([t.index for t in prepared_tracks(film, data_dir=self.root)], [3])

    def plays(self, film: MediaAsset, times: int = 5) -> None:
        """Press Play that many times, with the caption job running after each."""
        for _ in range(times):
            force = has_unprepared_text(film, data_dir=self.root)
            if enqueue_caption_prep([KEY], data_dir=self.root, reason="play", force=force):
                self.prep(film)
                (self.root / "caption-prep.json").unlink(missing_ok=True)

    def test_a_film_with_nothing_readable_is_left_alone(self) -> None:
        self.bodies.clear()
        self.plays(self.asset())
        self.assertEqual(self.reads, [2, 2, 2])

    def test_a_track_with_no_language_is_left_alone_too(self) -> None:
        self.bodies.clear()
        self.bodies[3] = vtt("autre", 600)
        self.plays(self.asset(text(2, language=""), text(3, language="fre")))
        self.assertEqual(self.reads.count(2), 3)

    def test_the_household_language_is_read_before_many_others(self) -> None:
        self.download()
        codes = ["fre", "ger", "spa", "ita", "por", "dut", "swe", "dan", "nor"]
        streams = [text(10 + n, language=code) for n, code in enumerate(codes)]
        self.bodies.update({10 + n: vtt(code, 600) for n, code in enumerate(codes)})
        # Listed last, and with a rank no better than the others.
        self.prep(self.asset(*streams, text(2)))
        self.assertIn("own", self.saved())

    def test_a_copy_that_left_no_text_does_not_count_as_a_read(self) -> None:
        self.download()
        for _ in range(3):
            extract_text_captions(
                self.asset(), data_dir=self.root, extractor=lambda *_: None, count_misses=False, household=["en"]
            )
        self.prep(self.asset())
        self.assertIn("own", self.saved())

    def test_a_track_with_few_lines_does_not_replace_a_full_download(self) -> None:
        self.download()
        self.bodies[2] = vtt("sign", 12)
        self.assertEqual(self.prep(self.asset()), "ready")
        self.assertIn("download 0", self.saved())
        self.assertFalse(has_own_text(self.asset(), ["en"], data_dir=self.root))

    def test_an_unreadable_track_leaves_the_download_alone(self) -> None:
        self.download()
        self.bodies.clear()
        self.assertEqual(self.prep(self.asset()), "ready")
        self.assertIn("download 0", self.saved())

    def test_forced_and_commentary_tracks_are_passed_over(self) -> None:
        streams = [text(2, forced=True), text(3, title="Director's Commentary"), text(4, title="SDH"), text(5)]
        self.assertEqual(getattr(own_stream(self.asset(*streams), ["en"]), "index", None), 5)
        self.assertEqual(getattr(own_stream(self.asset(*streams[:3]), ["en"]), "index", None), 4)
        self.assertIsNone(own_stream(self.asset(*streams[:2]), ["en"]))
        self.assertIsNone(own_stream(self.asset(text(2, language="fre")), ["en"]))

    def test_ffprobe_says_which_track_is_forced(self) -> None:
        raw = {"index": 2, "codec_type": "subtitle", "codec_name": "subrip", "disposition": {"forced": 1}}
        self.assertTrue(parse_ffprobe({"streams": [raw]}).streams[0].forced)

    # --- the background job

    def ensure(self, own: Any) -> dict[str, Any]:
        with patch("projectionist.library.subtitle_cache._opensubtitles_lookup", return_value={}) as lookup:
            with patch("projectionist.library.subtitles.plex_client_from_settings", return_value=None):
                result = ensure_household_subtitle(
                    self.settings, KEY, db=self.db, data_dir=self.root, own_text=own, now=1000.0
                )
        return {**result, "lookups": lookup.call_count}

    def test_job_does_not_ask_opensubtitles_for_text_the_film_already_has(self) -> None:
        result = self.ensure(lambda _key, languages: "en" in languages)
        self.assertEqual((result["ok"], result["reason"], result["lookups"]), (True, "in_file", 0))
        state = subtitle_state.get_state(self.db, KEY, "en") or {}
        self.assertEqual(state["status"], "in_file")
        # Checked again later: the file may have been replaced by one without subtitles.
        self.assertEqual(state["retry_after"], 1000.0 + subtitle_state.NONE_FOUND_RECHECK_SECONDS)

    def test_job_still_asks_when_the_film_has_none_or_cannot_be_read(self) -> None:
        def broken(_key: str, _languages: Any) -> bool:
            raise OSError("share is away")

        self.assertEqual(self.ensure(lambda *_: False)["lookups"], 1)
        self.assertEqual(self.ensure(broken)["lookups"], 1)

    def test_scheduled_job_looks_inside_the_file(self) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO library_items (rating_key, title, media_type, updated_at) VALUES (?, 'Film', 'movie', '2026-01-01')", (KEY,)
            )
        with (
            patch("projectionist.engine.routes.describe_title", return_value=self.asset()) as describe,
            patch("projectionist.library.subtitles.plex_client_from_settings", return_value=None),
            patch("projectionist.library.subtitle_cache._opensubtitles_lookup") as lookup,
            patch("projectionist.logging_config.resolve_data_dir", return_value=self.root),
        ):
            result = asyncio.run(subtitle_enrichment.run(self.db, self.settings, lambda: False))
        self.assertEqual((describe.call_count, lookup.call_count), (1, 0))
        self.assertEqual((result["in_file"], result["failed"], result["remaining"]), (1, 0, 0))


class ReplaceableKeepsUnpickedOnly(unittest.TestCase):
    def test_probe_streams_default_to_not_forced(self) -> None:
        self.assertFalse(replace(text(2)).forced)


if __name__ == "__main__":
    unittest.main()
