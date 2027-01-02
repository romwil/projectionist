# Projectionist — Web UI

The Projectionist frontend is a Vite + React SPA served from the same origin as the FastAPI backend (`/` and `/api/*`).

This guide maps the screens, navigation shell, and key controls you see in a browser today. For step-by-step member and owner how-tos, see [HELP.md](HELP.md) (also in-app at `/help`).

---

## Shell and visual system

Projectionist uses one unified **Brand v2** interface across desktop, tablet, and phone:

- **Themes:** **Lights Down** (smoked espresso `#15110e`, default) and **Lights Up** (daylight neutral `#f2f2f1`), with tungsten amber (`#ff843d`) as the primary accent. Switch from the **Account menu** or **Settings → Profile**.
- **Typography:** Self-hosted **Big Shoulders Display** (display), **Instrument Sans** (UI), **IBM Plex Mono** (technical metadata), and **IBM Plex Serif** (curator voice).
- **Desktop top bar (≥ 900 px):**
  - Four labelled navigation tabs: **Explore**, **Live** (shown when Live channels, Live Studio, or Antenna tuners are ready), **Library**, and **Search**.
  - **Ask the curator** pill (`/chat`; labelled **Ask** for Youth accounts).
  - **Bell** button opening the **Updates** panel with two tabs: **For you** (recommendations, arrivals, letters, account changes) and **Needs you** (joins, knocks, alerts). Running work is one quiet line at the bottom.
  - **Account menu** with **Profile & settings**, **Admin** (owners only), theme toggle, **Help**, and **Sign out** (when multi-user is enabled).
- **Phone / tablet bottom bar (< 900 px):** **Explore**, **Live** (when ready), **Library**, **Search**, and **Ask**. The bottom bar hides automatically over video players (`/watch/*`, `/live/watch`), Year in Review, and signed-out doors (`/login`, `/join`, `/setup`), and when the on-screen keyboard is open in chat on iOS.
- **Footer:** Quiet **Help · Privacy · About** links.

```
┌─────────────────────────────────────────────────────────────────────────┐
│ Projectionist   Explore · Live · Library · Search   [Ask]   🔔   Account │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│                        Active screen (/explore, …)                      │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
                            Help · Privacy · About
```

### Waiting, empty, and failed parts

Explore, titles, Library, Search, Live, Lists, the bell, and You use one kit: a skeleton sized like the content after a short wait, a plain empty line with one next step, and one box with **Try again** when a part fails. Owners can open **Details** on that box. Cached Explore, Library, Live, and title pages still paint the last good copy first.

### Default home

Opening `/` sends you to your default page — **Explore** (`/explore`) by default for new accounts, or **Ask the curator** (`/chat`) if you chose that in **Settings → Profile** and an LLM is configured. When multi-user is off (the default), Projectionist runs as one household workspace with no login screen.

---

## Routes

### Primary screens

