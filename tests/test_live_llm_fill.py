"""Per-channel curator LLM fill persistence (PRD-007 lifted)."""

from __future__ import annotations

import unittest
from types import SimpleNamespace


class LiveLlmFillMetaTests(unittest.TestCase):
    def test_set_station_meta_persists_llm_fill_default_off(self) -> None:
        from projectionist.live_channels.publish import (
            set_station_meta,
            station_craft_snapshot,
            station_meta_row,
        )

        settings = SimpleNamespace(tunarr=SimpleNamespace(station_meta={}))
        snap = station_craft_snapshot(settings, "ch-1")
        self.assertFalse(snap.get("llm_fill"))
        self.assertEqual(snap.get("llm_fill_intent"), "")

        set_station_meta(
            settings,
            "ch-1",
            media_scope="movies",
            source="motif",
            motif="noir",
            craft_filters={"genres": ["Crime"], "decade": 1940},
            llm_fill=True,
            llm_fill_intent="crime dramas, 1940s–1990s, no slashers",
        )
        row = station_meta_row(settings, "ch-1")
        self.assertTrue(row.get("llm_fill"))
        self.assertIn("crime dramas", row.get("llm_fill_intent") or "")

        snap = station_craft_snapshot(settings, "ch-1")
        self.assertTrue(snap["llm_fill"])
        self.assertIn("1940", str(snap["craft_filters"].get("decade")))
        self.assertEqual(snap["craft_filters"].get("genres"), ["Crime"])
        self.assertEqual(snap["source"], "motif")

        set_station_meta(settings, "ch-1", llm_fill=False, llm_fill_intent="")
        snap = station_craft_snapshot(settings, "ch-1")
        self.assertFalse(snap["llm_fill"])
        self.assertEqual(snap["llm_fill_intent"], "")

    def test_craft_honesty_note_mentions_genre_and_decade(self) -> None:
        from projectionist.live_channels.publish_programming import craft_soft_cap_honesty

        note = craft_soft_cap_honesty(fill_mode="soft", matched=4)["note"]
        self.assertIn("Genre and decade", note)
        self.assertIn("off-theme", note)

    def test_local_lineup_client_search_programs_returns_results_mapping(self) -> None:
        from projectionist.live_channels.lineup_client import LocalLineupClient

        client = LocalLineupClient()
        res = client.search_programs("sample query", limit=10)
        self.assertIsInstance(res, dict)
        self.assertEqual(res.get("results"), [])

    def test_collect_programs_handles_local_client_and_list_search_payload(self) -> None:
        from projectionist.live_channels.lineup_client import LocalLineupClient
        from projectionist.live_channels.publish_programming import (
            collect_programs_for_recipe,
        )
        from projectionist.live_channels.recipes import ChannelRecipe

        catalog = [
            {
                "id": "prog-1",
                "duration": 5_400_000,
                "title": "Sample Classic",
                "type": "movie",
                "genres": ["Action"],
                "plex_keys": ("rk-1",),
            }
        ]
        recipe = ChannelRecipe(
            name="Sample Action",
            number=104,
            source="motif",
            motif="action",
            media_scope="movies",
            item_hints=["Unmatched Hint Title", "Sample Classic"],
        )

        # Regression: LocalLineupClient.search_programs() must not raise AttributeError.
        picked = collect_programs_for_recipe(
            LocalLineupClient(),
            recipe,
            catalog=catalog,
        )
        self.assertEqual([p["title"] for p in picked], ["Sample Classic"])

        # Defensive: a client whose search_programs returns a bare list still succeeds.
        class _ListSearchClient(LocalLineupClient):
            def search_programs(self, *args, **kwargs):  # type: ignore[override]
                return []

        picked_list = collect_programs_for_recipe(
            _ListSearchClient(),
            recipe,
            catalog=catalog,
        )
        self.assertEqual([p["title"] for p in picked_list], ["Sample Classic"])

    def test_mask_settings_exposes_llm_configured(self) -> None:
        from projectionist.config_store import Settings
        from projectionist.web.app import _mask_settings

        no_llm = _mask_settings(Settings(llm_provider="anthropic", llm_api_key=""))
        self.assertFalse(no_llm["llm_configured"])

        keyed_llm = _mask_settings(
            Settings(llm_provider="anthropic", llm_api_key="sk-test-placeholder")
        )
        self.assertTrue(keyed_llm["llm_configured"])
        self.assertTrue(keyed_llm["llm_api_key_set"])
        self.assertEqual(keyed_llm["llm_api_key"], "")

        ollama_llm = _mask_settings(Settings(llm_provider="ollama", llm_api_key=""))
        self.assertTrue(ollama_llm["llm_configured"])


if __name__ == "__main__":
    unittest.main()
