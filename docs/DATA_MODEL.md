# Projectionist — Data Model

Reference for persistent storage: SQLite tables, settings fields, and Pydantic schemas. Ordered migrations live in `projectionist/library/db/migrations.py`; migration bodies in `projectionist/library/db/_schema.py` (plus a few inline helpers in `migrations.py`). Pydantic request/response models: `projectionist/models/schemas.py`.

---

## Storage layout

| Path | Format | Contents |
|------|--------|----------|
| `{DATA_DIR}/projectionist.db` | SQLite 3 | Library, embeddings, chat (lens-scoped), persona, lenses, preferences |
| `{DATA_DIR}/settings.json` | JSON | Connection settings and secrets |
| `{DATA_DIR}/jobs_state.json` | JSON | Durable background job history (library sync) |

Default `DATA_DIR`: `/config` in Docker, `./config` in local dev.

### Which database file opens

Startup opens the one real SQLite file in `{DATA_DIR}` (`projectionist.db`, then `curatorx.db`, then the ancient `mediacurator.db` name). A candidate that is missing, 0 bytes, or not a SQLite database is skipped, and the log names that file. Nothing is deleted or overwritten. When two or more real databases are present, startup refuses and names them instead of guessing. A brand-new install still creates `projectionist.db`.

On QA (2026-11-20) a root-owned empty `projectionist.db` sat next to the real `curatorx.db`. Before this rule, the process opened the empty file, could not write, and crash-looped. Removing the empty file restored startup. Nothing in that incident deleted the real database.

The empty file came from a root `sqlite3.connect` (and from `docker exec` as root), which creates a 0-byte file before any page is written. Diagnostic opens use `mode=rw`, so a missing path is not created. The entrypoint chowns stray files under `/config` that are not uid 1000. Runbooks use `docker exec -u projectionist`. The pre-rollout checklist in `docs/RELEASE.md` tells you to move a stray empty `projectionist.db` aside before production moves, and not to delete a non-empty database.

---

## SQLite schema

### Core library

#### `library_items`

Canonical Plex index enriched during sync and idle `metadata_enrichment`.

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER PK | Internal row ID |
| `rating_key` | TEXT UNIQUE | Plex rating key |
| `media_type` | TEXT | `movie` or `show` |
| `title` | TEXT | Display title |
| `year` | INTEGER | Release / first air **year** (coarse; not a substitute for ISO dates) |
| `summary` | TEXT | Plex/local blurb |
| `tmdb_overview` / `tagline` | TEXT | The media server's tagline. `tmdb_overview` is only filled by versions before migration 113, and emptied when a title is read again |
| `long_synopsis` | TEXT | Optional longer plot from Wikipedia/OMDb idle task; empty unless configured — **never invented** |
| `synopsis_source` | TEXT | Provenance for `long_synopsis` (`wikipedia` / `omdb`); empty when unset |
| `llm_logline` | TEXT | Optional idle LLM one-liner; empty unless task ran — **never invented** |
| `genres` | TEXT | JSON array |
| `cast` / `directors` / `keywords` | TEXT | JSON arrays (dual-written with `people`/`credits`) |
| `tmdb_id` / `tvdb_id` / `imdb_id` | | External IDs |
| `poster_url` / `backdrop_url` | TEXT | Art URLs |
| `runtime_minutes` / `content_rating` / `vote_average` | | From the media server |
| `original_language` / `countries` | TEXT | Language code; JSON country array |
| `release_date` / `first_air_date` / `last_air_date` | TEXT | ISO dates when known (`YYYY-MM-DD`) |
| `tmdb_collection_id` / `collection_name` | | Franchise / collection membership |
| `added_at` | INTEGER | Plex added timestamp (Unix); drives Recently Added feed |
| `view_count` | INTEGER | Plex plays |
| `last_viewed_at` | INTEGER | Unix timestamp |
| `view_offset_ms` | INTEGER | Plex partial-watch offset (milliseconds) |
| `duration_ms` | INTEGER | Plex media duration (milliseconds) |
| `file_size` | INTEGER | Bytes on disk |
| `in_radarr` / `in_sonarr` | INTEGER | 0/1 queue flags |
| `updated_at` | REAL | Last upsert |

**Indexes:** `tmdb_id`, `tvdb_id`, `media_type`, `added_at`, `release_date`, `tmdb_collection_id`.

#### `library_episodes`

Per-episode index for a show (`show_item_id` → `library_items`). Sync stores Plex episode identity, progress, and **`summary`** (episode plot text). Household bridges overlay that summary onto the show seed when you finish an episode — they do not embed each episode.

#### Plex watch evidence ledger

Plex played history, live progress, webhook terminal signals, and manual watched
changes are stored as normalized, append-only evidence. This path is deliberately
separate from `library_items.view_count`: replaying an ingest page is a no-op, and
an observation is not treated as proof of an uninterrupted viewing.

