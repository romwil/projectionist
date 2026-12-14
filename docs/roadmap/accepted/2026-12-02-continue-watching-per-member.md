# Fix: Continue Watching and resume are per member, never household-wide

**Date:** 2026-12-02 · **Priority:** first; a member can see another member's viewing today.
**Area:** `projectionist/library/feeds.py` (`feed_continue_watching`, `_local_continue_watching`), `projectionist/library/explore_hub.py`, `projectionist/library/continue_watching_progress.py`, `projectionist/library/playback.py` (resume offset, `_pick_show_episode`), `projectionist/library/watch_state.py`, Plex timeline reporting, the weekly letter.

## Intent

Continue Watching, resume points and "next episode" belong to **the signed-in member only**. Nothing a member watched may show up for another member: not on Explore, Title detail, the player's resume prompt, the weekly letter, Apprise or any API. This was always the intent; the household-wide behaviour is a bug.

## What's wrong today

- `feed_continue_watching` uses Plex `/library/onDeck` with the **server** token: the server owner's shelf, shown to every member (youth members already get it turned off, `explore_hub.py`).
- The local fallback and the resume offset read `library_items` / `library_episodes.view_offset_ms` and `last_viewed_at`: **one value per title for the whole household**. `_pick_show_episode` picks "next episode" from the same shared columns.
- `continue_watching_progress` notes are keyed by `(db path, rating_key)`, with no member.
- Playback progress written back to Plex goes to the server account unless the member signed in with Plex (`resolve_plex_watch_token`), so Plex's own on-deck mixes everyone too.

Per-member data already exists: `watch_events` / `watch_sessions` / `watch_completions` carry `user_id`.

## Fix

1. **Per-member progress store.** A `user_title_progress` table (user_id, rating_key, parent/show key, media_type, offset_ms, duration_ms, last_viewed_at, completed) written from every in-app progress report (engine and Plex paths) and from `watch_sessions` ingestion when the session maps to a member. Backfill once from `watch_sessions`/`watch_events` with a known `user_id`; **never** backfill from the shared `view_offset_ms` columns (they can't be attributed).
2. **Continue Watching rail = that table**, filtered by the requesting member. Plex on-deck is used only with that **member's own** Plex account token (Sign in with Plex), and merged with local progress; never with the server token. No token → local only.
3. **Resume and next episode** (`effective_start_offset_ms`, the resume prompt, `_pick_show_episode`, Title detail's resume/next-up) read the member's own progress. The shared `view_offset_ms` / `last_viewed_at` columns stop being read for any member-facing feature (keep them for owner/admin stats if used, labelled as household).
4. **Progress notes** keyed by `(db, user_id, rating_key)`.
5. **Caches** (explore hub snapshot, CW cache key) include the user id.
6. **Weekly letter:** "Pick up where you left off" comes back, from the member's own progress only, once 1–5 merge.

## Acceptance

- Unit/API: two members; A watches a movie halfway and an episode. B's Explore, Title detail resume, player resume prompt, next episode and weekly-letter preview show **none** of it; A's show all of it.
- Owner sees only the owner's own progress on Explore (a household view, if any, lives in Admin and says so).
- No member-facing code path calls `on_deck` with the server token (add a test that fails if it does).
- Migration is idempotent; backfill never assigns an event without a `user_id`.
- QA: two real profiles on `:8792`, check Explore and a title on each.