| Route | Screen | Purpose |
|-------|--------|---------|
| `/` | Home redirect | Routes to `/explore` (default) or `/chat` based on your preference and LLM setup |
| `/explore` | **Explore** | Cinema hero, **For you**, Recently Added, Recent Releases, On This Day, Revisit These, daily director/genre rotation, and Holiday & seasonal shelves |
| `/explore/related` | **Related titles** | Multi-signal and motif/theme chip walls with **Why?** layer breakdown and surprising neighbors (legacy `/explore/plot-lab` redirects here) |
| `/explore/tags` | **Explore tags** | Browse library facets and tags (`/explore/tag/:kind/:slug`, `/tag/:tagName`) |
| `/explore/section/:sectionId` | Section wall | Full wall for an Explore shelf |
| `/live` | **Live** | Blended Live TV guide across Live Studio scheduled channels, optional Antenna OTA tuners, and Weather Channel boards |
| `/live/watch` | **Live player** | Full-screen live channel playback (desktop pop-out at `/live/popout`) |
| `/library` | **Library** | Five-tab hub: **Browse** (default), **My list** (`?tab=watchlist`), **Shelves** (`?tab=shelves`), **Collections** (`?tab=collections`, including published Courses), and **Saved** (`?tab=saved`, saved curator replies). Legacy `/watchlist`, `/lists`, `/collections`, and `/explore/browse` redirect here |
| `/search` | **Search** | Fast library search across titles, people, and plots (plus optional search beyond the collection / Seerr request hand-off); press `/` from outside inputs to jump here |
| `/chat` | **Ask the curator** | Full-page curator conversation workspace with threads, persona selector, slash commands, inline title cards, rating cards, and confirm-gated *arr proposals |
| `/title/:mediaType/:itemId` | **Title detail** | Full-bleed art hero, **Play**, **Play in…** (send to a screen), **Watch together here**, trailer modal, Plot knowledge panel, personal review, More Like This, and season/episode list |
| `/watch-together/:sessionId` | **Watch together host** | This browser tab is the screen: the film, join code, who is here, and queued sends. Closing the tab ends the room |
| `/title/episode/:ratingKey` | **Episode detail** | Episode synopsis, air date, play/resume, mark watched, and series context |
| `/person/:tmdbPersonId` | **Person** | Filmography in your library and credits |
| `/watch/:ratingKey` | **Watch** | In-app theater player (Native Play or Plex HLS proxy), warm-up screen, audio/subtitle/quality pickers, skip intro/credits, PiP, and pop-out (`/watch/:ratingKey/popout`) |
| `/remote` | **Phone Remote** | Second-screen remote for a room (`/rooms/:roomId/remote`) or active shared session (`/remote/:sessionId`): title, join code and QR, who is here, transport, guest-remote switch, and knocks |
| `/inbox` | **Inbox** | Full-page view of the same two groups as the bell (**For you** and **Needs you**), with kind filters and the letter reader |
| `/year-in-review` | **Year in review** | Six-card household/personal recap (`/year-in-review/:year`) with one-tap list creation |

### Settings (`/settings/*`)

Organized into four groups:

| Group | Pages |
|-------|-------|
| **You** | **Profile** (`/settings/profile`: picture, name, this year, lately, badges), **Watching** (`/settings/watching`), **Your curator** (`/settings/curator`), **Letters & alerts** (`/settings/letters`), **Sign-in & devices** (`/settings/devices`: how you sign in, browsers, Apple TVs by library search, rooms, other screens at home, sign out everywhere), **Privacy & data** (`/settings/privacy`). Old `/settings/playback`, `/settings/notifications`, `/settings/taste`, `/settings/voice`, `/settings/apple-tv`, and `/settings/rooms` redirect. Watchlist and Lists settings live on Library. Room approvals live on the bell. |

### Admin (`/admin/*`, owners only)

Legacy `/config` redirects to `/admin` (`/admin/home`).

| Group | Pages |
|-------|-------|
| **Home** | **Home** (`/admin/home`) — four stats, Needs you, one health strip. Legacy `/admin/overview` redirects. |
| **System** | **Connections** (`/admin/system/connections` — one status per service, keys in a sheet), **Health** (`/admin/system/health` — server, disk, backups, weekly check-up, server speed, watch ledger), **Tasks** (`/admin/system/tasks` — rebuild For-you rails, last runs under each task), **Logs** (`/admin/system/logs`), **Network** (`/admin/system/network` — away address, proxy, home-network ranges, lobby port), **Advanced** (`/admin/system/advanced` — disk paths, MCP keys). Legacy `/admin/connections`, `/admin/health`, `/admin/tasks`, `/admin/logs`, `/admin/advanced` redirect. |
| **Library** | **Plex libraries & sync** (`/admin/library/plex` — mapping, Sync library, schedule, curator collections in Chat), **Arrivals** (`/admin/library/arrivals`), **Fix-ups** (`/admin/library/fix-ups` — still unmatched Radarr and Sonarr titles), **Requests** (`/admin/library/requests` — Sonarr/Radarr and Seerr), **Collections & knowledge** (`/admin/library/knowledge`), **Clean-up** (`/admin/library/cleanup`). Legacy `/admin/libraries`, `/admin/sync`, `/admin/seerr`, `/admin/taxonomy`, `/admin/dashboard`, and `/admin/issues` redirect. |
| **Household** | **Members** (`/admin/household`; legacy `/admin/members` redirects), **Messages** (`/admin/messages`), **Watching** (`/admin/watching/how-it-plays` and the other Watching pages — play through, quality ceiling, "How playback is going", pre-rolls, copies, playability with Check a title; away address and proxy live on `/admin/system/network`; legacy `/admin/playback` redirects), **Access** (`/admin/access` — invites & access requests), **Youth** (`/admin/youth`) |
| **Live & Lobby** | **Channels** (`/admin/live/channels` — Live Studio board and channel studio), **Antenna** (`/admin/live/antenna` — tuners, guide, last refresh), **Filler & station IDs** (`/admin/live/filler` — filler, ready check, captions, Live pre-rolls), **Weather Channel** (`/admin/live/weather` — narration, music folder, webcams, headlines), **Lobby screen** (`/admin/live/lobby`), **Holidays & seasons** (`/admin/live/holidays`). Unrated antenna programmes for Youth live on **People → Youth**. Legacy `/admin/live-channels`, `/admin/lobby`, `/admin/holidays` redirect. **Seerr** lives under Library → Requests. |
| **Health** | **Tasks** (`/admin/tasks`; legacy `/admin/scheduled-tasks` redirects), **Health** (`/admin/health` with tabs **Sync health**, **Usage / LLM spend**, **Issues / media**, **Security log**; legacy `/admin/usage` still opens Health. `/admin/dashboard` opens Library Clean-up and `/admin/issues` opens Library Fix-ups), **Logs** (`/admin/logs`) |
| **Letters & alerts** | **Email & push** (`/admin/letters/email` — SMTP/Resend, household push, tests), **Owner alerts** (`/admin/letters/owner-alerts`), **Letters** (`/admin/letters/letters` — house letter, newsletter, previews), **Year in review** (`/admin/letters/year-in-review`). Legacy `/admin/mail` and `/admin/newsletters` redirect. |
| **Advanced** | **Persona** (`/admin/persona`), **Advanced** (`/admin/advanced` — MCP keys & integrations) |

