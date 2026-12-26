"""Plex subtitle list / search / download helpers (P1e)."""

from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

from projectionist.connectors.plex import PlexClient, PlexSubtitleStream
from projectionist.library.subtitles import (
    DOWNLOAD_SOFT_FAIL,
    NO_CAPTIONS_AIRING,
    download_preferred_subtitles,
    has_preferred_subtitle,
    language_matches,
    pick_search_candidate,
    list_item_subtitles,
    live_subtitles_payload,
    normalize_subtitle_language,
    preferred_subtitle_languages,
    srt_to_vtt,
)


class PlexStreamCatalogTests(unittest.TestCase):
    def test_a_listing_keeps_container_codec_profile_level_and_bit_depth(self) -> None:
        import xml.etree.ElementTree as ET

        from projectionist.connectors.plex import title_streams_from_element

        element = ET.fromstring(
            """
            <Video ratingKey="900002" title="Example HEVC Film">
              <Media container="mkv">
                <Part>
                  <Stream streamType="1" codec="hevc" profile="Main 10" level="186" bitDepth="10" index="0" />
                  <Stream streamType="2" codec="dts" channels="6" index="1" />
                  <Stream streamType="3" codec="srt" languageCode="eng" index="2" />
                </Part>
              </Media>
            </Video>
            """
        )
        row = title_streams_from_element(element)
        self.assertEqual(row["rating_key"], "900002")
        self.assertEqual(row["container"], "mkv")
        self.assertEqual(row["streams"][0]["level"], "186")
        self.assertEqual(row["streams"][0]["bit_depth"], 10)
        self.assertEqual(row["streams"][0]["profile"], "Main 10")
        self.assertEqual(row["streams"][2]["codec"], "subrip")

    def test_a_listing_keeps_frame_size_and_hdr_without_ffprobe(self) -> None:
        from projectionist.connectors.plex import title_streams_from_element

        element = ET.fromstring(
            """
            <Video ratingKey="161000" title="A large film">
              <Media container="mkv" videoResolution="4k" colorTrc="smpte2084">
                <Part>
                  <Stream streamType="1" codec="hevc" profile="Main 10" level="153"
                          bitDepth="10" width="3840" height="2160" DOVIPresent="1" index="0" />
                  <Stream streamType="2" codec="eac3" channels="6" index="1" />
                </Part>
              </Media>
            </Video>
            """
        )
        row = title_streams_from_element(element)
        video = row["streams"][0]
        self.assertEqual(video["width"], 3840)
        self.assertEqual(video["height"], 2160)
        self.assertEqual(video["hdr"], "dolby-vision")

        listed = ET.fromstring(
            """
            <Video ratingKey="161001" title="Resolution only">
              <Media container="mkv" videoResolution="1080" />
            </Video>
            """
        )
        # No stream list, so there is nothing to plan. The Media-only fallback
        # needs a video codec. This one has neither, and stays empty.
        self.assertIsNone(title_streams_from_element(listed))
        fallback = ET.fromstring(
            """
            <Video ratingKey="161002" title="Codec on the media">
              <Media container="mkv" videoCodec="hevc" videoResolution="4k" colorTrc="smpte2084" />
            </Video>
            """
        )
        media_row = title_streams_from_element(fallback)
        self.assertEqual(media_row["streams"][0]["height"], 2160)
        self.assertEqual(media_row["streams"][0]["hdr"], "hdr10")
        self.assertTrue(media_row["streams"][0]["hdr_known"])

        summary = ET.fromstring(
            """
            <Video ratingKey="161003" title="Summary only">
              <Media container="mkv" videoCodec="hevc" videoProfile="main 10"
                     videoResolution="1080" width="1920" height="1080" />
            </Video>
            """
        )
        summary_row = title_streams_from_element(summary)
        summary_video = summary_row["streams"][0]
        self.assertEqual(summary_video["codec"], "hevc")
        self.assertEqual(summary_video["level"], "")
        self.assertEqual(summary_video["bit_depth"], 10)
        self.assertEqual(summary_video["hdr"], "")
        self.assertFalse(summary_video["hdr_known"])
        self.assertEqual(summary_video["height"], 1080)


