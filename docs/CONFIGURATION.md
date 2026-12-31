# Projectionist — Configuration

Settings persist to `{DATA_DIR}/settings.json` (default `/config/settings.json` in Docker, `./config` locally). Environment variables override file values when set.

Canonical branded variables use the `PROJECTIONIST_*` prefix. 

## Required

| Setting | Env var | Description |
|---------|---------|-------------|
| Plex URL | `PLEX_URL` | Plex server base URL |
| Plex server token | `PLEX_TOKEN` | Library access for sync (not household login) |
| Movie section | `PLEX_MOVIE_SECTION` | Plex movie library section key |
| TV section | `PLEX_TV_SECTION` | Plex TV library section key |
| TMDB API key | `TMDB_API_KEY` | Discovery and metadata enrichment |

---

## Recommended

| Setting | Env var | Description |
|---------|---------|-------------|
| Radarr URL / key | `RADARR_URL`, `RADARR_API_KEY` | Add movies after confirmation |
| Sonarr URL / key | `SONARR_URL`, `SONARR_API_KEY` | Add TV shows after confirmation |
| LLM provider | `LLM_PROVIDER` | Preset: `openai`, `anthropic`, `gemini`, `groq`, `mistral`, `together`, `deepseek`, `openrouter`, `ollama`, or `custom_openai_compatible` |
| LLM base URL | `LLM_BASE_URL` | Optional when using a preset provider (defaults apply) |
| LLM API key | `LLM_API_KEY` | Provider key (not required for Ollama) |
| LLM model | `LLM_MODEL` | e.g. `gpt-4o-mini`, `claude-sonnet-4-20250514`, `gemini-2.0-flash` |

---

## Optional

| Setting | Env var | Description |
|---------|---------|-------------|
| Fanart.tv key | `FANART_API_KEY` | Rich poster/backdrop art |
| OpenSubtitles key | `PROJECTIONIST_OPENSUBTITLES_API_KEY` (wins when set) or `OPENSUBTITLES_API_KEY` | Subtitle downloads and the Investigate hash. Also settable in **Admin → Connections**; the environment wins over the saved key. |
| OpenSubtitles account | `PROJECTIONIST_OPENSUBTITLES_USERNAME`, `PROJECTIONIST_OPENSUBTITLES_PASSWORD` | Optional sign-in so downloads use the account's daily allowance (VIP: 1,000 a day). Use the OpenSubtitles **username**, not the email address. The allowance belongs to the account: a free account gets 20 a day. Also settable in **Admin → Connections**, where **Run diagnostics** checks the key, the sign-in and the downloads left today; the environment wins. |
| TVDB key | `TVDB_API_KEY` | TV metadata parity (client present; sync wiring partial) |
| Long synopsis source | `PROJECTIONIST_LONG_SYNOPSIS_SOURCE` | Idle long plots. Default **`wikipedia`** (free, no key, deeper plot without LLM). Prefer **`off`** to disable (also empty/`none`/`disabled`). Or `omdb` / `auto`. Never overwrites Plex/TMDB. |
| OMDb API key | `OMDB_API_KEY` | Required only when synopsis source is `omdb` (or `auto` fallback). Free OMDb key. |

| Tautulli URL / key | `TAUTULLI_URL`, `TAUTULLI_API_KEY` | Watch stats for purge scoring |
| TV library path | `PROJECTIONIST_TV_MEDIA` (wins when set) or `TV_ROOT` | Container-visible TV root (`tv_root`). Unraid host default `/mnt/user/data/media/tv`, bind-mounted **read-write** at `/tv` (and the same host path). Investigate Apply renames episode files — never `:ro`. |
| Movie library path | `PROJECTIONIST_MOVIE_MEDIA` (wins when set) or `MOVIES_ROOT` | Container-visible movie root (`movies_root`). Unraid host default `/mnt/user/data/media/movies`, bind-mounted **read-write** at `/movies`. Paths are not secrets. |
| Preroll folder | `PROJECTIONIST_PREROLL_MEDIA` | Host folder of short videos, bind-mounted at `/preroll`. Play and Live each have their own switch in Admin (`preroll.play`, `preroll.live`). |
| Radarr root folder | `RADARR_ROOT_FOLDER` | Default path for movie adds |
| Sonarr root folder | `SONARR_ROOT_FOLDER` | Default path for series adds |
| Quality profile IDs | `RADARR_QUALITY_PROFILE_ID`, `SONARR_QUALITY_PROFILE_ID` | *arr quality profiles |
| Library sync interval | `library_sync_interval_hours` in settings | Minimum hours between auto-syncs (1–168, default 24) |
| Library sync hour | `library_sync_hour` in settings | Optional preferred local hour `0–23` for daily sync; `null` = interval-only. Uses container local time — set `TZ` (e.g. `America/New_York`) on Unraid if needed. |
| TV page size | `tv_page_size` in settings | Plex TV fetch batch size (50–2000, default 500) |
| Library enrich workers | `library_enrich_workers` in settings | Parallel workers for TMDB/Fanart enrichment **and** TV episode Plex fetches during library sync (1–16, default 6). SQLite upserts stay serial. |
| Sync reviews to Plex | `sync_reviews_to_plex` in settings | When `true`, saving a 1–5 star review writes the matching Plex user rating (2/4/6/8/10) via `PUT /:/rate` |
| Log level | `PROJECTIONIST_LOG_LEVEL` or `LOG_LEVEL` | `ERROR`, `WARNING`, `INFO` (default), or `DEBUG` |
| Log format | `LOG_FORMAT` or `PROJECTIONIST_LOG_FORMAT` | `text` (default) or `json` |
| App log file | `PROJECTIONIST_LOG_FILE` or `LOG_FILE` | Durable rotating log for **Admin → Logs**. Default `{DATA_DIR}/logs/projectionist.log` (Docker/Unraid: `/config/logs/projectionist.log`). Stdout still receives the same stream. |
| Log rotation | `PROJECTIONIST_LOG_MAX_BYTES` / `PROJECTIONIST_LOG_BACKUP_COUNT` | Max size per file (default 5 MiB) and rotated backups kept (default 3). |
| Privacy MCP key | `PROJECTIONIST_MCP_API_KEY` | Enables HTTP `/mcp` in **privacy** mode (public schema, read-only). Or generate in **Admin → Advanced**. |
| Full MCP key | `PROJECTIONIST_MCP_FULL_API_KEY` | Enables `/mcp` in **full** mode (internal fields + confirm-gated *arr proposes). Must differ from the privacy key. |
| MCP full confirm | `PROJECTIONIST_MCP_FULL_CONFIRM` | Active-curation scope: `1`/`true` lets the full MCP key confirm/execute its own *arr proposals. Off by default — a human confirms on the web plane. |
| Session secret | `PROJECTIONIST_SESSION_SECRET` | Multi-user session cookies (auto-generated under `DATA_DIR` if unset). Also encrypts saved keys and authenticator secrets when `PROJECTIONIST_SECRETS_KEY` is not set. If it changes, owners reset their code with `python -m projectionist.sign_in_code reset "<name>"` |
| Owner username | `PROJECTIONIST_OWNER_USERNAME` | Username for the env-seeded owner (default `owner`) |
| Owner password | `PROJECTIONIST_OWNER_PASSWORD` | Setup lock for a new install. Until this passcode is entered, the server only answers `/api/health`, `/api/ready`, and the lock page. Setup then creates the owner (Plex is optional). If it is unset, the lock page tells you to set it — nobody becomes owner by signing in first. An install that already has an owner never asks. If that owner is later gone, the same passcode opens setup again. Restarting with it set also resets the password of the owner whose username equals `PROJECTIONIST_OWNER_USERNAME` (default `owner`). Min 8 chars. |
| Webhook secret | `PROJECTIONIST_WEBHOOK_SECRET` | Required for Plex webhook auth (`X-Projectionist-Webhook-Secret` or legacy `X-Projectionist-Webhook-Secret`) |