| Table | Purpose |
|-------|---------|
| `watch_ingest_cursors` | One high-water mark per source and Plex server. A failed or cancelled page leaves the previous mark intact. |
| `watch_source_identities` | Stable source account → Projectionist user mapping. Exact `source_user_key == users.plex_user_id` (plex.tv id) maps as `plex_account_id`. The server-owner PMS local `/accounts` id (often `1`) is aliased to the linked owner when the account name matches the PLEX_TOKEN plex.tv username (`plex_server_account`). Unknown shared accounts stay `unmapped` / `user_id` NULL. |
| `watch_events` | Normalized movie/episode evidence with source kind, account key, rating key, event time, optional progress/duration, and a deterministic payload hash. |

The `watch_history_ingest` scheduled task runs every 15 minutes. Its first pass
is bounded to the newest 90 days or 10,000 rows, then later passes replay a
10-minute overlap around the stored high-water mark. Pages contain at most 250
rows. Provider event ids and normalized fingerprints enforce idempotency.

Only fields returned by Plex are normalized. Projectionist does not retain the
history response body, Plex token, client IP, or transcode details. Missing
account identity makes a row ineligible for personal mapping and is reported as
source-quality diagnostics rather than guessed from a display name.

Phase 2 also records `media.pause`, `media.stop`, and `media.scrobble` webhooks
before applying the separate 85% rating-prompt rule. While Plex reports active
sessions, a dedicated poller samples progress every 60 seconds; while idle or
unavailable, it backs off to five minutes. The poller stores a one-way hash of a
stable client identifier, never the device name, IP address, bandwidth, or raw
session response. Manual watched/unwatched writes append correction observations
only when the acting account has an exact linked Plex id; the token itself is
never stored.

These Phase 1–2 ingest paths do not reinterpret Plex aggregate counts or
materialize logical sessions/completions. Correlation and confidence remain a
separate Phase 3 evidence-processing concern.

#### Provenance rules (dates & plot text)

Projectionist treats missing metadata as a first-class state. Feeds and agent tools must not invent facts:

| Field | Source of truth | Must not |
|-------|-----------------|----------|
| `added_at` | Plex library | Invent “recently added” from `updated_at` alone |
| `release_date` / `first_air_date` | Media server's ISO date | Fabricate from `year` (year is coarse only) |
| `summary` | Plex | Overwrite with hallucinated synopsis |
| `tagline` | Media server | Fill from LLM guesswork |
| `long_synopsis` / `synopsis_source` | Optional Wikipedia/OMDb idle task | Overwrite the media server's; invent when source off or fetch misses |
| `llm_logline` | Optional idle LLM task | Run without a configured provider; invent when task skipped |

Sync and `metadata_enrichment` use `COALESCE` / non-empty guards so empty fields do not wipe good prior data — and empty stays empty when the source has nothing.

#### `people` / `credits`

Normalized cast & crew (Stage 1). JSON `cast` / `directors` on `library_items` remain for backward-compatible card rendering; person browse and shared-crew relations use these tables.

| Table | Key columns |
|-------|-------------|
| `people` | `id`, `tmdb_person_id` UNIQUE (optional), `name`, `profile_url`, `created_at` |
| `credits` | PK `(item_id, person_id, department, job, character)`; `billing_order`; FKs to `library_items` / `people` |

**Ids at each service.** `external_ids` (migration 111) has one row per `(kind, entity_id, source)`: `kind` is `title` or `person`, `entity_id` is our own number in `library_items` or `people`, `source` is `plex`, `imdb`, `tmdb`, `tvdb`, `wikidata` or `wikipedia`. No part of the app needs a title to have a Plex id.

**Reading.** `reference_facts` (migration 112) says when each title was looked up on Wikidata and which series it belongs to. `shelf_pages` keeps the sections of encyclopedia pages the curator has read. `tmdb_loglines` (migration 113) lists the titles whose `llm_logline` was written from TMDB's text, until the clean-up empties them.

#### `embeddings`

| Column | Type | Description |
|--------|------|-------------|
| `item_id` | INTEGER PK FK | References `library_items.id` |
| `vector` | TEXT | JSON float array (384-dim hash or provider length) |
| `embedding_model` | TEXT | Model id that produced the vector (rebuild hygiene) |

Layered embedding input uses summary + tagline + optional `long_synopsis` + optional `llm_logline` (plot section repeated for mild narrative weighting).

#### `item_neighbors`

Materialized plot similarity cache (idle `plot_neighbors`). More Like This, relations, and `find_similar_titles` surface **explainable** rows only (named plot link). Raw cosine peers may still sit in the cache for annotate / diagnostics.

| Column | Type | Description |
|--------|------|-------------|
| `item_id` / `neighbor_id` | INTEGER PK | Library item pair |
| `score` | REAL | Cosine similarity |
| `surprise_score` | REAL | High cosine with low genre/keyword/credit overlap |
| `explainable` | INTEGER | `1` when `specific_plot_link` named a shared subject |
| `plot_link_json` | TEXT | `{"sentence","terms"}` when explainable; `{}` once evaluated with no link |

