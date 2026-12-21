# Product map

Living product truth for Projectionist — positioning, surface map, SWOT, sequenced priorities, and parked non-goals. Baseline tip: **1.59.0** (Brand v2 web shell, Live Studio, Live Antenna, Courses, and Native Play with decode-error failover, beside-original copies, and next-episode pre-warm).

Related: [HELP.md](HELP.md) · [MEDIA_INTELLIGENCE.md](MEDIA_INTELLIGENCE.md) · [DELIGHT-WISHLIST.md](DELIGHT-WISHLIST.md) · [RELEASE.md](RELEASE.md) · [README](../README.md) · [roadmap board](roadmap/README.md) · [EXPERIENCE.md](EXPERIENCE.md)

---

## Positioning

**Cinema intelligence for your personal archive** — local-first companion between Plex and *arr. Not another Plex skin.

Runtime watch surfaces: **library Play** (`/watch`, served by Native Play's fallback chain or Plex HLS) and **Live** (`/live`, blending Live Studio household stations, Live Antenna tuners, and the Weather Channel). Projectionist does not attach a virtual tuner to Plex DVR; Live Studio schedules household stations in-app and Live Antenna reads real HDHomeRun, Tvheadend, and M3U tuners directly.

**Version truth:** Production LAN `http://<host>:8788` is prod version / health / admin UI. `https://<public-hostname>` is member-facing CDN/proxy — **not** version truth. Interactive UI QA is `:8792` only. Never stop the `:8790` app or prod `:8788` for QA. See [HOST.md](ops/HOST.md).

---

## Surface map

| Surface | Role |
|---------|------|
| **Explore** (`/explore`) | Default home: For you first, rails, arrivals, language landings, Related titles (`/explore/related`), Tags (`/explore/tags`) |
| **Live** (`/live`) | Blended guide for Live Studio household stations, Live Antenna tuners, and the Weather Channel (`/live/watch`) |
| **Library** (`/library`) | Five-tab hub: Browse, My list, Shelves, Collections (including owner-published Courses), and Saved |
| **Search** (`/search`) | Filtered movie, show, and person search across the archive |
| **Ask the curator** (`/chat`) | Library-grounded curator with persona switching, repository + private memory, and confirm-gated *arr / Seerr writes |
| **Play** (`/watch/{ratingKey}`) | Full-viewport theater player with Native Play (direct / remux / audio / bounded 1080p transcode → Plex fallback), warm-up screen, shrink / pop-out / PiP, and Phone Remote (`/remote`) |
| **Bell** (`For you` + `Activity`) | Top-bar notifications inbox (recommendations, arrivals, Live specials, access requests) plus background job and pending-action activity |
| **Settings** (`/settings/*`) | Personal preferences grouped under **You**, **Lists**, **Devices** (paired companions), and **Privacy** |
| **Admin** (`/admin/*`) | Owner hub grouped under **Overview**, **Setup** (`Connections`, `Libraries`), **Household** (`Members`, `Messages`, `Playback`, `Access`, `Youth`), **Experience** (`Live` [Studio + Antenna], `Lobby`, `Holidays & seasons`, `Seerr`), **Health** (`Tasks`, `Health`, `Library knowledge`, `Logs`), and **Advanced** (`Persona`, `Mail`, `Newsletters`, `Advanced`) |
| **Year in Review** (`/year-in-review`) | Six-card household annual retrospective |
| **Lobby Theater** (`:8791`) | LAN-only kiosk lightbox (enabled when the household relies on it) |
| **Booth Notes & Class / Study** (*planned*) | Time-coded commentary and study tracks during playback — see [TRACKS.md](TRACKS.md) |

---

## SWOT (short)

| | |
|--|--|
| **Strengths** | Honest why + local index; Brand v2 Explore-first shell; Native Play fallback chain; Live Studio + Live Antenna; Courses & Year in Review; Hub-first Unraid |
| **Weaknesses** | Named kinship still catching up on newly added libraries; Vite 8 parked; Jellyfin media source and image-caption OCR still ahead |
| **Opportunities** | Native Apple TV / iPhone / iPad clients against the published capability contract; owner operability (Doctor, guided remote access, passkeys/app door) |
| **Threats** | Plex / Seerr absorbing discovery; couch playback friction → "just use Plex" |

---

## Already shipped (do not reopen)

| Item | Note |
|------|------|
| Media intelligence R1–R4 & Explore For you | 1.37.54–59 |
| Admin UX redesign & Year in Review (all 6 cards) | 1.40.0, 1.49.1 |
| Unified UI launch & Brand v2 (`tokens-v2`, Explore-first shell, Bell menu, Watch theater, Weather Channel) | 1.49.0–1.51.0 |
| Live Antenna (shared tuner hub, blended guide, PSIP sweep, Schedules Direct / XMLTV / HDHomeRun / Tvheadend / M3U, tuner health & failover) | 1.52.0–1.53.0 |
| Courses & Watch parity | 1.54.0 |
| Live Studio phases 0–4 (schedule engine, Channel Studio, Curator programming, station IDs, mid-programme breaks, Pillow auto logos, viewing insights) | 1.54.0–1.57.0 |
| Native Play phases 0–1 (`play_events` telemetry card, fallback chain `copy → file → 1080p transcode → plex`, session routes, failover) | 1.55.0, 1.58.2 |

---

## Sequenced priorities

**Media-engine & native-client era** (source of truth: [roadmap board](roadmap/README.md)):

1. **Native Play hardening & next tiers** — collect real-household telemetry, image-caption OCR (`ENG-005`), pre-optimized copies (`ENG-014`), Jellyfin media source (`ENG-010`).
2. **Container hardening, identity & two doors** — `SEC-035`, `SEC-028`–`SEC-034` (passkeys/TOTP, linked accounts), `SEC-036` (app door `:8789`).
3. **Owner operability & community launch** — `PRD-026`–`PRD-028` (five-minute setup, Doctor, guided remote access).
4. **Timeline & Tracks** — scene detection and time-coded commentary/study tracks (`TML-003`+, `TRK-*`).

Living sequencing is the [roadmap board](roadmap/README.md).

---

## Live Studio and Live Antenna

Live blends two native sources plus the **Weather Channel** inside `/live`:

- **Live Studio** schedules household stations from your library with heuristic craft, per-channel Curator programming, station IDs, per-channel filler, mid-programme breaks, auto-rendered logos, and viewing insights (Admin → Live).
- **Live Antenna** reads real HDHomeRun, Tvheadend, and M3U tuners through a shared stream hub with PSIP and guide-provider schedules (Admin → Live → Antenna).

**Still parked:** attaching a virtual tuner or XMLTV server to Plex DVR — see *Parked / sunset* below.

## Community launch

The public community launch is still last and still has no date. Jellyfin (ENG-010) still comes before that launch. These three items are the start of the track. They follow container hardening (SEC-035) and the two doors (SEC-036). They are accepted and not this run.

| ID | Item | Why | Done when | Depends on | Status |
|----|------|-----|-----------|------------|--------|
| PRD-026 | **First-run setup and the install paths.** The wizard creates the owner with a passkey or a password plus TOTP, connects Plex, proposes a read-only path map from one probe per library, and can record a remote-access choice. It then invites the first member and offers a QR for a device. `docs/INSTALL.md` is the five-minute path for the Unraid template and for compose. After an update, the app can point at the release notes | A new household should reach a playing phone without a scavenger hunt | On a lab container, the wizard, a QR, and the Tailscale or Cloudflare walkthrough are enough to get a member's phone playing | SEC-030, SEC-031, SEC-035, SEC-036 | accepted |
| PRD-027 | **Doctor, the owner console, and a member report.** One check registry runs on demand, after an update, and daily. Each check has a plain explanation, fix steps, and a docs link. The first checks cover a settings file the app user cannot write, database integrity, disk space, Plex, the path map, ffmpeg, the clock, both doors, the exposure card, an available update, and mail. Admin → Household health shows the results. A red check banners the owner at sign-in and writes an inbox letter. A member can send a diagnostic report to that inbox with the device, the app version, the checks, and the error codes, and without viewing data | The product should name the broken thing and the fix | A root-owned settings file, a broken path map, an HTTP-only away address, and a missing owner second factor each produce the right sentence. The banner and the letter fire. A member's report arrives | SEC-035, SEC-036 | accepted |
| PRD-028 | **Guided remote access.** In-app walkthroughs sit beside `docs/REMOTE-ACCESS.md`: Tailscale or a VPN, Cloudflare Tunnel plus Access, a reverse proxy with forward-auth, and port forwarding. An optional Cloudflare assistant shows a plan from a pasted token and applies it only after the owner confirms. The token is not stored unless the owner opts in. Every change keeps an undo list. The assistant defaults to off. A household device on a cellular network can test `away` and `app_away` and report reachability and TLS back to Doctor | The safe path should be the one the wizard walks, and a token should not be stored by surprise | The assistant shows a plan against a mock API and applies nothing without confirmation. A phone test records a result for each address | SEC-036, PRD-027 | accepted |

**Client contract.** *Proposed* capability `doctor` ships with PRD-027. Owners can read the summary. A member report is a post with no viewing data. The platform handoff is `docs/roadmap/outbox/2026-11-26-PRD-027-support.md`. This file does not specify a client screen.

**Privacy.** Doctor checks and member reports stay on the household server. A report has no titles and no play history. The Cloudflare token is used for the confirmed session and is stored only when the owner opts in.

## Parked / sunset (near-term non-goals)

- Projectionist-managed Plex DVR virtual-tuner / XMLTV attach or tuner rebuild
- External virtual-tuner Docker orchestration or third-party daypart/chaos OpenAPI wrappers
- Newspaper EPG / re-run starter pack for external virtual tuners
- Gift queue, trust diary, Admin House seasonal veto
- Postgres / Redis; scraped or deep-linked "on Netflix" availability. Household streaming availability is EXP-023 (TMDB watch providers, JustWatch attribution, the server's own link). It is not a scraped deep link
- Vite 8 major until intentionally unparked (React Router 7 is already shipped)
- Lobby campaign polish unless the house relies on `:8791`
- Cookie rename Breaking minor; Database god-growth

Living sequencing lives here and in [roadmap/README.md](roadmap/README.md).