MCP details: [MCP.md](MCP.md). Privacy disclosure: [PRIVACY.md](PRIVACY.md) and in-app `/privacy`.

### Title research sources

`research_title` is the chat tool for a specific thin or uncertain record. It
uses only configured official APIs: TMDB (key required), Wikipedia MediaWiki
(no key), OMDb (optional key), and TVDB (optional v4 key/subscription for TV).
The response names every source checked and preserves source gaps instead of
inventing details. Source readiness appears in **Admin → Connections**; keys
remain masked and are never emitted to chat or MCP clients.

---

## Feature flags (optional, off by default)

Projectionist ships as a **single-owner homelab app** with no login screen. Household multi-user auth and Seerr integration are **opt-in** and stay disabled until you turn them on in Configuration or `settings.json`.

Default values (also in `config/settings.example.json`):

```json
{
  "features": {
    "multi_user_enabled": false,
    "seerr_enabled": false
  },
  "auth": {
    "mode": "disabled",
    "plex_login_enabled": true,
    "oidc_enabled": false,
    "local_login_enabled": false
  },
  "seerr": {
    "url": "",
    "api_key": "",
    "link_on_login": true,
    "require_linked_user_for_requests": false
  }
}
```

| Flag | Default | What it does when enabled |
|------|---------|---------------------------|
| `features.multi_user_enabled` | `false` | Login + session cookie; API middleware + per-user chat/actions when on — see [SECURITY.md](SECURITY.md) |
| `features.invite_only` | `true` | When multi-user is on, new Plex/OIDC users must redeem a `/join` invite (existing users unchanged) |
| `features.open_auto_provision` | `false` | Opt-in LAN-open: auto-provision new sign-ins as members (overrides invite-only) |
| `features.plex_collections_enabled` | `false` | Let the curator propose Plex collection create/add (confirm-gated) |
| `features.ephemeral_collection_gc_enabled` | `true` | Idle prune of expired `[Projectionist]` movie-night / agent collections |
| `features.ephemeral_collection_gc_dry_run` | `false` | Log what `collection_gc` would delete without calling Plex DELETE |
| `features.seerr_enabled` | `false` | Activates Seerr connector for household discovery and requests |
| `features.live_channels_enabled` | `false` | Native Live Channels (household `/live` from the library lineup); owner toggle in Admin → Live Channels |
| `features.live_studio` | `false` | Live Studio programme (SQLite airings, 14 days ahead) instead of the looping lineup. Owner API under `/api/admin/live-studio/`; the Channel Studio screens and, from phase 3, the Curator (draft a channel from a sentence, restock, weekly tune-ups, why an airing is on, specials that notify, holiday takeovers; task `live_studio_curator`). Off = today's engine |
| `tunarr.url` | `""` | BYO Tunarr base URL for Projectionist→Tunarr API; may be `host.docker.internal` for sibling containers |
| `tunarr.public_url` | `""` | LAN-reachable Tunarr base for **Plex** Live TV attach paste URLs (never `host.docker.internal`). Example: `http://<host>:18765` |
| `tunarr.host_port` | `0` | Preferred host port for managed Tunarr HTTP (default candidate **18765**; probed for freeness). `0` = built-in default |
| `tunarr.hdhr_port` | `0` | Preferred host port for Tunarr HDHR remap (default candidate **15004**; probed). Container still listens on 5004 internally |
| `tunarr.docker_orchestration` | `false` | Allow pull/start/stop of a Tunarr sibling when a Docker socket is present |
| `tunarr.image_tag` | `chrisbenincasa/tunarr:1.3.9` | Pinned image for orchestrated installs |
| `auth.mode` | `disabled` | Set to `plex`, `oidc`, or `local` when multi-user is on |
| `seerr.link_on_login` | `true` | After Plex login, bridge identity to Seerr |
| `seerr.require_linked_user_for_requests` | `false` | Block Seerr requests until the user is linked |

