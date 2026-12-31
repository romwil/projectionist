"""How far people go into film: totals only, no names and no titles."""

from __future__ import annotations

import json
import uuid

from projectionist.curator_ledger.depth import depth_counts
from tests.test_curator_picks import DAY, HOUR, LedgerFixture


class DepthTests(LedgerFixture):
    def counts(self, days: float = 30) -> dict[str, int]:
        return depth_counts(self.db, since=self.now - days * DAY, until=self.now)

    def film(self, key: str, director: str = "") -> None:
        self.db.upsert_library_item({"rating_key": key, "media_type": "movie", "title": f"Film {key}",
                                     "tmdb_id": int(key), "directors": [director] if director else []})

    def course(self, *keys: str, made: float, user: str | None = "local-alex", published: float | None = None) -> None:
        list_id = uuid.uuid4().hex
        self.db.create_curated_list(list_id=list_id, user_id=user, name=list_id, list_kind="course")
        for key in keys:
            self.db.add_curated_list_item(item_id=uuid.uuid4().hex, list_id=list_id, user_id=user, tmdb_id=int(key),
                                          tvdb_id=None, media_type="movie", title=f"Film {key}")
        with self.db.connect() as conn:
            conn.execute("UPDATE curated_lists SET created_at = ?, visibility = ?, published_at = ? WHERE id = ?",
                         (made, "published" if published else "private", published, list_id))

    def ask_from(self, key: str, at: float, user: str = "local-alex") -> None:
        session = uuid.uuid4().hex
        self.db.ensure_chat_session(session, "general", user_id=user)
        with self.db.connect() as conn:
            conn.execute("INSERT INTO curator_turns (message_id, user_id, session_id, started_at, total_ms, rounds,"
                         " finish, about_key) VALUES (?, ?, ?, ?, 1, 1, 'answered', ?)",
                         (uuid.uuid4().hex, user, session, at, key))

    def say(self, session: str, at: float) -> None:
        message = uuid.uuid4().hex
        self.db.ensure_chat_session(session, "general", user_id="local-alex")
        self.db.save_chat_message(session, message, "user", [{"type": "text", "content": "Hi"}])
        with self.db.connect() as conn:
            conn.execute("UPDATE chat_messages SET created_at = ? WHERE id = ?", (at, message))

    def test_nothing_gives_zeros(self) -> None:
        self.assertEqual(self.counts(), {"courses_started": 0, "courses_continued": 0, "courses_finished": 0,
                                         "talked_after": 0, "picked_up_again": 0, "threads_followed": 0})

    def test_course_started_continued_finished(self) -> None:
        for key in ("1", "2", "3"):
            self.film(key)
        self.course("1", "2", "3", made=self.now - 20 * DAY)
        seen = []
        for key, days in (("1", 12), ("2", 8), ("3", 4)):
            self.watch(key, start=self.now - days * DAY)
            c = self.counts()
            seen.append((c["courses_started"], c["courses_continued"], c["courses_finished"]))
        self.assertEqual(seen, [(1, 0, 0), (1, 1, 0), (1, 1, 1)])

    def test_two_course_films_in_one_sitting_is_not_continuing(self) -> None:
        self.film("1"), self.film("2"), self.film("3")
        self.course("1", "2", "3", made=self.now - 20 * DAY)
        noon = (self.now - 5 * DAY) // DAY * DAY + 12 * HOUR
        self.watch("1", start=noon, end=noon + HOUR)
        self.watch("2", start=noon + HOUR, end=noon + 2 * HOUR)
        self.assertEqual((self.counts()["courses_started"], self.counts()["courses_continued"]), (1, 0))

    def test_watching_a_course_film_before_the_course_existed_is_not_progress(self) -> None:
        self.film("1"), self.film("2")
        self.watch("1", start=self.now - 10 * DAY)
        self.course("1", "2", made=self.now - 5 * DAY)
        self.assertEqual(self.counts()["courses_started"], 0)

    def test_a_course_counts_for_others_only_once_published(self) -> None:
        self.film("1"), self.film("2")
        self.course("1", "2", made=self.now - 20 * DAY)
        self.watch("1", start=self.now - 5 * DAY, user="local-sam")
        self.assertEqual(self.counts()["courses_started"], 0)
        with self.db.connect() as conn:
            conn.execute("UPDATE curated_lists SET visibility = 'published', published_at = ?", (self.now - 6 * DAY,))
        self.assertEqual(self.counts()["courses_started"], 1)

    def test_talked_after_within_three_days_by_the_same_person(self) -> None:
        end = self.now - 10 * DAY
        self.watch("7", start=end - HOUR, end=end)
        self.ask_from("7", end + 3.1 * DAY)
        self.ask_from("7", end - HOUR)
        self.ask_from("7", end + HOUR, user="local-sam")
        self.ask_from("8", end + HOUR)
        self.assertEqual(self.counts()["talked_after"], 0)
        self.ask_from("7", end + 2.9 * DAY)
        self.ask_from("7", end + 2 * DAY)
        self.assertEqual(self.counts()["talked_after"], 1)

    def test_a_card_for_the_film_counts_as_talking_about_it(self) -> None:
        end = self.now - 10 * DAY
        self.watch("7", start=end - HOUR, end=end)
        self.show("7", at=end + DAY)
        self.assertEqual(self.counts()["talked_after"], 1)

    def test_talking_about_an_episode_from_its_shows_page_counts(self) -> None:
        end = self.now - 10 * DAY
        self.watch("71", parent="70", start=end - HOUR, end=end)
        self.ask_from("70", end + HOUR)
        self.assertEqual(self.counts()["talked_after"], 1)

    def test_picked_up_again_needs_a_later_day(self) -> None:
        noon = (self.now - 5 * DAY) // DAY * DAY + 12 * HOUR
        self.say("s1", noon), self.say("s1", noon + HOUR)
        self.assertEqual(self.counts()["picked_up_again"], 0)
        self.say("s1", noon + DAY), self.say("s1", noon + 2 * DAY)
        self.assertEqual(self.counts()["picked_up_again"], 1)

    def test_thread_needs_three_films_sixty_days_and_a_conversation(self) -> None:
        for key in ("1", "2", "3"):
            self.film(key, "A Director")
        self.watch("1", start=self.now - 50 * DAY), self.watch("2", start=self.now - 20 * DAY)
        self.show("2", at=self.now - 21 * DAY)
        self.watch("2", start=self.now - 9 * DAY)
        self.assertEqual(self.counts()["threads_followed"], 0)
        self.watch("3", start=self.now - 5 * DAY)
        self.assertEqual(self.counts()["threads_followed"], 1)

    def test_thread_without_a_conversation_or_too_slow_is_none(self) -> None:
        for key, days in (("1", 50), ("2", 20), ("3", 5)):
            self.film(key, "A Director")
            self.watch(key, start=self.now - days * DAY)
        for key, days in (("4", 70), ("5", 20), ("6", 5)):
            self.film(key, "B Director")
            self.watch(key, start=self.now - days * DAY)
        self.show("6", at=self.now - 6 * DAY)
        self.assertEqual(self.counts()["threads_followed"], 0)

    def test_only_what_happened_in_the_window(self) -> None:
        end = self.now - 40 * DAY
        self.watch("7", start=end - HOUR, end=end)
        self.ask_from("7", end + DAY)
        self.assertEqual((self.counts()["talked_after"], self.counts(60)["talked_after"]), (0, 1))

    def test_no_titles_or_names_in_the_result(self) -> None:
        self.assertTrue(all(isinstance(v, int) for v in self.counts().values()))
        self.assertNotIn("local-", json.dumps(self.counts()))

    def test_erased_member_is_gone(self) -> None:
        end = self.now - 10 * DAY
        self.watch("7", start=end - HOUR, end=end)
        self.ask_from("7", end + HOUR)
        self.say("s1", self.now - 9 * DAY), self.say("s1", self.now - 7 * DAY)
        self.assertEqual((self.counts()["talked_after"], self.counts()["picked_up_again"]), (1, 1))
        self.db.erase_user_data("local-alex")
        self.assertEqual(set(self.counts().values()), {0})
