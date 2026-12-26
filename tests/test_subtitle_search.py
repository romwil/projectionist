"""Find more subtitles: list what a search found, then fetch the one a person picked."""

from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from projectionist.connectors.plex import PlexClient
from projectionist.library import subtitle_search
from projectionist.library.db import Database
from projectionist.library.subtitle_cache import (
    OpenSubtitlesQuota,
    cached_subtitle_vtt,
    ensure_household_subtitle,
    write_cached,
)
from projectionist.library.subtitle_search import fetch_chosen_subtitle, search_title_subtitles
from tests.test_phase2_trust_core import _HouseholdApp

GOOD = b"1\n00:00:01,000 --> 00:00:03,000\nThe chosen line\n"
OLD = "1\n00:00:01,000 --> 00:00:03,000\nThe old line\n"
RIGHT = "The.Clockwork.Machine.1965.1080p.BluRay"
WRONG = "The.Paper.Lighthouse.1965.1080p.BluRay"
PLEX_KEY = "/library/streams/77?provider=secret-provider-path"


class _Tunarr:
    subtitle_language_primary = "en"
    subtitle_language_fallback = "es"


class _Settings:
    plex_url = "http://plex.test:32400"
    plex_token = "SECRET-TOKEN"
    opensubtitles_api_key = "SECRET-KEY"
    tunarr = _Tunarr()


def _row(file_id: int, release: str, *, language: str = "en", **attrs) -> dict:
    return {
        "attributes": {
            "language": language,
            "release": release,
            "files": [{"file_id": file_id, "file_name": attrs.pop("file_name", f"{release}.srt")}],
            **attrs,
        }
    }


class _OpenSubtitles:
    def __init__(self, rows=(), *, error: Exception | None = None, body: bytes = GOOD) -> None:
        self.rows, self.error, self.body = list(rows), error, body
        self.searches: list[dict] = []
        self.downloads: list[int] = []

    def search(self, params):
        self.searches.append(dict(params))
        if self.error:
            raise self.error
        return self.rows

    def download(self, file_id):
        self.downloads.append(file_id)
        if self.error:
            raise self.error
        return self.body, 5, None


def _stream(sid: str, title: str, *, key: str, attrs: str = "") -> str:
    return (
        f'<Stream id="{sid}" streamType="3" language="English" languageCode="eng" format="srt" '
        f'title="{title}" key="{key}" {attrs} />'
    )


