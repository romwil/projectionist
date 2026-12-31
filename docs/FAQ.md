# Projectionist FAQ

Common questions, answered with the concrete command or example you'd actually use. This is the canonical FAQ; [wiki/FAQ.md](wiki/FAQ.md) points here. For day-to-day feature walkthroughs, see [HELP.md](HELP.md) (in-app `/help`).

## What is Projectionist?

A household media-intelligence platform for self-hosted **Plex** libraries — Explore-first browsing, an optional BYO-LLM curator (**Ask the curator**), in-app playback (**Native Play** with automatic fallback to Plex), **Live Studio** and optional **Antenna** channels, **Lobby Theater**, **Courses**, and a privacy-first **MCP** interface. It indexes what you own into SQLite (credits, dates, plot layers, explainable neighbors), lets your LLM query that index with surgical tool calls, recommends with concrete reasons, and only writes to Radarr/Sonarr after you confirm. Your Plex token and collection details never leave your hardware.

**Try it in one line** once you're set up: open **Ask the curator** (`/chat`) and ask *"What should we watch tonight, under two hours, that I haven't seen?"* — you get a shortlist from *your* shelves, each with a reason. See [MCP.md](MCP.md).

## What is Lobby Theater?

An optional **LAN-only** full-screen lightbox for a TV or kiosk in your lobby — separate from the main app port. When something is playing on Plex, the board shows **now playing** with progress; when idle, it rotates posters from your library. Owners enable it under **Admin → Live & Lobby → Lobby screen** (`/admin/live/lobby`; old `/admin/lobby` still opens) and open the dedicated theater port (default **8791**). Idle carousels can pick a feed with `?feed=recently_added`, `recently_released`, or `trending` (aliases: `recently-added`, `recent-releases`, `popular`). Keep the port on your private LAN only — do not publish it through a public reverse proxy. See [SECURITY.md](SECURITY.md) and [HELP.md](HELP.md#lobby-theater-owners).

## How does in-app playback (Native Play) work?

Clicking **Play** opens `/watch/{ratingKey}` directly in the browser (no Plex token ever reaches the client). When **Native Play** (`features.native_play`, configured under **Admin → Playback**) is enabled, Projectionist serves HLS directly from your media files — picking a pre-optimized copy, direct play, remux, audio-only encode, or bounded 1080p H.264 transcode — and automatically fails over to Plex transcoding if the local chain cannot play a file. When Native Play is off, playback proxies Plex HLS directly. See [PLAYBACK_ENGINE.md](PLAYBACK_ENGINE.md) and [HELP.md](HELP.md#play-in-projectionist).

## Which Docker image should I use?

| Tag | When |
|-----|------|
| `romwil/projectionist:latest` | Everyday Unraid / Compose (CA template default) |
| `romwil/projectionist:<MAJOR.MINOR>` | Track a minor line (for example `1.58`) |
| `romwil/projectionist:<X.Y.Z>` | Pin an exact release (for example `1.58.2`; see [CHANGELOG.md](../CHANGELOG.md)) |

```bash
docker pull romwil/projectionist:latest        # everyday
docker pull romwil/projectionist:1.58          # track the minor line
docker pull romwil/projectionist:1.58.2        # pin an exact release
```

Images are multi-arch (**amd64 + arm64**) and run as non-root UID/GID 1000 (`projectionist`). See [wiki/Installation.md](wiki/Installation.md).

## Unraid Force Update pulled 0 B and I'm still on an old version

**0 B** normally means you already have the newest image: Unraid's update pulls the tag from Docker Hub first. If the version still looks old, Docker kept the old image under the `latest` name. Pull it by hand, then use Force Update (your `/config` is kept):

```bash
docker pull romwil/projectionist:latest
```

If Unraid says *Configuration not found*, its saved template is an old one it can't read: [replace it](wiki/Unraid.md#installed-before-1596).

Verify what you're actually running:

```bash
docker exec -u 1000 projectionist cat /app/.build-info
```

Details: [DOCKER.md](DOCKER.md#unraid-force-update-pulls-0-b--stays-on-an-old-version).

## Where is my data stored?

Everything lives under `/config` (`DATA_DIR`) on the owner's disk:

| File | Contents |
|------|----------|
| `settings.json` | Connections, feature flags, onboarding |
| `projectionist.db` | Library index, chat, persona, checkpoints (opens legacy `curatorx.db` if the new file is absent) |
| `jobs_state.json` | Durable sync job history |

Projectionist checks SQLite file headers on startup (`projectionist/dbfiles.py`): an empty or non-SQLite stray file (such as a 0-byte file left by `sqlite3` CLI) is skipped with a warning rather than hiding a real database, and startup refuses to guess if two real databases are both present. Always run container commands with `docker exec -u 1000` so files under `/config` stay owned by UID 1000.

Back up the whole directory before major changes:

```bash
tar czf projectionist-config-$(date +%F).tgz -C /mnt/user/appdata/projectionist config
```

## Do I need an LLM API key?

Only for conversational curation (**Ask the curator**) and optional LLM-assisted Live Studio programming. Explore, Library, Search, in-app Watch, Live playback, and setup all work without an LLM — or you can point at a local **Ollama** (or other OpenAI-compatible) endpoint for a nothing-leaves-the-LAN setup:

```dotenv
# .env
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=llama3.1
# no key needed for local Ollama
```

## Is multi-user / Seerr required?

No. Defaults are **single-owner, no login, Seerr off**. Enable them only if you need household sign-in or Seerr requests. See [wiki/Multi-User.md](wiki/Multi-User.md) and [wiki/Seerr.md](wiki/Seerr.md).

## How do I enable household sign-in?

Turn on multi-user under **Admin → Household → Members** (`/admin/household`), then enable the sign-in methods you want. New members join with a one-time `/join` invite from **Admin → Household → Access** (`/admin/access`) — invite-only is on by default. Existing accounts keep signing in as usual.

- **Sign in with Plex** — Overseerr-style plex.tv PIN / link flow (most common)
- **Local password** — set on the join page when the invite allows it, or owner-registered accounts
- **OIDC** — Authelia, Authentik, Keycloak, or another OIDC IdP

Want the old LAN-open behavior (anyone who can reach Plex/SSO becomes a member)? Enable **Open auto-provision** in **Admin → Household → Members**.

Pasting a Plex token on `/login` is an advanced fallback only. The **Plex server token** in **Admin → Connections** is separate — it is for library sync, not household login. Full walkthrough: [wiki/Multi-User.md](wiki/Multi-User.md).

## Will a sync survive a container restart?

Yes. Sync **state** is persisted; an in-flight job is marked failed with *"Interrupted by server restart — start sync again."* Starting again resumes from the last **phase checkpoint** while it is still valid (≤72h), so finished phases aren't redone and unchanged titles skip re-embedding. See [wiki/Library-Sync.md](wiki/Library-Sync.md).

## How do I watch sync progress?

Open **Admin → Libraries** (`/admin/libraries`) or click the top-bar **Bell** icon and switch to **Activity** to see live phase, counts, and percent for running jobs and scheduled tasks. Or poll it from a terminal:

```bash
curl -s http://localhost:8788/api/library/stats | python3 -m json.tool
```

## Where is About / Privacy / Help?

Open the **Account menu** (top right) or use the footer links (**Help · Privacy · About**). Help is at `/help` ([HELP.md](HELP.md)), Privacy at `/privacy` ([PRIVACY.md](PRIVACY.md)), and About at `/about` ([ABOUT.md](ABOUT.md)).

## What is Explore?

**Explore** (`/explore`) is the default home: a cinema hero, discovery rails (For you, Recently Added, Recent Releases, On This Day, Revisit These, rotating director/genre/holiday shelves), and direct links into **Live**, **Library**, **Search**, and **Ask the curator**. Full tour: [HELP.md](HELP.md#explore).

## Why is "More Like This" / Related titles empty?

Neighbors and motifs are **materialized by idle scheduler tasks** after sync (`plot_neighbors`, `summary_motifs`, `title_relations_refresh`). Empty means the cache hasn't been built yet — not that your library has no similar titles. Leave the container idle after a sync, then confirm the tasks are enabled in **Admin → Tasks** (`/admin/tasks`). Check coverage directly:

```bash
curl -s http://localhost:8788/api/library/knowledge-coverage | python3 -m json.tool
```

## Why doesn't Related titles find a title I know matches those motifs?

Motif chips are a **small lexical extract** from plot text (up to 18 tokens per title). A pure **Motifs only** AND wall needs every selected chip present as a facet, so intersections can miss titles even when the free text or TMDB keywords already contain the idea. Switch to **Multi-signal** mode (the default on `/explore/related`) and the same selection also matches via keywords and plot text. Worked case study: [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md#case-study-kill-bill--bride--coma).

## How do idle tasks deepen library knowledge?

After sync, the idle scheduler trickles metadata, embeddings, motifs, and neighbor edges so Explore and Chat stay fast. Owners tune cadence in **Admin → Tasks** (`/admin/tasks`). Coverage climbs over hours/days on large libraries; neighbor edges often lag embeddings. Full why/what/how: [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md#idle-tasks--purpose-trickle-auto-tune).

## Lights Up vs Lights Down?

**Lights Down** is the smoked-espresso cinema room (default). **Lights Up** is the bright daylight neutral theme. **Match system** follows your OS preference. Switch themes from the **Account menu** or **Settings → Profile** (`/settings/profile`).

## How is this different from Overseerr / Seerr?

Projectionist is a **taste-aware household media platform** (Explore rails, RAG curator, in-app Watch, Live Studio/Antenna, ratings, purge advice, confirmation-gated *arr, owner health tools). Seerr is an optional request front-end for members — it complements Projectionist; it doesn't replace it.

## Can I export or delete everything Projectionist knows about me?

Yes, from **Settings → Privacy & data** (`/settings/privacy`):

- **Download my data** gives you one file with everything stored for your account (JSON, or a readable Markdown version with your chat messages). It holds your rows only.
- **Delete a note** removes one thing the curator remembered.
- **Delete my data** removes your chats, memory, viewing record, watchlist, lists, ratings, inbox, and activity counts, and keeps your account so you can start fresh.

To leave entirely, ask the owner to remove your account in **Admin → Household → Members** (`/admin/household`). A few records stay, without your name: problems you reported, your join request and invite, curator voices you shared, and knowledge the curator saved for the household. Security log entries keep an account number. Daily backups hold older copies for up to a week, but restoring one never brings back a removed account or data you deleted; backups the owner downloaded elsewhere are out of reach, as are copies the AI provider kept.

The same actions work from a terminal (signed in as that account):

```bash
# Everything stored for your account
curl -s -b 'curatorx_session=YOUR_SESSION' \
  http://localhost:8788/api/me/memory > my-projectionist-export.json
# Delete my data (keeps the account)
curl -s -b 'curatorx_session=YOUR_SESSION' -X POST -H 'Content-Type: application/json' \
  -d '{"confirm": "delete my data"}' http://localhost:8788/api/me/data/erase
```

The full map of what removal deletes and keeps is on the [Privacy](PRIVACY.md#getting-a-copy-or-leaving) page (`/privacy`).

## Where is the privacy policy?

In-app at **`/privacy`** (no login), and the same document in [PRIVACY.md](PRIVACY.md). It covers household vs owner data, the export/purge map, MCP exposure, voice, and watchlist token use.

## What are the two MCP API keys?

| Env / Admin → Advanced | Mode |
|------------------------|------|
| `PROJECTIONIST_MCP_API_KEY` | **Privacy** — public content schema, read-only library tools |
| `PROJECTIONIST_MCP_FULL_API_KEY` | **Full** — internal library fields + confirm-gated *arr propose tools |

The two keys must differ. Either (or both) enables HTTP `/mcp`. Generate/rotate in **Admin → Advanced** (`/admin/advanced`), or set the env vars. Use `PROJECTIONIST_*` only — in-app `CURATORX_*` reads closed in **1.34.0**. Compose/Unraid templates may still map a leftover `CURATORX_*` name into `PROJECTIONIST_*` at the shell layer; do not rely on that for new installs.

```bash
docker run -d --name projectionist -p 8788:8788 \
  -v /path/to/config:/config \
  -e PROJECTIONIST_MCP_API_KEY="a-long-random-privacy-key" \
  romwil/projectionist:latest
```

See [MCP.md](MCP.md) and [.env.example](../.env.example).

## How does Plex watchlist sync work?

Local watchlist pins (**Library → My list**, `/library?tab=watchlist`) can sync with Plex Discover when you enable sync in **Settings → Watchlist** (`/settings/watchlist`). A refresh **pulls from Plex** then lists your local pins. Projectionist stores an **encrypted** copy of your Sign-in-with-Plex account token for that purpose only — never the server library token as a stand-in. Re-sign in if the token goes missing. Details: [PRIVACY.md](PRIVACY.md).

## Can Projectionist publish named lists to Plex Lists?

**Not yet.** Projectionist supports **local** named shelves and playlists (**Library → Shelves**, `/library?tab=shelves`, and **Settings → Lists**, plus chat tools `list_lists` / `create_list` / `add_to_list` / `remove_from_list`), as well as owner-published **Collections & Courses** (**Library → Collections**, `/library?tab=collections`, see [HELP.md](HELP.md#collections--courses-publish-a-list-to-members)). Official PMS docs cover Playlists/Collections, and Discover documents Watchlist add/remove only, so publish-to-Plex-Lists remains deferred rather than faking a broken sync.

## What's the difference between a shelf (list), playlist, collection/course, and watchlist?

A **watchlist** (**My list**) is a personal reminder that can sync with Plex Discover. A **shelf (list)** is a durable named group ("70s paranoia"); a **playlist** uses the same local storage for a planned viewing sequence ("Friday double feature"). A **collection or course** is an owner-published shelf shared across the household, optionally with ordered study steps and notes. Adding or removing a collection membership never deletes a library title.

## Can I export a filtered library view?

Yes, from the browse controls on **Library → Browse** (`/library?tab=browse`) and other library-query walls. Export uses the same filters and sort direction as the view, caps the result, and accepts only a safe column allowlist (title, year, type, genres, runtime, rating, watch state, counts/dates, public IDs). It is intentionally **not** an unrestricted database dump — paths, Plex credentials, and internal operational fields are excluded.

## What happens when I report bad video, audio, or metadata?

The report is saved in an **owner queue** (**Admin → Health → Issues / media**, `/admin/health?tab=issues`) with the title identity, problem type, and optional note. Members can report but **never** directly command Radarr/Sonarr or delete a file. An owner can reject, resolve, or run a supported, logged repair — which safely skips if the title isn't managed, is ambiguous, or is unsupported. Projectionist never blindly deletes files or promises a subtitle/download result.

## Where should I look next?

- [HELP.md](HELP.md) / in-app `/help` — role-aware product help
- [ONBOARDING.md](ONBOARDING.md) — first-run setup, step by step
- [WEB_UI.md](WEB_UI.md) — screens, routes, and navigation
- [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md) — library knowledge depth
- [PLAYBACK_ENGINE.md](PLAYBACK_ENGINE.md) — Native Play and playback engine architecture
- [PRIVACY.md](PRIVACY.md) / in-app `/privacy` — data use + export/purge map
- [MCP.md](MCP.md) — dual-mode MCP keys and tools
- [DESIGN.md](DESIGN.md) — visual tokens, layout, and interaction patterns
- [wiki/Home.md](wiki/Home.md) — wiki index
- [wiki/Troubleshooting.md](wiki/Troubleshooting.md) — common failures
- [CHANGELOG.md](../CHANGELOG.md) — release notes
