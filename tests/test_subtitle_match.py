"""A subtitle file has to be for the title that is playing."""

from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

from projectionist.connectors.plex import PlexClient
from projectionist.library.subtitle_match import SubtitleTitle, release_matches

FILM = SubtitleTitle(names=("The Clockwork Machine",), year=1965)
EPISODE = SubtitleTitle(names=("Harbor Lights",), season=2, episode=3, episode_name="Low Tide")


class ReleaseMatchTests(unittest.TestCase):
    def check(self, title: SubtitleTitle, cases: dict[str, bool]) -> None:
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(release_matches(name, title), expected)

    def test_a_film(self) -> None:
        self.check(
            FILM,
            {
                "The Clockwork Machine": True,
                "The.Clockwork.Machine.1965.1080p.BluRay.x264-[GRP]": True,
                "Clockwork Machine, The (1965)": True,
                "[site.example] The Clockwork Machine 1966 DVDRip": True,
                "The.Clockwork.Machine.Directors.Cut.1965.srt": True,
                "The.Clockwork.Machine.en.srt": True,
                "The.Clockwork.Machine.2004.1080p": False,
                "The.Clockwork.Machine.Returns.1965.1080p": False,
                "The.Clockwork.Machine.2.1967": False,
                "Clock": False,
                "Those Brave Men and Their Clockwork Machine 1965": False,
                "English": False,
                "": False,
            },
        )

    def test_punctuation_accents_and_ampersands(self) -> None:
        self.check(SubtitleTitle(names=("Spider-Boy & Zoë’s Day",)), {"SpiderBoy.and.Zoes.Day.2001": True})
        self.check(SubtitleTitle(names=("(500) Lanterns",), year=2009), {"(500).Lanterns.2009.720p": True})
        self.check(SubtitleTitle(names=("The Lantern", "La Linterna")), {"La.Linterna.1999.DVDRip": True})
        self.check(SubtitleTitle(names=("1931",), year=2019), {"1931.2019.1080p": True, "1931": True})

    def test_an_episode(self) -> None:
        self.check(
            EPISODE,
            {
                "Harbor.Lights.S02E03.720p.WEB": True,
                "Harbor Lights - 2x03 - Low Tide": True,
                "Harbor.Lights.2011.S02E03": True,
                "Harbor.Lights.S02E02E03.720p": True,
                "Harbor.Lights.S02E02-E04": True,
                "Harbor Lights Season 2 Episode 3": True,
                "Harbor Lights - Low Tide": True,
                "Harbor.Lights.S02E04.720p": False,
                "Harbor.Lights.S01E03": False,
                "Harbor.Lights.UK.S02E03": False,
                "Other.Lights.S02E03": False,
                "Harbor Lights": False,
            },
        )

    def test_an_episode_whose_name_starts_with_an_article(self) -> None:
        title = SubtitleTitle(names=("Harbor Lights",), season=2, episode=4, episode_name="The Long Pier")
        self.check(title, {"Harbor Lights - The Long Pier": True, "Harbor Lights - Long Pier": True, "Harbor Lights - The Pier": False})

    def test_a_show_named_with_its_country_or_year(self) -> None:
        us = SubtitleTitle(names=("Harbor Lights (US)",), season=1, episode=1)
        self.check(us, {"Harbor.Lights.US.S01E01": True, "Harbor.Lights.S01E01": True, "Harbor.Lights.UK.S01E01": False})
        dated = SubtitleTitle(names=("Harbor Lights (2005)",), season=1, episode=1)
        self.check(dated, {"Harbor.Lights.2005.S01E01": True, "Harbor.Lights.1963.S01E01": False})


def _stream(sid: str, title: str, **extra: str) -> str:
    attrs = {"providerTitle": "OpenSubtitles", "key": f"/library/streams/{sid}", **extra}
    rest = " ".join(f'{key}="{value}"' for key, value in attrs.items() if value)
    return f'<Stream id="{sid}" streamType="3" languageCode="eng" format="srt" title="{title}" {rest} />'


class PlexTracksTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = PlexClient("http://plex.test:32400", "token")

    def item(self, *streams: str) -> str:
        return (
            '<MediaContainer><Video type="movie" title="The Clockwork Machine" year="1965"><Media><Part>'
            + "".join(streams)
            + "</Part></Media></Video></MediaContainer>"
        )

    def ids(self, attached: str, found: str = "") -> list[str]:
        def answer(path: str) -> ET.Element:
            return ET.fromstring(found if "/subtitles?" in path else attached)

        with patch.object(self.client, "_request_xml", side_effect=answer):
            rows = self.client.search_subtitles("42") if found else self.client.list_subtitle_streams("42")
        return [row.id for row in rows]

    def test_a_downloaded_track_for_another_film_is_left_out(self) -> None:
        self.assertEqual(
            self.ids(
                self.item(
                    _stream("1", "Clock"),
                    _stream("2", "The.Clockwork.Machine.1965.DVDRip"),
                    _stream("3", ""),
                    _stream("4", "Anything", hashMatch="1"),
                    _stream("5", "Commentary", providerTitle="", index="3"),
                    _stream("6", "SDH", providerTitle="Local Media Assets"),
                )
            ),
            ["2", "3", "4", "5", "6"],
        )

    def test_a_search_keeps_only_this_film(self) -> None:
        found = "<MediaContainer>" + "".join(
            [
                _stream("1", "Clock"),
                _stream("2", ""),
                _stream("3", "Those Brave Men 1965"),
                _stream("4", "The.Clockwork.Machine.1965.1080p"),
            ]
        ) + "</MediaContainer>"
        self.assertEqual(self.ids(self.item(), found), ["4"])

    def test_nothing_is_downloaded_when_every_result_is_another_film(self) -> None:
        from types import SimpleNamespace

        from projectionist.library.subtitles import download_preferred_subtitles

        found = f"<MediaContainer>{_stream('9', 'Those Brave Men 1965')}</MediaContainer>"
        attached = self.item(_stream("1", "Clock"))
        settings = SimpleNamespace(
            tunarr=SimpleNamespace(subtitle_language_primary="en", subtitle_language_fallback="")
        )
        with (
            patch("projectionist.library.subtitles.plex_client_from_settings", return_value=self.client),
            patch.object(
                self.client, "_request_xml", side_effect=lambda p: ET.fromstring(found if "/subtitles?" in p else attached)
            ),
            patch.object(self.client, "download_subtitle") as download,
        ):
            result = download_preferred_subtitles(settings, "42")
        download.assert_not_called()
        self.assertEqual((result["ok"], result["reason"], result["streams"]), (False, "none_found", []))


if __name__ == "__main__":
    unittest.main()
