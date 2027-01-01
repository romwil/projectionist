"""What Year in review and the Profile line may say: true, from our own facts, by a real name."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from projectionist import profile_note
from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.library.embeddings import build_item_embedding_text
from projectionist.library.seasonal_curation import _candidate_dossier
from projectionist.live_channels.curator_channel import _movie_program_from_row
from projectionist.member_names import greeting_name
from projectionist.scheduler.tasks import llm_logline_enrichment as loglines
from projectionist.watch_tracker.correlate import rebuild_watch_derivations
from projectionist.watch_tracker.models import WatchEventInput
from projectionist.watch_tracker.rollups import build_year_rollup, year_bounds_ms
from projectionist.watch_tracker.store import ingest_watch_events
from projectionist.year_in_review import voice
from projectionist.year_in_review.chapters import build_closing, build_overture, build_tv_genre
from projectionist.year_in_review.snapshot import build_reel_for_user
from tests.test_llm_reply import provider_reply

THEIRS = "Words copied from TMDB."
OURS = "Words from the media server."


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "facts.db")
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.db.close)
        self.db.upsert_plex_user(
            user_id="m1", display_name="sam.example", email="m@example.com", plex_user_id="111", role="member"
        )

    def title(self, key: str, **fields) -> int:
        row = {"rating_key": key, "media_type": "movie", "title": f"Film {key}", "year": 2001,
               "summary": OURS, "tmdb_overview": THEIRS, "genres": ["Drama"], "runtime_minutes": 90}
        row.update(fields)
        return self.db.upsert_library_item(row)

    def row(self, item_id: int):
        return self.db.library_item_by_id(item_id)

    def watch(self, year: int, *plays) -> None:
        start, _ = year_bounds_ms(year)
        ingest_watch_events(self.db, [
            WatchEventInput(
                source="plex_history", source_event_id=f"{year}-{i}", source_event_kind="history_played",
                server_machine_id="srv", source_user_key="111", rating_key=key, media_type=kind,
                parent_rating_key=parent, occurred_at_ms=start + (i + 1) * 3_600_000, terminal=True,
            )
            for i, (kind, key, parent) in enumerate(plays)
        ])
        rebuild_watch_derivations(self.db, user_id="m1")

    def user(self) -> dict:
        return self.db._row_to_user(self.db.get_user("m1"))

    def reel_prompt(self, reel: dict, facts=()) -> str:
        reply = provider_reply(json.dumps({"chapters": []}))
        with (
            patch("projectionist.agent.providers.get_chat_provider"),
            patch("projectionist.telemetry.llm_track.tracked_chat", AsyncMock(return_value=reply)) as chat,
        ):
            asyncio.run(voice._generate_voice_async(
                self.db, Settings(), reel, user_id="m1", year=2026, persona={},
                title_facts=list(facts), memory_notes=[], chat_snippets=[],
            ))
        return "\n".join(m["content"] for m in chat.call_args.args[2])


class NoTmdbTextForTheModelTests(Base):
    def test_the_reel_describes_titles_in_the_media_servers_words(self) -> None:
        self.title("1")
        self.title("2", summary="")
        reel = {"chapters": [{"posters": [{"rating_key": "1"}, {"rating_key": "2"}]}]}
        self.assertEqual([f["overview"] for f in voice._title_facts(self.db, reel)], [OURS, ""])

    def test_one_line_plots(self) -> None:
        self.title("1")
        self.title("2", summary="")
        seen = []

        async def generate(_settings, *, title, year, plot, db):
            seen.append(plot)
            return "A line."

        with (
            patch.object(loglines, "_generate_logline", generate),
            patch.object(loglines, "REQUEST_PAUSE_SECONDS", 0),
        ):
            asyncio.run(loglines.run(self.db, Settings(llm_api_key="k"), lambda: False))
        self.assertEqual(seen, [OURS])
        self.assertEqual(self.db.count_items_needing_llm_logline(), 0)

    def test_live_channel_drafts(self) -> None:
        first, second = self.title("1"), self.title("2", summary="")
        self.assertEqual(_movie_program_from_row(self.row(first))["overview"], OURS)
        self.assertEqual(_movie_program_from_row(self.row(second))["overview"], "")

    def test_seasonal_rails_embeddings_and_plot_excerpts(self) -> None:
        item = self.title("1", summary="")
        row = self.row(item)
        scored = {"library_item_id": item, "row": row}
        self.assertEqual(_candidate_dossier(scored)["synopsis"], "")
        self.assertNotIn(THEIRS, asyncio.run(build_item_embedding_text(row)))
        self.assertNotIn(THEIRS, self.db.plot_text_for_items([item])[item])


class HonestGenreTests(Base):
    def rollup(self):
        show = self.title("s1", media_type="show", title="Show one", genres=["Drama"])
        other = self.title("s2", media_type="show", title="Show two", genres=["Comedy"])
        for item, key in ((show, "e1"), (show, "e2"), (other, "e3")):
            self.db.upsert_library_episode(
                {"show_item_id": item, "rating_key": key, "season_number": 1, "episode_number": 1, "title": key}
            )
        self.watch(2026, ("episode", "e1", "s1"), ("episode", "e2", "s1"), ("episode", "e3", "s2"))
        return build_year_rollup(self.db, user_id="m1", year=2026)

    def test_the_genre_is_told_as_part_of_the_whole(self) -> None:
        body = build_tv_genre(self.rollup(), {})["body"]
        self.assertIn("2 of your 3", body)

    def test_the_model_gets_totals_and_is_told_not_to_stretch_them(self) -> None:
        rollup = self.rollup()
        prompt = self.reel_prompt({"chapters": [], "rollup": rollup.as_dict()})
        self.assertIn("3 episode finishes", prompt)
        self.assertIn("Drama 2", prompt)
        self.assertIn("Comedy 1", prompt)
        self.assertIn("Never say all, every or only", prompt)


    def test_the_model_gets_every_rating_and_may_not_add_from_memory(self) -> None:
        posters = [{"title": "One", "stars": 5.0}, {"title": "Two", "stars": 3.5}, {"title": "Three"}]
        prompt = self.reel_prompt({"chapters": [{"id": "ratings", "kind": "ratings", "posters": posters}]})
        self.assertIn("One (5.0 stars), Two (3.5 stars), Three]", prompt)
        self.assertIn("only as the title facts give them", prompt)
        self.assertIn("never guess their gender, and name nobody else", prompt)


    def applied(self, body: str, *, genre: int = 107, total: int = 127) -> str:
        standard = f"On TV, Drama led — {genre} of your {total} episode finishes. Then Comedy."
        reel = {
            "rollup": {"episode_completions": total, "tv_genre_counts": {"Drama": genre, "Comedy": 39}},
            "chapters": [{"id": "tv-genre", "kind": "tv_genre", "body": standard}],
        }
        voice._apply_voice_payload(reel, {"chapters": [{"id": "tv-genre", "body": body}]})
        return reel["chapters"][0]["body"]

    def test_a_claim_the_numbers_do_not_hold_is_replaced_and_the_rest_kept(self) -> None:
        standard = "On TV, Drama led — 107 of your 127 episode finishes. Then Comedy."
        for claim in (
            "Drama owned the year — all 107 of your episode finishes lived in that lane.",
            "Drama was your lane, with 107 finishes.",
            "Of 127 finishes, every episode was Drama.",
        ):
            self.assertEqual(self.applied(claim + " Comedy kept you company."), standard + " Comedy kept you company.")

    def test_other_ways_to_say_the_whole_year_are_caught_even_beside_the_total(self) -> None:
        good = "Drama took 107 of your 127 finishes."
        for claim in (
            "Everything you watched was Drama.",
            "You watched nothing but Drama.",
            "Your whole year was Drama.",
            "Every single thing you put on was Drama.",
            "It was Drama exclusively.",
            "It was 100% Drama.",
        ):
            self.assertEqual(self.applied(f"{good} {claim}"), good, claim)

    def test_a_right_sentence_is_kept_beside_one_that_is_dropped(self) -> None:
        right = "Drama took 107 of your 127 finishes, and it held all year."
        self.assertEqual(self.applied(right + " You finished every episode. Comedy came next."), right + " Comedy came next.")
        self.assertEqual(self.applied(right), right)

    def test_true_words_stay_as_written(self) -> None:
        good = "Drama took 107 of your 127 finishes. You weren't serious all the time."
        self.assertEqual(self.applied(good), good)
        every = "All 107 of your episode finishes were Drama."
        self.assertEqual(self.applied(every, total=107), every)


class OwnersStarsTests(Base):
    def stars(self, role: str) -> dict:
        from projectionist.year_in_review.signals import collect_social_signals

        with self.db.connect() as conn:
            conn.execute("UPDATE users SET role = ? WHERE id = 'm1'", (role,))
            conn.execute("UPDATE library_items SET plex_user_rating_stars = 5")
        return collect_social_signals(self.db, user_id="m1", year=2026)

    def test_the_owners_plex_stars_are_never_another_members(self) -> None:
        self.title("1")
        self.watch(2026, ("movie", "1", None))
        self.assertTrue(self.stars("owner")["ratings"])
        member = self.stars("member")
        self.assertEqual(member["ratings"], [])
        self.assertFalse(member["ratings_sources"]["plex"])


class MissingTitleTests(Base):
    def test_titles_gone_from_the_library_count_but_are_not_named(self) -> None:
        self.title("here", title="Still here")
        self.watch(
            2026, ("movie", "gone", None), ("movie", "here", None),
            ("episode", "gone-ep", "gone-show"), ("episode", "gone-ep2", None),
        )
        rollup = build_year_rollup(self.db, user_id="m1", year=2026)
        self.assertEqual((rollup.movie_completions, rollup.episode_completions), (2, 2))
        self.assertEqual([t.title for t in rollup.top_movies], ["Still here"])
        self.assertEqual(rollup.top_shows, [])
        self.assertEqual([t.title for t in rollup.peak_month_titles], ["Still here"])


class GreetingTests(Base):
    def test_a_chosen_or_real_name_is_used_and_a_username_is_not(self) -> None:
        for user, name in (
            ({"preferred_name": "Sam", "display_name": "sam.example"}, "Sam"),
            ({"preferred_name": "s.a.m", "display_name": "x"}, "s.a.m"),
            ({"display_name": "Sam Example"}, "Sam Example"),
            ({"display_name": "Sam"}, "Sam"),
            ({"display_name": "Anne-Marie"}, "Anne-Marie"),
            ({"display_name": "sam.example"}, ""),
            ({"display_name": "sam_example"}, ""),
            ({"display_name": "sam1984"}, ""),
            ({"display_name": "sam@example.com"}, ""),
            ({}, ""),
        ):
            self.assertEqual(greeting_name(user), name, user)

    def test_the_reel_speaks_without_a_name_when_it_knows_none(self) -> None:
        for n in range(4):
            self.title(str(n))
        self.watch(2026, *[("movie", str(n), None) for n in range(4)])
        reel = build_reel_for_user(self.db, user_id="m1", year=2026)["reel"]
        self.assertEqual(reel["display_name"], "")
        self.assertTrue(reel["chapters"][0]["body"].startswith("This is the year on your screen"))
        rollup = build_year_rollup(self.db, user_id="m1", year=2026)
        self.assertTrue(build_closing(rollup, {"display_name": ""})["body"].startswith("That’s the reel. "))
        self.assertTrue(build_overture(rollup, {"display_name": "Sam"})["body"].startswith("Sam, this is"))
        prompt = self.reel_prompt(reel)
        self.assertNotIn("sam.example", prompt)
        self.assertIn("no name", prompt)


class ProfileLineInJanuaryTests(Base):
    def prompt(self, now: datetime) -> str:
        with (
            patch("projectionist.agent.providers.get_chat_provider"),
            patch.object(profile_note, "_model_settings_for", return_value=Settings()),
            patch("projectionist.telemetry.llm_track.tracked_chat", AsyncMock(return_value=provider_reply("A line."))) as chat,
        ):
            profile_note.refresh_profile_note(
                self.db, Settings(), self.user(), now=now.timestamp(), force=True
            )
        return "\n".join(m["content"] for m in chat.call_args.args[2])

    def seed(self) -> None:
        for n in range(5):
            self.title(str(n))
        self.watch(2026, *[("movie", str(n), None) for n in range(5)])
        self.watch(2027, ("movie", "0", None))

    def test_early_in_the_year_last_year_leads(self) -> None:
        self.seed()
        prompt = self.prompt(datetime(2027, 1, 2, tzinfo=timezone.utc))
        self.assertIn("Last year (2026): 5 films", prompt)
        self.assertIn("This year so far (2027): 1 films", prompt)
        self.assertIn("not new here", prompt)
        self.assertNotIn("sam.example", prompt)

    def test_later_with_hardly_any_plays_last_year_leads_but_the_year_is_not_new(self) -> None:
        self.seed()
        prompt = self.prompt(datetime(2027, 9, 2, tzinfo=timezone.utc))
        self.assertIn("Last year (2026): 5 films", prompt)
        self.assertIn("not new here", prompt)
        self.assertNotIn("only begun", prompt)

    def test_later_this_year_stands_alone(self) -> None:
        self.seed()
        self.watch(2027, *[("movie", str(n), None) for n in range(5)])
        prompt = self.prompt(datetime(2027, 6, 2, tzinfo=timezone.utc))
        self.assertIn("This year so far (2027): 5 films", prompt)
        self.assertNotIn("2026", prompt)

    def test_a_long_line_ends_at_a_sentence_or_a_word(self) -> None:
        def store(text: str) -> None:
            profile_note._store_note(self.db, user_id="m1", note=text, generated_at=1.0)

        store("A full sentence. " + "word " * 80)
        self.assertEqual(profile_note._existing(self.db, "m1")["note"], "A full sentence.")
        store("word " * 80)
        kept = profile_note._existing(self.db, "m1")["note"]
        self.assertTrue(kept.endswith("word…"), kept)
        self.assertLessEqual(len(kept), profile_note.NOTE_MAX_CHARS)
        self.seed()
        self.assertIn("at most 30 words", self.prompt(datetime(2027, 1, 2, tzinfo=timezone.utc)))

    def lines(self, *replies: str) -> tuple:
        with (
            patch("projectionist.agent.providers.get_chat_provider"),
            patch.object(profile_note, "_model_settings_for", return_value=Settings()),
            patch(
                "projectionist.telemetry.llm_track.tracked_chat",
                AsyncMock(side_effect=[provider_reply(r) for r in replies]),
            ) as chat,
        ):
            return profile_note.refresh_profile_note(self.db, Settings(), self.user(), force=True), chat.call_count

    def test_a_line_that_guesses_a_gender_is_asked_for_again_then_dropped(self) -> None:
        good = "You had a good year."
        self.assertEqual(self.lines(good), (good, 1))
        self.assertEqual(self.lines("She's all in on drama.", "You are all in on drama."), ("You are all in on drama.", 2))
        self.assertEqual(self.lines("She loves drama.", "He loves drama."), ("You are all in on drama.", 2))

    def test_a_line_that_is_too_long_is_asked_for_again_then_shortened(self) -> None:
        self.assertEqual(self.lines("word " * 80, "You had a good year."), ("You had a good year.", 2))
        self.assertTrue(self.lines("word " * 80, "word " * 80)[0].endswith("word…"))

    def test_a_long_line_is_kept_when_the_second_try_gives_nothing(self) -> None:
        for second in ("", RuntimeError("no answer")):
            with self.db.connect() as conn:
                conn.execute("DELETE FROM user_profile_notes")
            replies = [provider_reply("word " * 80), second if isinstance(second, Exception) else provider_reply(second)]
            with (
                patch("projectionist.agent.providers.get_chat_provider"),
                patch.object(profile_note, "_model_settings_for", return_value=Settings()),
                patch("projectionist.telemetry.llm_track.tracked_chat", AsyncMock(side_effect=replies)),
            ):
                line = profile_note.refresh_profile_note(self.db, Settings(), self.user(), force=True)
            self.assertTrue(line.endswith("word…"), line)

    def test_a_really_new_member_has_no_last_year(self) -> None:
        prompt = self.prompt(datetime(2027, 1, 2, tzinfo=timezone.utc))
        self.assertNotIn("2026", prompt)
        self.assertNotIn("not new here", prompt)


if __name__ == "__main__":
    unittest.main()
