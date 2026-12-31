# Projectionist — Design Document

Product principles, Brand v2 unified shell, playback and Live theater decisions, lens isolation, agent behavior, and API design for the current Projectionist release. Items marked **Future** are planned but not fully shipped.

---

## Product principles

1. **Intent-aware, not averaged** — Taste lives in **curation lenses**, not one global profile. Casual watches must not poison curated study lanes.

2. **Explore-first, chat-deep** — Explore is the default home for every member and every client. The top bar pairs **Explore · Live · Library · Search** with **Ask the curator** (`/chat`, labelled **Ask** for Youth) as the deep curator loop. Settings, sync, title detail, and Admin support that map.

3. **One unified shell** — Desktop top bar (≥900 px) and mobile bottom bar (<900 px) carry every primary destination, with the top-bar **Bell** (`For you` and `Needs you`, plus one quiet working line) and **Account menu** (`Profile & settings`, `Admin` for owners, theme toggle, Help, Sign out). Full-screen video players and signed-out doors hide navigation chrome cleanly.

4. **Explain the “why”** — Every title card carries a `recommendation_reason`.

5. **Sovereign identity** — Name your curator; tune persona sliders and switch personas per conversation without redeploying.

6. **Confirm before changing the fleet** — Radarr/Sonarr/Seerr mutations always require explicit confirmation.

7. **Bring your own provider** — LLM and embeddings are configurable; Ollama on the homelab is first-class.

8. **Homelab pragmatism** — Single container (non-root), SQLite, no mandatory cloud beyond TMDB and your chosen LLM.
9. **Safe browse and repair** — Library exports apply the same member privacy schema as browse results; media problems become durable reports for owner review rather than member-triggered *arr mutations.

## Browse exports and media issue repair

Library browse endpoints accept an explicit sort direction while retaining each field's established default when no direction is provided. CSV exports reuse those filters but are capped and privacy-sanitized before rows are serialized, so a household member cannot turn a convenient download into a path or Plex-token disclosure.

Reporting a bad title creates an issue-queue record. Members can report, but only owners can resolve or execute a repair. Safe repair playbooks identify an already-managed *arr title, optionally remove a known bad Radarr movie file, and enqueue the documented search command. When the title is not managed or its identity is incomplete, Projectionist records a skip reason rather than guessing an endpoint or deleting files.

### Shared browse interaction standard

`MediaBrowseControls` is the standard for a collection-sized result set: a visible sort plus `sort_dir`, filters that reflect the source's actual data, a poster/list pivot, durable column choices, and CSV only when the wall maps faithfully to the library query. `MediaBrowseResults` keeps poster and dense-row variants aligned. A list row must carry the same `PosterActionMenu` as its poster counterpart so accessibility, muscle memory, and role checks do not vary by layout.

`PosterActionMenu` is a bottom-corner grip rather than another set of always-visible poster buttons. Its sections follow user intent: view/play, collect (watchlist/list/playlist), discover, report, then owner tools. It is present on library posters and compact title cards where sensible. The control is not a privilege escalation: report is broadly available; repair and index changes remain owner-gated.

`ShareActionMenu` applies that same portaled-grip pattern to curator responses and saved library pages. An action first ensures a sanitized, account-scoped saved item exists, then acts on its authenticated `/library/:id` route. Copy, export, print/PDF, and system share are conveniences around that private route, never public-link issuance. Library list rows make the originating persona visible with an avatar/name badge and keep the one-to-two sentence persona-voiced summary subordinate to the owner's title.

### Repair safety model

The issue lifecycle is `open → approved/repairing → resolved` or `rejected`, with a durable append-only repair log from the user's point of view. The frontend may optimistically describe a submitted report as queued, but must never imply that it repaired media. Owner repair code must prefer “skipped because target is not safe/known” over a speculative *arr call. Auto-repair remains opt-in by issue code and is intentionally narrower than owner manual repair; no playbook performs a blind file delete, metadata rewrite, or bulk action.

---

## Visual language (Brand v2)

Two complementary themes share layout, sharp radii (`3 / 6 / 10 px`), and typography; only color tokens swap via `html[data-theme]` (`frontend/src/styles/01-tokens.css`):

| Theme | Preference value | Palette | Feel |
|-------|------------------|---------|------|
| **Lights Down** | `lights_down` (default) | Smoked espresso (`--pj-bg: #15110e`) | Cinema chamber — warm dark surfaces, warm paper text |
| **Lights Up** | `lights_up` | Daylight gallery (`--pj-bg: #f2f2f1`) | Bright archive — light surfaces, same accent discipline |
| **Match system** | `system` | Follows `prefers-color-scheme` | Automatic switch |

Accent stays a single **tungsten amber** (`--pj-accent: #ff843d`; no blue→violet gradients). Self-hosted typography pairs **Big Shoulders Display** (condensed display headlines), **Instrument Sans** (UI & body), **IBM Plex Mono** (metadata, clocks, channel numbers, technical figures), and **IBM Plex Serif** (editorial notes and curator prose). Atmosphere comes from subtle ambient washes and reduce-motion-aware brand motion (`BrandMotionSync`), not glow stacks or pill chrome. Theme toggle lives in the **Account menu** and **Settings → Profile**.

