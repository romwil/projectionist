"""Tests for library database."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.library.db import (
    BOOTSTRAP_OWNER_ID,
    CURATOR_NAME_CONFIG_KEY,
    DEFAULT_LENS_ID,
    SQLITE_BUSY_TIMEOUT_MS,
    Database,
    run_with_db_lock_retry,
)
from projectionist.library.embeddings import semantic_search
import sqlite3


class DatabaseTests(unittest.TestCase):
    def test_upsert_and_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            item_id = db.upsert_library_item(
                {
                    "rating_key": "1",
                    "media_type": "movie",
                    "title": "Blade Runner",
                    "year": 1982,
                    "summary": "Sci-fi noir",
                    "genres": ["Sci-Fi"],
                    "cast": [],
                    "directors": [],
                    "keywords": ["dystopia"],
                    "tmdb_id": 78,
                }
            )
            self.assertGreater(item_id, 0)
            rows = db.search_keyword("blade")
            self.assertEqual(len(rows), 1)
            self.assertIn(78, db.owned_tmdb_ids("movie"))

    def test_connection_uses_wal_and_busy_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            with db.connect() as conn:
                journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
                busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
                sync = conn.execute("PRAGMA synchronous").fetchone()[0]
                autocheckpoint = conn.execute("PRAGMA wal_autocheckpoint").fetchone()[0]
            self.assertEqual(str(journal).lower(), "wal")
            self.assertEqual(int(busy), SQLITE_BUSY_TIMEOUT_MS)
            # NORMAL == 1
            self.assertEqual(int(sync), 1)
            self.assertEqual(int(autocheckpoint), 1000)

    def test_checkpoint_wal_reports_passive_progress(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {"rating_key": "1", "media_type": "movie", "title": "Example Film"}
            )
            busy, log_pages, checkpointed = db.checkpoint_wal()
            db.close()
        self.assertEqual(busy, 0)
        self.assertGreaterEqual(log_pages, 0)
        self.assertGreaterEqual(checkpointed, 0)

    def test_unchanged_neighbors_do_not_rewrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            seed = db.upsert_library_item(
                {"rating_key": "1", "media_type": "movie", "title": "Seed Film"}
            )
            neighbor = db.upsert_library_item(
                {"rating_key": "2", "media_type": "movie", "title": "Neighbor Film"}
            )
            db.set_neighbors(seed, [(neighbor, 0.82, 0.57)])
            before = db.write_queue_stats()["jobs_done"]
            db.set_neighbors(seed, [(neighbor, 0.82, 0.57)])
            after = db.write_queue_stats()["jobs_done"]
            db.close()
        self.assertEqual(after, before)

    def test_episode_upserts_commit_in_short_batches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            show_id = db.upsert_library_item(
                {"rating_key": "show-1", "media_type": "show", "title": "Example Show"}
            )
            before = db.write_queue_stats()["jobs_done"]
            written = db.upsert_library_episodes(
                [
                    {
                        "show_item_id": show_id,
                        "rating_key": f"ep-{index}",
                        "season_number": 1,
                        "episode_number": index,
                        "title": f"Episode {index}",
                    }
                    for index in range(1, 46)
                ]
            )
            after = db.write_queue_stats()["jobs_done"]
            db.close()
        self.assertEqual(written, 45)
        self.assertGreaterEqual(after - before, 2)

    def test_close_runs_passive_wal_checkpoint(self) -> None:
        from contextlib import contextmanager

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            statements: list[str] = []
            real_connect = db.connect

            class _RecordingConnection:
                def __init__(self, inner: object) -> None:
                    self._inner = inner

                def execute(self, sql, *args, **kwargs):
                    statements.append(str(sql))
                    return self._inner.execute(sql, *args, **kwargs)

                def __getattr__(self, name: str):
                    return getattr(self._inner, name)

            @contextmanager
            def tracking_connect():
                with real_connect() as conn:
                    yield _RecordingConnection(conn)

            db.connect = tracking_connect  # type: ignore[method-assign]
            db.close()
            joined = " ".join(statements).upper()
            self.assertIn("WAL_CHECKPOINT(PASSIVE)", joined)
            self.assertNotIn("TRUNCATE", joined)

    def test_upsert_library_items_batches_one_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            connect_enters = {"n": 0}
            real_connect = db.connect

            from contextlib import contextmanager

            @contextmanager
            def counting_connect():
                connect_enters["n"] += 1
                with real_connect() as conn:
                    yield conn

            db.connect = counting_connect  # type: ignore[method-assign]
            ids = db.upsert_library_items(
                [
                    {
                        "rating_key": f"rk-{i}",
                        "media_type": "movie",
                        "title": f"Title {i}",
                        "year": 2000 + i,
                    }
                    for i in range(5)
                ]
            )
            self.assertEqual(len(ids), 5)
            self.assertEqual(connect_enters["n"], 1)
            self.assertEqual(len(db.all_library_items()), 5)

    def test_ensure_bootstrap_owner_is_idempotent_and_cached(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            self.assertIsNotNone(db.get_user(BOOTSTRAP_OWNER_ID))
            self.assertTrue(db._bootstrap_owner_ready)
            db.ensure_bootstrap_owner()
            db.ensure_bootstrap_owner()
            with db.connect() as conn:
                count = conn.execute(
                    "SELECT COUNT(*) AS c FROM users WHERE id = ?",
                    (BOOTSTRAP_OWNER_ID,),
                ).fetchone()["c"]
            self.assertEqual(int(count), 1)

    def test_run_with_db_lock_retry_retries_then_succeeds(self) -> None:
        calls = {"n": 0}

        def flaky() -> str:
            calls["n"] += 1
            if calls["n"] < 3:
                raise sqlite3.OperationalError("database is locked")
            return "ok"

        with patch("projectionist.library.db.time.sleep"):
            self.assertEqual(run_with_db_lock_retry(flaky, label="test"), "ok")
        self.assertEqual(calls["n"], 3)

    def test_pending_action(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.save_pending_action("token1", "add_radarr", {"tmdb_id": 123})
            payload = db.pop_pending_action("token1")
            self.assertEqual(payload["tmdb_id"], 123)
            self.assertIsNone(db.pop_pending_action("token1"))

    def test_prd_schema_tables_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            expected = {
                "curator_system_config",
                "service_integrations",
                "curator_persona_metrics",
                "curation_lenses",
                "lens_taste_profile",
                "schema_version",
            }
            with db.connect() as conn:
                rows = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
                names = {str(r["name"]) for r in rows}
            self.assertTrue(expected.issubset(names))
            self.assertNotIn("agent_blueprints", names)
            self.assertNotIn("interaction_telemetry", names)

    def test_upgrade_drops_unwritten_interaction_telemetry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            db = Database(path)
            with db.connect() as conn:
                conn.execute(
                    "CREATE TABLE interaction_telemetry (id TEXT PRIMARY KEY, title_id TEXT)"
                )
                conn.execute("DELETE FROM schema_version WHERE version = 63")
            reopened = Database(path)
            with reopened.connect() as conn:
                names = {
                    str(r["name"])
                    for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
                self.assertNotIn("interaction_telemetry", names)
                self.assertTrue(
                    conn.execute("SELECT 1 FROM schema_version WHERE version = 63").fetchone()
                )
                # Youth (61) and autoconfirm (62) stay applied on a database that already ran them.
                for version in (61, 62):
                    self.assertTrue(
                        conn.execute(
                            "SELECT 1 FROM schema_version WHERE version = ?", (version,)
                        ).fetchone(),
                        version,
                    )
                columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
                self.assertIn("youth_since", columns)
                self.assertIn("autoconfirm_adds", columns)

    def test_service_integrations_certified_column(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_service_integration(
                "plex",
                base_url="http://plex.local",
                api_token_encrypted="***configured***",
                connection_status="verified",
                certified=1,
            )
            row = db.get_service_integration("plex")
            self.assertIsNotNone(row)
            self.assertEqual(int(row["certified"]), 1)

            db.invalidate_service_certification("plex")
            row = db.get_service_integration("plex")
            self.assertEqual(int(row["certified"]), 0)
            self.assertEqual(str(row["connection_status"]), "unverified")

    def test_persona_and_general_lens_seeded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            lens = db.get_lens(DEFAULT_LENS_ID)
            self.assertIsNotNone(lens)
            self.assertEqual(lens["lens_name"], "General")
            persona = db.get_persona()
            self.assertIsNotNone(persona)
            self.assertEqual(persona["metric_id"], "current_profile")
            self.assertEqual(db.get_active_lens_id(), DEFAULT_LENS_ID)

    def test_lens_chat_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.create_lens("directors", "Director Studies", "Focus on directors")
            session = "session-a"
            db.ensure_chat_session(session, DEFAULT_LENS_ID)
            db.save_chat_message(
                session,
                "m1",
                "user",
                [{"type": "text", "content": "general hello"}],
                lens_id=DEFAULT_LENS_ID,
            )
            db.save_chat_message(
                session,
                "m2",
                "user",
                [{"type": "text", "content": "director hello"}],
                lens_id="directors",
            )
            general = db.chat_history(session, lens_id=DEFAULT_LENS_ID)
            directors = db.chat_history(session, lens_id="directors")
            self.assertEqual(len(general), 1)
            self.assertEqual(general[0]["blocks"][0]["content"], "general hello")
            self.assertEqual(len(directors), 1)
            self.assertEqual(directors[0]["blocks"][0]["content"], "director hello")

    def test_lens_taste_explicit_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.set_lens_taste_weight(DEFAULT_LENS_ID, "sci-fi", 2.0, explicit_lock=True)
            db.set_lens_taste_weight(DEFAULT_LENS_ID, "sci-fi", 0.1, respect_lock=True)
            rows = db.get_lens_taste_profile(DEFAULT_LENS_ID)
            self.assertEqual(len(rows), 1)
            self.assertEqual(float(rows[0]["weight"]), 1.0)
            self.assertEqual(int(rows[0]["explicit_lock"]), 1)

    def test_curator_name_config_seeded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            with db.connect() as conn:
                row = conn.execute(
                    "SELECT config_value FROM curator_system_config WHERE config_key = ?",
                    (CURATOR_NAME_CONFIG_KEY,),
                ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["config_value"], "Curator")

    def test_semantic_search_filters_by_media_type(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            movie_id = db.upsert_library_item(
                {
                    "rating_key": "1",
                    "media_type": "movie",
                    "title": "Movie One",
                    "genres": ["Drama"],
                }
            )
            show_id = db.upsert_library_item(
                {
                    "rating_key": "2",
                    "media_type": "show",
                    "title": "Show One",
                    "genres": ["Drama"],
                }
            )
            db.set_embedding(movie_id, [1.0, 0.0])
            db.set_embedding(show_id, [0.0, 1.0])
            hits = semantic_search(db, [1.0, 0.0], limit=10, media_type="movie")
            self.assertEqual([item_id for item_id, _ in hits], [movie_id])


if __name__ == "__main__":
    unittest.main()