class PlexSubtitleClientTests(unittest.TestCase):
    def _client(self) -> PlexClient:
        return PlexClient("http://plex.test:32400", "token")

    def test_list_subtitle_streams_parses_labels(self) -> None:
        xml = """
        <MediaContainer>
          <Video ratingKey="42" type="movie" title="Heat">
            <Media>
              <Part>
                <Stream id="1" streamType="1" codec="h264" />
                <Stream id="2" streamType="2" codec="aac" />
                <Stream id="9" streamType="3" language="English" languageCode="eng"
                        displayTitle="English (SRT External)" format="srt"
                        key="/library/streams/9" external="1" hearingImpaired="1" />
                <Stream id="10" streamType="3" language="Spanish" languageCode="spa"
                        displayTitle="Spanish" format="srt" forced="1"
                        key="/library/streams/10" />
              </Part>
            </Media>
          </Video>
        </MediaContainer>
        """
        client = self._client()
        with patch.object(client, "_request_xml", return_value=ET.fromstring(xml)):
            streams = client.list_subtitle_streams("42")
        self.assertEqual(len(streams), 2)
        self.assertTrue(streams[0].hearing_impaired)
        self.assertTrue(streams[0].external)
        self.assertIn("SDH", streams[0].to_dict()["label"])
        self.assertTrue(streams[1].forced)

    def test_subtitle_source_classification_from_plex_xml(self) -> None:
        xml = """
        <MediaContainer>
          <Video ratingKey="42" type="movie" title="Sample Film">
            <Media>
              <Part>
                <Stream id="101" streamType="3" index="2" language="English" languageCode="eng"
                        displayTitle="English (SRT)" format="srt" />
                <Stream id="102" streamType="3" language="English" languageCode="eng"
                        displayTitle="English (SRT External)" format="srt"
                        key="/library/streams/102" external="1" />
                <Stream id="103" streamType="3" language="Spanish" languageCode="spa"
                        displayTitle="Spanish (SRT External)" format="srt"
                        key="/library/streams/103" />
                <Stream id="104" streamType="3" language="French" languageCode="fra"
                        displayTitle="French" format="srt"
                        key="/library/streams/104" external="1"
                        providerTitle="OpenSubtitles.com" hashMatch="1" fpsAdjusted="25" />
                <Stream id="105" streamType="3" language="German" languageCode="deu"
                        displayTitle="German" format="srt"
                        key="/library/streams/105" external="1" providerTitle="Plex" />
                <Stream id="106" streamType="3" language="Italian" languageCode="ita"
                        displayTitle="Italian" format="srt" key="/library/streams/106" />
              </Part>
            </Media>
          </Video>
        </MediaContainer>
        """
        client = self._client()
        with patch.object(client, "_request_xml", return_value=ET.fromstring(xml)):
            streams = [s.to_dict() for s in client.list_subtitle_streams("42")]
        by_id = {row["id"]: row for row in streams}
        self.assertEqual(by_id["101"]["source"], "embedded")
        self.assertFalse(by_id["101"]["hash_match"])
        self.assertIsNone(by_id["101"]["fps_adjusted"])

        self.assertEqual(by_id["102"]["source"], "sidecar")
        self.assertFalse(by_id["102"]["hash_match"])
        self.assertIsNone(by_id["102"]["fps_adjusted"])

        self.assertEqual(by_id["103"]["source"], "sidecar")

        self.assertEqual(by_id["104"]["source"], "opensubtitles")
        self.assertTrue(by_id["104"]["hash_match"])
        self.assertEqual(by_id["104"]["fps_adjusted"], 25.0)

        self.assertEqual(by_id["105"]["source"], "plex")
        self.assertFalse(by_id["105"]["hash_match"])

        self.assertEqual(by_id["106"]["source"], "plex")
        self.assertFalse(by_id["106"]["hash_match"])
        self.assertIsNone(by_id["106"]["fps_adjusted"])

    def test_search_subtitles_classifies_opensubtitles_and_plex(self) -> None:
        xml = """
        <MediaContainer>
          <Stream id="201" key="provider://opensubtitles/201" languageCode="en"
                  format="srt" providerTitle="OpenSubtitles.com" moviehashMatch="1" />
          <Stream id="202" key="provider://plex/202" languageCode="en"
                  format="srt" providerTitle="Plex" />
        </MediaContainer>
        """
        client = self._client()
        with patch.object(client, "_request_xml", return_value=ET.fromstring(xml)):
            streams = [s.to_dict() for s in client.search_subtitles("42")]
        self.assertEqual(streams[0]["source"], "opensubtitles")
        self.assertTrue(streams[0]["hash_match"])
        self.assertEqual(streams[1]["source"], "plex")
        self.assertFalse(streams[1]["hash_match"])

    def test_search_and_download_hit_pms_paths(self) -> None:
        client = self._client()
        search_xml = """
        <MediaContainer>
          <Stream id="99" key="provider://sub/99" languageCode="en"
                  displayTitle="English" format="srt" />
        </MediaContainer>
        """
        paths: list[str] = []

        def fake_xml(path: str):
            paths.append(path)
            return ET.fromstring(search_xml)

        empty_paths: list[str] = []

        def fake_empty(path: str, *, method: str = "GET") -> None:
            empty_paths.append(f"{method}:{path}")

        with patch.object(client, "_request_xml", side_effect=fake_xml):
            hits = client.search_subtitles("42", language="en")
        self.assertEqual(len(hits), 1)
        self.assertTrue(hits[0].searchable)
        self.assertIn("/library/metadata/42/subtitles?", paths[0])
        self.assertIn("language=en", paths[0])

        with patch.object(client, "_request_empty", side_effect=fake_empty):
            client.download_subtitle("42", "provider://sub/99")
        self.assertEqual(len(empty_paths), 1)
        self.assertTrue(empty_paths[0].startswith("PUT:"))
        self.assertIn("key=provider", empty_paths[0])


