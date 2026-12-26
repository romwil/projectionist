"""Copies kept beside their original, and getting the next episode ready."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from projectionist.engine import beside_copies
from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.source import MediaAsset
from tests.playback_helpers import write_prepared


def _probe(audio_codec: str = "dts", channels: int = 6, video_codec: str = "h264") -> ProbeResult:
    return ProbeResult(
        container="matroska",
        format_name="matroska,webm",
        duration_s=1800.0,
        bitrate=4_000_000,
        size=1000,
        streams=[
            MediaStream(index=0, codec_type="video", codec=video_codec, profile="High", width=1920, height=1080, level="41"),
            MediaStream(index=1, codec_type="audio", codec=audio_codec, language="eng", channels=channels, default=True),
            MediaStream(index=2, codec_type="subtitle", codec="subrip", language="eng"),
        ],
    )


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data_dir = root / "config"
        self.show = root / "tv" / "Example Show" / "Season 01"
        self.show.mkdir(parents=True)
        self.source = self.show / "Example Show - S01E02 - Example.mkv"
        self.source.write_bytes(b"x" * 1000)
        self.commands: list[list[str]] = []

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def runner(self, command: list[str], destination: Path) -> str:
        self.commands.append(command)
        return write_prepared(command, destination, b"m" * 400)

    def make(self, plan: str = "audio", probe: ProbeResult | None = None, budget: int = 10_000) -> str:
        return beside_copies.make_copy(
            self.data_dir,
            "200002",
            self.source,
            probe or _probe(),
            plan=plan,
            budget_bytes=budget,
            runner=self.runner,
        )


class BesideCopyTests(_Base):
    def test_quick_copies_make_room_before_an_overnight_encode(self) -> None:
        def make(key: str, plan: str) -> str:
            source = self.show / f"{key}.mkv"
            source.write_bytes(b"x" * 400)
            return beside_copies.make_copy(
                self.data_dir, key, source, _probe(), plan=plan, budget_bytes=1000, runner=self.runner
            )

        self.assertEqual([make("1", "transcode"), make("2", "audio"), make("3", "audio")], ["made"] * 3)
        kept = {row["rating_key"]: row["encoded"] for row in beside_copies.list_copies(self.data_dir)}
        self.assertEqual(kept, {"1": True, "3": False})

    def test_an_encode_takes_the_place_of_a_quick_copy(self) -> None:
        self.assertEqual(self.make("audio"), "made")
        self.assertEqual(self.make("transcode"), "made")
        self.assertEqual([r["encoded"] for r in beside_copies.list_copies(self.data_dir)], [True])
        self.assertEqual(self.make("audio"), "ready")

    def test_two_copies_at_once_share_the_budget(self) -> None:
        other = self.show / "other.mkv"
        other.write_bytes(b"x" * 1000)
        inner: list[str] = []

        def runner(command: list[str], destination: Path) -> str:
            for key, source in (("3", other), ("200002", self.source)):
                inner.append(
                    beside_copies.make_copy(
                        self.data_dir, key, source, _probe(), plan="audio", budget_bytes=1500, runner=self.runner
                    )
                )
            return self.runner(command, destination)

        made = beside_copies.make_copy(
            self.data_dir, "200002", self.source, _probe(), plan="audio", budget_bytes=1500, runner=runner
        )
        self.assertEqual((made, inner), ("made", ["budget", "failed"]))
        self.assertEqual(beside_copies._MAKING, {})

    def test_no_copy_is_deleted_when_that_would_not_make_enough_room(self) -> None:
        self.make()
        self.assertFalse(beside_copies.make_room(self.data_dir, 900, 1000, evict="none"))
        self.assertEqual(len(beside_copies.list_copies(self.data_dir)), 1)

    def test_one_visible_file_beside_the_original(self) -> None:
        self.assertEqual(self.make(), "made")
        copy = self.show / "Example Show - S01E02 - Example.projectionist"
        self.assertTrue(copy.is_file())
        self.assertEqual(sorted(p.name for p in self.show.iterdir()), sorted([self.source.name, copy.name, ".plexignore"]))
        command = self.commands[0]
        self.assertIn("-f", command)
        self.assertEqual(command[command.index("-f") + 1], "mp4")
        self.assertEqual(command[command.index("-c:v") + 1], "copy")
        self.assertEqual(command[command.index("-c:a:0") + 1], "aac")
        self.assertEqual(command[command.index("-ac:a:0") + 1], "2")
        self.assertIn("-sn", command)

    def test_the_copy_plays_as_aac_stereo_with_the_video_as_it_was(self) -> None:
        self.make()
        asset = beside_copies.ready_asset(self.data_dir, "200002")
        self.assertIsNotNone(asset)
        assert asset is not None and asset.probe is not None
        video, audio = asset.probe.streams
        self.assertEqual((video.codec, video.width, video.height, video.index), ("h264", 1920, 1080, 0))
        self.assertEqual((audio.codec, audio.channels, audio.index), ("aac", 2, 1))
        self.assertEqual(asset.probe.container, "mp4")
        self.assertEqual(asset.identity.get("source_audio_index"), 1)

    def test_remux_keeps_audio_an_mp4_can_carry(self) -> None:
        self.make(plan="remux", probe=_probe(audio_codec="eac3", channels=6))
        command = self.commands[0]
        self.assertEqual(command[command.index("-c:a:0") + 1], "copy")
        asset = beside_copies.ready_asset(self.data_dir, "200002")
        assert asset is not None and asset.probe is not None
        self.assertEqual((asset.probe.streams[1].codec, asset.probe.streams[1].channels), ("eac3", 6))

    def test_hevc_is_tagged_for_apple_players(self) -> None:
        self.make(plan="remux", probe=_probe(audio_codec="aac", channels=2, video_codec="hevc"))
        command = self.commands[0]
        self.assertEqual(command[command.index("-tag:v") + 1], "hvc1")

    def test_plexignore_is_added_to_never_replaced_and_tidied(self) -> None:
        ignore = self.show / ".plexignore"
        ignore.write_text("extras/*\n", encoding="utf-8")
        self.make()
        lines = ignore.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], "extras/*")
        self.assertIn("*.projectionist", lines)
        beside_copies.remove(self.data_dir, "200002")
        self.assertEqual(ignore.read_text(encoding="utf-8"), "extras/*\n")
        self.assertFalse(any(self.show.glob("*.projectionist")))

    def test_a_plexignore_that_was_only_ours_goes_with_the_last_copy(self) -> None:
        self.make()
        self.assertTrue((self.show / ".plexignore").is_file())
        beside_copies.remove(self.data_dir, "200002")
        self.assertFalse((self.show / ".plexignore").exists())

    def test_a_changed_original_deletes_its_copy(self) -> None:
        self.make()
        self.source.write_bytes(b"y" * 1200)
        self.assertIsNone(beside_copies.ready_asset(self.data_dir, "200002"))
        self.assertFalse(any(self.show.glob("*.projectionist")))
        self.assertEqual(beside_copies.list_copies(self.data_dir), [])

    def test_a_removed_original_deletes_its_copy(self) -> None:
        self.make()
        self.source.unlink()
        self.assertIsNone(beside_copies.ready_asset(self.data_dir, "200002"))
        self.assertFalse(any(self.show.glob("*.projectionist")))

    def test_a_failed_copy_leaves_nothing_behind(self) -> None:
        result = beside_copies.make_copy(
            self.data_dir, "200002", self.source, _probe(), plan="audio", budget_bytes=10_000, runner=lambda c, d: "failed"
        )
        self.assertEqual(result, "failed")
        self.assertEqual([p.name for p in self.show.iterdir()], [self.source.name])

    def test_the_least_recently_played_copy_makes_room(self) -> None:
        other = self.show / "Example Show - S01E01 - Example.mkv"
        other.write_bytes(b"x" * 1000)
        beside_copies.make_copy(
            self.data_dir, "200001", other, _probe(), plan="audio", budget_bytes=2_000, runner=self.runner,
            now=lambda: 100.0,
        )
        self.assertEqual(self.make(budget=1_300), "made")
        keys = [row["rating_key"] for row in beside_copies.list_copies(self.data_dir)]
        self.assertEqual(keys, ["200002"])

    def test_a_title_bigger_than_the_budget_is_not_copied(self) -> None:
        self.assertEqual(self.make(budget=10), "budget")
        self.assertFalse(any(self.show.glob("*.projectionist")))

    def test_a_ready_copy_is_not_made_twice(self) -> None:
        self.make()
        self.assertEqual(self.make(), "ready")
        self.assertEqual(len(self.commands), 1)


class PreparedCopyTests(_Base):
    """A copy that plays without ffmpeg: its index, its languages, and who is using it."""

    def _languages(self, *extra: MediaStream) -> ProbeResult:
        probe = _probe()
        probe.streams.extend(extra)
        return probe

    def _index(self) -> Path:
        return beside_copies.index_path(self.data_dir, "200002")

    def test_a_language_a_member_prefers_comes_along_in_a_format_everyone_plays(self) -> None:
        probe = self._languages(
            MediaStream(index=3, codec_type="audio", codec="ac3", language="fra", title="Commentary", channels=2),
            MediaStream(index=4, codec_type="audio", codec="ac3", language="fra", channels=6),
            MediaStream(index=5, codec_type="audio", codec="ac3", language="deu", channels=6),
        )
        made = beside_copies.make_copy(
            self.data_dir, "200002", self.source, probe, plan="remux", budget_bytes=10_000, runner=self.runner,
            languages={"fr", "eng", "jpn"},
        )
        self.assertEqual(made, "made")
        command = self.commands[0]
        self.assertEqual([command[i + 1] for i, x in enumerate(command) if x == "-map"], ["0:0", "0:1", "0:4", "0:2"])
        asset = beside_copies.ready_asset(self.data_dir, "200002")
        assert asset is not None and asset.probe is not None
        self.assertEqual(asset.identity["prepared"]["audio"], {"1": 0, "4": 1})
        tracks = [(s.index, s.codec, s.channels, s.default) for s in asset.probe.streams if s.codec_type == "audio"]
        self.assertEqual(tracks, [(1, "aac", 2, True), (2, "aac", 2, False)])

    def test_a_copy_without_its_index_is_not_a_copy(self) -> None:
        self.make()
        self._index().write_text("{}", encoding="utf-8")
        self.assertIsNone(beside_copies.ready_asset(self.data_dir, "200002"))
        self.assertFalse(any(self.show.glob("*.projectionist")))
        self.assertFalse(self._index().exists())

    def test_a_run_that_leaves_no_index_is_a_failed_copy(self) -> None:
        def runner(command: list[str], destination: Path) -> str:
            destination.write_bytes(b"m" * 400)
            return "complete"

        made = beside_copies.make_copy(
            self.data_dir, "200002", self.source, _probe(), plan="audio", budget_bytes=10_000, runner=runner
        )
        self.assertEqual(made, "failed")
        self.assertEqual([p.name for p in self.show.iterdir()], [self.source.name])

    def _made_before(self, **note) -> None:
        """A copy from before copies had an index."""
        self.make()
        path = beside_copies._note_path(self.data_dir, "200002")
        old = {k: v for k, v in beside_copies._read_note(path).items() if k not in {"prepared", "audio_tracks"}}
        beside_copies._write_note(path, {**old, **note})
        self._index().unlink()

    def test_an_older_copy_still_plays_and_is_made_again(self) -> None:
        self._made_before()
        asset = beside_copies.ready_asset(self.data_dir, "200002")
        assert asset is not None
        self.assertNotIn("prepared", asset.identity)
        self.assertEqual(self.make(), "made")
        self.assertIn("prepared", beside_copies.ready_asset(self.data_dir, "200002").identity)

    def test_an_older_overnight_encode_is_left_alone(self) -> None:
        self._made_before(encoded=True)
        self.assertEqual(self.make(), "ready")

    def test_a_copy_on_a_screen_stays(self) -> None:
        self.make()
        copy = next(self.show.glob("*.projectionist"))
        beside_copies.hold("play-1", "200002")
        self.addCleanup(beside_copies.release, "play-1")
        self.assertFalse(beside_copies.make_room(self.data_dir, 900, 1000))
        self.assertEqual(self.make("transcode"), "in_use")
        self.source.write_bytes(b"y" * 1200)
        self.assertIsNone(beside_copies.ready_asset(self.data_dir, "200002"))
        self.assertTrue(copy.is_file())
        beside_copies.release("play-1")
        self.assertIsNone(beside_copies.ready_asset(self.data_dir, "200002"))
        self.assertFalse(copy.exists())

    def test_the_owner_can_delete_one_that_is_playing(self) -> None:
        self.make()
        beside_copies.hold("play-1", "200002")
        self.addCleanup(beside_copies.release, "play-1")
        beside_copies.remove(self.data_dir, "200002", even_in_use=True)
        self.assertFalse(any(self.show.glob("*.projectionist")))

    def test_a_play_that_begins_while_a_copy_is_made_keeps_its_file(self) -> None:
        self._made_before()
        self.addCleanup(beside_copies.release, "play-1")
        before = next(self.show.glob("*.projectionist")).stat().st_ino

        def runner(command: list[str], destination: Path) -> str:
            beside_copies.hold("play-1", "200002")
            return self.runner(command, destination)

        made = beside_copies.make_copy(
            self.data_dir, "200002", self.source, _probe(), plan="audio", budget_bytes=10_000, runner=runner
        )
        self.assertEqual(made, "in_use")
        self.assertEqual([p.stat().st_ino for p in self.show.glob("*.projectionist*")], [before])

    def test_a_finished_copy_is_claimed_until_it_is_in_place(self) -> None:
        """Nobody else may start on the same file between the last write and the move."""
        part = beside_copies.part_path_for(self.source)
        real, unclaimed = beside_copies._LOCK, []

        class Watched:
            def __enter__(self) -> None:
                real.acquire()

            def __exit__(self, *_: object) -> None:
                unclaimed.append(part.exists() and part not in beside_copies._MAKING)
                real.release()

        with patch.object(beside_copies, "_LOCK", Watched()):
            self.assertEqual(self.make(), "made")
        self.assertNotIn(True, unclaimed)
        self.assertNotIn(part, beside_copies._MAKING)

    def _text_tracks(self) -> MediaAsset:
        return MediaAsset(rating_key="200002", local_path=str(self.source), readable=True, probe=_probe())

    def test_text_subtitles_are_kept_on_the_way_past(self) -> None:
        from projectionist.engine.caption_on_demand import embedded_caption

        def runner(command: list[str], destination: Path) -> str:
            Path(command[-1]).write_text("WEBVTT\n\n00:01.000 --> 00:02.000\nA line\n", encoding="utf-8")
            return self.runner(command, destination)

        beside_copies.make_copy(
            self.data_dir, "200002", self.source, _probe(), plan="audio", budget_bytes=10_000, runner=runner
        )
        found = embedded_caption(self._text_tracks(), 2, data_dir=self.data_dir, wait_s=0)
        self.assertEqual(found.status, "ready")
        self.assertIn("A line", found.webvtt)

    def test_a_foreign_film_with_a_copy_has_its_subtitles_ready(self) -> None:
        """Without this it went to Plex until the background caption job got to it."""
        from projectionist.engine.captions import CAPTION_PENDING_REASON, caption_fallback_reason

        streams = [MediaStream(index=0, codec_type="video", codec="h264", width=1920, height=1080)]
        streams += [MediaStream(index=1, codec_type="audio", codec="flac", language="jpn", channels=2, default=True)]
        languages = ["swe"] * 14 + ["eng", "eng"]
        streams += [
            MediaStream(index=number, codec_type="subtitle", codec="subrip", language=language, subtitle_kind="text")
            for number, language in enumerate(languages, start=2)
        ]
        probe = ProbeResult("mkv", "matroska", 60, 0, 1000, streams)
        asset = MediaAsset(rating_key="200002", local_path=str(self.source), readable=True, probe=probe)
        settings = SimpleNamespace(engine=SimpleNamespace())

        def why() -> str:
            return caption_fallback_reason(asset, title_language="ja", settings=settings, data_dir=self.data_dir)

        def runner(command: list[str], destination: Path) -> str:
            for word in command:
                if word.endswith(".vtt"):
                    Path(word).write_text("WEBVTT\n\n00:01.000 --> 00:02.000\nA line\n", encoding="utf-8")
            return self.runner(command, destination)

        self.assertEqual(why(), CAPTION_PENDING_REASON)
        made = beside_copies.make_copy(
            self.data_dir, "200002", self.source, probe, plan="audio", budget_bytes=10_000, runner=runner
        )
        self.assertEqual((made, why()), ("made", ""))

    def test_subtitles_prepared_before_the_copy_stay_prepared(self) -> None:
        from projectionist.engine import caption_prep

        subtitles = [
            MediaStream(index=number, codec_type="subtitle", codec="subrip", language=language, subtitle_kind="text")
            for number, language in ((2, "eng"), (3, "fra"))
        ]
        probe = ProbeResult("mkv", "matroska", 60, 0, 1000, [*_probe().streams[:2], *subtitles])
        asset = MediaAsset(rating_key="200002", local_path=str(self.source), readable=True, probe=probe)
        text = "WEBVTT\n\n00:01.000 --> 00:02.000\nA line\n"

        def only_english(_source: Path, index: int, dest: Path) -> None:
            if index == 2:
                dest.write_text(text, encoding="utf-8")

        caption_prep.extract_text_captions(asset, data_dir=self.data_dir, extractor=only_english)

        def runner(command: list[str], destination: Path) -> str:
            for word in command:
                if word.endswith(".vtt"):
                    Path(word).write_text(text, encoding="utf-8")
            return self.runner(command, destination)

        beside_copies.make_copy(
            self.data_dir, "200002", self.source, probe, plan="audio", budget_bytes=10_000, runner=runner
        )
        found = caption_prep.prepared_tracks(asset, data_dir=self.data_dir)
        self.assertEqual([track.language for track in found], ["en", "fr"])

    def test_a_subtitle_that_fails_does_not_cost_the_copy(self) -> None:
        def runner(command: list[str], destination: Path) -> str:
            if "webvtt" in command:
                self.commands.append(command)
                return "failed"
            return self.runner(command, destination)

        made = beside_copies.make_copy(
            self.data_dir, "200002", self.source, _probe(), plan="audio", budget_bytes=10_000, runner=runner
        )
        self.assertEqual((made, len(self.commands)), ("made", 2))

    def test_members_languages_are_read_from_their_settings(self) -> None:
        from projectionist.web.playback_prefs import preferred_audio_languages

        users = [{"playback": {"audio_language": x}} for x in ("fra", "original", "")] + [{}]
        self.assertEqual(preferred_audio_languages(SimpleNamespace(list_users=lambda: users)), {"fra"})
        self.assertEqual(preferred_audio_languages(None), set())


class CopyBackendAudioTests(_Base):
    def test_a_copy_beside_the_original_refuses_another_audio_track(self) -> None:
        from projectionist.engine.profiles import named_profile
        from projectionist.playback.backends.file import CopyBackend

        self.make()
        asset = beside_copies.ready_asset(self.data_dir, "200002")
        del asset.identity["prepared"]  # one from before copies had an index
        profile = named_profile("chrome")
        backend = CopyBackend(asset, profile, workdir=self.data_dir / "runs", ffmpeg="ffmpeg", plan="direct")
        with self.assertRaises(ValueError):
            backend.configure(audio_id="5")
        # Unlike before, a change in the middle isn't ignored either.
        backend.set_audio("5")
        with self.assertRaises(ValueError):
            backend.start(0)
        self.assertFalse(beside_copies._held("200002"))

    def test_an_older_copy_is_kept_while_it_plays_too(self) -> None:
        from projectionist.engine.profiles import named_profile
        from projectionist.playback.backends.file import CopyBackend

        self.make()
        asset = beside_copies.ready_asset(self.data_dir, "200002")
        del asset.identity["prepared"]
        process = SimpleNamespace(pid=1, poll=lambda: 0, terminate=lambda: None, kill=lambda: None, wait=lambda timeout=None: 0)
        backend = CopyBackend(
            asset, named_profile("chrome"), workdir=self.data_dir / "runs", ffmpeg="ffmpeg", plan="direct",
            holder="play-1", spawner=lambda argv, cwd: process,
        )
        backend.start(0)
        beside_copies.remove(self.data_dir, "200002")
        self.assertTrue(any(self.show.glob("*.projectionist")))
        backend.stop()
        beside_copies.remove(self.data_dir, "200002")
        self.assertFalse(any(self.show.glob("*.projectionist")))

    def test_an_older_copy_accepts_its_own_track(self) -> None:
        from projectionist.engine.profiles import named_profile
        from projectionist.playback.backends.file import CopyBackend

        self.make()
        asset = beside_copies.ready_asset(self.data_dir, "200002")
        del asset.identity["prepared"]
        backend = CopyBackend(asset, named_profile("chrome"), workdir=self.data_dir / "runs", ffmpeg="ffmpeg", plan="direct")
        backend.configure(audio_id="1")


class PrewarmTests(_Base):
    def _asset(self, audio_codec: str, container: str = "matroska") -> MediaAsset:
        probe = _probe(audio_codec=audio_codec, channels=2 if audio_codec == "aac" else 6)
        probe.container = container
        probe.format_name = "mov,mp4,m4a,3gp,3g2,mj2" if container == "mp4" else "matroska,webm"
        return MediaAsset(rating_key="200002", local_path=str(self.source), readable=True, probe=probe)

    def _prepare(self, asset: MediaAsset) -> str:
        from projectionist.engine.profiles import named_profile
        from projectionist.playback.prewarm import Prewarmer

        settings = SimpleNamespace(engine=SimpleNamespace(copy_budget_bytes=10_000))
        prewarmer = Prewarmer(
            data_dir=self.data_dir, settings_factory=lambda: settings, db_factory=lambda: None, runner=self.runner,
            enabled=True,
        )
        with patch("projectionist.engine.routes.describe_title", return_value=asset), patch(
            "projectionist.engine.routes.household_media_source", return_value=None
        ), patch("projectionist.engine.routes._dir", return_value=self.data_dir), patch(
            "projectionist.engine.routes._settings", return_value=SimpleNamespace(engine=SimpleNamespace())
        ):
            return prewarmer.prepare("200002", named_profile("chrome"))

    def test_audio_the_browser_cant_play_gets_a_copy_beside_the_original(self) -> None:
        self.assertEqual(self._prepare(self._asset("dts")), "made")
        self.assertTrue(any(self.show.glob("*.projectionist")))

    def test_a_ready_copy_is_used_as_it_is(self) -> None:
        self._prepare(self._asset("dts"))
        self.assertEqual(self._prepare(self._asset("dts")), "ready")
        self.assertEqual(len(self.commands), 1)

    def test_a_file_that_plays_as_it_is_is_only_read_ahead(self) -> None:
        self.assertEqual(self._prepare(self._asset("aac", container="mp4")), "warm")
        self.assertEqual(self.commands, [])

    def test_off_under_tests_unless_asked(self) -> None:
        from projectionist.playback.prewarm import Prewarmer

        self.assertTrue(os.environ.get("PYTEST_CURRENT_TEST"))
        prewarmer = Prewarmer(data_dir=self.data_dir, settings_factory=lambda: None, db_factory=lambda: None)
        self.assertFalse(prewarmer.request("200002", object()))


class PrewarmHookTests(unittest.TestCase):
    def _service(self, requests: list):
        from projectionist.playback.routes import NativePlayService

        service = NativePlayService.__new__(NativePlayService)
        service.prewarmer = SimpleNamespace(request=lambda key, profile: requests.append(key) or True)
        return service

    def test_an_episode_asks_for_the_next_one(self) -> None:
        requests: list = []
        session = SimpleNamespace(info={"media_type": "episode", "next_episode": {"rating_key": "200003"}})
        self._service(requests)._prewarm_next(session, object())
        self.assertEqual(requests, ["200003"])

    def test_a_movie_or_a_last_episode_asks_for_nothing(self) -> None:
        requests: list = []
        service = self._service(requests)
        service._prewarm_next(SimpleNamespace(info={"media_type": "movie", "next_episode": None}), object())
        service._prewarm_next(SimpleNamespace(info={"media_type": "episode", "next_episode": None}), object())
        self.assertEqual(requests, [])


class CopyWhilePausedTests(unittest.TestCase):
    """A movie that stays paused gets its copy made, once, and only when it needs one."""

    def _asked(self, *, pings: int = 1, **over) -> list:
        import threading

        from projectionist.playback.routes import NativePlayService

        requests: list = []
        service = NativePlayService.__new__(NativePlayService)
        service.prewarmer = SimpleNamespace(request=lambda key, profile: requests.append((key, profile)) or True)
        service._lock = threading.RLock()
        service._pause_copies = set()
        service.context = lambda session: SimpleNamespace(profile="chrome")
        given = {"state": "paused", "kind": "file", "plan": "audio", "quality": "original", "media_type": "movie", **over}
        session = SimpleNamespace(
            id="s1", rating_key="200002", state=given["state"], quality=given["quality"],
            step=SimpleNamespace(kind=given["kind"], plan=given["plan"]), info={"media_type": given["media_type"]},
        )
        for _ in range(pings):
            service._copy_while_paused(session)
        return requests

    def test_a_paused_movie_asks_once(self) -> None:
        for plan in ("audio", "remux", "try"):
            with self.subTest(plan=plan):
                self.assertEqual(self._asked(plan=plan, pings=3), [("200002", "chrome")])

    def test_nothing_is_made_when_it_would_not_help(self) -> None:
        for over in (
            {"state": "playing"},
            {"state": "starting"},
            {"plan": "direct"},
            {"plan": "transcode"},
            {"kind": "copy", "plan": "direct"},
            {"kind": "plex", "plan": "transcode"},
            {"quality": "720p"},
            {"media_type": "episode"},
        ):
            with self.subTest(over=over):
                self.assertEqual(self._asked(**over), [])


if __name__ == "__main__":
    unittest.main()