Quiet oval controls must remain discoverable: selectors use a `selectable-oval` token, a Material `expand_more` icon, and a token-backed hover/focus fill. New controls favor icon buttons with accessible labels/tooltips; their colors must use shared theme tokens so Lights Down and Lights Up stay equivalent.

| Token role | Intent |
|------------|--------|
| Surfaces | Layered `--pj-bg` / `--pj-surface` / `--pj-surface-raised` per theme |
| Accent | Tungsten amber (`--pj-accent: #ff843d`) for primary CTAs and focus |
| Type | Big Shoulders Display, Instrument Sans, IBM Plex Mono, IBM Plex Serif |
| Text size | Per-user preference (`small` / `medium` / `large`) via `--base-font-size` |

---

## Unified shell layout

The SPA is TypeScript (`React Router 7`, `Vite 6`). Projectionist serves one React application (`frontend/src/App.tsx`) with a shared **AppShell** across authenticated screens (`frontend/src/lib/primaryNav.ts`):

| Region | Contents |
|--------|----------|
| **Desktop top bar (≥900 px)** | Projectionist mark, primary tabs (**Explore**, **Live** when channels are ready, **Library**, **Search**), **Ask the curator** pill (`/chat`; **Ask** for Youth), **Bell** utility button, and **Account menu** |
| **Mobile bottom bar (<900 px)** | Five items (**Explore**, **Live**, **Library**, **Search**, **Ask**), auto-hidden over video players (`/watch/*`, `/live/watch`), Year in Review, and signed-out doors |
| **Bell panel** | Two tabs: **For you** (recommendations, arrivals, letters, account notes) and **Needs you** (joins, knocks, alerts). Running work is one quiet line at the bottom |
| **Account menu** | **Profile & settings** (`/settings`), **Admin** (`/admin`, owners only), theme switcher, **Help** (`/help`), and Sign out |
| **Explore** | Default home at `/explore` with Related titles (`/explore/related`), Tags (`/explore/tags`), and section drill-downs |
| **Library** | Five-tab hub at `/library` (**Browse**, **My list**, **Shelves**, **Collections** including Courses, **Saved**) |
| **Ask the curator** | Full-page curator workspace at `/chat` with conversation list, **AgentAvatar**, title cards, and **PersonaSelector** |
| **Footer** | Subtle **Privacy** and **About** links; **What’s New** opens as a lightweight release modal |

Leaf pages (title detail, episode detail, person, tag, Explore section) keep **BackLink** *plus* AppShell — never BackLink instead of the shell.

### Visual state tokens

| Token | Meaning |
|-------|---------|
| `.agent-pulse` | **Chat** agent state only: idle / thinking / error (not library sync) |
| Ambient tint | Subtle background shift from **per-thread** conversation context + persona accent |
| Bell working line | Running sync and job progress as one quiet line at the bottom of the bell |
| Context label | Inferred topic (`context_label`) stored per thread; updates when switching conversations |

---

## Title cards & title detail

Title cards across rails, grids, and chat responses share the same affordances:

| Action | Behavior |
|--------|----------|
| **Click title / poster** | Navigate to `/title/{movie\|show}/{id}` — AppShell sticky header (AppNav + BackLink), backdrop hero, synopsis, meta tiles, cast/tags |
| **Watch trailer** | YouTube trailer modal when `trailer_youtube_key` is present — glyph `movie`, label **Trailer** |
| **Play** | Shown when the title is in-library (`play_rating_key` or `rating_key`); opens `/watch/{key}` in Projectionist — the **only** gold primary on the title CTA row. Glyph `play_circle`. **Open in Plex** stays overflow / error fallback. |
| **More Like This** | Horizontal neighbor carousel from cached `item_neighbors` (empty until idle `plot_neighbors` ran) |
| **Recommend / Watch together** | Multi-user: pick household peers + optional note; unread inbox on home — glyph `groups` |
| **Pin (☆)** | Add/remove local watchlist pin |
| **Why this?** | Expand `recommendation_reason` / facet matches (also surfaced on detail) |
| **Add / Request** | Radarr, Sonarr, or Seerr via confirmation flow — gold primary only when Play is absent |
| **Not interested** | Preference dismiss signal |
| **Review / Watched / Chat** | Title surfaces use `TitleCtaBar` (see **Playback & Title surfaces**) — short labels + tooltips; never long equal-weight pills |

Runtime under 100 minutes gets emphasis on the card. Show cards may display a TV progress ring.

In-library **TV show** title detail (full page and drawer) includes **Seasons & episodes**: accordion seasons with episode codes, runtime, size, and watched state from `library_episodes`. Episode **titles** open episode detail (`/title/episode/{ratingKey}`); the gold **Play** control jumps straight to `/watch/{ratingKey}`. Owners can typed-`DELETE` confirm a season or episode (Sonarr files + Plex metadata + index), or remove the whole show through the existing delete dialog.

### Agent avatar