class SubtitleServiceTests(unittest.TestCase):
    def test_normalize_and_match_language(self) -> None:
        self.assertEqual(normalize_subtitle_language("en-US"), "en")
        self.assertEqual(normalize_subtitle_language("eng"), "eng")
        stream = PlexSubtitleStream(id="1", language="English", language_code="eng")
        self.assertTrue(language_matches(stream, "en"))
        self.assertTrue(has_preferred_subtitle([stream], ["en"]))
        pgs = PlexSubtitleStream(id="2", language="English", language_code="eng", format="pgs")
        self.assertFalse(has_preferred_subtitle([pgs], ["en"]))
        self.assertIsNone(pick_search_candidate([pgs]))
        srt_hit = PlexSubtitleStream(
            id="3", language="English", language_code="eng", format="srt", key="provider://sub/3"
        )
        self.assertEqual(pick_search_candidate([pgs, srt_hit]).id, "3")

    def test_pgs_only_english_still_asks_plex_for_text(self) -> None:
        class _Tunarr:
            subtitle_language_primary = "en"
            subtitle_language_fallback = ""

        class _Settings:
            plex_url = "http://plex.test:32400"
            plex_token = "token"
            tunarr = _Tunarr()

        pgs = PlexSubtitleStream(id="9", language="English", language_code="eng", format="pgs")
        srt = PlexSubtitleStream(
            id="10",
            language="English",
            language_code="eng",
            format="srt",
            key="provider://sub/10",
        )
        attached = PlexSubtitleStream(
            id="11",
            language="English",
            language_code="eng",
            format="srt",
            key="/library/streams/11",
        )
        client = PlexClient("http://plex.test:32400", "token")
        lists = [[pgs], [pgs, attached]]
        with (
            patch(
                "projectionist.library.subtitles.plex_client_from_settings",
                return_value=client,
            ),
            patch.object(client, "list_subtitle_streams", side_effect=lists),
            patch.object(client, "search_subtitles", return_value=[srt]) as search,
            patch.object(client, "download_subtitle") as download,
        ):
            result = download_preferred_subtitles(_Settings(), "42")
        self.assertTrue(result["ok"])
        self.assertTrue(result["downloaded"])
        search.assert_called()
        download.assert_called()
        self.assertTrue(any(row.get("renderable") for row in result["streams"]))

    def test_reading_a_saved_subtitle_again_changes_nothing(self) -> None:
        once = srt_to_vtt("1\n00:00:01,000 --> 00:00:02,000\nTom & <i>Jerry</i> <script>x</script>\n")
        self.assertIn("Tom &amp; <i>Jerry</i> &lt;script&gt;x&lt;/script&gt;", once)
        self.assertEqual(srt_to_vtt(once), once)

    def test_srt_to_vtt(self) -> None:
        srt = "1\n00:00:01,000 --> 00:00:02,000\nHello\n"
        vtt = srt_to_vtt(srt)
        self.assertTrue(vtt.startswith("WEBVTT"))
        self.assertIn("00:00:01.000 --> 00:00:02.000", vtt)
        self.assertNotIn("\n1\n", f"\n{vtt}")

    def test_list_and_download_soft_fail(self) -> None:
        class _Tunarr:
            subtitle_language_primary = "en"
            subtitle_language_fallback = ""

        class _Settings:
            plex_url = "http://plex.test:32400"
            plex_token = "token"
            tunarr = _Tunarr()

        settings = _Settings()
        client = PlexClient("http://plex.test:32400", "token")

        with (
            patch(
                "projectionist.library.subtitles.plex_client_from_settings",
                return_value=client,
            ),
            patch.object(client, "list_subtitle_streams", return_value=[]),
            patch.object(client, "search_subtitles", return_value=[]),
        ):
            listed = list_item_subtitles(settings, "1")
            self.assertTrue(listed["ok"])
            self.assertFalse(listed["has_preferred"])
            result = download_preferred_subtitles(settings, "1")
            self.assertFalse(result["ok"])
            self.assertEqual(result["reason"], "none_found")
            self.assertIn("Plex couldn’t find", result["message"])
            self.assertEqual(result["message"], DOWNLOAD_SOFT_FAIL)

        bare = type("S", (), {"plex_url": "", "plex_token": "", "tunarr": _Tunarr()})()
        listed = list_item_subtitles(bare, "1")
        self.assertFalse(listed["ok"])
        self.assertEqual(listed["reason"], "plex_unconfigured")

    def test_live_payload_honest_empty_without_mapping(self) -> None:
        class _Tunarr:
            subtitle_language_primary = "en"
            subtitle_language_fallback = "es"

        class _Settings:
            plex_url = ""
            plex_token = ""
            tunarr = _Tunarr()

        payload = live_subtitles_payload(
            _Settings(),
            channel_id="ch-1",
            now_program={"title": "OTA News", "plex_rating_key": None},
        )
        self.assertEqual(payload["empty_message"], NO_CAPTIONS_AIRING)
        self.assertEqual(payload["reason"], "no_plex_mapping")
        self.assertEqual(preferred_subtitle_languages(_Settings()), ["en", "es"])