### Doors & public info

| Route | Purpose |
|-------|---------|
| `/setup` | First-time bootstrap wizard (`1 Environment → 2 Connections → 3 Owner`) and signed-in first-run owner setup (`Unlock → You → Plex server → Libraries → Your curator → Household → Lights down`) |
| `/login`, `/sign-in/code`, `/link`, `/join`, `/invite/:token` | Sign-in, device code pairing, and one-time household invite join doors |
| `/help`, `/privacy`, `/about` | In-app Help ([HELP.md](HELP.md)), Privacy ([PRIVACY.md](PRIVACY.md)), and About ([ABOUT.md](ABOUT.md)) |

---

## Key screens & controls

### Watch theater (`/watch/:ratingKey`)

- Plays via **Native Play** (when enabled under **Admin → Playback**) with automatic fallback to Plex HLS, or directly through the auth'd Plex HLS proxy — no PMS token ever reaches the browser.
- **Warm-up screen:** When startup takes longer than ~0.8 s, displays the title's art, an honest playback step status, and optional dry warm-up copy until the first frame plays.
- **Controls & shortcuts:** `Space` / `k` play-pause, `j` / `←` −15 s, `l` / `→` +15 s, `f` fullscreen, `m` mute, `c` captions, `Escape` exits captions → fullscreen → player. Double-tap left/right thirds on touch to skip; one-tap resume; iPad/desktop Picture-in-Picture; audio track, subtitle track, and quality pickers; Skip Intro / Skip Credits markers when available.
- Background playback continues by default when switching tabs; opt in to **Pause when backgrounded** in **Settings → Playback**.
- See [HELP.md](HELP.md#play-in-projectionist) and [PLAYBACK_ENGINE.md](PLAYBACK_ENGINE.md).

### Live guide, Live Studio & Antenna (`/live`, `/admin/live/channels`)

- Members browse one blended guide on `/live` combining scheduled **Live Studio** channels, optional **Antenna** OTA channels (with source filter and busy-tuner Join sheet), and the **Weather** channel boards.
- Owners build and program stations inside **Admin → Live & Lobby → Channels** (Live Studio: Board, Pool, Schedule, Programme, Look & health — plus Curator-assisted drafting, station IDs, filler, mid-programme breaks, PNG logos, and per-member visibility) and adopt tuners on **Antenna**. Household filler, captions, and Live pre-rolls live on **Filler & station IDs**. Weather narration, music, webcams, and headlines live on **Weather Channel**. See [HELP.md](HELP.md#live) and [HELP.md](HELP.md#live-channels-owners).

### Ask the curator (`/chat`)

- Full-page conversation workspace with thread history, **New** thread, persona selector (five built-in presets plus custom slider personas), starter prompt chips, inline title cards with **Why this?**, helpful/not-helpful reactions (`👍`/`👎`), and confirm-gated Radarr/Sonarr/Plex-collection proposals.
- **Slash commands:** `/help`, `/stats`, `/sync` (single-owner mode only), `/rate <title>`, `/purge`, `/collections`.
- **Personal reviews:** Near-complete watches can surface inline 1–5 star rating cards; optional sync to Plex star ratings includes an inline keep/replace conflict banner.
- **Saving replies:** Use the action menu under any curator reply to save it privately under **Library → Saved** (`/library/saved/:pageId`), export Markdown/JSON/text, print, or share. There are no public unauthenticated share links.
- See [HELP.md](HELP.md#chat).

### Library, Browse, Lists & Courses (`/library`)

- **Browse** (`/library?tab=browse`) is backed by server-paginated `/api/library/query` with sort/direction, media type/watch/year/genre filters, poster/list toggle, column picker, page-size selector (`48`, `100`, `500`, or `All` capped at 5,000 rows), and privacy-safe CSV export.
- **My list** (`?tab=watchlist`) shows personal pins with optional Plex Discover sync.
- **Shelves** (`?tab=shelves`) holds local lists and viewing playlists.
- **Collections** (`?tab=collections`) shows owner-published household collections and ordered **Courses** with step notes.
- Every poster's **⋮ action menu** shares the same model: detail, play, watchlist pin, shelf membership, related titles, **Report issue** (saved to **Admin → Health → Issues / media**), and owner-only library tools.

---

## Login flow (optional multi-user)

When `features.multi_user_enabled` is `true`:

1. The app loads `GET /api/features` and `GET /api/auth/me`.
2. Unauthenticated browsers redirect to `/login`; API middleware requires a session for protected `/api/*` routes (see [SECURITY.md](SECURITY.md)).
3. Sign in with any enabled method (**Sign in with Plex** PIN flow, **local password**, or **OIDC**). New members join via a one-time `/join` invite unless Open auto-provision is turned on.
4. **Owners** see **Admin** in the Account menu; **Members** and **Youth** see **Profile & settings** only (Youth accounts have rating ceilings enforced across Explore, Search, Live, Watch, and Chat).

---

## API highlights

| Area | Representative endpoints |
|------|--------------------------|
| **Chat & persona** | `POST /api/chat`, `GET /api/chat/stream`, `GET/PUT /api/persona`, `POST /api/chat/messages/{id}/feedback`, `GET/POST /api/reviews` |
| **Library & Explore** | `POST /api/library/sync`, `GET /api/library/stats`, `GET /api/library/query`, `GET /api/library/health`, `GET /api/library/knowledge-coverage`, `GET /api/title/{media_type}/{id}` |
| **Playback & sessions** | `POST /api/playback/sessions`, `POST /api/playback/sessions/{id}/seek`, `GET /api/rooms`, `POST /api/sessions`, `WS /api/sessions/{id}/live` |
| **Live & Antenna** | `GET /api/live/guide`, `GET /api/live/channels`, `/api/admin/live/studio/*`, `/api/admin/live/ota/*` |
| **Actions & issues** | `POST /api/actions/propose`, `POST /api/actions/confirm`, `POST /api/media-issues`, `GET /api/watchlist` |
| **Auth & setup** | `GET /api/features`, `GET /api/auth/me`, `POST /api/auth/plex/pin`, `POST /api/auth/local/login`, `POST /api/auth/logout`, `GET /api/setup/wizard`, `POST /api/setup/test/{service}` |

---

## Related documentation

- [HELP.md](HELP.md) — in-app Help source (`/help`)
- [ONBOARDING.md](ONBOARDING.md) — first-run setup, step by step
- [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md) — library knowledge depth
- [PLAYBACK_ENGINE.md](PLAYBACK_ENGINE.md) — Native Play and playback engine
- [SHARED_SESSIONS.md](SHARED_SESSIONS.md) — rooms, phone remote, and handheld captions
- [SECURITY.md](SECURITY.md) — threat model and auth boundaries
- [DESIGN.md](DESIGN.md) — Brand v2 visual system and interaction patterns
- [ARCHITECTURE.md](ARCHITECTURE.md) — system and data flows
