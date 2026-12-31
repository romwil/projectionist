# Projectionist

[![License: AGPL-3.0-only](https://img.shields.io/badge/License-AGPL--3.0--only-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Docker Hub](https://img.shields.io/badge/docker-romwil%2Fprojectionist-2496ED?logo=docker&logoColor=white)](https://hub.docker.com/r/romwil/projectionist)
[![Version](https://img.shields.io/badge/version-1.59.22-green.svg)](CHANGELOG.md)

**Projectionist is a private movie-and-TV companion for your Plex household: ask for something to watch, browse your library by mood and connection, watch in-app or on household live stations, and keep everyone's picks their own.**

Open source and self-hosted: local-first, no phone-home, with taste modeling, in-app playback, Live Studio and antenna channels, MCP access, and Owner, Member, and Youth accounts for one household.

It sits beside Plex and your *arr stack: browse Explore rails, ask a library-grounded curator, watch movies, episodes, and live channels in the browser, rate what you saw, and add titles to Radarr or Sonarr only after you confirm. Bring your own LLM (cloud or local). Built for Unraid and Docker.

---

## Overview

Ordinary recommenders blend everything a household watches into one noisy profile. Projectionist keeps every member's taste, watch history, chats, and lists separate — and your LLM never bulk-exports your collection. It issues targeted tool calls against a local SQLite index of structured credits, motifs, and layered plot text. Your Plex token, media files, and viewing history stay on your own hardware.

> The curator runs focused queries against a fast, predictable local index — low cost, explainable reasons, and your Plex server stays private.

---

## Architecture

```
                        ┌────────────────────────────────────┐
                        │       Projectionist UI / MCP       │
                        │      (Owner · Member · Youth)      │
                        └─────────────────┬──────────────────┘
                                          │
         ┌────────────────┬───────────────┼───────────────┬────────────────┐
         ▼                ▼               ▼               ▼                ▼
   ┌───────────┐   ┌────────────┐  ┌────────────┐  ┌─────────────┐  ┌────────────┐
   │  Chat /   │   │  Explore / │  │  Playback  │  │ Live Studio │  │  Dual-key  │
   │  Curator  │   │  Library / │  │  Engine &  │  │  & Antenna  │  │  MCP tools │
   │           │   │  Courses   │  │ Native Play│  │  Tuner Hub  │  │            │
   └─────┬─────┘   └──────┬─────┘  └──────┬─────┘  └──────┬──────┘  └──────┬─────┘
         │                │               │               │                │
         └────────────────┴───────────────┼───────────────┴────────────────┘
                                          ▼
                             ┌────────────────────────┐
                             │   Local SQLite index   │
                             │  + optional vec ANN    │
                             └────────────┬───────────┘
                                          │
         ┌────────────────┬───────────────┼───────────────┬────────────────┐
         ▼                ▼               ▼               ▼                ▼
   ┌───────────┐   ┌────────────┐  ┌────────────┐  ┌─────────────┐  ┌────────────┐
   │   Plex    │   │   Media    │  │ HDHomeRun  │  │  Radarr /   │  │  BYO LLM   │
   │  library  │   │   files    │  │ Tvheadend  │  │  Sonarr /   │  │  endpoint  │
   │           │   │ (optional) │  │ (optional) │  │   Seerr     │  │ (optional) │
   └───────────┘   └────────────┘  └────────────┘  └─────────────┘  └────────────┘
```

Core principles: **sync vs idle trickle**, **materialized similarity**, **honest provenance**, and **homelab SQLite constraints**. Dual MCP keys (privacy / full) let you share read-only library access externally while keeping *arr mutations behind a separate trust boundary. See [MCP.md](docs/MCP.md), [ARCHITECTURE.md](docs/ARCHITECTURE.md), and [PLAYBACK_ENGINE.md](docs/PLAYBACK_ENGINE.md).

---

## Key capabilities

- **Explore, Search, and Chat** — Lights Down and Lights Up themes; `/explore` home with **For you** first (named household connections, seasonal holiday shelves, and tags); title detail with trailer, Watch on Plex, and **More Like This**; library-grounded **Chat** with explainable "why this?" reasons and **Ask the curator** available across the app
- **Library Play & Native Play** — in-app `/watch` for movies and episodes powered by Projectionist's playback engine (remux and transcode with automatic Plex fallback) plus opt-in **Native Play** (`features.native_play`: single HLS session across file, copy, and Plex backends with automatic failover); Skip intro and credits markers, Up Next countdown, audio and subtitle track switching, subtitle style and timing controls, quality ladder, scrubber preview thumbnails, shrink / pop-out, hold-to-2x, and phone remote (`/remote`) ([PLAYBACK_ENGINE.md](docs/PLAYBACK_ENGINE.md))
- **Live Channels (Live Studio & Live Antenna)** — household stations built from your library (`/live` Guide, Watch, Weather Channel, pop-out) crafted in **Admin → Live**. Turn on **Live Studio** (`features.live_studio`) for the five-tab Channel Studio (Board, Pool, Schedule, Programme, Look & health) with Curator-drafted channels, station IDs, per-channel filler, mid-programme breaks, server-rendered PNG logos, per-member visibility, and Viewing insights. Turn on **Live Antenna** (`features.live_ota_enabled`) to add HDHomeRun or Tvheadend over-the-air tuners with a shared tuner hub, blended guide (Schedules Direct, HDHomeRun, XMLTV, PSIP), Youth rating gates, and failover ([LIVE_OTA_DRIVERS.md](docs/LIVE_OTA_DRIVERS.md))
- **Courses & Lists** — personal and shared lists (`/lists`) plus **Courses** with ordered modules, Markdown study notes, progress tracking, and curator syllabus tools
- **Bell menu & arrivals** — unified notification bell (**For you** and **Needs you**, with running work as one quiet line) backed by Plex webhooks, WebSocket events, polling, and Sonarr/Radarr imports; new-episode cards, peer recommendations, and explicit confirmation before adding titles to Radarr, Sonarr, or Seerr
- **Ratings, watchlists & Year in review** — 1–5 star reviews (optional Plex sync), whole-season and episode watch-state controls, Plex Discover watchlist pull, badges on **Settings → Profile**, and a six-card household Year in review
- **Lobby Theater** — open-LAN kiosk lightbox on a dedicated port (`8791` by default): live **now playing** from Plex sessions, idle poster carousel from your library (`?feed=recently_added`, `recently_released`, or `trending`; aliases: `recently-added`, `recent-releases`, `popular`), and Weather Channel wall mode (**Admin → Lobby**)
- **Named kinship & owner console** — library composition charts, health gauges, multi-select purge, named kinship coverage (`with_explainable_neighbors_pct`), durable jobs that survive restarts, idle curation trickle, and daily on-box backups
- **Privacy-first MCP** — dual trust-plane keys over the same local index ([MCP.md](docs/MCP.md))
- **Household accounts & BYO LLM** — optional multi-user with Owner, Member, and Youth roles; **Sign in with Plex** (PIN), local password, and/or OIDC; OpenAI, Anthropic, Ollama, or any OpenAI-compatible endpoint with streaming replies
- **Unraid-ready** — `romwil/projectionist:latest`, multi-arch (`amd64` + `arm64`), single `/config` volume, non-root container

Projectionist complements disk tools like [Reclaimspace](https://github.com/romwil/reclaimspace): Reclaimspace quarantines duplicate files; Projectionist helps you decide *what* deserves the space.

---

## Quick start

### Docker Hub (recommended)

```bash
docker pull romwil/projectionist:latest
docker run -d --name projectionist \
  -p 8788:8788 \
  -e PROJECTIONIST_SESSION_SECRET="$(openssl rand -hex 32)" \
  -e PROJECTIONIST_OWNER_PASSWORD='choose-a-long-passcode' \
  -v /path/to/projectionist/config:/config \
  romwil/projectionist:latest
```

Open **http://localhost:8788**, unlock the setup lock with `PROJECTIONIST_OWNER_PASSWORD`, and complete the setup wizard (**Environment → Connections → Owner**).

### Docker Compose

```yaml
services:
  projectionist:
    image: romwil/projectionist:latest
    ports:
      - "8788:8788"
    volumes:
      - ./config:/config
    environment:
      - PROJECTIONIST_SESSION_SECRET=change-me
      - PROJECTIONIST_OWNER_PASSWORD=choose-a-long-passcode
    restart: unless-stopped
```

Or from a clone:

```bash
git clone https://github.com/romwil/projectionist.git
cd projectionist
cp .env.example .env
./scripts/docker-dep-manifests.sh
docker compose up -d --build
```

### Local development

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[web]"
cd frontend && npm install && npm run build && cd ..
DATA_DIR=./config python -m projectionist.web
```

### Windows (PowerShell)

WSL/bash is not required. One-shot setup: `.\scripts\setup-dev.ps1`. Or from the repo root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[web]"
cd frontend; npm install; npm run build; cd ..
$env:DATA_DIR = ".\config"
python -m projectionist.web
```

Or: `.\scripts\dev-server.ps1` (builds the frontend if needed; default **http://127.0.0.1:8788**).

**Python:** Prefer python.org 3.12 (not Microsoft Store). Per-user install:

```powershell
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
Remove-Item -Recurse -Force .venv -ErrorAction SilentlyContinue
.\scripts\setup-dev.ps1
```

**E2E (mocked Playwright, port 8799):** `.\scripts\run-e2e.ps1` or `npm run test:e2e`. Playwright starts the app via `node scripts/start-e2e-server.mjs` (not bash). Avoid using **8788** for e2e if that port is an SSH tunnel to production.

---

## Docker Hub / Unraid

Published multi-arch images (**amd64 + arm64**):

| Tag | Use |
|-----|-----|
| [`romwil/projectionist:latest`](https://hub.docker.com/r/romwil/projectionist) | Everyday Unraid / Compose (CA template default) |
| [`romwil/projectionist:<MAJOR.MINOR>`](https://hub.docker.com/r/romwil/projectionist) | Track a minor line |
| [`romwil/projectionist:<X.Y.Z>`](https://hub.docker.com/r/romwil/projectionist) | Pin an exact release (see [CHANGELOG.md](CHANGELOG.md)) |

**Unraid:** search for "Projectionist" in Community Applications. If it isn't listed, [add the template by hand](docs/wiki/Unraid.md#install-from-template):

| Setting | Value |
|---------|-------|
| Repository | `romwil/projectionist:latest` |
| Port | `8788` |
| Config path (existing installs) | `/mnt/user/appdata/curatorx/config` → `/config` |
| Config path (new installs) | `/mnt/user/appdata/projectionist/config` → `/config` is fine |

Existing Unraid installs should keep `/mnt/user/appdata/curatorx*` — those host paths are stable. New installs may use `…/projectionist`.

Full steps: [Wiki → Unraid](docs/wiki/Unraid.md) · [Docker guide](docs/DOCKER.md)

---

## Configuration

Settings live in `{DATA_DIR}/settings.json` (Docker: `/config/settings.json`). Environment variables from `.env` seed first-run values.

**Config is for connecting services:** Plex server URL + **server token** (library sync), movie/TV libraries, TMDB, your LLM, and optionally Radarr/Sonarr. That server token is not the household login path.

### Environment variables (branded prefix)

Prefer `PROJECTIONIST_*` only. Legacy `CURATORX_*` env names are no longer read as of **1.34.0** — rename keys before upgrading.

| Variable | Purpose |
|----------|---------|
| `PROJECTIONIST_OWNER_PASSWORD` | Setup lock passcode for a fresh install |
| `PROJECTIONIST_SESSION_SECRET` | Session signing secret |
| `PROJECTIONIST_WEBHOOK_SECRET` | Shared secret for inbound webhooks |
| `PROJECTIONIST_MCP_*` | MCP mode / API keys (see [MCP.md](docs/MCP.md)) |
| `PROJECTIONIST_LOG_LEVEL` | Logging verbosity |
| `PROJECTIONIST_LOG_FILE` | Optional override for the durable app log (default `{DATA_DIR}/logs/projectionist.log`; Unraid: `/config/logs/projectionist.log`) |
| `DATA_DIR` | Config + SQLite directory (unchanged; not brand-prefixed) |

See [CONFIGURATION.md](docs/CONFIGURATION.md) and [Wiki → Configuration](docs/wiki/Configuration.md) for the full matrix.

---

## Privacy & no phone-home

**No phone-home.** Activity (chat turn counts, plays started here) is counted on your server, kept 90 days, and never sent anywhere. No cloud account is required. See [PRIVACY.md](docs/PRIVACY.md) (also the in-app **`/privacy`** page) for what is stored, what household members vs owners see, and what MCP / the LLM receive. Operators: [SECURITY.md](docs/SECURITY.md).

---

## Optional household features

Default install is **single-owner** — no login screen. Household, Live, and Native Play features are opt-in:

| Flag | Default | Effect |
|------|---------|--------|
| `features.multi_user_enabled` | `false` | Login + session cookies; Owner, Member, and Youth partitioning |
| `features.seerr_enabled` | `false` | Seerr discovery and request path for members |
| `features.live_channels_enabled` | `false` | Household Live channels at `/live` from your library lineup (**Admin → Live**) |
| `features.live_studio` | `false` | Channel Studio (Board, Pool, Schedule, Programme, Look & health) with Curator programming, station IDs, breaks, and Viewing insights |
| `features.live_ota_enabled` | `false` | Live Antenna over-the-air tuners (HDHomeRun / Tvheadend) blended into `/live` (**Admin → Live → Antenna**) |
| `features.native_play` | `false` | Unified Native Play HLS sessions across file, copy, and Plex backends with automatic failover |

Auth methods are opt-in: **Sign in with Plex** (PIN), **local password** (owner registration), and/or **OIDC** (Authelia, Authentik, Keycloak, etc.). The login page shows whatever is configured (`auth_methods` from `GET /api/features`).

Details: [Wiki → Multi-User](docs/wiki/Multi-User.md) · [Wiki → Seerr](docs/wiki/Seerr.md) · [CONFIGURATION.md](docs/CONFIGURATION.md)

---

## Documentation & wiki

| Doc | Description |
|-----|-------------|
| **[Wiki home](docs/wiki/Home.md)** | In-repo wiki index |
| [About](docs/ABOUT.md) | What Projectionist is, what it isn't, and how it fits a household |
| [Help](docs/HELP.md) | In-app Help source (`/help`); role-aware product guide |
| [Onboarding](docs/ONBOARDING.md) | First-run checklist |
| [FAQ](docs/FAQ.md) | Common questions |
| [Web UI](docs/WEB_UI.md) | Workspace layout, navigation, and routes |
| [Privacy](docs/PRIVACY.md) | Data use (household + owner); in-app `/privacy` |
| [Security](docs/SECURITY.md) | Threat model and findings checklist |
| [Penetration tests](docs/security/pentests/README.md) | Repeatable Protocol v1.0 + harness |
| [Product map](docs/PRODUCT.md) | Positioning, surface map, SWOT, and sequenced priorities |
| [Roadmap board](docs/roadmap/README.md) | Media-engine era + experience convergence items |
| [Experience](docs/EXPERIENCE.md) | Brand v2 and one design language across web and native clients |
| [Playback engine](docs/PLAYBACK_ENGINE.md) | Household playback engine and Native Play (ENG) |
| [Live Studio API](docs/LIVE_STUDIO_API.md) | Live Studio API contract and capabilities for clients |
| [Live Antenna drivers](docs/LIVE_OTA_DRIVERS.md) | HDHomeRun and Tvheadend tuner driver setup and diagnostics |
| [Shared sessions](docs/SHARED_SESSIONS.md) | Rooms, guests, second-screen (SES) |
| [Timeline](docs/TIMELINE.md) | Time-coded title knowledge (TML) |
| [Tracks](docs/TRACKS.md) | Moments, Booth Notes, Class / Study (TRK) |
| [Native clients](docs/NATIVE_CLIENTS.md) | Device pairing, capabilities, API contract (NAT) |
| [Curator knowledge](docs/CURATOR_KNOWLEDGE.md) | Library knowledge depth, motifs, idle curation |
| [Media intelligence](docs/MEDIA_INTELLIGENCE.md) | How Projectionist indexes, understands, and connects a library |
| [Architecture](docs/ARCHITECTURE.md) | System context and data flows |
| [Design](docs/DESIGN.md) | UX principles and agent tools |
| [Data model](docs/DATA_MODEL.md) | SQLite schema |
| [MCP](docs/MCP.md) | Dual-mode MCP keys, schemas, and tools |
| [Configuration](docs/CONFIGURATION.md) | Env vars and settings |
| [Docker / Unraid](docs/DOCKER.md) | Container deployment |
| [Release runbook](docs/RELEASE.md) | Version bump, CHANGELOG, GitHub release, multi-arch Docker Hub |
| [Delight wishlist](docs/DELIGHT-WISHLIST.md) | Delight roadmap for human and MCP personas (Phases 1–6 in Archive) |
| [Tech debt](docs/TECH-DEBT.md) | Tracked engineering debt and architecture follow-ups |
| [Documentation style](docs/DOCS_STYLE.md) | The durable docs standard (warm + E-E-A-T, worked examples, runnable snippets) |
| [Testing (e2e / CA)](docs/TESTING.md) | Playwright and CA release checklist |
| [Value-based testing](TESTING.md) | How to write logic-level backend tests |
| [Feature testing blueprint](docs/superpowers/specs/2026-07-29-feature-testing-environment-blueprint.md) | CI + QA sidecar + Interactive UI QA + pentest layers |
| [Cursor QA environment design](docs/superpowers/specs/2026-07-29-cursor-qa-environment-design.md) | Product-agnostic extract for other Cursor projects |
| [Changelog](CHANGELOG.md) | Release notes |

---

## Testing

```bash
# Backend
.venv/bin/python -m pytest

# Frontend unit
cd frontend && npm run test:unit

# Mocked Playwright (no live Plex/LLM required)
npm run test:e2e
```

CA-focused suites and live optional gates: [TESTING.md](docs/TESTING.md). Full-stack layers (value tests, mocked e2e, maintainer QA, red-hat pentest): [Feature testing environment blueprint](docs/superpowers/specs/2026-07-29-feature-testing-environment-blueprint.md).

---

## Contributing

1. Fork [romwil/projectionist](https://github.com/romwil/projectionist)
2. Create a feature branch: `git checkout -b feat/your-idea`
3. Install: `pip install -e ".[web]"` and `cd frontend && npm install`
4. Run the unit suites above, then open a PR with a clear description and test plan

**Docs gate:** user-facing changes update the relevant guide **and** add a benefit-led CHANGELOG `### Highlights` entry, meeting [docs/DOCS_STYLE.md](docs/DOCS_STYLE.md). Documentation is a first-class deliverable, checked in every PR.

No CLA. Inbound contributions use the same AGPL-3.0-only license.

Open [issues](https://github.com/romwil/projectionist/issues) for ideas and bugs.

---

## License

Projectionist is licensed under the **GNU Affero General Public License v3.0 only** (`AGPL-3.0-only`). See [LICENSE](LICENSE).

Household, Unraid Community Applications, and Docker Hub installs stay a free self-host app. If you run a modified copy as a network service, you must offer the corresponding source to its users.

Releases **through 1.36.2** — including already-shipped Hub tags — remain MIT. This change applies to new code and future releases.

The name **Projectionist** and the logo are not a grant to call forks “Projectionist.”