**Live Channels env overrides** (optional; prefer settings UI for BYO URL):

| Env var | Behavior |
|---------|----------|
| `PROJECTIONIST_TUNARR_URL` | Fills `tunarr.url` when the settings file leaves it empty |
| `PROJECTIONIST_TUNARR_PUBLIC_URL` | Fills `tunarr.public_url` when the settings file leaves it empty (Plex-facing attach base) |
| `PROJECTIONIST_TUNARR_HOST_PORT` | Preferred managed Tunarr HTTP host port (probed; default start **18765**) |
| `PROJECTIONIST_TUNARR_HDHR_PORT` | Preferred managed Tunarr HDHR host port (probed; default start **15004**) |
| `PROJECTIONIST_TUNARR_IMAGE` | When set, wins over `tunarr.image_tag` (deploy pin) |
| `PROJECTIONIST_TUNARR_MEDIA_BINDS` | Comma-separated Docker binds for Tunarr media (e.g. `/mnt/user/data/media:/data/media:ro`). Must match Plex on-disk paths inside Tunarr so ffmpeg can seek local files; without this, cold Live TV tunes often end immediately in Plex |
| `PROJECTIONIST_TUNARR_FILLER_BINDS` | **Deprecated.** Filler folders are now `live.filler_binds`, edited in Admin → Live → Filler folders. When this variable is set it still overrides the Admin list (and logs a warning once); unset it. There is no replacement variable. It is not the host mount variable `PROJECTIONIST_FILLER_BINDS` (below) |
| `PROJECTIONIST_FILLER_BINDS` | **Host only.** Read by `scripts/unraid-rollout.sh` (`host:container:ro`, comma-separated) and turned into read-only `-v` mounts. The app never reads it. The container path must match a folder listed in Admin → Live → Filler folders |
| `PROJECTIONIST_BACKUP_BINDS` | **Host only.** Read by `scripts/unraid-rollout.sh` (`host:container`, read-write) and turned into a `-v` mount for the off-box backup copy. The app never reads it. Put the host folder on other storage than appdata, and name the container path (for example `/backups`) in Admin → System → Health → Backups → Off-box copy |
| `PROJECTIONIST_DOCKER_ORCHESTRATION` | When set (`1`/`true`/`yes`/`on`), wins over `tunarr.docker_orchestration` |
| `PROJECTIONIST_HOST_DATA_DIR` (alias `HOST_DATA_DIR`) | Host path of the Config volume for managed Tunarr Docker binds (e.g. `/mnt/user/appdata/projectionist/config`). Required when docker.sock is mounted so Tunarr is not created at host `/config/tunarr` |
| `PROJECTIONIST_HOST_IP` / `HOST_IP` | Optional LAN IP used to derive Plex attach URLs when `tunarr.public_url` is unset and Admin is opened via a Docker-only host |

**Managed Tunarr ports:** new creates do **not** assume host `8000` (heavily reused on Unraid). Projectionist starts candidates at **18765** (HTTP) and **15004** (HDHR remap), checks Docker published ports, and walks upward until free. Existing containers keep their published mapping (e.g. a maintainer host Tunarr already on `8000` is left alone). Plex attach uses the **actual** published HTTP port in `public_url`.

**Plex attach URLs:** the Admin checklist prefers `tunarr.public_url`, then a LAN-safe `tunarr.url`, then the browser `Host` / `PROJECTIONIST_PUBLIC_URL` / host IP with Tunarr’s **published** port. Projectionist may keep `http://host.docker.internal:<port>` for its own API calls; that hostname must never be pasted into Plex. Example LAN paste: `http://<host>:18765/` (tuner) and `…/api/xmltv.xml` (guide) — or whatever port was allocated.

**Published guide length:** that XMLTV file is seven days (`programmingHours` **168**), not Tunarr’s short default window. Scheduler task `live_guide_week` (also once at startup) rolls the next week when fewer than two days remain, refills a station from its saved lineup only when that station’s cycle is shorter than a week, and asks Plex to re-read the guide. It does not recreate the tuner. After an upgrade, use **Refresh Plex map** once (not **Rebuild tuner in Plex**).

**Publish note:** Re-publishing starters is additive by channel number. Existing numbers refresh lineups when `fill_programming=true` (default); with `fill_programming=false` they count as skipped (`number_exists`). A free number with a colliding name is renamed (for example `Mystery 2`) and still created. Craft publish remaps an occupied form number to the next free dial slot.

**Unraid CA:** the template does not mount the Docker socket. A socket is root on the host, and `rollout.sh` stops if `MOUNT_DOCKER_SOCK` or `DOCKER_SOCK` is set. Point Live Channels at a Tunarr URL you run yourself. `PROJECTIONIST_HOST_DATA_DIR` still names the host path of the Config volume (default `/mnt/user/appdata/projectionist/config`).

**For a new install:** set `PROJECTIONIST_OWNER_PASSWORD` (8+ characters). The server stays on the lock page until that passcode is entered, then setup creates the owner with sign-in on. An install that already has an owner keeps its current mode and does not show the lock.