Assistant messages show a circular **AgentAvatar** (curator initial) beside the bubble. Streaming state adds a subtle pulse so the chat feels inhabited without competing with title cards.

---

## Playback & Title surfaces (intentional decisions)

These surfaces share one bar: **picture first, one gold primary, quiet chrome, Lights Down atmosphere.** They are not dashboards and not Netflix button salads.

### Watch theater (`/watch/{ratingKey}`)

| Decision | Why |
|----------|-----|
| **One viewport composition** (`100dvh`, `overflow: hidden`, fixed shell) | Living-room Play must fill the screen. Poster art must never grow the document or force scroll-to-find controls. |
| **Cover poster behind contain video** | Atmosphere without lying about the frame. Video letterboxes honestly; art is backdrop only. |
| **OSD hierarchy** | Primary = Play/Pause + scrubber + clock. ±15 is discreet (double-tap thirds remain the living-room skip). CC, **Shrink onto page**, Fullscreen, and **Close** are on the bar. Browser picture-in-picture, **Pop out of the window**, and Open in Plex stay under **More**. Close leaves the player. Shrink floats the same player above the page you left; it does not pause and does not replace pop-out. A bottom-third tap shows the bar for the normal idle, and a second tap there hides it. After pause, the center Play glyph stays one idle longer than the bar, then leaves a clean frame. |
| **Large center play when paused** | One clear invitation; auto-hide OSD on idle; mouse move / tap reveals chrome. |
| **Keep playing when backgrounded** | Mac Spaces / tab hide must not kill the reel. Default: keep buffering. Opt-in **Pause when backgrounded** (Settings → Profile, browser-local) soft-pauses for kiosks. |
| **Keyboard** | Space/`K`/`S` play-pause; `J`/`A`/← −15s; `L`/`D`/→ +15s; `F` fullscreen; `M` mute; `C` captions. |
| **Mobile 390** | ≥44px primaries, safe-area insets, no Pop-out in the primary row, landscape immersive. |
| **Phone landscape** | Detect phone by short/long edge (not width alone) so rotating to ~844×390 keeps `--phone` chrome. OSD uses `(orientation: landscape) and (max-height: 500px)` — compact title, hidden episode line, transport fully inside the shell with `env(safe-area-inset-*)`. |
| **Fullscreen** | Desktop: Fullscreen API on the theater root (video + OSD together). iPhone Safari: `video.webkitEnterFullscreen()` — iOS does not fullscreen a div. CSS `theater-player--immersive` is the last fallback when neither API exists. |
| **Play letterbox** | Default: blurred poster around the contain frame. More → **Black frame** (per-browser) swaps to a black letterbox; **Use poster border** restores art. Live TV does not take this pref unless it shares the same stage chrome. |
| **CC** | WebVTT tracks inside the Native Play / engine playlist (`SUBTITLES` group) or overlay text/VTT/SRT first (fetch from Plex when needed). Bitmap PGS/VobSub is never an overlay chip. Last resort: **English (from Plex)** burns that stream into the Plex fallback transcode — member pick only, never auto-selected; switching restarts playback at the playhead. Off is `subtitles=none`. Timing offset is viewer-local. |
| **Honest empty / loading / error** | Warm-up screen (`capabilities.warmup_screen: 1`, showing real server step + versioned copy) while waking disks or preparing a stream; Resume/Start over; automatic Native Play failover (`copy → file → 1080p transcode → plex`); Try again + Open in Plex — never a blank stall or dead Play. |
| **Movie preroll** | Every movie play draws a random trailer from `/preroll` while the server pre-warms the film (`preroll_warm_start: 1`). Episodes skip it. The bumper plays through: no on-screen title, no skip control. Each browser picks independently (no shared preroll clock). |

Implementation lives in `LibraryWatchPage` / `TheaterPlayer` / `LibraryPlayer` / `WarmupScreen` / `PrerollStage` + `frontend/src/styles/13-watch.css`. Live TV keeps its cable-box OSD language; library Play borrows the dark stage and quiet transport.

### Live theater (`/live` & `/live/watch`)

| Decision | Why |
|----------|-----|
| **Blended guide** | Live Studio household stations, Live Antenna broadcast tuners (with `LiveTunerStrip` status), and the **Weather Channel** share one guide with source filters (`All`, `Stations`, `Antenna`). |
| **Cable OSD motion-reveal** | Ch± / CC / Fullscreen stay behind idle hide — living-room chrome, not a permanent HUD. |
| **Flex & break lower-third (persistent)** | While station IDs, mid-programme breaks, or continuity filler air (`osd.isFlex`), a quiet strip shows **Up next on {channel}**, the next title (`nextDisplay`), and a soft countdown from `seconds_remaining` clamped to the next programme boundary. It is **not** gated on OSD idle hide; it vanishes when the programme resumes. No buttons on the strip. |
| **Cable OSD fits the player** | Full OSD (channel, progress, Next, actions) sizes within the player below Live chrome — no viewport clipping of the Next line; safe-area bottom inset; inner scroll only if still too tall. |
| **Brand v2 type + amber** | Big Shoulders Display / Instrument Sans / IBM Plex Mono + tungsten amber — same theater language as Lights Down. |
| **Tuning + movie-start preroll** | Same warm-up language as Play. A Live bumper plays only when the OSD says a movie is starting or about to air — not on every tune, not before a show, and not as break filler. No title, no skip. A hung first frame times out and the lineup continues. OSD stays above the overlay. |
| **Pause past program boundary** | Ask **Rejoin live** vs **Finish this, then rejoin live** — Projectionist owns the schedule and may stretch reality to finish the paused piece. |
| **Guide station tune** | The left-column channel header is a button. Click or Enter tunes that station. Show cells keep their own tune. |
| **Weather Channel** | Last guide row (`?channel=weather`), not a toolbar icon. All-day **Local forecast** block. Current-conditions board and a days-ahead grid (one column per returned day) flip about every 10s. Sky follows the WMO code. Ticker is humidity and rain chance, not the current temperature. Open-Meteo for the household default or a per-profile place; optional music from the owner-chosen folder; spoken via browser TTS. |

