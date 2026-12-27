"""Native Play client profiles: validated reported profiles and the Dolby Vision rule."""

from __future__ import annotations

import unittest

from projectionist.engine.planner import plan_playback
from projectionist.engine.probe import MediaStream, ProbeResult, parse_ffprobe
from projectionist.engine.profiles import (
    APPLE_TV_4K,
    CHROME,
    DeviceProfile,
    ProfileError,
    VideoCapability,
    profile_from_mapping,
)
from projectionist.engine.source import MediaAsset
from projectionist.playback.chain import build_chain

APPLE_REPORTED = {
    "id": "reported",
    "containers": ["mp4", "hls-fmp4", "hls-ts"],
    "video": [
        {"codec": "hevc", "max_level": "5.1", "hdr": ["hdr10"], "bit_depth": 10},
        {"codec": "h264", "max_level": "5.2"},
    ],
    "audio": ["aac", "ac3", "eac3"],
    "captions": ["webvtt"],
    "max_channels": 6,
}


def _asset(video: MediaStream, audio_codec: str = "aac", *, key: str = "100001", local: bool = True) -> MediaAsset:
    return MediaAsset(
        rating_key=key,
        source_path="/media/placeholder.mkv",
        local_path="/media/placeholder.mkv" if local else "",
        readable=True,
        reason="",
        probe=ProbeResult(
            container="mkv",
            format_name="matroska",
            duration_s=600.0,
            bitrate=8_000_000,
            size=100,
            streams=[
                video,
                MediaStream(index=1, codec_type="audio", codec=audio_codec, channels=6, language="eng"),
            ],
        ),
    )


def _hevc(*, hdr: str = "", dv_profile: int = 0, width: int = 1920, height: int = 1080) -> MediaStream:
    return MediaStream(
        index=0,
        codec_type="video",
        codec="hevc",
        profile="Main 10",
        level="120",
        bit_depth=10,
        bit_depth_known=True,
        hdr=hdr,
        hdr_known=True,
        dv_profile=dv_profile,
        width=width,
        height=height,
    )


class ReportedProfileTests(unittest.TestCase):
    def test_apple_style_profile_remuxes_an_hevc_1080p_title(self) -> None:
        profile = profile_from_mapping(APPLE_REPORTED, client="appletv")
        self.assertEqual(profile.client, "appletv")
        planned = plan_playback(_asset(_hevc(), "eac3"), profile)
        self.assertEqual(planned["plan"], "remux")

    def test_levels_are_clamped_and_names_normalised(self) -> None:
        raw = {**APPLE_REPORTED, "video": [{"codec": "HEVC", "max_level": "9.9"}]}
        profile = profile_from_mapping(raw, client="mac")
        self.assertEqual(profile.video[0].codec, "hevc")
        self.assertEqual(profile.video[0].max_level, "6.2")

    def test_garbage_is_refused(self) -> None:
        cases = [
            {**APPLE_REPORTED, "video": [{"codec": "realvideo", "max_level": "4"}]},
            {**APPLE_REPORTED, "audio": ["dolby-magic"]},
            {**APPLE_REPORTED, "containers": ["avi"]},
            {**APPLE_REPORTED, "video": [{"codec": "hevc", "max_level": "high"}]},
            {**APPLE_REPORTED, "video": [{"codec": "hevc", "hdr": ["hdr11"]}]},
            {**APPLE_REPORTED, "video": []},
        ]
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(ProfileError):
                profile_from_mapping(raw, client="iphone")
        with self.assertRaises(ProfileError):
            profile_from_mapping(APPLE_REPORTED, client="toaster")

    def test_without_client_the_legacy_reading_is_unchanged(self) -> None:
        raw = {**APPLE_REPORTED, "video": [{"codec": "realvideo", "max_level": "4"}]}
        profile = profile_from_mapping(raw)
        self.assertEqual(profile.video[0].codec, "realvideo")
        self.assertNotIn("client", profile.as_public())