class _Plex(PlexClient):
    """The real client with its HTTP calls answered from memory."""

    def __init__(self, *, found: str = "", attached: str = "", after: str | None = None, down: bool = False) -> None:
        super().__init__(_Settings.plex_url, _Settings.plex_token)
        self.found, self.attached, self.after, self.down = found, attached, after, down
        self.asked: list[str] = []

    def _request_xml(self, path: str):
        if self.down:
            raise RuntimeError("HTTP 500 from http://plex.test:32400/?X-Plex-Token=SECRET-TOKEN")
        if "/subtitles?" in path:
            return ET.fromstring(f"<MediaContainer>{self.found if 'language=en' in path else ''}</MediaContainer>")
        return ET.fromstring(
            '<MediaContainer><Video ratingKey="100" type="movie" title="The Clockwork Machine" year="1965">'
            f"<Media><Part>{self.attached}</Part></Media></Video></MediaContainer>"
        )

    def _request_empty(self, path: str, *, method: str = "GET") -> None:
        self.asked.append(f"{method} {path}")
        if self.after is not None:
            self.attached = self.after

    def fetch_subtitle_bytes(self, stream_key: str) -> bytes:
        return GOOD

    def media_file_paths(self, rating_key: str):
        return []


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.db = Database(self.data_dir / "test.db")
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO library_items (rating_key, media_type, title, year, imdb_id, updated_at) "
                "VALUES ('100', 'movie', 'The Clockwork Machine', 1965, 'tt0012345', 1)"
            )
        subtitle_search.forget_searches()

    def use(self, *, plex=None, opensubtitles=None, wait: float = 0) -> None:
        for target, value in (
            ("projectionist.library.subtitles.plex_client_from_settings", plex),
            ("projectionist.library.subtitle_search._opensubtitles", opensubtitles),
        ):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (("PLEX_WAIT_S", wait), ("PLEX_POLL_S", 0)):
            patcher = patch.object(subtitle_search, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def search(self) -> dict:
        return search_title_subtitles(_Settings(), "100", db=self.db)

    def choose(self, result_id: str) -> dict:
        return fetch_chosen_subtitle(_Settings(), "100", result_id, db=self.db, data_dir=self.data_dir)


class SearchTests(_Case):
    def test_lists_both_sources_by_name_without_downloading(self) -> None:
        opensubtitles = _OpenSubtitles([_row(1, RIGHT, hearing_impaired=True)])
        plex = _Plex(found=_stream("77", "The Clockwork Machine 1965 DVDRip", key=PLEX_KEY))
        self.use(plex=plex, opensubtitles=opensubtitles)

        payload = self.search()

        self.assertTrue(payload["ok"])
        self.assertEqual(
            [
                (r["name"], r["source"], r["language"], r["language_code"], r["hearing_impaired"], r["hash_match"])
                for r in payload["results"]
            ],
            [
                (RIGHT, "opensubtitles", "English", "en", True, False),
                ("The Clockwork Machine 1965 DVDRip", "plex", "English", "en", False, False),
            ],
        )
        self.assertEqual(opensubtitles.downloads, [])
        self.assertEqual(plex.asked, [])

    def test_searches_even_when_a_track_is_attached_and_saved(self) -> None:
        write_cached("100", "en", OLD, data_dir=self.data_dir)
        attached = _stream("9", RIGHT, key="/library/streams/9")
        self.use(plex=_Plex(attached=attached), opensubtitles=_OpenSubtitles([_row(1, RIGHT)]))
        self.assertEqual([r["name"] for r in self.search()["results"]], [RIGHT])

    def test_files_for_another_title_are_left_out(self) -> None:
        self.use(
            plex=_Plex(found=_stream("77", WRONG, key=PLEX_KEY)),
            opensubtitles=_OpenSubtitles([_row(1, WRONG), _row(2, RIGHT)]),
        )
        self.assertEqual([r["name"] for r in self.search()["results"]], [RIGHT])

    def test_a_file_matched_to_the_video_is_kept_and_first(self) -> None:
        self.use(
            opensubtitles=_OpenSubtitles(
                [_row(2, RIGHT, download_count=900), _row(1, "cwm-odd-name", moviehash_match=True)]
            )
        )
        self.assertEqual(
            [(r["name"], r["hash_match"]) for r in self.search()["results"]],
            [("cwm-odd-name", True), (RIGHT, False)],
        )

    def test_the_file_name_can_vouch_for_an_odd_release_name(self) -> None:
        self.use(opensubtitles=_OpenSubtitles([_row(1, "1080p BluRay GRP", file_name=f"{RIGHT}.srt")]))
        self.assertEqual([r["name"] for r in self.search()["results"]], [f"{RIGHT}.srt"])

    def test_household_language_first_then_the_most_downloaded(self) -> None:
        self.use(
            opensubtitles=_OpenSubtitles(
                [
                    _row(1, RIGHT + ".ES", language="es", download_count=999),
                    _row(2, RIGHT + ".A", download_count=1),
                    _row(3, RIGHT + ".B", download_count=50),
                    _row(4, RIGHT + ".FR", language="fr"),
                    _row(5, RIGHT + ".Forced", foreign_parts_only=True),
                ]
            )
        )
        self.assertEqual([r["name"][len(RIGHT):] for r in self.search()["results"]], [".B", ".A", ".ES"])

    def test_the_same_file_from_both_sources_is_listed_once(self) -> None:
        self.use(
            plex=_Plex(found=_stream("77", RIGHT, key=PLEX_KEY)),
            opensubtitles=_OpenSubtitles([_row(1, RIGHT)]),
        )
        self.assertEqual(len(self.search()["results"]), 1)

    def test_no_token_key_or_provider_path_reaches_the_browser(self) -> None:
        self.use(
            plex=_Plex(found=_stream("77", RIGHT, key=PLEX_KEY)),
            opensubtitles=_OpenSubtitles(error=RuntimeError("HTTP 500 from https://x/?k=SECRET-KEY")),
        )
        text = json.dumps(self.search())
        self.assertIn(RIGHT, text)
        self.assertNotIn("SECRET", text)
        self.assertNotIn("secret-provider-path", text)

    def test_nothing_found_is_not_an_error(self) -> None:
        self.use(plex=_Plex(), opensubtitles=_OpenSubtitles())
        payload = self.search()
        self.assertTrue(payload["ok"])
        self.assertEqual((payload["results"], payload["reason"]), ([], "none_found"))
        self.assertTrue(payload["message"])

    def test_a_failed_search_says_so(self) -> None:
        self.use(plex=_Plex(down=True), opensubtitles=_OpenSubtitles(error=RuntimeError("boom")))
        payload = self.search()
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["reason"], "error")
        self.assertNotIn("SECRET", json.dumps(payload))

    def test_nowhere_to_search_says_so(self) -> None:
        self.use()
        self.assertEqual(self.search()["reason"], "not_set_up")