**To enable multi-user or Seerr later:** open **Admin → Multi-user auth** and **Admin → Seerr** (or edit `{DATA_DIR}/settings.json`), set `features.multi_user_enabled` to `true`, enable one or more of `auth.plex_login_enabled`, `auth.local_login_enabled`, and `auth.oidc_enabled` (set `auth.mode` to match your primary method), and save. For Seerr, set `features.seerr_enabled` to `true`, add your Seerr URL and API key, and test the connection. The frontend reads `GET /api/features` (`auth_methods`, flags) to show or hide login options, Seerr request buttons, and user-management UI.

### Multi-user login

When `features.multi_user_enabled` is `true`, Projectionist requires sign-in for the chat UI and enforces session auth on `/api/*` (allowlisted health/features/auth/webhooks). See [SECURITY.md](SECURITY.md) and [PRIVACY.md](PRIVACY.md).

1. **Enable in Admin** — Turn on **Enable multi-user auth** and choose login methods (Plex, local password, OIDC).
2. **Set a session secret (required for any real deploy)** — Export `CURATORX_SESSION_SECRET` to a long random string in your container or `.env`. Without it, Projectionist auto-generates one under `DATA_DIR` (or refuses the public dev default for multi-user).
3. **Sign in** — Open Projectionist; you are redirected to `/login`. Use a configured method. For Plex, Projectionist opens the plex.tv link flow; after approval, Projectionist stores a signed session cookie. A pasted Plex token is not a sign-in method.
4. **Roles** — On a new install the owner is created in setup, after `PROJECTIONIST_OWNER_PASSWORD` is entered. A Plex, SSO, or local sign-in cannot become owner just by arriving first. Optional `PROJECTIONIST_OWNER_USERNAME` (default `owner`) is the account whose password a restart will reset when `PROJECTIONIST_OWNER_PASSWORD` is set (see [Owner recovery](HELP.md#owner-recovery)). Owners can promote/demote, disable, or remove users under **Admin → Users**. Chat, pending actions, watchlist, recommendations, and reviews are partitioned by user. Turning household login off is possible only after that owner exists; Admin then warns that the LAN is trusted.
5. **Seerr bridge** — With Seerr enabled and **Link Plex users to Seerr on login** checked, Projectionist calls Seerr `POST /auth/plex` during Plex login and stores `seerr_user_id` + permissions on the user row.
6. **OIDC** — Set `oidc_issuer_url`, `oidc_client_id`, `oidc_client_secret`, and `oidc_redirect_uri` (callback to your Projectionist URL). The authorize flow uses a CSRF `state` parameter.

| Endpoint | Purpose |
|----------|---------|
| `GET /api/auth/me` | Current signed-in user (401 when multi-user is on and no session) |
| `POST /api/auth/plex/pin` | Start Plex PIN login; returns `auth_url` to open |
| `GET /api/auth/plex/pin/{id}` | Poll PIN; when authorized, upsert user and set session cookie |
| `POST /api/auth/local/register` | Owner local-password registration (when enabled) |
| `POST /api/auth/local/login` | Local password login |
| `GET /api/auth/oidc/authorize` | Start OIDC (when enabled) |
| `GET /api/auth/oidc/callback` | OIDC callback |
| `POST /api/auth/logout` | Clear session cookie |
| `GET /api/users` | List household users (owner only) |
| `PATCH /api/users/{id}` | Change role (owner only) |

**Proxy / Unraid notes**

- **Plex PIN:** No OAuth callback URL is required. The browser opens plex.tv; Projectionist polls plex.tv from the server. Allow outbound HTTPS to `plex.tv` / `app.plex.tv`.
- **OIDC:** Configure `oidc_redirect_uri` to your Projectionist callback URL (must be reachable by the IdP).
- Serve Projectionist over HTTPS (or trusted LAN HTTP) as usual for the HttpOnly session cookie (`SameSite=Lax`).

**Troubleshooting**

- **401 after enabling multi-user** — Expected until you sign in at `/login`.
- **Popup blocked** — Use the **Open Plex sign-in** link on the login page.
- **Plex sign-in never completes** — Confirm outbound access to plex.tv; retry Sign in with Plex.
- **Seerr not linked** — Confirm Seerr URL/API key, enable **Link on login**, and ensure the Plex account exists in Seerr.

---

## Library sync (Settings)

After onboarding, open **Config** / **Settings**. The **Library sync** card lets you pull your Plex libraries into Projectionist on demand.

| Control | What it does |
|---------|----------------|
| **Sync library** | Starts a background job (`POST /api/library/sync`) |
| Movie/show counts | From `GET /api/library/stats` — how many titles are indexed |
| Last sync | When the most recent sync finished (or "Never" if you have not synced yet) |
| Status line | Polls `/api/jobs` every few seconds while a sync is running |

**When to use it:** after adding new movies or shows in Plex, when title cards look stale, or when `/stats` in chat shows an old last-sync time. Automatic sync also runs on a schedule (`library_sync_interval_hours`, default 24 h). Optionally set `library_sync_hour` (0–23) so daily sync prefers a clock hour in the container’s local timezone (`TZ` env) instead of firing purely on elapsed time after the last run.

**If sync fails:** check Plex server URL / server token and library section keys in Config, then read container logs (`docker compose logs -f curatorx`). The status line shows the error when the job fails. After a container restart, start sync again — phase checkpoints resume unfinished work when still valid (≤72h).

### Library health dashboard

Settings includes a **Library health** section with three at-a-glance metrics from `GET /api/library/health`:

| Metric | Meaning |
|--------|---------|
| **Unwatched %** | Share of indexed titles with zero plays |
| **Stale adds** | Titles added 90+ days ago that you still have not watched |
| **Rating coverage** | Share of watched titles that have a personal 1–5 star review |

Use these to spot backlog, forgotten imports, and gaps in your review log before asking the curator for purge or rating suggestions.

### Export your taste data

Any signed-in account can download its own taste data as JSON from **Admin → System → Health → Export your taste data** (`GET /api/me/taste-export`, file `projectionist-my-taste-YYYY-MM-DD.json`). The file includes only the caller's rows (an owner also gets legacy rows that predate multi-user and have no account):

- `message_feedback` — helpful / not-helpful reactions on curator replies
- `preference_facts` — explicit and inferred taste signals
- `user_title_reviews` — your personal star ratings and notes

Other members' data is never in this file. Nothing is uploaded automatically.

```bash
curl -sS -b cookies.txt -o my-taste.json http://localhost:8788/api/me/taste-export
```

### Full household backup

**Admin → System → Health → Full household backup** (`GET /api/admin/backup/snapshot`, owner only) downloads a zip of `settings.json` and the whole SQLite database. That includes every member's chats, memory, and watch history. Store it like a password vault. Each download records who took it and when.

---

## Seerr (optional household requests)

Seerr (Overseerr / Jellyseerr) lets household **members** request movies and shows without direct Radarr/Sonarr access. Projectionist remains the **owner's intelligence layer**; members see **Request in Seerr** on title cards when multi-user mode is enabled.

### Setup steps (novice homelab)

1. **Install Seerr** — Deploy [Seerr](https://github.com/seerr-team/seerr) on your LAN alongside Plex, Radarr, and Sonarr. Complete its setup wizard and link Plex + *arr inside Seerr.
2. **Create an API key** — In Seerr: **Settings → General → API Key**. Copy the key.
3. **Enable in Projectionist** — **Config → Seerr** → check **Enable Seerr integration**, enter URL (e.g. `http://10.0.0.10:5055`) and API key, click **Test connection**.
4. **Certify** — A successful test marks Seerr certified (same as Plex/Radarr). Save settings.
5. **Roles** — Owners keep **Add to Radarr/Sonarr**. Members (when multi-user is on) get **Request in Seerr**. Check `GET /api/features` → `request_path` (`arr` or `seerr`).

### API endpoints

| Endpoint | Purpose |
|----------|---------|
| `GET /api/features` | `request_path`, `user.role`, Seerr flags |
| `GET /api/requests` | Proxy to Seerr pending request queue |
| `POST /api/setup/test/seerr` | Validate URL + API key |
| Agent `request_via_seerr` | Queue a title (confirmation optional) |
| Agent `approve_seerr_request` | Owner approves a pending request |

### Troubleshooting

- **401 on test** — Regenerate the Seerr API key and save again in Config.
- **Connection refused** — Verify the URL from the Projectionist host/container (not just your desktop browser).
- **Members still see Radarr** — Requires `features.seerr_enabled` **and** `user.role` = `member` from `GET /api/features`.
- **Request fails after confirm** — Ensure Radarr/Sonarr are configured in Seerr and the service API key has admin/request rights.

---

## Plex review sync

Projectionist can mirror your **personal 1–5 star reviews** back to Plex so they appear as Plex user ratings on movies and shows you own.

| Setting | Default | What it does |
|---------|---------|--------------|
| `sync_reviews_to_plex` | `true` | When enabled, every saved review with a Plex `rating_key` triggers `PUT /:/rate` |

**Star mapping:** Projectionist uses 0.5–5 stars internally (half-star steps). Plex stores ratings on a 0–10 scale, so Projectionist maps `stars × 2` (e.g. `4.5→9`, `5→10`).

**Where to turn it on:** Configuration → **Plex library mapping** → check **Sync personal reviews to Plex star ratings**, then save (the toggle saves immediately).

**Requirements:** Plex URL and token must be configured. The reviewed title needs a Plex `rating_key` (usually present after a library sync). If sync fails (Plex offline, missing key), the review is still saved locally; `plex_rating_synced` stays `false` until a later save succeeds.

**Reading Plex ratings:** During library sync, Projectionist reads each title's Plex `userRating` (0–10 scale) and stores it as `plex_user_rating_stars` (1–5) on `library_items`. Episode-level Plex ratings are stored on `library_episodes.plex_user_rating_stars` during TV episode sync.

**Immediate cache update:** When a review syncs to Plex (including after you choose **Replace on Plex**), Projectionist updates the local `plex_user_rating_stars` cache immediately — you do not need to wait for the next library sync to see the new rating in chat or library queries.

**Rating conflicts:** If Plex already has a different star rating when you save a review with sync enabled, the API returns **409** with `code: plex_rating_conflict` and the message `Plex has X★ — keep or replace?`. Your review is saved locally either way. Choose **Keep Plex rating** to leave Plex unchanged, or **Replace on Plex** (resubmit with `replace_plex_rating: true`) to overwrite Plex.

**Collections (curator tools):** The agent can propose creating Plex collections or adding owned titles to an existing collection when `features.plex_collections_enabled` is `true`. These writes require the same confirmation tokens as Radarr/Sonarr adds — nothing is sent to Plex until you confirm (one-click Confirm in chat/status dock, or by saying yes so the agent calls `confirm_pending_action` with the pending token). Turn this on in Configuration → **Plex library mapping** → **Allow curator to manage Plex collections**.

Agent / movie-night collections are tagged with a `[Projectionist]` title prefix and recorded with a TTL (`ephemeral_collection_ttl_hours`, default 168). Idle task `collection_gc` deletes only those tracked rows when expired — never owner-named evergreen collections without the marker. Owner toggles: `features.ephemeral_collection_gc_enabled` (default true) and `features.ephemeral_collection_gc_dry_run` (log-only).

---

## Plex webhooks (near-completion rating prompts)

Projectionist can receive **Plex webhook** events so rating prompts appear soon after you finish a movie or episode — without waiting for the next library sync.

### Webhook URL

Point Plex at this endpoint (replace host/port with your Projectionist server):

```text
http://YOUR_CURATORX_HOST:8765/api/webhooks/plex
```

Examples:

| How you run Projectionist | Typical URL |
|----------------------|-------------|
| Docker on Unraid (`8765:8765`) | `http://YOUR_UNRAID_IP:8765/api/webhooks/plex` |
| Same machine as Plex | `http://127.0.0.1:8765/api/webhooks/plex` |
| Reverse proxy | `https://curatorx.yourdomain.com/api/webhooks/plex` |

Plex must be able to reach this URL from the Plex Media Server host (LAN IP is fine; `localhost` only works if Plex and Projectionist share the same container/network namespace).

### Webhook authentication (optional)

If your Projectionist instance is reachable from outside your trusted LAN, set a shared secret so random callers cannot queue rating prompts.

| Setting | Env var | Header |
|---------|---------|--------|
| `webhook_secret` | `PROJECTIONIST_WEBHOOK_SECRET` | `X-Projectionist-Webhook-Secret` (or legacy `X-Projectionist-Webhook-Secret`) |

When `webhook_secret` is non-empty, every `POST /api/webhooks/plex` must include the header with the same value. Requests without a matching header receive **401 Unauthorized**. When the secret is empty (default), webhooks work as before with no header required.

**Homelab tip:** Generate a long random string (e.g. `openssl rand -hex 32`), add it to `.env` as `CURATORX_WEBHOOK_SECRET=...`, restart Projectionist, then configure your reverse proxy or a small script to inject the header when forwarding Plex webhooks — Plex itself does not send custom headers, so the secret is most useful behind a proxy you control or on a LAN-only URL.

### Setup steps (novice homelab / Unraid)

1. **Confirm Projectionist is reachable** — Open the Projectionist UI in your browser. Note the host IP and port (default **8765** in `docker-compose.yml`).
2. **Open Plex webhook settings** — Plex Web App → your avatar → **Account Settings** → **Webhooks** (or Plex Media Server → **Settings** → **Webhooks**, depending on Plex version).
3. **Add the URL** — Paste `http://YOUR_CURATORX_IP:8765/api/webhooks/plex` and save.
4. **Test with a short watch** — Play a movie or episode past **85%**, then stop playback. Within a few seconds, open Projectionist chat; a persona-voiced rating card should appear at the bottom of the thread.
5. **Optional: Tautulli** — If you use Tautulli, configure it under **Config → Tautulli**. Library sync will also use Tautulli `get_metadata` for completion % when Plex `viewOffset` is missing locally.

### What Projectionist listens for

| Plex event | Behavior |
|------------|----------|
| `media.stop` | If `viewOffset / duration ≥ 85%`, queue a rating prompt |
| `media.scrobble` | Plex marks a title watched (~90%+); queue a rating prompt |
| `media.pause` | Same completion check as stop (useful on some clients) |

Prompts are skipped when you already saved a review, or if you dismissed the same title within the last 30 days.

**Personal watch nudges need a mapped Plex identity.** Projectionist only queues “You’re X% through…” prompts when the webhook `Account.id` matches a Projectionist user with that Plex id linked (Admin → Access / household users). Unmapped or server-token watches are ignored on purpose so one person’s progress never becomes another account’s nudge.

### Troubleshooting

- **No prompt after finishing** — Confirm the webhook URL is saved in Plex and Projectionist logs show `Plex webhook` entries. Try a full stop (not just back-button) past 85%. If logs show `unattributed_account`, link that Plex user under Admin → Access so personal nudges can bind.
- **Connection refused** — Use the LAN IP Projectionist listens on, not `localhost`, unless Plex runs on the same host.
- **Prompt only after sync** — Webhook not reaching Projectionist; fix URL/firewall. Sync-based detection still works via `viewOffset` during library sync.
- **Duplicate prompts** — One row per `(user_id, rating_key)` in `rating_prompt_queue`; re-watching updates completion but won't spam if you already reviewed.

---

## Logging

Projectionist logs to **stdout/stderr** for Docker and systemd deployments. Set the level in `.env` or `docker-compose.yml`:

| Level | What you see |
|-------|----------------|
| **ERROR** | Failures only (sync crashes, tool errors, HTTP hard failures) |
| **WARNING** | HTTP errors/timeouts, episode sync skips, LLM chat errors, invalid settings |
| **INFO** | Startup, sync start/finish, scheduler triggers, action propose/confirm, phase counts |
| **DEBUG** | Per-job progress, TMDB/Fanart enrichment skips, agent tool calls, env/settings merge |

Examples:

```bash
# Follow live logs
docker compose logs -f curatorx

# Verbose troubleshooting
CURATORX_LOG_LEVEL=DEBUG docker compose up -d

# Errors only
CURATORX_LOG_LEVEL=ERROR docker compose up -d
```

API keys and tokens are never written to logs (URLs and error bodies are redacted).

### Data retention (idle task)

`data_retention` prunes accumulating tables once per day. Defaults (override via matching attributes on settings if present):

| Setting key | Default | Table |
|-------------|---------|-------|
| `telemetry_retention_days` | 90 | `system_telemetry_stream` |
| `interaction_retention_days` | 90 | `interaction_telemetry` |
| `anniversary_retention_days` | 30 | `daily_anniversaries` |
| `task_run_retention_days` | 60 | `scheduled_task_runs` (durable scheduler history) |

`engine_session_cleanup` runs hourly and deletes engine playback scratch folders (`<data>/engine/sessions/<id>`, HLS segments). Stopping a play deletes its folder; the task also stops sessions idle for 24 hours (their media token expired after 6) and removes folders no live session owns that are over 15 minutes old, such as those left by a restart or a closed tab.

### Scheduled tasks (owner Admin)

| Control | Notes |
|---------|-------|
| Cadence (`run_interval_seconds`) | Owner presets / custom hours; auto-tune may nudge within caps for trickle tasks |
| Batch (`items_per_cycle`) | Persisted for metadata / embeddings / neighbors / LLM logline / long synopsis; auto-tune adjusts after successful runs |
| History / rate | `GET …/history`, `GET …/rate`; list payload includes measured items/hour when history exists |

### Long synopsis (owner)

Idle task `long_synopsis_enrichment` fills nullable `library_items.long_synopsis` + `synopsis_source` from Wikipedia (no key) or OMDb (key).

**Why Wikipedia is the default:** it is free, needs no API key, and adds deeper plot text without spending LLM tokens. Fresh installs and settings files that omit the key use `wikipedia`. If you previously saved an explicit empty string, that stays disabled (same as `off`).

```json
{
  "long_synopsis_source": "wikipedia",
  "omdb_api_key": ""
}
```

Disable with preferred value `off` (also `none` / `disabled` / empty):

```json
{ "long_synopsis_source": "off" }
```

Or env: `CURATORX_LONG_SYNOPSIS_SOURCE=wikipedia` / `off` / `auto` / `omdb` and optional `OMDB_API_KEY=…`. Themes do not need keys — `keyword_theme_tagging` maps TMDB keywords already in the DB.

### First-start idle bootstrap

On IdleScheduler start, if foundational knowledge tasks have **never run** (`last_run_at` null), Projectionist runs a one-shot sequenced bootstrap instead of waiting for multi-day intervals:

1. `metadata_enrichment` (only if metadata backlog > 0)
2. `summary_motifs`
3. `keyword_theme_tagging`
4. `long_synopsis_enrichment` (only if source is enabled — Wikipedia by default)
5. `semantic_embeddings` (only if zero embeddings exist and titles still need them)

Tasks run **one after another** (not in parallel). Progress is stored under `idle_bootstrap_queue` / `idle_bootstrap_completed` in `curator_system_config` so restarts resume once and do not loop forever. Logs look like `bootstrap: running summary_motifs because never run` (history trigger=`bootstrap`). Existing installs where those tasks already ran mark completed immediately with nothing to do.

---

## LLM providers

| Provider | Default base URL | Notes |
|----------|------------------|-------|
| **openai** | `https://api.openai.com/v1` | OpenAI API |
| **anthropic** | `https://api.anthropic.com` | Native Claude API (`LLM_API_KEY` + `LLM_MODEL`) |
| **gemini** | `https://generativelanguage.googleapis.com/v1beta/openai` | Google Gemini via OpenAI-compatible layer |
| **groq** | `https://api.groq.com/openai/v1` | Groq inference |
| **mistral** | `https://api.mistral.ai/v1` | Mistral API |
| **together** | `https://api.together.xyz/v1` | Together AI |
| **deepseek** | `https://api.deepseek.com/v1` | DeepSeek API |
| **openrouter** | `https://openrouter.ai/api/v1` | OpenRouter gateway |
| **ollama** | `http://localhost:11434/v1` | Local inference; no API key required |
| **custom_openai_compatible** | User-defined | Set `LLM_BASE_URL` manually (LiteLLM, vLLM, etc.) |

Embeddings use `LLM_EMBEDDING_MODEL` and optional `LLM_EMBEDDING_BASE_URL`. Without an embedding API, deterministic hash embeddings (384-dim) are used.

---

## Curator persona (database-backed)

Persona settings live in SQLite (`curator_persona_metrics`), not only `settings.json`:

| Field | API | Description |
|-------|-----|-------------|
| Curator name | `PUT /api/persona` | Display name; injected into system prompt |
| Vocabulary density | `val_bro_prof` | 0.0 (bro) → 1.0 (professorial) |
| Interaction friction | `val_dipl_snark` | 0.0 (diplomatic) → 1.0 (snarky) |
| Automation autonomy | `val_pass_auto` | 0.0 (passive) → 1.0 (autonomous) |

Curator name can also be stored in `curator_system_config` via `PUT /api/system-config`.

---

## Curation lenses

| Concept | Storage | API |
|---------|---------|-----|
| Active lens | `curator_system_config.active_lens_id` | `GET/PUT /api/lenses/active` |
| Lens registry | `curation_lenses` table | `GET/POST /api/lenses` |
| Taste weights | `lens_taste_profile` | Per-lens cluster tags with optional explicit lock |
| Chat scope | `lens_id` on sessions/messages | Pass `lens_id` on `POST /api/chat` |

Default lens: **`general`**.

---

## Live Antenna

Off until `features.live_ota_enabled` is `true`. The owner manages tuners in Admin → Live → Antenna. Settings live in the `live_ota` block of `settings.json` (no environment variables); out-of-range values are clamped at load.

| Key | Default | Meaning |
|---|---|---|
| `max_concurrent_streams` | `2` | Live encoders across all channels and qualities (1–16) |
| `profile` | `balanced` | `balanced` (720p30) or `full_motion` (60p) |
| `remote_default_quality` | `medium` | Starting quality away from home: `high`, `medium`, `low` |
| `remote_upload_budget_mbps` | `10` | Total bitrate for away-from-home streams |
| `remote_streams_per_member` | `2` | Away-from-home antenna streams per member |
| `lan_cidrs` | `[]` | Extra ranges that count as home, on top of private ranges |
| `idle_stop_seconds` | `30` | Free a tuner after this long with no viewer (10–600) |
| `guide_order` | `by_number` | `by_number`, `antenna_first`, `projectionist_first` |
| `psip_sweep` | `true` | Collect broadcast guide data on idle tuners |
| `discovery_cidrs` | `[]` | Remembered network ranges for the tuner search (each a /22 or smaller) |
| `cloud_discovery` | `false` | Allows one call to SiliconDust's discovery service |
| `youth_unrated` | `allow` | `allow` or `block` unrated programmes for youth accounts |
| `allow_public_addresses` | `false` | Allows a tuner or M3U stream at a non-private address |

**Guide sources.** The broadcast guide (PSIP) is always on for antenna tuners. In Admin → Live → Antenna → Guide the owner can add Schedules Direct (username, password and postal code, then an antenna lineup; recommended), the HDHomeRun guide (offered when an adopted HDHomeRun has a guide sign-in; a 403 shows as Not entitled), and XMLTV by URL (`.xml` or `.xml.gz`, optional basic auth) or by uploaded file (up to 200 MB, kept under `DATA_DIR/live_ota/guide/`). An M3U source with a guide URL gets its own guide source automatically. Scheduler task `live_ota_guide_refresh` refreshes every source every 6 hours and soon after startup (the HDHomeRun guide every 20–28 hours, as SiliconDust asks), then matches guide channels to antenna channels by number and call sign. Each fetch has a 60 s timeout and a 200 MB cap; a failed refresh keeps the last good guide. With `youth_unrated: block`, programmes with no rating, and channels with no guide, are hidden from youth accounts; a rating above the member's ceiling is always blocked.

In Docker bridge mode (the shipped compose files), broadcast and SSDP discovery can't reach the LAN. The tuner search then sweeps a network range: the one you enter, or a /22 around the container's LAN address when it has one. You can always add a tuner by address. See [DOCKER.md](DOCKER.md#live-antenna-tuners-and-networking).

**Profile.** `balanced` encodes 720p at 30 frames a second. `full_motion` keeps 60 frames a second for sports and costs roughly twice the CPU per encoder; lower `max_concurrent_streams` if you turn it on. Both can be switched from the Streams panel in Admin → Live → Antenna; new streams use the new profile.

**Tvheadend.** Added by address (port `9981` is assumed) with an optional user name and password. The login is stored encrypted with the other tuner secrets and is never returned by the API. Use a Tvheadend user with streaming rights and, for scans, admin rights.

**Tuner health.** Every five minutes the server checks each tuner. An owner notification goes out when a tuner has been unreachable for 15 minutes, when it comes back, when a channel has no signal (at most hourly) and when a channel scan finishes. If a tuner drops mid-stream, the stream moves to another tuner carrying the same channel (up to three times).

---

## Pre-rolls

The owner sets Play and Live independently with `GET/PUT /api/admin/preroll`. Defaults: Play on, Live on, members cannot skip. `clips` is empty for the whole folder, or a subfolder name. `GET /api/preroll/next?context=movie|live` returns 204 with `X-Preroll-Reason` of `off`, `no_folder`, `empty`, or `unreadable` when there is no clip.

```json
{
  "play": { "enabled": true, "clips": "", "members_can_skip": false },
  "live": { "enabled": true, "clips": "", "when": "film_starts" }
}
```

## Away address

The owner sets this in **Admin → Household → Playback**, or with `PUT /api/network/public-base-url`. It is stored as `network.public_base_url` in `settings.json`: an `http` or `https` origin, with no path, query, username, or password. An empty string clears it.

Signed-in `GET /api/features` publishes `addresses.away` (that origin, or `""`) and `addresses.home` (the last origin seen from the home network, remembered until restart). Signed-out clients do not receive either string. Engine playlist and segment URLs stay relative; clients join them to whichever address they are using.

There is no environment variable. A settings file that contains something other than an origin is ignored for this field so the household still starts.

## Proxy in front

The owner sets this in **Admin → Household → Playback**, or with `PUT /api/network/proxy`. It is stored as `network.proxy_kind` (`none`, `cloudflare` or `forwarded`) and `network.trusted_proxies` in `settings.json`. `PROJECTIONIST_PROXY_KIND` and `PROJECTIONIST_TRUSTED_PROXIES` win when set. What each kind means is in [SECURITY.md](SECURITY.md#naming-the-proxy-in-front).

---

## Secrets handling

API keys are stored in `settings.json` on the config volume when saved via the UI. Environment variables (including values from `.env` when running locally or via Docker `env_file`) override file values at runtime and are **not** written back unless you explicitly save a new value in Settings.

`GET /api/settings` masks secret fields and returns `{field}_set: true` plus `{field}_source` (`env` or `file`) instead of raw values. The config UI shows placeholders such as “Configured via environment (.env)” for env-backed secrets.

Local dev: copy `.env.example` to `.env` — the web app loads it on startup (`load_dotenv_file`). Docker Compose also passes `.env` via `env_file`.

---

## Related documentation

- [ONBOARDING.md](ONBOARDING.md) — first-run flow
- [DATA_MODEL.md](DATA_MODEL.md) — full schema reference
- [DOCKER.md](DOCKER.md) — container env seeding
