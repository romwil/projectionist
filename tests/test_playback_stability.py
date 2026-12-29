"""Quality ladder, segment streaming, caption fallback, cue formatting and
caption segmenting fixes (playback stability, 1.53.2)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from projectionist.config_store import Settings
from projectionist.engine.captions import CaptionRendition, audio_is_household_language
from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.quality import (
    available_quality_steps,
    build_quality_metadata,
    parse_playback_quality,
    source_bitrate_kbps_from,
)
from projectionist.engine.remux import caption_files
from projectionist.engine.source import MediaAsset
from projectionist.library import playback
from projectionist.library.subtitles import neutralize_subtitle_cues


def _ids(steps):
    return [step["id"] for step in steps]


class QualityLadderTests(unittest.TestCase):
    def test_high_bitrate_1080p_offers_1080p_step(self) -> None:
        steps = available_quality_steps(
            source_width=1920, source_height=1080, source_bitrate_kbps=33_000
        )
        self.assertEqual(
            _ids(steps),
            [
                "original",
                "1080p-20",
                "1080p-12",
                "1080p-10",
                "1080p",
                "720p",
                "720p-3",
                "720p-2",
                "480p",
                "328p",
            ],
        )

    def test_every_offered_step_can_be_chosen(self) -> None:
        steps = available_quality_steps(source_width=3840, source_height=2160, source_bitrate_kbps=60_000)
        for step in steps:
            with self.subTest(step=step["id"]):
                self.assertEqual(parse_playback_quality(step["id"]), step["id"])

    def test_ordinary_1080p_does_not_offer_same_resolution_step(self) -> None:
        steps = available_quality_steps(
            source_width=1920, source_height=1080, source_bitrate_kbps=9_000
        )
        self.assertEqual(_ids(steps), ["original", "720p", "720p-3", "720p-2", "480p", "328p"])

    def test_metadata_carries_both_key_sets(self) -> None:
        meta = build_quality_metadata(
            source_width=1920, source_height=1080, source_bitrate_kbps=33_000
        )
        self.assertEqual(meta["available"], meta["steps"])
        self.assertEqual(meta["source_summary"], meta["source"])
        self.assertIn("1080p", _ids(meta["available"]))

    def test_bitrate_from_size_and_duration(self) -> None:
        # 23.2 GB over ~94 minutes is roughly 33 Mbps.
        kbps = source_bitrate_kbps_from(file_size=23_200_000_000, duration_ms=5_640_000)
        self.assertGreater(kbps, 30_000)
        self.assertEqual(source_bitrate_kbps_from(bitrate_bps=8_000_000), 8_000)
        self.assertEqual(source_bitrate_kbps_from(), 0)


class _FakeUpstream:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0
        self.closed = False
        self.headers = {"Content-Type": "video/mp2t"}
        self.status = 200
        self.reads = 0

    def read(self, size: int = -1) -> bytes:
        self.reads += 1
        chunk = self._data[self._pos : self._pos + size]
        self._pos += len(chunk)
        return chunk

    def close(self) -> None:
        self.closed = True


class SegmentStreamingTests(unittest.TestCase):
    def test_segment_streams_in_chunks_and_closes_upstream(self) -> None:
        upstream = _FakeUpstream(b"x" * (200 * 1024))
        with mock.patch.object(playback, "urlopen", return_value=upstream):
            chunks, content_type, status = playback.open_plex_stream("http://plex.invalid/seg.ts")
            self.assertEqual(upstream.reads, 0, "nothing is read before the response starts")
            first = next(chunks)
            self.assertEqual(len(first), 64 * 1024)
            rest = b"".join(chunks)
        self.assertEqual(len(first) + len(rest), 200 * 1024)
        self.assertTrue(upstream.closed)
        self.assertEqual((content_type, status), ("video/mp2t", 200))

    def test_upstream_http_error_raises_before_streaming(self) -> None:
        from urllib.error import HTTPError

        err = HTTPError("http://plex.invalid/seg.ts", 404, "nf", {}, None)
        with mock.patch.object(playback, "urlopen", side_effect=err):
            with self.assertRaises(playback.PlaybackError):
                playback.open_plex_stream("http://plex.invalid/seg.ts")


def _asset(audio_language: str, *, default: bool = True) -> MediaAsset:
    return MediaAsset(
        rating_key="sample-1",
        readable=True,
        probe=ProbeResult(
            container="mkv",
            format_name="matroska",
            duration_s=5400.0,
            bitrate=0,
            size=0,
            streams=[
                MediaStream(index=0, codec_type="video", codec="h264", width=1920, height=1080),
                MediaStream(
                    index=1,
                    codec_type="audio",
                    codec="pcm",
                    language=audio_language,
                    default=default,
                ),
                MediaStream(
                    index=2, codec_type="subtitle", codec="hdmv_pgs_subtitle", language="eng"
                ),
            ],
        ),
    )


class CaptionFallbackTests(unittest.TestCase):
    def test_household_language_audio(self) -> None:
        settings = Settings()
        self.assertTrue(audio_is_household_language(_asset("eng"), settings))
        self.assertFalse(audio_is_household_language(_asset("jpn"), settings))
        self.assertFalse(audio_is_household_language(_asset("und"), settings))

    def test_english_audio_foreign_title_stays_on_engine(self) -> None:
        from projectionist.engine.captions import caption_fallback_reason

        with tempfile.TemporaryDirectory() as tmp:
            reason = caption_fallback_reason(
                _asset("eng"),
                title_language="ja",
                settings=Settings(),
                data_dir=Path(tmp),
                renditions=[],
            )
        self.assertEqual(reason, "")


class CueFormattingTests(unittest.TestCase):
    def _cue(self, text: str) -> str:
        out = neutralize_subtitle_cues(f"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n{text}\n")
        return out.split("\n")[3]

    def test_keeps_bare_formatting_tags(self) -> None:
        self.assertEqual(
            self._cue("<i>Hello</i> <b>there</b> <u>you</u>"),
            "<i>Hello</i> <b>there</b> <u>you</u>",
        )

    def test_ass_toggles_become_tags_and_overrides_drop(self) -> None:
        self.assertEqual(self._cue("{\\an8}{\\i1}Up top{\\i0}"), "<i>Up top</i>")

    def test_escapes_everything_else(self) -> None:
        line = self._cue(
            '<script>x</script><img src=x onerror=1><i class="a">y</i> & <font color=red>z</font>'
        )
        self.assertNotIn("<script", line)
        self.assertNotIn("<img", line)
        self.assertNotIn("<font", line)
        self.assertNotIn("<i class", line)
        self.assertIn("&amp;", line)


class CaptionSegmentTests(unittest.TestCase):
    def test_boundary_cue_lands_in_one_segment(self) -> None:
        vtt = (
            "WEBVTT\n\n"
            "00:00:10.000 --> 00:00:12.000\nEarly\n\n"
            "00:00:59.000 --> 00:01:02.000\nStraddles\n\n"
            "00:01:30.000 --> 00:01:32.000\nLater\n"
        )
        rendition = CaptionRendition(
            track_id="en0", language="en", name="English", default=True, webvtt=vtt
        )
        _lines, files = caption_files([rendition], duration_ms=600_000)
        texts = [text for name, text in files.items() if name.endswith(".vtt")]
        self.assertEqual(sum(text.count("Straddles") for text in texts), 1)
        self.assertEqual(sum(text.count("Later") for text in texts), 1)


if __name__ == "__main__":
    unittest.main()


class FullLadderTests(unittest.TestCase):
    def test_labels_match_plex_steps(self) -> None:
        steps = available_quality_steps(
            source_width=1920, source_height=1080, source_bitrate_kbps=34_100
        )
        self.assertEqual(
            [s["label"] for s in steps[1:]],
            [
                "1080p · 20 Mbps",
                "1080p · 12 Mbps",
                "1080p · 10 Mbps",
                "1080p · 8 Mbps",
                "720p · 4 Mbps",
                "720p · 3 Mbps",
                "720p · 2 Mbps",
                "480p · 1.5 Mbps",
                "328p · 0.7 Mbps",
            ],
        )

    def test_original_row_carries_the_source_bitrate(self) -> None:
        steps = available_quality_steps(
            source_width=1920, source_height=1080, source_bitrate_kbps=34_100
        )
        self.assertEqual(steps[0]["bitrate_kbps"], 34_100)
        unknown = available_quality_steps(source_width=1920, source_height=1080)
        self.assertIsNone(unknown[0]["bitrate_kbps"])