class ChooseTests(_Case):
    def test_the_chosen_opensubtitles_file_replaces_the_saved_one(self) -> None:
        write_cached("100", "en", OLD, data_dir=self.data_dir)
        opensubtitles = _OpenSubtitles([_row(1, RIGHT), _row(2, RIGHT + ".Other")])
        self.use(plex=_Plex(), opensubtitles=opensubtitles)
        wanted = next(r for r in self.search()["results"] if r["name"].endswith(".Other"))

        payload = self.choose(wanted["id"])

        self.assertTrue(payload["ok"])
        self.assertEqual(opensubtitles.downloads, [2])
        self.assertEqual(payload["stream_id"], "cached-en")
        self.assertIn("cached-en", [row["id"] for row in payload["streams"]])
        self.assertIn("The chosen line", cached_subtitle_vtt("100", "cached-en", data_dir=self.data_dir) or "")

    def test_a_second_language_is_listed_beside_the_first(self) -> None:
        write_cached("100", "en", OLD, data_dir=self.data_dir)
        self.use(plex=_Plex(), opensubtitles=_OpenSubtitles([_row(1, RIGHT, language="es")]))
        payload = self.choose(self.search()["results"][0]["id"])
        self.assertEqual(payload["stream_id"], "cached-es")
        self.assertEqual([row["id"] for row in payload["streams"]], ["cached-en", "cached-es"])

    def test_a_choice_survives_a_restart(self) -> None:
        opensubtitles = _OpenSubtitles([_row(1, RIGHT)])
        self.use(plex=_Plex(), opensubtitles=opensubtitles)
        chosen = self.search()["results"][0]["id"]
        subtitle_search.forget_searches()
        self.assertTrue(self.choose(chosen)["ok"])
        self.assertEqual(opensubtitles.downloads, [1])

    def test_only_a_file_from_this_titles_search_can_be_chosen(self) -> None:
        opensubtitles = _OpenSubtitles([_row(1, RIGHT)])
        self.use(plex=_Plex(), opensubtitles=opensubtitles)
        payload = self.choose("not-a-result")
        self.assertEqual((payload["ok"], payload["reason"]), (False, "unknown_result"))
        self.assertEqual(opensubtitles.downloads, [])

    def test_plex_fetches_the_chosen_file_and_it_is_saved(self) -> None:
        old = _stream("9", RIGHT + ".Old", key="/library/streams/9")
        plex = _Plex(
            found=_stream("77", RIGHT, key=PLEX_KEY),
            attached=old,
            after=old + _stream("10", RIGHT, key="/library/streams/10", attrs='providerTitle="OpenSubtitles"'),
        )
        self.use(plex=plex, wait=5)
        payload = self.choose(self.search()["results"][0]["id"])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["stream_id"], "cached-en")
        self.assertEqual(len(plex.asked), 1)
        self.assertIn("The chosen line", cached_subtitle_vtt("100", "cached-en", data_dir=self.data_dir) or "")
        self.assertNotIn("SECRET", json.dumps(payload))

    def test_a_file_plex_already_has_is_not_fetched_again(self) -> None:
        plex = _Plex(
            found=_stream("77", RIGHT, key=PLEX_KEY), attached=_stream("9", RIGHT, key="/library/streams/9")
        )
        self.use(plex=plex)
        self.assertEqual(self.choose(self.search()["results"][0]["id"])["stream_id"], "cached-en")
        self.assertEqual(plex.asked, [])

    def test_the_attached_sdh_file_is_not_taken_for_the_plain_one(self) -> None:
        sdh = _stream("9", RIGHT, key="/library/streams/9", attrs='hearingImpaired="1"')
        plex = _Plex(
            found=_stream("77", RIGHT, key=PLEX_KEY),
            attached=sdh,
            after=sdh + _stream("10", RIGHT, key="/library/streams/10"),
        )
        self.use(plex=plex, wait=5)
        with patch.object(plex, "fetch_subtitle_bytes", return_value=GOOD) as fetched:
            self.choose(self.search()["results"][0]["id"])
        self.assertEqual(len(plex.asked), 1)
        self.assertEqual([call.args[0] for call in fetched.call_args_list], ["/library/streams/10?encoding=utf-8"])

    def test_another_file_that_appears_meanwhile_is_not_saved(self) -> None:
        plex = _Plex(
            found=_stream("77", RIGHT, key=PLEX_KEY),
            after=_stream("10", RIGHT + ".Other", key="/library/streams/10"),
        )
        self.use(plex=plex)
        payload = self.choose(self.search()["results"][0]["id"])
        self.assertEqual(payload["reason"], "download_started")
        self.assertIsNone(cached_subtitle_vtt("100", "cached-en", data_dir=self.data_dir))

    def _fetched(self, plex: _Plex) -> list[str]:
        """Choose the first result; the addresses of the files read from Plex."""
        with patch.object(plex, "fetch_subtitle_bytes", return_value=GOOD) as fetched:
            self.choose(self.search()["results"][0]["id"])
        return [call.args[0].split("?")[0] for call in fetched.call_args_list]

    def test_the_sdh_file_that_arrives_first_is_not_taken_for_the_plain_one(self) -> None:
        plex = _Plex(
            found=_stream("77", RIGHT, key=PLEX_KEY),
            after=_stream("10", RIGHT, key="/library/streams/10", attrs='hearingImpaired="1"')
            + _stream("11", RIGHT, key="/library/streams/11"),
        )
        self.use(plex=plex, wait=5)
        self.assertEqual(self._fetched(plex), ["/library/streams/11"])

    def test_a_download_that_lost_its_sdh_mark_is_used_when_nothing_better_comes(self) -> None:
        plex = _Plex(
            found=_stream("77", RIGHT, key=PLEX_KEY, attrs='hearingImpaired="1"'),
            after=_stream("10", RIGHT, key="/library/streams/10"),
        )
        self.use(plex=plex)
        self.assertEqual(self._fetched(plex), ["/library/streams/10"])

    def test_a_forced_track_with_the_same_name_is_not_the_chosen_file(self) -> None:
        forced = _stream("9", RIGHT, key="/library/streams/9", attrs='forced="1"')
        plex = _Plex(
            found=_stream("77", RIGHT, key=PLEX_KEY),
            attached=forced,
            after=forced + _stream("10", RIGHT, key="/library/streams/10"),
        )
        self.use(plex=plex, wait=5)
        self.assertEqual(self._fetched(plex), ["/library/streams/10"])

    def test_a_shown_file_can_be_chosen_after_a_restart_when_the_other_source_is_back(self) -> None:
        opensubtitles = _OpenSubtitles([_row(1, RIGHT)], error=RuntimeError("down"))
        plex = _Plex(
            found=_stream("77", RIGHT, key=PLEX_KEY), attached=_stream("9", RIGHT, key="/library/streams/9")
        )
        self.use(plex=plex, opensubtitles=opensubtitles)
        shown = self.search()["results"][0]
        self.assertEqual(shown["source"], "plex")
        subtitle_search.forget_searches()
        opensubtitles.error = None
        self.assertEqual(self.choose(shown["id"])["stream_id"], "cached-en")

    def test_a_small_change_in_the_name_is_still_the_chosen_file(self) -> None:
        plex = _Plex(
            found=_stream("77", RIGHT, key=PLEX_KEY),
            after=_stream("10", RIGHT.replace(".", " ") + ".srt", key="/library/streams/10"),
        )
        self.use(plex=plex)
        self.assertEqual(self.choose(self.search()["results"][0]["id"])["stream_id"], "cached-en")

    def test_an_attached_file_is_known_by_its_own_title_when_listed_by_another(self) -> None:
        shown = f'displayTitle="{RIGHT}" hashMatch="1"'
        plex = _Plex(
            found=_stream("77", "retail-disc-rip", key=PLEX_KEY, attrs=shown),
            attached=_stream("9", "retail-disc-rip", key="/library/streams/9", attrs='hashMatch="1"'),
        )
        self.use(plex=plex)
        found = self.search()["results"][0]
        self.assertEqual(found["name"], RIGHT)
        self.assertEqual(self.choose(found["id"])["stream_id"], "cached-en")
        self.assertEqual(plex.asked, [])

    def test_an_automatic_fetch_that_ends_later_keeps_the_chosen_file(self) -> None:
        """Play looks for a file by itself; a choice made meanwhile must win."""
        chosen = GOOD.decode()

        class _Slow(_OpenSubtitles):
            def download(inner, file_id):  # noqa: N805
                write_cached("100", "en", chosen, data_dir=self.data_dir, source="opensubtitles")
                return OLD.encode(), 5, None

        payload = ensure_household_subtitle(
            _Settings(), "100", db=self.db, data_dir=self.data_dir, plex_client=_Plex(),
            opensubtitles=_Slow([_row(1, RIGHT)]),
        )
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["reason"], "already_cached")
        self.assertIn("The chosen line", cached_subtitle_vtt("100", "cached-en", data_dir=self.data_dir) or "")

    def test_an_automatic_copy_from_plex_keeps_the_chosen_file(self) -> None:
        plex = _Plex(attached=_stream("9", RIGHT, key="/library/streams/9"))

        def slow(_key: str) -> bytes:
            write_cached("100", "en", GOOD.decode(), data_dir=self.data_dir, source="opensubtitles")
            return OLD.encode()

        with patch.object(plex, "fetch_subtitle_bytes", side_effect=slow):
            payload = ensure_household_subtitle(
                _Settings(), "100", db=self.db, data_dir=self.data_dir, plex_client=plex
            )
        self.assertEqual(payload["reason"], "already_cached")
        self.assertIn("The chosen line", cached_subtitle_vtt("100", "cached-en", data_dir=self.data_dir) or "")

    def test_plex_still_working_is_said_plainly(self) -> None:
        plex = _Plex(found=_stream("77", RIGHT, key=PLEX_KEY))
        self.use(plex=plex)
        chosen = self.search()["results"][0]["id"]
        payload = self.choose(chosen)
        self.assertEqual((payload["ok"], payload["reason"], payload["stream_id"]), (True, "download_started", ""))
        self.assertIn("Choose it again", payload["message"])

        plex.attached = _stream("10", RIGHT, key="/library/streams/10")
        self.assertEqual(self.choose(chosen)["stream_id"], "cached-en")
        self.assertEqual(len(plex.asked), 1)

    def test_a_file_we_cannot_draw_leaves_the_saved_one_alone(self) -> None:
        write_cached("100", "en", OLD, data_dir=self.data_dir)
        self.use(plex=_Plex(), opensubtitles=_OpenSubtitles([_row(1, RIGHT)], body=b"<html>no</html>"))
        payload = self.choose(self.search()["results"][0]["id"])
        self.assertEqual((payload["ok"], payload["reason"]), (False, "unreadable"))
        self.assertIn("The old line", cached_subtitle_vtt("100", "cached-en", data_dir=self.data_dir) or "")

    def test_the_download_limit_is_named(self) -> None:
        opensubtitles = _OpenSubtitles([_row(1, RIGHT)])
        self.use(plex=_Plex(), opensubtitles=opensubtitles)
        chosen = self.search()["results"][0]["id"]
        opensubtitles.error = OpenSubtitlesQuota("limit")
        payload = self.choose(chosen)
        self.assertEqual((payload["ok"], payload["reason"]), (False, "quota"))
        self.assertIn("limit", payload["message"])


