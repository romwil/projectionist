# Experience convergence

One design language across web, phone, tablet, and TV. The web app and native clients feel like one product because they share one language, one navigation model, one voice, and one source for design values.

**Status:** Core web convergence shipped (Brand v2 and unified navigation landed in 1.50.0–1.51.0; remaining follow-ups tracked below). Item IDs (`EXP-…`) are tracked in [docs/roadmap/](roadmap/README.md).
**Audience:** Developers / contributors; members for behavior.
**Related:** [DESIGN.md](DESIGN.md) · [PRODUCT.md](PRODUCT.md) · [NATIVE_CLIENTS.md](NATIVE_CLIENTS.md) · [DOCS_STYLE.md](DOCS_STYLE.md)

Jump to: [Densities](#one-language-three-densities) · [Items](#roadmap-items) · [Warm-up screen](#warm-up-screen) · [Open decisions](#open-decisions)

---

## One language, three densities

| Density | Where | Feel |
|---------|-------|------|
| **Cinema** | TV clients, Watch, Live, Title, the top of Explore | Art fills the screen; one sentence; one tungsten amber action |
| **Companion** | Phone, tablet, web Explore / Library / Search / Chat / Inbox | Touch-first, art-led cards; the *why* on focus / hover / tap, not as a wall of text |
| **Workbench** | Admin | Dense and utilitarian; same Brand v2 type and amber accent |

**Brand v2 visual tokens (shipped 1.51.0):** Lights Down (`#15110e` smoked espresso room) and Lights Up (`#f2f2f1` neutral daylight booth), tungsten amber accent (`#ff843d`), sharp radii (`3/6/10 px`), and self-hosted **Big Shoulders Display**, **Instrument Sans**, **IBM Plex Mono**, and **IBM Plex Serif**.

**Explore is the default home** for every member, Youth, and guest, on every client. The top bar puts **Explore · Live · Library · Search** plus **Ask the curator**, the **Bell** (For you + Needs you), and the **Account menu** in one shared shell.

---

## Roadmap items

| ID | Item | Why | Done when | Depends on | Status |
|----|------|-----|-----------|------------|--------|
| EXP-001 | **Design tokens as source of truth** — `frontend/src/styles/01-tokens.css` Brand v2 tokens (`#15110e` / `#f2f2f1`, `#ff843d`, self-hosted typefaces); stylelint and token discipline across web and email | One edit keeps web and email coherent | Brand v2 tokens live across all web screens and email | — | done (web + email; Swift sync tracked on native lane) |
| EXP-002 | **One navigation model** — Explore · Live · Library · Search + Ask the curator + Bell + Account menu on desktop; five-item bottom bar on phone | Members stop learning a different map per device | Desktop top bar and <900 px bottom bar share one model (`primaryNav.ts`); Live shown when stations exist | EXP-001 | done |
| EXP-003 | **Explore, cinema-first** — For you **hero** (backdrop, title, one *why* sentence, Play / More), discovery shelves below, Library Pulse after discovery rails | First paint is cinema, not tools | First viewport at 1440 and 390 is art plus one sentence | EXP-001, EXP-004 | done |
| EXP-004 | **Voice pass on *why* sentences** (server) — templates in the curator's voice; quality gate refuses fragments; never "You" about household evidence (PRIV-001) | For you stops reading like debug output | Sampled For you cards have no fragments, lowercase names, or account handles | — | done |
| EXP-005 | **Member-vocabulary sweep** — no system terms (cosine, Scheduled Tasks, turnstyle, agent activity, CuratorX) on member or Youth surfaces; one assistant name (UX-006); GRO-015 | Members never see internals | Copy lint passes in CI | — | done |
| EXP-006 | **Art never looks broken** — authenticated `GET /api/library/art/{media_type}/{item_id}` serves cached posters and backdrops under the SEC-013 egress policy (`features.cached_art`) | Clients cannot show art while thumbs stay on Plex and the API strips the token | Credentialed clients load posters and backdrops from the cached route | SEC-013 | done |
| EXP-007 | **Search for watching, not managing** — owner bulk tools live in Library / Admin → Libraries; search results are art-led | Search is a primary peer on every client | Member and owner search focus on finding something to watch | EXP-002 | done |
| EXP-008 | **Live guide polish** — clean blended guide for Live Studio, Antenna, and Weather channels with now/next previews and Youth-safe rows | Guide stays readable on short slots and mixed sources | No wrapped time text at any width; Youth-skipped rows explain themselves | — | done |
| EXP-009 | **Inbox & Bell** — Updates panel behind the top-bar Bell with **For you** (inbox) and **Activity** (running jobs, sync, tasks) plus `/inbox` | Inbox stops looking like an admin queue; background work moves into the Bell | Single unread count; Activity surfaces running and recent work | EXP-002 | done |
| EXP-010 | **Chat, quieter** — full-page **Ask the curator** (`/chat`), deduplicated thread list, starter chips, persona selector, inline title cards with art and **Play / Play in…** | Chat's core is calm and legible | Full-page workspace with no legacy side-dock clutter | EXP-005 | done |
| EXP-011 | **Design gallery** (VIS-021) as a shared visual reference route screenshot-tested in both themes | Native clients match one gallery | Gallery route renders every primitive and anchor screen | EXP-001 | proposed |
| EXP-012 | **Title detail keeps navigation** without breaking the hero: transparent shell over full-bleed art | Cinema hero without trapping the member | Back and primary peers reachable on title detail at every width | EXP-002 | done |
| EXP-013 | **Explore is the default home** — server default of `default_page` is `explore` for new accounts; explicit `chat` still works | Matches native clients | New member's first sign-in lands on Explore; `default_page = chat` still lands on Chat | — | done |
| EXP-014 | **Weather boards on every web width** — six boards (right now, next 12 hours, five-day, almanac, headlines, radar) with chyron; timed channel at ≥768 px, scrolling page below 768 px; UV index and air quality stay hooks | Forecast reads clearly on TV, tablet, and phone | Clean layouts at 390, 834, and 1440; reduced motion shows latest radar frame | — | done |
| EXP-015 | **Headline controls** — owner setting under Admin → Live → Weather → Headlines, on by default; Youth hides headlines unless allowed; local headlines use place news search | Members can turn news off; Youth stays protected | Off stops fetches and hides headlines; local headlines stay place search | EXP-014 | done |
| EXP-016 | **Poster depth on the web** — unified Poster component with rim light, two-layer shadow, bottom scrim, reduced-motion-aware lift, and deterministic placeholders | Shelves have light and edge; missing art never looks flat | Used across Explore, Library, Title, and Live shelves | EXP-006 | done |
| EXP-017 | **Optional owner RSS for local weather headlines** — optional owner-supplied feeds instead of the default place search; any new host documented in PRIVACY.md first | Owners who want a local paper or station feed can add one | Owner can save feed URLs; empty list keeps today's search | EXP-015 | proposed |
| EXP-018 | **Warm-up screen** — versioned lines file (`GET /api/playback/warmup-lines`), session `step` names, owner humor setting, and web warm-up screen (`warmup_screen: 1`). See [Warm-up screen](#warm-up-screen) | The wait before the first frame tells the truth and feels intentional | Shipped on web and server (`warmup_screen: 1`) | ENG-015 | done |
| EXP-019 | **Installable web app** — manifest, app-shell service worker (never caches API responses, art, or media), install prompt, media keys, and player shortcuts | Browser households get a standalone window and media keys | Shipped; opens on Explore; push notifications wait on NAT-006 | — | done |
| EXP-020 | **Holiday & seasonal shelves** — scored candidates, theme, roles, grounded notes, owner preview, Admin → Holidays & seasons, and optional Holiday Live channel blocks (`holiday_shelves`) | Seasonal shelves have a theme and owner control | Shipped; Youth responses omit After bedtime | — | done |
| EXP-021 | **Reasons people can believe** — ranked link builder (series/collection, director/writer, top-billed cast, member behavior, era/genre/tone, curated theme); raw plot n-grams never become sentences | Recommendations name a real connection or say nothing | Shipped across For you, inbox, nudges, and newsletters | EXP-004 | done |
| EXP-022 | **Weekly household letter** — HTML + plain-text email in Lights Down with inline CID posters (no remote fetch on open, no tracking pixel), member-scoped history/ceiling/persona, and owner test send | Safe to open anywhere and tailored to each member | Shipped (`GET/PUT /api/admin/weekly-letter`, `POST /api/admin/weekly-letter/send`) | EXP-021 | done |
| EXP-023 | **Where to watch** — TMDB watch providers for the household's region, cached ~1 day, household services first, JustWatch attribution, local service tags only (no linked streaming accounts), Youth ceiling respected | Titles outside the library show where they stream | Owner picks services; unowned titles show provider offers with attribution; proposed capability `where_to_watch` | — | accepted |
| EXP-024 | **Optional Trakt history** — owner-enabled Trakt API import (not streaming-account sign-in) | Optional outside watch history without scraping | *Proposed.* Not started | EXP-023 | proposed |

**Client contract.** `EXP-021` improves the reason sentences the server already returns. Proposed capability `where_to_watch` will ship with `EXP-023`: the payload names the household's services first, the offer (`stream`, `rent`, or `buy`), the server's link, and JustWatch attribution; clients do not fabricate deep links. See `docs/roadmap/outbox/2026-11-26-EXP-023-where-to-watch.md`.

**Privacy.** `EXP-023` looks up TMDB IDs the server already has and never sends a member's watch history to TMDB; service tags stay on the household server. `EXP-022` embeds posters as inline CID attachments so opening the email never fetches from your server and carries no tracking pixel.

---

## Warm-up screen

Shipped on server and web (`capabilities.warmup_screen` is `1`). Other clients use [the outbox handoff](roadmap/outbox/2026-11-22-EXP-018-apple.md).

**Why.** The wait before the first frame is real work: waking disks, probing, remuxing, encoding audio, preparing captions, or falling back to Plex. A screen that shows the title's art, tells the truth about the current step, and offers one dry line makes that wait part of the show.

**How it works today:**

- `GET /api/playback/warmup-lines` returns a versioned document (`version: 1`) with a general pool and a pool per playback `step` (`waking_disk`, `probing`, `remuxing`, `encoding_audio`, `preparing_captions`, `falling_back`, `waiting_on_plex`, `buffering`).
- Owners can set Warm-up humor to **On** (default), **Dry** (status line only, art kept), or **Off** (minimal indicator on the art). Lines stay appropriate for Youth; errors are never jokes; lines do not repeat in a session.
- On the web, a start taking longer than ~0.8 s shows the title's art, a step line, and an honest live status region (joke lines are hidden from assistive tech; reduced motion disables drift/flicker). Failover moves smoothly to `falling_back` without flashing an error. After ~45 s with no first frame, jokes stop and the screen offers **Keep waiting**, **Try again**, and **Back** with the reason.
- On Live, brief tuning static appears first; if tuning takes longer than ~1.5 s, the warm-up screen takes over with the program's or channel's art.

**Honest limits.** Warm-up does not make a slow disk spin up faster. Copy is static and no external host is contacted.

---

## Open decisions

- `EXP-011` (design gallery), `EXP-017` (optional owner RSS for weather headlines), `EXP-023` (Where to watch), and `EXP-024` (optional Trakt history) remain proposed/accepted and are not yet shipped.
- UV index and air quality on Weather boards remain hooks until requested.

## See also

- [DESIGN.md](DESIGN.md) — Brand v2 tokens, typography, and screen anatomy
- [WEB_UI.md](WEB_UI.md) — current web screens and routes
- Carry-forward triage of 2026-11-01 review rows: [roadmap/accepted/2026-11-19-review-carryforward-triage.md](roadmap/accepted/2026-11-19-review-carryforward-triage.md)