class ChannelCreateSubtitlesTests(unittest.TestCase):
    def test_channel_create_body_respects_settings_default(self) -> None:
        from projectionist.config_store import TunarrSettings
        from projectionist.live_channels.publish import channel_create_body
        from projectionist.live_channels.recipes import ChannelRecipe

        recipe = ChannelRecipe(name="Mystery", number=100, source="motif")
        off = channel_create_body(
            recipe,
            transcode_config_id="tc-1",
            channel_id="cid-1",
            start_time_ms=1_700_000_000_000,
        )
        self.assertFalse(off["channel"]["subtitlesEnabled"])

        class _Settings:
            tunarr = TunarrSettings(subtitles_enabled_default=True)

        on = channel_create_body(
            recipe,
            transcode_config_id="tc-1",
            channel_id="cid-2",
            start_time_ms=1_700_000_000_000,
            settings=_Settings(),
        )
        self.assertTrue(on["channel"]["subtitlesEnabled"])


class GuidePlexKeyTests(unittest.TestCase):
    def test_normalize_program_extracts_plex_rating_key(self) -> None:
        from projectionist.live_channels.guide import _normalize_program

        now = _normalize_program(
            {
                "title": "Heat",
                "start": 1_700_000_000_000,
                "stop": 1_700_007_200_000,
                "externalKey": "plex|src|4242",
            }
        )
        self.assertEqual(now["plex_rating_key"], "4242")


if __name__ == "__main__":
    unittest.main()