Implementation: `LivePlayer` + `WeatherChannelPlayer` + `buildFlexLowerThird` / `buildOsdModel` / `clamp_flex_progress_to_next` in `liveChannels.js` + `guide.py` + `frontend/src/styles/12-live.css`.

### Title surfaces (full page + mini sheet)

Shared implementation: `TitleCtaBar` + `frontend/src/lib/titleCta.js`. Mini sheet, full title page, episode detail, and poster overlay must not invent parallel labels or icons.

| Decision | Why |
|----------|-----|
| **One gold primary** | In-library → **Play**. Not-in-library → **Add** / **Request** (or guest lock copy). Never two competing primaries. |
| **Secondary (icon-forward)** | Compact ghost actions with **tooltip + aria-label**. Short visible label on desktop; icon-only (≥44px) on 390 and in the mini sheet. |
| **Secondary order** | Trailer → Rate → Watched → Chat → Together → Add (Add only when Play already owns primary). |
| **Overflow / More** | **Portaled popover** anchored to the More button (`useAnchoredPopover` + `createPortal` → `document.body`) — never a `<details>` that expands the sheet. Contents: Open in Plex, phone-collapsed Chat/Together/Add, Mark as bad media, Delete (owner, last). Stack **above** the title drawer scrim/panel (portal `z-index: 1000`; drawer panel is `90`) or the menu opens invisibly under the sheet. Escape closes More before the sheet. |
| **Sheet vs full page** | Drawer (`TitleDetailDrawer`) is the same CTA grammar at compact density; full page adds backdrop hero + seasons. |

#### Locked terms

| Action | Visible label | Tooltip / aria-label |
|--------|---------------|----------------------|
| Play | Play | Play in Projectionist |
| Add / Request | Add to Radarr / Add to Sonarr / Request in Seerr | same as visible |
| Trailer | Trailer | Watch trailer |
| Review | Rate | Leave a review |
| Watched toggle | Watched / Unwatched | Mark as watched / Mark as unwatched |
| Chat | Chat | Chat about this |
| Watch together | Together | Watch together |
| Open in Plex | Open in Plex | Open in Plex |
| More | More | More actions |
| Mark as bad media | Mark as bad media | (menu) |
| Delete | Delete | (menu, owner) |

Do **not** ship long peer pills (“Leave a review”, “Mark as unwatched”, “Chat about this”, “Watch together”) on the secondary row — those verbs live in tooltips / More menu copy. Poster ⋮ menu and Help docs may still use the full verb (“Mark as watched”) because they are labelled menu rows, not icon-forward chrome.

#### Locked Material Symbols (Outlined)

| Action | Glyph |
|--------|-------|
| Play | `play_circle` |
| Add | `add_circle` |
| Trailer | `movie` |
| Review | `rate_review` |
| Mark watched (currently unwatched) | `visibility` |
| Mark unwatched (currently watched) | `visibility_off` |
| Chat | `forum` |
| Watch together | `groups` |
| More | `more_horiz` |
| Open in Plex | `open_in_new` |
| Mark as bad media | `report` |
| Delete | `delete` |

`chat` and `rate_review` must stay distinct — never two speech-bubble peers on the same row.

#### Spacing

Single wrapping row with consistent `gap` (token `--space-2`). No staggered uneven pill stacks. Touch targets ≥ **44px** on 390 and in the mini sheet.

### Show → seasons → episodes → episode detail

| Step | Surface | Intent |
|------|---------|--------|
| Show | `/title/show/{id}` | Hero + synopsis + **Play** (on-deck / first unwatched) + seasons panel. |
| Seasons | Accordion on show detail | Browse; episode rows show code, title, runtime, watched. |
| Episode list → detail | Title opens `/title/episode/{ratingKey}` | Still/meta/air date/runtime/watched; **Play** primary to `/watch/{rk}`; next/prev episode; back to show. |
| Episode → Play | Gold Play (or theater from list Play) | Always `rating_key` → `/watch/{ratingKey}`. Open in Plex stays overflow. |