class RouteTests(_HouseholdApp):
    def setUp(self) -> None:
        super().setUp()
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO library_items (rating_key, media_type, title, year, content_rating, updated_at) "
                "VALUES ('100', 'movie', 'The Clockwork Machine', 1965, 'R', 1)"
            )

    def _post(self, client, **body):
        return client.post("/api/library/items/100/subtitles/choose", json=body)

    def test_a_member_searches_and_chooses(self) -> None:
        member = self._client_for("member")
        with patch.object(subtitle_search, "search_title_subtitles", return_value={"ok": True, "results": []}) as search:
            answer = member.get("/api/library/items/100/subtitles/search")
        self.assertEqual((answer.status_code, answer.json()), (200, {"ok": True, "results": []}))
        self.assertEqual(search.call_args.args[1], "100")
        with patch.object(subtitle_search, "fetch_chosen_subtitle", return_value={"ok": True}) as choose:
            self.assertEqual(self._post(member, result_id="abc").status_code, 200)
        self.assertEqual(choose.call_args.args[1:3], ("100", "abc"))
        self.assertEqual(self._post(member).status_code, 422)

    def test_a_youth_member_above_their_limit_is_refused(self) -> None:
        youth = self._client_for("youth")
        with patch.object(subtitle_search, "search_title_subtitles") as search:
            self.assertEqual(youth.get("/api/library/items/100/subtitles/search").status_code, 403)
        search.assert_not_called()
        self.assertEqual(self._post(youth, result_id="abc").status_code, 403)

    def test_an_unknown_title_is_not_found(self) -> None:
        self.assertEqual(
            self._client_for("member").get("/api/library/items/999/subtitles/search").status_code, 404
        )

    def test_the_browser_never_keeps_a_saved_file_that_can_be_replaced(self) -> None:
        write_cached("100", "en", OLD, data_dir=self.data_dir)
        answer = self._client_for("member").get("/api/library/items/100/subtitles/cached-en/file")
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.headers["cache-control"], "private, no-store")


if __name__ == "__main__":
    unittest.main()