class ChainTests(unittest.TestCase):
    def test_browser_hard_title_uses_a_ready_copy_else_transcodes(self) -> None:
        vc1 = MediaStream(index=0, codec_type="video", codec="vc1", width=1920, height=1080, level="3")
        source = _asset(vc1)
        copy = _asset(
            MediaStream(index=0, codec_type="video", codec="h264", profile="High", level="41", width=1920, height=1080),
            key="100001",
        )
        copy.probe.container = "mp4"
        with_copy = build_chain(source, CHROME, ready_copy=copy)
        self.assertEqual(with_copy[0].kind, "copy")
        self.assertEqual(with_copy[-1].kind, "plex")
        without = build_chain(source, CHROME)
        self.assertEqual([(step.kind, step.plan) for step in without], [("file", "transcode"), ("plex", "transcode")])

    def test_the_first_sound_track_decides_not_a_later_one(self) -> None:
        h264 = MediaStream(index=0, codec_type="video", codec="h264", profile="High", level="41", width=1920, height=1080)
        source, copy = _asset(h264, "ac3"), _asset(h264, "ac3")
        for media in (source, copy):
            media.probe.streams.append(MediaStream(index=2, codec_type="audio", codec="aac", channels=2, language="eng"))
        copy.probe.container = "mp4"
        steps = build_chain(source, CHROME, ready_copy=copy)
        self.assertEqual([(step.kind, step.plan) for step in steps][:2], [("file", "audio"), ("file", "transcode")])
        apple = profile_from_mapping(APPLE_REPORTED, client="appletv")
        self.assertEqual(build_chain(source, apple)[0].plan, "remux")

    def test_4k_never_gets_a_software_transcode(self) -> None:
        vc1 = MediaStream(index=0, codec_type="video", codec="vc1", width=3840, height=2160, level="3")
        steps = build_chain(_asset(vc1), CHROME)
        self.assertEqual([step.kind for step in steps], ["plex"])

    def test_unreadable_title_goes_to_plex(self) -> None:
        steps = build_chain(_asset(_hevc(), local=False), CHROME)
        self.assertEqual([step.kind for step in steps], ["plex"])


class DolbyVisionTests(unittest.TestCase):
    def test_profile_8_1_remuxes_on_a_dolby_vision_device(self) -> None:
        steps = build_chain(_asset(_hevc(hdr="dolby-vision", dv_profile=8)), APPLE_TV_4K)
        self.assertEqual((steps[0].kind, steps[0].plan), ("file", "remux"))
        self.assertIn("Dolby Vision 8", steps[0].reason)

    def test_profile_5_remuxes_on_a_dolby_vision_device(self) -> None:
        steps = build_chain(_asset(_hevc(hdr="dolby-vision", dv_profile=5)), APPLE_TV_4K)
        self.assertEqual((steps[0].kind, steps[0].plan), ("file", "remux"))

    def test_profile_5_without_dolby_vision_goes_to_plex(self) -> None:
        hdr10_only = DeviceProfile(
            id="hdr10-only",
            containers=["mp4", "hls-fmp4"],
            video=[VideoCapability("hevc", "5.1", ["hdr10"])],
            audio=["aac"],
        )
        steps = build_chain(_asset(_hevc(hdr="dolby-vision", dv_profile=5), "aac"), hdr10_only)
        self.assertEqual([step.kind for step in steps], ["plex"])
        self.assertIn("Dolby Vision 5", steps[0].reason)

    def test_profile_7_plays_as_hdr10(self) -> None:
        steps = build_chain(_asset(_hevc(hdr="dolby-vision", dv_profile=7)), APPLE_TV_4K)
        self.assertEqual(steps[0].kind, "file")
        self.assertIn("Dolby Vision 7 plays as HDR10", steps[0].reason)

    def test_legacy_planner_ignores_the_rule(self) -> None:
        planned = plan_playback(_asset(_hevc(hdr="dolby-vision", dv_profile=7)), APPLE_TV_4K)
        self.assertNotIn("Dolby Vision 7", str(planned))

    def test_probe_reads_the_dovi_profile_and_hides_zero(self) -> None:
        payload = {
            "format": {"format_name": "matroska", "duration": "10"},
            "streams": [
                {
                    "index": 0,
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "side_data_list": [{"side_data_type": "DOVI configuration record", "dv_profile": 8}],
                },
                {"index": 1, "codec_type": "audio", "codec_name": "aac"},
            ],
        }
        probe = parse_ffprobe(payload)
        self.assertEqual(probe.streams[0].dv_profile, 8)
        public = probe.as_public()
        rows = public["streams"] if isinstance(public, dict) else []
        self.assertEqual(rows[0].get("dv_profile"), 8)
        self.assertNotIn("dv_profile", rows[1])


if __name__ == "__main__":
    unittest.main()