#### `title_relations`

Lightweight title graph (idle `title_relations_refresh`).

| Column | Type | Description |
|--------|------|-------------|
| `from_id` / `to_id` | INTEGER | Library item endpoints |
| `relation` | TEXT | `collection`, `neighbor`, `shared_crew`, optional `llm_theme` |
| `weight` | REAL | Edge strength |
| `source` | TEXT | Provenance label (`tmdb_collection`, `item_neighbors`, …) |

**PK:** `(from_id, to_id, relation)`.

#### `library_facets` (motif / theme)

| Column | Type | Description |
|--------|------|-------------|
| `item_id` | INTEGER FK | References `library_items.id` |
| `facet_type` | TEXT | Sync types: `director`, `actor`, `keyword`, `genre`, `country`, `language` (plus idle `motif` / `theme`). Genres also remain on `library_items.genres` JSON as the source for facet rebuild. |
| `facet_value` | TEXT | Facet string |

Idle motif/theme replaces only its own `facet_type` so sync-managed facets are preserved.

##### Why motifs were sparse (and what changed)

`summary_motifs` builds searchable plot tokens from layered text (`summary` + `tmdb_overview` + `tagline` + optional `long_synopsis` + optional `llm_logline`). Early versions kept only **8 rare unigrams per title** after a document-frequency band. That hard cap routinely crowded out high-signal words that still appear in the blurb — e.g. Kill Bill Vol. 1 literally contains “The Bride” + “coma”, but attached motifs kept `coma` and dropped `bride`; Vol. 2 stored the possessive `bride's` instead of `bride`. Plot Lab AND on motifs alone was therefore structurally blind even when the library “knew” the film.

Current extraction:

1. **Possessive normalize** — `bride's` → `bride`
2. **Unigrams + high-signal bigrams** — e.g. `the bride`, `death list`
3. **Split per-title budget** — top rare tokens **plus** guaranteed retention for tokens that also appear as keyword stems
4. **Plot Lab hybrid query** (default) — each selected token may match via motif / keyword / theme facet **or** live plot-text `LIKE` (including `long_synopsis`), AND across tokens; pure motif-AND remains available via `plot_match_mode=motifs`

**Themes (no LLM):** idle `keyword_theme_tagging` maps frequent keywords onto a small controlled vocabulary and writes `facet_type='theme'`.

Knowledge coverage stats (`GET /api/library/stats` → `knowledge_coverage`, or `/api/library/knowledge-coverage`) expose % with overview / motifs / keywords / raw neighbors / **explainable neighbors** / **opened-title explainable neighbors** (`with_explainable_neighbors_opened_pct` over `kinship_miss` keys) / loglines so sparsity stays visible to Admin/Explore. Owner `GET /api/library/kinship-miss` lists those demand keys (title, why queued, hit_count, last miss) without auto-repair.

