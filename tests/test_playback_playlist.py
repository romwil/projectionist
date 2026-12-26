"""Native Play phase 1: the session's master and media playlists."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from projectionist.engine.captions import CaptionRendition
from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.quality import quality_step_by_id
from projectionist.playback.playlist import (
    SDH_CHARACTERISTICS,
    compose_master,
    compose_media,
    epoch_caption,
    find_run,
    renditions_for,
    video_codec_string,
    write_epoch_captions,
)
from projectionist.playback.session import Run
from tests.playback_helpers import make


def probe(video, audio, bitrate=12_000_000):
    return ProbeResult(container="mkv", format_name="matroska", duration_s=7200.0, bitrate=bitrate, size=1, streams=[video, audio])


H264_AAC = probe(
    MediaStream(index=0, codec_type="video", codec="h264", width=1920, height=1080, profile="High", level="41", frame_rate=23.976),
    MediaStream(index=1, codec_type="audio", codec="aac", channels=2, language="eng", title="English"),
)
HEVC10_EAC3 = probe(
    MediaStream(index=0, codec_type="video", codec="hevc", width=1920, height=1080, profile="Main 10", level="120", bit_depth=10, hdr="hdr10", frame_rate=24.0),
    MediaStream(index=1, codec_type="audio", codec="eac3", channels=6, language="eng", title="English 5.1"),
)

CAPTIONS = [
    CaptionRendition(track_id="en", language="en", name="English", default=True, webvtt="WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello\n"),
    CaptionRendition(track_id="en_sdh", language="en", name="English SDH", default=False, webvtt="WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n[door]\n"),
    CaptionRendition(track_id="es_forced", language="es", name="Spanish Forced", default=False, webvtt="WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHola\n"),
]


def write_run(root: Path, index: int, segments: int, *, seconds: float = 6.0, finished: bool = False, start_ms: int = 0, epoch: int = 1) -> Run:
    directory = root / f"run{index}"
    directory.mkdir(parents=True, exist_ok=True)
    lines = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-TARGETDURATION:6", '#EXT-X-MAP:URI="init.mp4"']
    for i in range(segments):
        lines += [f"#EXTINF:{seconds:.3f},", f"seg_{i:04d}.m4s"]
        (directory / f"seg_{i:04d}.m4s").write_bytes(b"\0" * 750_000)
    if finished:
        lines.append("#EXT-X-ENDLIST")
    (directory / "stream.m3u8").write_text("\n".join(lines) + "\n")
    return Run(index=index, epoch=epoch, kind="file", plan="remux", start_ms=start_ms, directory=str(directory))


class MasterTests(unittest.TestCase):
    def test_h264_aac_tags_are_exact(self) -> None:
        session = make()
        text = compose_master(session, renditions_for(H264_AAC, plan="remux"))
        lines = text.splitlines()
        self.assertEqual(lines[:3], ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS"])
        self.assertIn(
            '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="English",DEFAULT=YES,AUTOSELECT=YES,LANGUAGE="eng",CHANNELS="2"',
            lines,
        )
        self.assertIn(
            '#EXT-X-STREAM-INF:BANDWIDTH=15000000,AVERAGE-BANDWIDTH=12000000,CODECS="avc1.640029,mp4a.40.2",'
            'RESOLUTION=1920x1080,FRAME-RATE=23.976,VIDEO-RANGE=SDR,AUDIO="aud"',
            lines,
        )
        self.assertEqual(lines[-1], "e1/media.m3u8")

    def test_hevc_10bit_eac3_tags_are_exact(self) -> None:
        session = make()
        text = compose_master(session, renditions_for(HEVC10_EAC3, plan="remux", captions=CAPTIONS))
        self.assertIn('CODECS="hvc1.2.4.L120.B0,ec-3"', text)
        self.assertIn("VIDEO-RANGE=PQ", text)
        self.assertIn("FRAME-RATE=24.000", text)
        self.assertIn('NAME="English 5.1",DEFAULT=YES,AUTOSELECT=YES,LANGUAGE="eng",CHANNELS="6"', text)
        self.assertIn('SUBTITLES="subs"', text)
        self.assertIn(
            '#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="English",DEFAULT=YES,AUTOSELECT=YES,FORCED=NO,'
            'LANGUAGE="en",URI="e1/subs/en.m3u8"',
            text,
        )
        self.assertIn(f'NAME="English SDH",DEFAULT=NO,AUTOSELECT=NO,FORCED=NO,LANGUAGE="en",CHARACTERISTICS="{SDH_CHARACTERISTICS}"', text)
        self.assertIn('NAME="Spanish Forced",DEFAULT=NO,AUTOSELECT=YES,FORCED=YES,LANGUAGE="es"', text)

    def test_transcode_advertises_the_capped_h264_step(self) -> None:
        text = compose_master(make(), renditions_for(HEVC10_EAC3, plan="transcode", quality_step=quality_step_by_id("720p")))
        self.assertIn('CODECS="avc1.640028,mp4a.40.2"', text)
        self.assertIn("RESOLUTION=1280x720", text)
        self.assertIn("VIDEO-RANGE=SDR", text)
        self.assertIn("AVERAGE-BANDWIDTH=4000000", text)
        self.assertIn('CHANNELS="2"', text)

    def test_measured_peak_plus_ten_percent(self) -> None:
        r = renditions_for(H264_AAC, plan="remux", measured_peak_bps=20_000_000)
        self.assertEqual(r.peak_bps, 22_000_000)

    def test_codec_strings(self) -> None:
        self.assertEqual(video_codec_string("h264", "Main", "4.0"), "avc1.4D4028")
        self.assertEqual(video_codec_string("hevc", "Main", "93"), "hvc1.1.6.L93.90")
        self.assertEqual(video_codec_string("vp9"), "")
        self.assertEqual(video_codec_string("av1", "Main", "4"), "av01.0.04M.08")
        self.assertEqual(video_codec_string("av1", "Main", "13", 10), "av01.0.13M.10")
        self.assertEqual(video_codec_string("av1", "High", "-99"), "av01.1.08M.08")

    def test_codecs_never_lists_the_audio_alone(self) -> None:
        def master(codec: str) -> str:
            title = probe(
                MediaStream(index=0, codec_type="video", codec=codec, width=640, height=480, profile="Main", level="4"),
                MediaStream(index=1, codec_type="audio", codec="opus", channels=2),
            )
            return compose_master(make(), renditions_for(title, plan="audio", audio_codec="aac"))

        self.assertIn('CODECS="av01.0.04M.08,mp4a.40.2"', master("av1"))
        self.assertNotIn("CODECS=", master("vp9"))

    def test_master_uses_the_current_epoch(self) -> None:
        session = make()
        session.epoch = 3
        text = compose_master(session, renditions_for(H264_AAC, plan="remux", captions=CAPTIONS[:1]))
        self.assertIn("e3/media.m3u8", text)
        self.assertIn('URI="e3/subs/en.m3u8"', text)


class MediaTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_none_until_a_segment_is_ready(self) -> None:
        session = make()
        session.runs = [Run(index=1, epoch=1, kind="file", plan="remux", start_ms=0, directory=str(self.root / "missing"))]
        self.assertIsNone(compose_media(session))

    def test_media_playlist_has_discontinuity_at_swap(self) -> None:
        session = make()
        first = write_run(self.root, 1, 3)
        first.frozen_segments = 2
        second = write_run(self.root, 2, 2, finished=True, start_ms=12_000)
        session.runs = [first, second]
        text = compose_media(session)
        lines = text.splitlines()
        self.assertIn("#EXT-X-PLAYLIST-TYPE:EVENT", lines)
        self.assertIn("#EXT-X-INDEPENDENT-SEGMENTS", lines)
        self.assertEqual(lines.count("#EXT-X-DISCONTINUITY"), 1)
        swap = lines.index("#EXT-X-DISCONTINUITY")
        self.assertEqual(lines[swap - 1], "r1/seg_0001.m4s")  # frozen: the third segment is left out
        self.assertEqual(lines[swap + 1], '#EXT-X-MAP:URI="r2/init.mp4"')
        self.assertEqual(lines[8], '#EXT-X-MAP:URI="r1/init.mp4"')
        self.assertEqual(lines[-1], "#EXT-X-ENDLIST")
        self.assertNotIn("r1/seg_0002.m4s", text)

    def test_playback_starts_where_it_was_asked_to(self) -> None:
        # A resume starts on the keyframe before the asked position; a row saved by an older version has no target.
        for target, start, expected in ((0, 0, "0.000"), (603_250, 600_000, "3.250"), (600_000, 600_000, "0.000"), (None, 600_000, "0.000")):
            with self.subTest(target=target, start=start):
                session = make()
                session.target_ms = target
                session.runs = [write_run(self.root, 1, 2, start_ms=start)]
                session.position_ms = 900_000  # the viewer has moved on; the tag stays
                text = compose_media(session)
                self.assertEqual(text.count("#EXT-X-START:"), 1)
                self.assertIn(f"#EXT-X-START:TIME-OFFSET={expected},PRECISE=YES", text)

    def test_only_the_current_epoch_is_listed(self) -> None:
        session = make()
        old = write_run(self.root, 1, 2, epoch=1)
        new = write_run(self.root, 2, 1, epoch=2, start_ms=600_000)
        session.runs = [old, new]
        session.epoch = 2
        text = compose_media(session)
        self.assertNotIn("r1/", text)
        self.assertIn("r2/seg_0000.m4s", text)
        self.assertNotIn("#EXT-X-DISCONTINUITY\n", text)
        self.assertNotIn("#EXT-X-ENDLIST", text)
        self.assertIs(find_run(session, "r1"), old)
        self.assertIsNone(find_run(session, "r9"))
        self.assertIsNone(find_run(session, "../r1"))

    def test_epoch_captions_are_aligned_to_the_first_run(self) -> None:
        session = make(position_ms=601_500)
        session.duration_ms = 7_200_000
        session.runs = [write_run(self.root, 1, 1, start_ms=600_000)]
        cue = "WEBVTT\n\n00:10:05.000 --> 00:10:06.000\nLine\n"
        lines = write_epoch_captions(session, [CaptionRendition(track_id="en", language="en", name="English", default=True, webvtt=cue)], self.root / "captions")
        self.assertEqual(len(lines), 1)
        body = epoch_caption(self.root / "captions", 1, "en.vtt") or ""
        self.assertIn("00:00:05.000 --> 00:00:06.000", body)
        self.assertIn("en_0001.vtt", epoch_caption(self.root / "captions", 1, "en.m3u8") or "")
        self.assertIsNone(epoch_caption(self.root / "captions", 1, "../e1.json"))
        self.assertIsNone(epoch_caption(self.root / "captions", 2, "en.vtt"))
        # A long film has hundreds of pieces: one file each took seconds on a network share.
        self.assertEqual(len(list((self.root / "captions").rglob("*"))), 1)


if __name__ == "__main__":
    unittest.main()
