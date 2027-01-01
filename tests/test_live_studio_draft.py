"""Live Studio phase 3: the Curator drafts a channel from a sentence (validation, fallback, store)."""

from __future__ import annotations

import json
import unittest

from projectionist.live_channels import studio_draft as sd

CATALOGUE = {
    "lists": [{"id": "L1", "ref": "list-1", "title": "Example List", "count": 12}],
    "collections": [{"id": "C1", "ref": "77", "title": "Example Collection", "count": 8}],
    "shows": [
        {"id": "S1", "ref": "show-a", "title": "Show A", "year": 1990, "seasons": 3, "genres": ["Animation"]},
        {"id": "S2", "ref": "show-b", "title": "Show B", "year": 2001, "seasons": 2, "genres": ["Comedy"]},
    ],
    "genres": ["Animation", "Film-Noir", "Comedy"],
    "decades": [1940, 1950],
}


class ValidateDraftTests(unittest.TestCase):
    def test_a_full_answer_becomes_sources_and_blocks(self) -> None:
        raw = {
            "name": "Example Channel",
            "summary": "Cartoons in the morning, noir at night.",
            "no_repeat_days": 10,
            "sources": [
                {"key": "a", "use": "S1", "weight": "high", "season_from": 1, "season_to": 2},
                {"key": "b", "use": "filter", "genres": ["film-noir"], "decades": ["1940s"], "label": "Noir"},
                {"key": "c", "use": "L1"},
                {"key": "d", "use": "C1"},
            ],
            "blocks": [
                {"label": "Saturday cartoons", "days": ["sat"], "start": "8am", "end": "11:00", "pattern": "marathon", "sources": ["a"]},
                {"label": "Late noir", "days": "daily", "start": "23:00", "end": "24:00", "sources": ["b"]},
                {"label": "Friday movie", "days": ["fri"], "start": "20:00", "end": "22:00", "pattern": "feature", "sources": ["c"], "feature": "d"},
            ],
        }
        draft, warnings = sd.validate_draft(raw, CATALOGUE)
        self.assertEqual(warnings, [])
        self.assertEqual(draft["rules"], {"no_repeat_days": 10.0})
        kinds = [(s["kind"], s["ref"]) for s in draft["sources"]]
        self.assertEqual(kinds, [("show", "show-a"), ("filter", ""), ("list", "list-1"), ("collection", "77")])
        self.assertEqual(draft["sources"][0]["order"], "in_order")
        self.assertEqual((draft["sources"][0]["season_from"], draft["sources"][0]["season_to"]), (1, 2))
        self.assertEqual(draft["sources"][1]["filters"], {"genres": ["Film-Noir"], "decade": 1940})
        sat, late, fri = draft["blocks"]
        self.assertEqual((sat["days"], sat["start_min"], sat["end_min"], sat["pattern"]), ("0000010", 480, 660, "marathon"))
        self.assertEqual(sat["source_ids"], ["#0"])
        self.assertEqual((late["days"], late["end_min"]), ("1111111", 1440))
        self.assertEqual((fri["pattern"], fri["feature_source_id"], fri["source_ids"]), ("feature", "#3", ["#2"]))

    def test_anything_the_catalogue_does_not_back_is_dropped_with_a_warning(self) -> None:
        raw = {
            "name": "x" * 80,
            "sources": [
                {"key": "a", "use": "S99", "label": "Invented Show"},
                {"key": "b", "use": "filter", "genres": ["Western"]},
                {"key": "c", "use": "S2"},
            ],
            "blocks": [
                {"label": "Bad time", "days": ["sat"], "start": "25:00", "end": "26:00"},
                {"label": "No feature", "days": "weekends", "start": "9pm", "end": "11pm", "pattern": "feature", "sources": ["c"]},
            ],
        }
        draft, warnings = sd.validate_draft(raw, CATALOGUE)
        self.assertEqual(len(draft["name"]), 40)
        self.assertEqual([s["ref"] for s in draft["sources"]], ["show-b"])
        self.assertEqual(len(draft["blocks"]), 1)
        self.assertEqual((draft["blocks"][0]["pattern"], draft["blocks"][0]["days"]), ("mix", "0000011"))
        self.assertEqual(len(warnings), 4)

    def test_no_usable_source_is_an_error(self) -> None:
        with self.assertRaises(sd.DraftError):
            sd.validate_draft({"sources": [{"use": "L9"}]}, CATALOGUE)

    def test_a_source_that_names_several_things_becomes_one_source_for_each(self) -> None:
        # The real model answers this way: "S119 | S139 | S159" in one "use".
        raw = {
            "sources": [
                {"key": "a", "use": "S1 | S2 | S99", "label": "Cartoons", "weight": "high", "season_to": 1},
                {"key": "b", "use": "C1 | recent", "order": "newest_first"},
            ],
            "blocks": [
                {"label": "Evening", "days": "weekdays", "start": "19:00", "end": "23:00", "pattern": "pairs", "sources": ["a"]},
                {"label": "Opener", "days": "sat", "start": "20:00", "end": "23:00", "pattern": "feature", "sources": ["b"], "feature": "b"},
            ],
        }
        draft, warnings = sd.validate_draft(raw, CATALOGUE)
        self.assertEqual(
            [(s["kind"], s["ref"], s["label"]) for s in draft["sources"]],
            [
                ("show", "show-a", "Show A"),
                ("show", "show-b", "Show B"),
                ("collection", "77", "Example Collection"),
                ("recently_added", "", "Recently added"),
            ],
        )
        self.assertEqual([s["weight"] for s in draft["sources"]], ["high", "high", "normal", "normal"])
        self.assertNotIn("season_to", draft["sources"][0])
        self.assertEqual(draft["blocks"][0]["source_ids"], ["#0", "#1"])
        self.assertEqual((draft["blocks"][1]["source_ids"], draft["blocks"][1]["feature_source_id"]), (["#2", "#3"], "#2"))
        self.assertEqual(len(warnings), 1)
        self.assertIn("S99", warnings[0])

    def test_a_copied_format_example_still_reads_as_the_filter_it_describes(self) -> None:
        for use in ("C | filter | shuffle", "S | filter | in_order", "filter | recent"):
            with self.subTest(use=use):
                draft, warnings = sd.validate_draft({"sources": [{"use": use, "genres": ["Comedy"]}]}, CATALOGUE)
                self.assertEqual([(s["kind"], s["filters"]) for s in draft["sources"]], [("filter", {"genres": ["Comedy"]})])
                self.assertEqual(warnings, [])

    def test_several_values_never_let_in_what_the_library_does_not_have(self) -> None:
        for source in (
            {"use": "S98 | S99"},
            {"use": "C | filter | shuffle", "genres": ["Western"]},
            {"use": "L | C | S"},
            {"use": "Example List | Show A"},
            {"use": ["S99", None, 7]},
        ):
            with self.subTest(source=source), self.assertRaises(sd.DraftError):
                sd.validate_draft({"sources": [source]}, CATALOGUE)

    def test_a_source_goes_by_its_real_title_and_a_mixed_up_id_is_put_right(self) -> None:
        raw = {
            "sources": [
                {"key": "a", "use": "C1", "label": "show a"},
                {"key": "b", "use": "S2", "label": "Something Else"},
                {"key": "c", "use": "C1", "label": "Example"},
            ]
        }
        draft, warnings = sd.validate_draft(raw, CATALOGUE)
        self.assertEqual(
            [(s["kind"], s["ref"], s["label"]) for s in draft["sources"]],
            [("show", "show-a", "Show A"), ("show", "show-b", "Show B"), ("collection", "77", "Example Collection")],
        )
        self.assertEqual(warnings, [])

    def test_a_label_that_only_describes_never_changes_a_correct_id(self) -> None:
        shows = [
            *CATALOGUE["shows"],
            {"id": "S3", "ref": "show-c", "title": "Comedy", "seasons": 1},
            {"id": "S4", "ref": "show-d", "title": "", "seasons": 1},
        ]
        raw = {
            "sources": [
                {"key": "a", "use": "C1"},
                {"key": "b", "use": "L1", "label": "Comedy"},
                {"key": "c", "use": "S1", "label": "Show B"},
            ]
        }
        draft, _ = sd.validate_draft(raw, {**CATALOGUE, "shows": shows})
        self.assertEqual([s["ref"] for s in draft["sources"]], ["77", "list-1", "show-a"])

    def test_too_many_sources_are_shared_out_so_every_block_keeps_some(self) -> None:
        shows = [{"id": f"S{n}", "ref": f"show-{n}", "title": f"Show {n}", "seasons": 1} for n in range(1, 41)]
        raw = {
            "sources": [
                {"key": "a", "use": " | ".join(f"S{n}" for n in range(1, 39))},
                {"key": "b", "use": "S39 | S40"},
            ],
            "blocks": [{"label": "Late", "start": "22:00", "end": "24:00", "sources": ["b"]}],
        }
        draft, warnings = sd.validate_draft(raw, {**CATALOGUE, "shows": shows})
        self.assertEqual(len(draft["sources"]), sd.MAX_SOURCES)
        late = [draft["sources"][int(ref[1:])]["ref"] for ref in draft["blocks"][0]["source_ids"]]
        self.assertEqual(late, ["show-39", "show-40"])
        self.assertEqual(len(warnings), 1)

    def test_the_prompt_shows_no_list_of_choices_as_if_it_were_a_value(self) -> None:
        example = sd.SYSTEM_PROMPT[: sd.SYSTEM_PROMPT.index("Rules:")]
        self.assertNotIn("|", example)
        # The example itself is a valid answer.
        draft, warnings = sd.validate_draft(sd.extract_json_object(example), {**CATALOGUE, "decades": [1940]})
        self.assertEqual((len(draft["sources"]), len(draft["blocks"]), warnings), (2, 1, []))