Episode detail uses local index fields (title, season/episode, aired_at, runtime, watched). Synopsis/thumb enrichments stay optional when present — never invent copy.

---

## Explore hub

Route: `/explore` (default home; top bar **Explore** tab).

Explore is a **hub** with primary children:

| Child | Route | Role |
|-------|-------|------|
| **Feeds (hub)** | `/explore` | For you, Continue Watching, Recently Added, New episodes, Recent Releases, On This Day rails |
| **Tags** | `/explore/tags` (+ `/tag/:name`) | Keyword facet search → tag wall |
| **Related titles** | `/explore/related` | Motif chips → multi-signal filtered poster wall; seed search → neighbor rail (`/explore/plot-lab` redirects here) |
| **Section pages** | `/explore/section/:sectionId` | Paginated drill-down for a single feed |

| Hub section | Role |
|-------------|------|
| **Recently Added** | Movies/shows by `added_at` (`/api/library/feeds/recently-added`) |
| **Recently added episodes** | Fresh episode arrivals (`/api/library/feeds/recently-added-episodes`) — not whole shows |
| **Recent Releases** | `/api/library/feeds/recent-releases` — honest empty until ISO dates enriched |
| **Library Pulse** | Compact stats from overview + health (not a second dashboard) |
| **On This Day** | `/api/library/feeds/on-this-day` (calendar mode or milestone fallback) |

Explore home loads via **`GET /api/library/feeds/hub`** (one payload, short server TTL + client session cache) so rails paint without a request waterfall. TV library browse defaults to **`sort=episode_added_at`** (freshest episode per show). Empty rails show API `note` text (sync hasn’t recorded dates, neighbors not materialized yet) rather than inventing filler. Person pages (`/person/:id`) and title detail sit under the same AppShell chrome. Double-feature pairing stays a Chat agent tool — not an Explore rail.

---

## Library hub & Watchlist

**Library** (`/library`) brings browsing and personal lists into one five-tab hub: **Browse** (default), **My list** (`?tab=watchlist`), **Shelves** (`?tab=shelves`), **Collections** (`?tab=collections`, including owner-published Courses), and **Saved** (`?tab=saved`). Legacy `/watchlist`, `/lists`, and `/collections` routes redirect here.

| Surface | Job |
|---------|-----|
| **Library → My list (`/library?tab=watchlist`)** | Full media explore list — poster/title grid of merged Plex Discover + local pins, multi-select bulk toolbar (**Remove** = unpin/soft; owner-only **Delete** = typed `DELETE` confirm with **Index only** vs **Full remove**), title click opens the right-docked **TitleDetailDrawer** (with **Open full page**). |
| **Settings → Lists → Watchlist** | Sync/token only — Plex Discover pull/push toggles, enable flags, Sync now, and pull stats (`Pulled N · unresolved M`). |

- My list **pull-syncs from Plex Discover** on load when a Sign-in-with-Plex account token is available, then lists local + imported pins.
- Plex Discover pull **paginates the full watchlist** (`X-Plex-Container-Start/Size`) so large watchlists import completely, not just the first page.
- Watchlist rows open **title detail** (drawer first, full page from the drawer).
- Agent tools: `query_watchlist`, `add_to_watchlist`, `remove_from_watchlist`, `curate_watchlist`, `critique_watchlist`.

---

## Owner hub (`/admin`)

Owners open **Admin → Overview** (`/admin/overview`, via the Account menu) for household status and library intelligence (pure SVG/CSS charts — no charting library), plus five grouped sections (**Setup**, **Household**, **Experience**, **Health**, **Advanced**):

| Area | Contents |
|------|----------|
| **Overview** | Needs attention alerts (backups, tasks, connectivity), household snapshot, Year in Review entry |
| **Health & Library knowledge** | Coverage %, Named kinship, purge candidates with confirmation, durable scheduled-task history & measured rates |
| **Playback** | Native Play switch, "How playback is going" telemetry card, path mappings, library playability report |
| **Live** | Live Studio (Board, Pool, Schedule, Programme, Look & health) and Live Antenna (tuners, streams, guide) |