Product explanation: [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md) · [MEDIA_INTELLIGENCE.md](MEDIA_INTELLIGENCE.md). Durable `scheduled_task_runs` history + auto-tune: [ARCHITECTURE.md](ARCHITECTURE.md#why-last-run-only-failed-and-what-replaced-it).

#### `preference_facts`

Taste signals for agent context and purge scoring.

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER PK | |
| `signal_type` | TEXT | `explicit`, `positive`, `negative`, `add`, `dismiss` |
| `text` | TEXT | Natural language description |
| `weight` | REAL | Signed weight |
| `tmdb_id` / `tvdb_id` / `media_type` | | Optional title scope |
| `created_at` | REAL | Unix timestamp |

#### `chat_sessions`

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Session UUID |
| `created_at` / `updated_at` | REAL | |
| **`lens_id`** | TEXT | **Curation lens scope** (default `general`) |

#### `chat_messages`

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Message UUID |
| `session_id` | TEXT FK | References `chat_sessions.id` |
| `role` | TEXT | `user`, `assistant`, `system` |
| `blocks_json` | TEXT | JSON message blocks |
| `created_at` | REAL | |
| **`lens_id`** | TEXT | **Lens filter for history queries** (default `general`) |

Chat history API and agent context load messages filtered by `lens_id` so lenses remain isolated within a session.

#### `curator_picks`

One row per library title an answer showed (migration 107), written by `curator_ledger/picks.py` when an answer is saved. It holds the title's `rating_key`, where it was asked (`chat`, `panel`, `player`), the reason given, and when it was shown, opened, played, rated, dismissed and finished. `finish_kind` is `verified` (Play was pressed on the pick) or `likely` (shown, then started within 7 days by the same person). The two are never added together. Deleted with the chat, kept 180 days. `features.curator_ledger` in `settings.json` turns it off.

#### `curator_turns`

One row per answer a member received (migration 108), written by `curator_ledger/turns.py`: the model, the time to the first words and to the end, each lookup in order (`tools_json`: name, arguments, milliseconds, whether it worked, how many results), tokens with Anthropic's cached ones apart, an estimated price, how it ended (`answered`, `stopped`, `out_of_rounds`) and the title whose page it was asked from (`about_key`). Arguments can hold the member's own words, so they are cut to 1,000 characters and the row is deleted with the chat or after 30 days. An answer that was cut off leaves no row. `features.curator_ledger` turns this off too.

#### `message_feedback`

Helpful / not-helpful reactions on assistant messages (curator training signals).

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Feedback row UUID |
| `message_id` | TEXT FK | References `chat_messages.id` |
| `session_id` | TEXT FK | References `chat_sessions.id` |
| `user_id` | TEXT FK nullable | References `users.id`; bootstrap owner when multi-user is off |
| `feedback_type` | TEXT | `helpful` or `not_helpful` |
| `excerpt` | TEXT | Truncated assistant message text sent to preference training |
| `created_at` | REAL | Unix timestamp |

Unique per `(message_id, user_id)`. `reason` (migration 109) is `wrong_facts`, `not_for_me` or `missed_the_ask`, when a member says why an answer was not helpful. A `helpful` vote also writes a `positive` row to `preference_facts`; a `not_helpful` one teaches nothing about taste, and `not_for_me` marks that answer's `curator_picks` as dismissed.

#### `watchlist_pins`

Personal shelf of titles pinned from chat title cards.

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Pin UUID |
| `user_id` | TEXT FK nullable | References `users.id`; NULL when multi-user is off |
| `tmdb_id` | INTEGER | Movie TMDB id (optional) |
| `tvdb_id` | INTEGER | Show TVDB id (optional) |
| `media_type` | TEXT | `movie` or `show` |
| `title` | TEXT | Display title |
| `created_at` | REAL | Unix timestamp |

Unique per `(user_id, media_type, tmdb_id, tvdb_id)`.

#### `curated_lists`

Per-user named shelves (local Projectionist lists). Plex Lists publish is deferred — see FAQ.

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | List UUID |
| `user_id` | TEXT FK nullable | References `users.id`; NULL when multi-user is off |
| `name` | TEXT | Display name (unique per user) |
| `description` | TEXT | Optional blurb |
| `created_at` | REAL | Unix timestamp |
| `updated_at` | REAL | Unix timestamp |

#### `curated_list_items`

Titles on a curated list (TMDB/TVDB identity; optional library link).

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Item UUID |
| `list_id` | TEXT FK | References `curated_lists.id` |
| `tmdb_id` | INTEGER | Optional TMDB id |
| `tvdb_id` | INTEGER | Optional TVDB id |
| `media_type` | TEXT | `movie` or `show` |
| `title` | TEXT | Display title |
| `library_item_id` | INTEGER FK nullable | Best-effort link to `library_items.id` |
| `position` | INTEGER | Order within the list |
| `note` | TEXT | Markdown note shown with the title (course notes) |
| `group_title` | TEXT | Module heading; consecutive items with one title form a module (migration 90) |
| `group_subtitle` | TEXT | Optional module subheading (migration 90) |
| `created_at` | REAL | Unix timestamp |

Unique per `(list_id, media_type, tmdb_id, tvdb_id)`.

#### `users`

Household accounts (schema present; login enforced only when `features.multi_user_enabled` is true).

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Projectionist user id (`bootstrap-owner` for single-user installs) |
| `display_name` | TEXT | Shown in UI |
| `email` | TEXT | Optional |
| `role` | TEXT | `owner`, `member`, or `guest` |
| `plex_user_id` | TEXT UNIQUE | Plex account link |
| `plex_token_enc` | TEXT | Optional encrypted Plex token (Seerr bridge) |
| `seerr_user_id` | INTEGER | Cached Seerr user id |
| `seerr_permissions` | INTEGER | Cached Seerr permission bitmask |
| `oidc_sub` | TEXT UNIQUE | OIDC subject |
| `avatar_url` | TEXT | Optional |
| `created_at` | REAL | |
| `last_login_at` | REAL | |

On first run with multi-user disabled, a bootstrap **owner** row is inserted automatically.

#### `pending_actions`

Confirmation-gated *arr operations (10-minute TTL).

| Column | Type | Description |
|--------|------|-------------|
| `token` | TEXT PK | UUID hex |
| `action_type` | TEXT | `add_radarr`, `add_sonarr`, `remove_arr` |
| `payload_json` | TEXT | Action-specific JSON |
| `created_at` / `expires_at` | REAL | |

#### `sync_state`

Key-value job metadata (e.g. `last_sync` JSON with item/embedding counts).

---

### Curator memory

The curator has **two memory scopes** (dual-scope model installed by `_migrate_curator_memory`): shared, source-cited **repository memory** about titles/people/companies, and private, per-account **user memory**. See [ARCHITECTURE.md](ARCHITECTURE.md#curator-memory-subsystem) and [DESIGN.md](DESIGN.md#curator-memory-model-110).

#### `memory_entities`

The subject of repository knowledge — a title, person, company, location, or other.

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Entity id |
| `entity_type` | TEXT | `person`, `company`, `title`, `location`, or `other` (CHECK-constrained) |
| `name` | TEXT | Display name |
| `external_ids_json` | TEXT | JSON map of external ids (TMDB/TVDB/IMDb), default `{}` |
| `library_item_id` | INTEGER | Optional link to `library_items.id` |
| `created_at` / `updated_at` | REAL | Unix timestamps; `created_at` is "known since" |
| `archived_at` | REAL | Soft-archive timestamp (nullable) |

Unique per `(entity_type, name)`.

#### `memory_snapshots`

Append-only research snapshots for an entity (freshness = latest `fetched_at`). Written by `research_*` tools and idle `entity_memory_enrichment`.

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Snapshot id |
| `entity_id` | TEXT FK | References `memory_entities(id)` |
| `payload_json` | TEXT | Provider-normalized, **path-free** research payload |
| `sources_json` | TEXT | JSON array of provenance sources, default `[]` |
| `fetched_at` | REAL | When the provider data was retrieved (drives freshness) |
| `created_at` | REAL | Row insert time |

#### `memory_relations`

Optional edges between entities (e.g. person↔title), attributable to a snapshot.

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Relation id |
| `source_entity_id` / `target_entity_id` | TEXT FK | Endpoints in `memory_entities` |
| `relation_type` | TEXT | Relation label |
| `snapshot_id` | TEXT FK nullable | Sourcing `memory_snapshots(id)` |
| `created_at` | REAL | Unix timestamp |

#### `memory_insights`

Durable, source-cited synthesis saved via `save_repo_insight` (Scholar cited knowledge).

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Insight id |
| `entity_id` | TEXT FK | References `memory_entities(id)` |
| `insight` | TEXT | The lasting fact / synthesis |
| `citations_json` | TEXT | JSON citations (`{source, ref, note}`) so the claim is repeatable with provenance |
| `created_at` | REAL | Unix timestamp |
| `archived_at` | REAL | Soft-archive timestamp (nullable) |

#### `memory_entity_activity`

Best-effort discussion counter per entity (never fatal); lets recall flag "frequently discussed" and grooming prioritize hot entities.

| Column | Type | Description |
|--------|------|-------------|
| `entity_id` | TEXT PK FK | References `memory_entities(id)` |
| `discussion_count` | INTEGER | Times the entity has come up (default 0) |
| `last_discussed_at` | REAL | Unix timestamp (nullable) |

#### `user_memory_notes`

Private per-account memory behind `UserMemoryService` (fail-closed authorization).

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Note id (migrated preference rows use a `pref-` prefix) |
| `user_id` | TEXT FK | References `users(id)` **ON DELETE CASCADE** |
| `kind` | TEXT | `self_disclosure`, `learning_goal`, `watch_intention`, `watched_external`, `follow_up`, or `preference` |
| `text` | TEXT | The note |
| `metadata_json` | TEXT | JSON metadata (default `{}`); preference migration stores `signal_type`, `weight`, `tmdb_id`, `tvdb_id`, `media_type` |
| `created_at` / `updated_at` | REAL | Unix timestamps |
| `archived_at` | REAL | Soft-archive timestamp (nullable) |

Indexed by `(user_id, created_at DESC)`. `preference_facts` is migrated **idempotently** into this table (`INSERT OR IGNORE`, `pref-`-prefixed ids); legacy `preference_facts` rows are retained only as a rollback-compatibility source and new account-scoped writes use this unified store.

#### `user_memory_events`

Lightweight per-user activity log for memory operations.

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Event id |
| `user_id` | TEXT | Owning account |
| `event_type` | TEXT | Event label |
| `target_id` | TEXT | Optional related id (nullable) |
| `created_at` | REAL | Unix timestamp |
| `metadata_json` | TEXT | JSON metadata (default `{}`) |

#### Provenance & freshness rules (memory)

- **Path-free by construction.** Only provider-normalized payloads enter repository memory — local file paths, Plex rating keys, and credentialed URLs are never stored.
- **Freshness = latest snapshot.** `recall_repo_memory` / `search_memory` derive freshness from the newest `memory_snapshots.fetched_at` vs `memory_entities.created_at` ("known since"); stale entities are refreshed by idle `entity_memory_enrichment`, never per chat turn.
- **Citations travel with claims.** Insights carry `citations_json` so the curator cites in prose from tool output — there is no separate citation UI.
- **Privacy scoping.** A user reads only their own `user_memory_notes`; the owner may review/export another account **only** when it is Youth-flagged (`users.is_youth`). Purge hard-deletes a user's notes + chat sessions/messages atomically while shared repository knowledge remains intact.

---

### PRD cognitive tables

From the historical PRD (local `archive/docs/archive/curatorx_prd.md`, not in the shared tree):

#### `curator_system_config`

| Column | Type | Description |
|--------|------|-------------|
| `config_key` | TEXT PK | e.g. `active_lens_id`, `curator_name` |
| `config_value` | TEXT | |
| `updated_at` | DATETIME | |

#### `service_integrations`

| Column | Type | Description |
|--------|------|-------------|
| `service_name` | TEXT PK | `plex`, `radarr`, `sonarr`, `tmdb`, … |
| `base_url` | TEXT | |
| `credential_marker` | TEXT | Presence marker only (`***configured***`) — not ciphertext; secrets live in encrypted `settings.json` |
| `connection_status` | TEXT | `unverified`, `verified`, `error` |
| `last_tested_at` | DATETIME | |

#### `curator_persona_metrics`

| Column | Type | Description |
|--------|------|-------------|
| `metric_id` | TEXT PK | Default `current_profile` |
| `curator_name` | TEXT | Display name (default `Curator`) |
| `val_bro_prof` | REAL | Vocabulary: bro (0) → professorial (1) |
| `val_dipl_snark` | REAL | Tone: diplomatic (0) → snarky (1) |
| `val_pass_auto` | REAL | Autonomy: passive (0) → autonomous (1) |
| `last_modified` | DATETIME | |

#### `curation_lenses`

| Column | Type | Description |
|--------|------|-------------|
| `lens_id` | TEXT PK | e.g. `general`, `directors` |
| `lens_name` | TEXT | Display name |
| `description` | TEXT | Optional |
| `created_at` | DATETIME | |

Seeded on init: **`general`** lens.

#### `lens_taste_profile`

| Column | Type | Description |
|--------|------|-------------|
| `lens_id` | TEXT FK | References `curation_lenses` |
| `cluster_tag` | TEXT | Taste cluster identifier |
| `weight` | REAL | Default 1.0 |
| `explicit_lock` | INTEGER | 1 = block automatic telemetry updates |
| `last_updated` | DATETIME | |

**Primary key:** `(lens_id, cluster_tag)`.

#### `interaction_telemetry`

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | |
| `title_id` | TEXT | Library or external title reference |
| `lens_id` | TEXT FK | Lens context |
| `source` | TEXT | `chat_thread`, `tautulli_webhook`, `widget_input`, … |
| `event_type` | TEXT | `watch_complete`, `deep_query`, … |
| `watch_duration_seconds` | INTEGER | |
| `completion_percentage` | REAL | |
| `timestamp` | DATETIME | |

#### `agent_blueprints` (removed)

Unused stub table; dropped in schema migration 36. Do not recreate.

#### `user_title_reviews`

Personal 1–5 star ratings and optional free-text notes for titles you have watched. Separate from message helpful/not-helpful reactions.

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Review UUID |
| `rating_key` | TEXT | Plex rating key when known |
| `tmdb_id` / `tvdb_id` | INTEGER | External IDs for lookup |
| `media_type` | TEXT | `movie` or `show` |
| `title` | TEXT | Display title |
| `stars` | INTEGER | 1–5 |
| `review_text` | TEXT | Optional short review |
| `review_tags` | TEXT | JSON array of taste tags |
| `prompted_by` | TEXT | `user`, `near_complete`, `slash_rate`, `curator_suggestion` |
| `session_id` | TEXT | Chat thread when captured in UI |
| `lens_id` | TEXT | Active lens |
| `plex_rating_synced` | INTEGER | Plex write-back flag |
| `created_at` / `updated_at` | REAL | Unix timestamps |

#### `rating_prompt_queue`

Proactive near-completion prompts (≥85% watched) surfaced in chat for the
**watcher who earned them** — never household-global server-token progress.

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT PK | Prompt UUID |
| `user_id` | TEXT NOT NULL | Projectionist user who owns this nudge |
| `rating_key` | TEXT | Plex item or episode key |
| `media_type` | TEXT | `movie` or `show` |
| `title` | TEXT | Prompt headline |
| `completion_pct` | REAL | Detected watch progress |
| `detected_at` | REAL | When queued |
| `prompted_at` | REAL | When the prompt was shown in chat |
| `dismissed_at` | REAL | Skip — 30-day cooldown before re-prompt |
| `review_id` | TEXT | Linked `user_title_reviews.id` after save |

Unique on `(user_id, rating_key)`. Multi-user installs enqueue via Plex webhook
`Account.id` → user mapping; library sync only attributes scans in single-user mode.

---

## Live Antenna (`ota_*`)

Migrations 87 and 88 (`live_ota_guide`). Live Antenna is off until `features.live_ota_enabled` is on. Design: [2026-12-09-live-antenna-design.md](superpowers/specs/2026-12-09-live-antenna-design.md).

| Table | Key | Holds |
|---|---|---|
| `ota_tuners` | `id` (uuid); unique `(driver, device_id)` | Adopted tuners and M3U sources: driver, model, firmware, `base_url`, tuner count, status. Driver is `hdhomerun`, `tvheadend` or `m3u`. `secret_enc` (HDHomeRun `DeviceAuth`, Tvheadend login, M3U credentials) is encrypted with `secrets_crypto` and never returned by the API. |
| `ota_tuner_channels` | `(tuner_id, guide_number)` | Raw scan results. `stream_path` stays on the server. `state` is `present`, `missing` (gone in the last scan) or `unavailable` (encrypted, AC-4 audio, or a public address in an M3U). |
| `ota_channels` | `id` (`ota:<number>-<name>`) | The antenna lineup viewers see. `sources_json` lists tuner channels in priority order. `edited_fields` names the fields the owner changed, which a scan never overwrites. |
| `ota_guide_providers` | `id` (`<kind>:<id>`; `psip` for the broadcast guide) | Guide sources: `kind` (`psip`, `schedules_direct`, `hdhomerun`, `xmltv_url`, `xmltv_file`, `m3u_epg`), `priority` (lower wins a time slot), `config_json`, `last_status` (`ok`, `failed`, `not_entitled`), `last_error`, `guide_until`. `secret_enc` (XMLTV basic-auth password, the SHA-1 of the Schedules Direct password) is encrypted and never returned. |
| `ota_guide_channels` | `(provider_id, guide_channel_id)` | Each provider's channel list from its last refresh: display names, parsed number and call sign, icon. Feeds matching and the editor's pick list. |
| `ota_guide_matches` | `(channel_id, provider_id)` | Which guide channel each antenna channel reads from each provider: `method` (`number_callsign`, `number`, `callsign`, `manual`), `confidence`, `locked` (an owner pick; matching never changes it; a locked row with no guide channel means "no guide from this source"). `ota_channels.guide_provider_id`/`guide_channel_id`/`match_method` mirror the best enabled provider. |
| `ota_programs` | `(provider_id, guide_channel_id, start)` | Guide programmes from every provider. A refresh replaces a provider's upcoming rows for the channels it sent in one transaction; rows that ended over 6 hours ago are pruned. `rating` feeds the youth gate; `icon_url` is served through `/api/live-ota/art/...` (Schedules Direct art is kept as `sd:<uri>`). |

On disk, not in SQLite: channel logos live in `DATA_DIR/live_ota/logos/` (owner uploads, plus copies of logos fetched from the tuner, refreshed weekly). Tuner health (online/offline, last check, notification timers) and live stream state are held in memory and rebuilt after a restart.


## Live Studio (`live_*`)

Migration 91 (`live_studio`). Read only while `features.live_studio` is on; otherwise the looping `DATA_DIR/live_lineup.json` engine stays in charge and these tables are left alone. This is Live Studio phase 1 (the engine); the owner screens come later.

| Table | Key | Holds |
|---|---|---|
| `live_channels` | `id` (the lineup channel's id after import); unique `number` | Name, icon, `enabled`, `sort_order`, `youth_safe`, `rules_json` (order, `no_repeat_days`, `skip_watched_days`, `youth_max_rating`, `pad_max_ms`, `rebuild_at`; phase 3: `intent` (the owner's sentence), `restock` (`off`/`suggest`/`auto`), `holiday_takeover` (`enabled`, `start_min`, `end_min`)), `look_json` (guide filler title, holiday id), `programme_built_at`. |
| `live_sources` | `id` | A channel's pool: `kind` (`list`, `collection`, `show`, `filter`, `items`, `holiday`, `recently_added`), `ref`, `label`, `weight` (Low 1, Normal 2, High 4), `rules_json` (order and other per-source overrides, season range, `skip_specials`; an imported source also keeps its old `recipe` and the cycle's `sequence`; the Curator's restock source has `restock` and `rating_keys`; a holiday source on a channel that joins holidays has `holiday_id`, `lineup_channel_id` and `takeover_only`, so it airs only in its takeover block). |
| `live_blocks` | `id` | When things air: `days` (seven `0`/`1` characters, Monday first), `start_min`/`end_min` (minutes from local midnight; an end at or before the start runs past midnight), `pattern` (`mix`, `marathon`, `pairs`, `feature`), `source_ids_json` (empty = the whole pool). A channel with no blocks is one all-day Mix. |
| `live_cursors` | `(channel_id, source_id, show_key)` | Where each source is: `next_season`/`next_episode` per show, and the order state in `state_json` (position, shuffle deck). |
| `live_airings` | `id`; index `(channel_id, starts_at_ms)` | The materialised programme, 14 days ahead: `kind` (`content`, `flex`, `special`), title fields, `source_id`, `block_id`, `pinned`, `why`, `cursor_json` (the source's state before this draw, so a rebuild can rewind), and `layout_json` (migration 95: a station ID `ident_ms` before the programme and mid-programme `breaks`, each `at_ms` in the file and `len_ms` long; `ends_at_ms` includes them). A rebuild keeps everything that starts in the next 6 hours and every pinned airing. |
| `live_specials` | `id` | A pinned airing (`kind = airing`) or a temporary block (`takeover`) with `payload_json` and `notify` (on: everyone who can watch the channel gets a bell card). A holiday takeover's payload carries `holiday_id`. |
| `live_curator_suggestions` | `id`; index `(channel_id, kind, created_at)` | Migration 94. The Curator's `restock` picks (`payload_json.picks`, each with a `why`) and weekly `tuneup` weight changes (`payload_json.changes`), with `status` `pending`/`applied`/`dismissed`. Owners hear about them through the `live-studio` bell kind. |
| `live_tunes` | `id`; unique `(user_id, airing_id)`; index `(channel_id, at_ms)` | Migration 96. The first time a member tuned in to a Live Studio airing (`at_ms`), for the channel's Viewing insights on Look & health: who, when, and whether they stayed for the next programme. Kept 90 days (data retention); erased with a member's activity. |

The importer (`live_channels/studio_import.py`) turns each lineup channel and its `station_meta` recipe into one channel with one source, starting at the title on now. It never writes `live_lineup.json`, so turning the flag off is the rollback.

---

## Settings model

Python dataclass `Settings` in `projectionist/config_store.py`, persisted as `settings.json`. Environment variables override file values.

See [CONFIGURATION.md](CONFIGURATION.md) for the full field list. Secret fields are masked on `GET /api/settings` with `{field}_set` booleans.

Persona sliders and curator name are **not** in `settings.json` — they live in `curator_persona_metrics` and `curator_system_config`.

---

## Pydantic schemas

Defined in `projectionist/models/schemas.py`.

### Lens and persona

| Model | Key fields |
|-------|------------|
| `Lens` | `lens_id`, `lens_name`, `description`, `created_at` |
| `LensCreate` | `lens_id`, `lens_name`, `description` |
| `ActiveLensUpdate` | `lens_id` |
| `PersonaMetrics` | `curator_name`, `val_bro_prof`, `val_dipl_snark`, `val_pass_auto` |

### Chat (lens-aware)

| Model | Key fields |
|-------|------------|
| `ChatRequest` | `message`, `session_id`, **`lens_id`** (optional) |
| `ChatMessage` | `id`, `role`, `blocks`, **`lens_id`** |
| `ChatMessageBlock` | `type`, `content`, `items`, `action`, `payload` |

### Titles and actions

| Model | Purpose |
|-------|---------|
| `TitleCard` / `TitleDetail` | Card and detail page payloads |
| `PreferenceSignal` | Taste signals; optional `lens_id` |
| `ActionConfirmRequest` | Confirmation token execution |

---

## Entity relationships

```mermaid
erDiagram
    curation_lenses ||--o{ chat_sessions : scopes
    curation_lenses ||--o{ chat_messages : filters
    curation_lenses ||--o{ lens_taste_profile : weights
    library_items ||--o| embeddings : has
    library_items ||--o{ library_facets : tagged
    library_items ||--o{ credits : credits
    people ||--o{ credits : appears_in
    library_items ||--o{ item_neighbors : similar_to
    library_items ||--o{ title_relations : relates
    chat_sessions ||--o{ chat_messages : contains
    library_items {
        int id PK
        text title
        int year
        text release_date
        int added_at
        text tmdb_overview
        text tagline
        int tmdb_collection_id
    }
    people {
        int id PK
        int tmdb_person_id UK
        text name
    }
    credits {
        int item_id FK
        int person_id FK
        text department
        text job
    }
    embeddings {
        int item_id PK
        text embedding_model
    }
    item_neighbors {
        int item_id FK
        int neighbor_id FK
        real score
        real surprise_score
        int explainable
        text plot_link_json
    }
    title_relations {
        int from_id FK
        int to_id FK
        text relation
        real weight
        text source
    }
    library_facets {
        int item_id FK
        text facet_type
        text facet_value
    }
```

### Homelab SQLite constraints

- Single process, WAL + busy timeout — see [ARCHITECTURE.md](ARCHITECTURE.md#sqlite-concurrency-model).
- Prefer **materialized caches** (`item_neighbors`, `title_relations`) over per-request O(n²) scoring.
- Idle tasks trickle with per-cycle caps so chat stays responsive on NAS / Unraid hardware.

---

## Related documentation

- [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md) — knowledge dimensions, motifs, idle curation
- [PRODUCT.md](PRODUCT.md) — product surface map and parked Live non-goals
- [MEDIA_INTELLIGENCE.md](MEDIA_INTELLIGENCE.md) — kinship layers and miss telemetry
- [ARCHITECTURE.md](ARCHITECTURE.md) — sync and chat data flows
- [DESIGN.md](DESIGN.md) — block schema and API usage
- Historical PRD (`curatorx_prd.md`) — retained locally under `archive/docs/archive/` (gitignored)