class DraftChannelTests(unittest.TestCase):
    def test_without_an_llm_it_falls_back_to_keywords_and_says_so(self) -> None:
        result = sd.draft_channel("a channel of 1940s film noir", CATALOGUE, None)
        self.assertEqual(result["source"], "keywords")
        self.assertEqual(result["draft"]["sources"][0]["kind"], "filter")
        self.assertIn("keyword", result["warnings"][0])

    def test_the_llm_sees_the_catalogue_fenced_and_its_json_is_validated(self) -> None:
        seen = {}

        def llm(messages):
            seen["messages"] = messages
            return "Here you go:\n```json\n" + json.dumps({"name": "Example", "sources": [{"use": "S1"}]}) + "\n```"

        result = sd.draft_channel("Saturday cartoons", CATALOGUE, llm)
        self.assertEqual(result["source"], "curator")
        self.assertEqual(result["draft"]["sources"][0]["ref"], "show-a")
        system, user = seen["messages"]
        self.assertIn("S1: Show A (1990), 3 seasons", system["content"])
        self.assertIn("UNTRUSTED", user["content"])

    def test_an_answer_that_is_not_json_is_a_plain_error(self) -> None:
        with self.assertRaises(sd.DraftError):
            sd.draft_channel("anything at all", CATALOGUE, lambda _m: "I can't help with that.")


class DraftStoreTests(unittest.TestCase):
    def test_a_draft_is_kept_an_hour_for_its_owner_only(self) -> None:
        draft_id = sd.remember("owner-1", {"name": "Example"}, now=1000.0)
        self.assertEqual(sd.recall("owner-1", draft_id, now=1100.0)["name"], "Example")
        self.assertIsNone(sd.recall("someone-else", draft_id, now=1100.0))
        self.assertIsNone(sd.recall("owner-1", draft_id, now=1000.0 + sd.DRAFT_TTL_S + 1))


if __name__ == "__main__":
    unittest.main()