Background **idle scheduler** tasks pre-warm health metrics, taste refresh, embeddings, anniversaries, and recommendation caches so Admin and chat stay responsive. See [ARCHITECTURE.md](ARCHITECTURE.md#agent-tools-vs-background-scheduler).

---

## Multi-user recommendations

When `features.multi_user_enabled` is on:

1. Any title card can **Recommend** to household peers (`RecommendModal`).
2. Recipients see unread items in the household **Inbox** (`/inbox`) with a chrome badge.
3. Dismiss one or dismiss-all clears the inbox items.

Local curated lists (Settings → Lists) remain separate from peer recommendations.

---

## Lens isolation UX

### User mental model

A **lens** is a taste sandbox — like separate playlists for “comfort rewatch” vs “director study.” Switching lenses (API / advanced config) changes:

- Which chat messages appear in history
- Which taste weights apply (`lens_taste_profile`)
- Which telemetry bucket receives future events (ingestion is live; cross-lens sharing remains limited)

Ambient context inference complements lenses for everyday chat; legacy lens CRUD remains available for power users.

### Default and custom lenses

- **`general`** — seeded at install; default active lens.
- **Custom lenses** — created via `POST /api/lenses` with URL-safe `lens_id`.

### Cross-contamination firewall

Watch completions and chat signals under lens A do not update taste weights for lens B unless:

- The user explicitly shares a preference across lenses (**Future**), or
- A lens has `explicit_lock = 0` and shared global preference facts apply (global `preference_facts` remain cross-lens today).

### API contract

```json
POST /api/chat
{
  "message": "Find neo-noir gaps",
  "session_id": "optional-uuid",
  "lens_id": "general",
  "persona_id": "optional-persona-template-id"
}
```

Response includes `lens_id` on the assistant message. History queries use the same filter server-side. SSE streaming (`GET /api/chat/stream`) emits `token`, `tool_call`, `done`, and `error` events for incremental UI updates.

---

## Persona tuning UX

### Conversation-level personas (1.5+)

The composer **PersonaSelector** switches persona per thread: five built-in presets (Classic Curator, Blunt Archivist, Enthusiastic Scout, Academic Critic, Night Owl Host), plus owner-shared and user-private custom personas. Threads show the active persona in the sidebar; “set as default” applies to new conversations.

### Seven personality sliders

Configured in **Admin → Persona** / persona create-edit modal and stored on persona templates:

| Slider | Field | Low (0.0) | High (1.0) |
|--------|-------|-----------|------------|
| Vocabulary | `val_bro_prof` | Casual | Professorial |
| Tone | `val_dipl_snark` | Diplomatic | Snarky |
| Autonomy | `val_pass_auto` | Passive | Autonomous |
| Depth | `val_depth` | Quick picks | Deep dives |
| Obscurity | `val_obscurity` | Mainstream | Niche |
| Verbosity | `val_verbosity` | Concise | Detailed |
| Formality | `val_formality` | Chatty | Structured |

**Curator name** updates greetings, page title, and LLM system prompt via `build_system_prompt()` — no container restart required.

Presets set welcome copy, composer hints, accent, and review prompt voice; live sync progress on the **bell working line** always takes priority over persona flavor text.

---

## Profile & preferences

Under **Settings → Profile** (when signed in):

- Display name / household identity (multi-user)
- **UI font size** — `small` / `medium` / `large` (persisted as `ui_font_size`, applied via CSS variable)
- **Theme** — Lights Up / Lights Down / Match system (also cycled from the top-bar icon)

---

## Delight features (chat home)

Shipped alongside the idle scheduler (1.6+):

| Feature | UX |
|---------|-----|
| **On This Day** | Anniversary prompts inside **More from home** on chat home (closed until opened) |
| **Library at a Glance** | One-time post-sync summary (genres, decade range, hidden gems), same closed disclosure |
| **Night Owl** | After evening hours, softer top-bar palette + runtime-aware tonight picks |
| **Double Feature** | Chat agent tool + `DoubleFeatureCard` (not an Explore rail) |
| **Surprise Me** | Dice button → `QuickPickCard` reveal |
| **Streaks** | Top-bar chip after 3+ conversations in 30 days |

---

## User journeys

### Onboarding

```mermaid
flowchart TD
    Start[Open :8788] --> Setup[/setup Bootstrap Wizard]
    Setup --> Env[1 Environment]
    Env --> Conn[2 Connections]
    Conn --> Owner[3 Owner]
    Owner --> FirstRun[First-run: Plex -> Libraries -> Invite]
    FirstRun --> Sync[Sync library]
    Sync --> Explore[Explore /explore]
```

### Genre exploration

1. User opens **Ask the curator** (`/chat`) or browses **Explore** (`/explore`).
2. Sends: "Explore neo-noir based on what I love."
3. Agent calls `explore_genre` / `search_library` with preference context.
4. Cards appear inline; clicking a card opens the title drawer or full detail page (`/title/{movie|show}/{id}`).
5. Dismissals record preference signals; adds go through confirmation flow.
6. Play opens `/watch/{ratingKey}` directly (with Native Play or Plex fallback); optionally recommend to household peers.

### Gap finding, watch tonight, purge

Purge remains advisory in chat; *arr remove requires confirmation. Owners can also multi-select purge candidates under **Admin → Health**. See agent catalog below.

---

## UI design system

Theme tokens in `frontend/src/styles/01-tokens.css` (`html[data-theme="lights-down|lights-up"]`):

- **AppShell** — shared Brand v2 desktop top bar (`Explore`, `Live`, `Library`, `Search`, `Ask the curator`, Bell `For you` + `Needs you`, Account menu) and mobile bottom bar (<900 px) across authenticated routes
- Smoked espresso (`#15110e`) / daylight (`#f2f2f1`) surfaces, tungsten amber (`#ff843d`), sharp radii (`3/6/10 px`), and self-hosted Big Shoulders Display / Instrument Sans / IBM Plex Mono / IBM Plex Serif
- Title cards with poster, reason text, optional “Why this?”, and library / Play / recommend actions
- Title detail as a full-bleed hero composition (not a card stack), with sticky header that includes AppShell + BackLink
- Running work is one quiet line at the bottom of the bell; failures that need an answer sit on **Needs you**
- User chat bubbles use a warm-tinted background; assistant rows include AgentAvatar
- Footer Privacy / About — never compete with brand in the top bar; What’s New is optional overlay chrome, not a top-bar chip

Typography and accent colors follow persona presets where configured; avoid treating persona flavor as operational status.

---

## Button & field primitives (VIS-002 / VIS-003)

`frontend/src/components/Button.tsx` + `.btn` in `styles/01-tokens.css`:

- **Variants (5):** `neutral` (the default — a plain surface button, never
  gold), `primary` (the one gold action per action group), `secondary`
  (outlined, no fill), `ghost` (icon-forward / low-emphasis, no border or
  fill), `danger` (destructive).
- **Sizes (3):** `sm` (34px), `md` (44px — the tap-target floor), `lg` (52px).
- **Known migration gap:** a bare `<button>` with no class still inherits a
  legacy gold-fill default from `styles/02-nav-chrome.css` (`button, .btn-link
  { background: var(--accent); … }`), predating this primitive. That default
  was left in place rather than inverted blind, because dozens of existing
  screens rely on it without an explicit class and a global flip could not be
  visually verified across all of them in one pass. New UI should use
  `<Button>` (or an explicit `.btn-*` class) rather than a bare `<button>`;
  inverting the legacy default (and auditing/re-classing every bare-button
  call site) is tracked as follow-up work, not done in this pass.

The local sign-in field primitive (`.login-field input/textarea`,
`.login-token-field input` in `styles/05-chat-responsive.css`) is shared by
`/login`, `/join`, and `/setup` — all three already reuse the same
`.login-field` markup, so one CSS rule styles every public-route form: ≥44px
tall, 6px radius, a `--border-field` boundary (≥3:1 on every surface in both
themes — stronger than the decorative `--border`), 8px label→input gap, 16px
between field groups, and a visible `:focus-visible` ring using `--accent-ink`.

## Focus contract (A11Y-003 / A11Y-007 / A11Y-009)

- Every focusable element gets a ≥2px `outline` with ≥3:1 contrast via a
  global `:focus-visible { outline: 2px solid var(--accent-ink); }` in
  `styles/01-tokens.css`. Components may override with their own
  `:focus-visible` rule, but must keep a real `outline` — never
  `outline: none` with no replacement indicator.
- Dialogs/drawers (`AppNav`, `ConfirmModal`, `KeyboardHelpModal`, …) move
  focus in on open, trap Tab inside, close on Escape (unless a destructive
  operation is running), and restore focus to the trigger on close. The
  shared logic lives in `src/lib/focusContract.ts`
  (`getFocusableElements`, `trapTabKey`, `isDialogDismissKey`) plus the
  `useFocusTrap` hook in `src/hooks/useFocusTrap.ts` — wire new dialogs
  through those rather than re-deriving the behavior.

## Agent tools

Core tools include library search and facet query (`motif` / `theme` included), **`find_similar_titles`**, **`list_relations`** / **`walk_relations`**, **`titles_by_person`**, genre exploration, gap analysis, hidden gems, watch-tonight / tonight picks, purge candidates, preference recording, Radarr/Sonarr/Seerr propose/confirm, reviews and review dialogue, watchlist and local lists, Plex collections (when enabled), anniversaries, library snapshot, double feature, and quick-pick roulette.

**Research & memory tools** back the two-scope curator memory (see below):

| Tool | Scope | Purpose |
|------|-------|---------|
| **`research_title`** / **`research_person`** / **`research_company`** | Repository | Retrieve source-cited public facts from configured official APIs (TMDB details/credits/keywords/images, Wikipedia, optional OMDb/TVDB), persisting a snapshot. Honest source gaps — not arbitrary web browsing. |
| **`compare_filmographies`** | Repository | Compare two people's TMDB filmographies by counts and shared credits only — never subjective "similarity." |
| **`recall_repo_memory`** | Repository | Read the latest snapshot + freshness + saved insights + how often an entity has come up. Consult **before** declaring a gap. |
| **`search_memory`** | Repository | Fuzzy "what do I already know about X"; returns matching entities with type/freshness to then `recall_repo_memory`. |
| **`save_repo_insight`** | Repository | Persist a durable, cited insight (`{source, ref, note}`) against a known entity — shared library knowledge, not private user facts. |
| **`remember_about_user`** / **`recall_user_memory`** | Per-user | Store/read the signed-in account's own private disclosures, goals, watch intentions, and follow-ups (fail-closed; never another account). |

Keyword routing still applies when no LLM provider is configured — same heuristics as earlier releases.

Agent tools are **synchronous and user-triggered**; long batch work (metadata enrichment, embeddings, plot neighbors, title relations, motifs/themes, taste refresh, health metrics, anniversary scan, recommendation warmup, data retention) belongs to the **background idle scheduler** with circuit-breaker quarantine. Boundary rules: [ARCHITECTURE.md](ARCHITECTURE.md#agent-tools-vs-background-scheduler). MCP surface: [MCP.md](MCP.md).

---

## Curator memory model (1.10)

The curator has **two memory scopes**, both readable and writable, so it behaves as if it remembers rather than starting cold each turn.

**Repository memory (shared, source-cited).** Research on titles, people, and companies is persisted as append-only `memory_snapshots` under `memory_entities`, refreshed by idle `entity_memory_enrichment`. The curator reads it back with `recall_repo_memory` (latest snapshot + freshness + insights + how often it's come up) and `search_memory` (fuzzy "what do I already know about X", backed by `search_repository_memory`). Durable synthesis is saved as `memory_insights` through `save_repo_insight`, which stores citations (`{source, ref, note}`) so the claim can be repeated with provenance — there is no separate citation UI; the agent cites in prose from tool output. `memory_entity_activity` counts discussions per entity (best-effort, never fatal) so recall can flag "frequently discussed" and grooming can prioritize hot entities. Only provider-normalized, path-free payloads are ever stored; local file paths and rating keys never enter this scope.

**Per-user memory (private, fail-closed).** `user_memory_notes` hold a signed-in account's disclosures, goals, watch intentions, and follow-ups behind `UserMemoryService`, whose `_authorize` is fail-closed: a caller reads only their own notes, and the owner may review **only** Youth-flagged accounts. Adults are isolated from each other and from the owner.

**Per-turn injection.** `build_system_prompt(user_id, user_role)` injects a compact, privacy-safe "what you already know about this signed-in user" block next to the lens/preference context, plus a "resume where we left off" line drawn from `follow_up`/`watch_intention` notes. It reads only the caller's own notes, injects nothing when there is no signed-in user or no notes, and degrades silently on any error. The system and persona prompts state plainly that persistent, cited memory exists and instruct the curator to consult it **before** declaring a gap. The "no arbitrary web browsing/scraping" guardrail is retained; research is framed as durable cited retrieval with staleness-aware refresh.

### Design intent

Folded from the original curator-memory design note; these are the load-bearing invariants:

- **Two clean planes.** Durable, sanitized *media knowledge* (repository) is deliberately separated from private *partnership memory* (per-user). Repository memory is append-only research about people, companies, and titles across entity, snapshot, relation, insight, and activity records; it **never** stores Plex paths, tokens, or credentialed URLs.
- **Authorization fails closed.** A user reads only their own per-user memory. An owner may review/export another account **only** when that account carries the owner-set **Youth mode** flag (`users.is_youth`). Adult-member memory is never an owner view, and adults are isolated from each other.
- **Export ↔ purge symmetry.** Export is available to the account holder. Purge hard-deletes that user's notes and chat sessions/messages atomically; shared repository knowledge remains intact.
- **Transparent research.** Person/company research uses configured official APIs and records public, source-attributed snapshots. Filmography comparison reports only transparent overlap/counts — it does not infer subjective similarity. Idle `entity_memory_enrichment` refreshes a small batch of stale repository entities and never touches private user memory.
- **Preference migration.** `preference_facts` is migrated idempotently into `user_memory_notes`; legacy rows are retained solely as a rollback-compatibility source, and new account-scoped preference writes use the unified store.

---

## API surface (highlights)

| Area | Endpoints |
|------|-----------|
| Chat | `POST /api/chat`, `GET /api/chat/stream` (SSE tokens) |
| Library | sync, stats, health, purge, aggregates, quick-pick, anniversaries, overview, query, facets |
| Explore feeds | `GET /api/library/feeds/hub` (home), `…/recently-added`, `…/recently-added-episodes`, `…/recent-releases`, `…/on-this-day` |
| Neighbors / motifs | `GET /api/library/neighbors/{item_id}`, `GET /api/library/motifs` |
| Title | `GET /api/title/{media_type}/{id}`, `GET /api/title/{media_type}/{id}/neighbors` |
| Setup | wizard, certifications, settings, service tests |
| Persona | legacy `GET/PUT /api/persona`; templates CRUD + per-thread `persona_id` |
| Lenses / context | `GET /api/lenses`, `GET /api/context/active` |
| Watchlist | list / pin / remove + Plex pull sync |
| Recommendations | create / list / dismiss (multi-user) |
| Actions | propose / confirm pending tokens |
| Auth | Plex PIN, local password, OIDC — `/api/auth/*`; `GET /api/features` returns `auth_methods` |
| Admin | dashboard data, scheduled tasks (+ quarantine reset), telemetry, training export |
| Optional household | `/api/users/*` when multi-user enabled |

Full route tables: [WEB_UI.md](WEB_UI.md).

---

## Related documentation

- [WEB_UI.md](WEB_UI.md) — workspace layout and chat features
- [ARCHITECTURE.md](ARCHITECTURE.md) — system context, scheduler boundary, SQLite concurrency
- [wiki/Home.md](wiki/Home.md) — operator wiki
- [FAQ.md](FAQ.md) — common questions
- [TESTING.md](../TESTING.md) — value-based testing pattern
- [docs/TESTING.md](TESTING.md) — Playwright / CA release checklist
