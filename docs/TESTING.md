# End-to-end UI testing

Projectionist uses [Playwright](https://playwright.dev/) for browser tests against the full stack (FastAPI + built React SPA).

For **value-based backend unit tests** (assert exact tool/SQL results, not just response shape), see the root [TESTING.md](../TESTING.md).

Full-stack testing environment blueprint (CI + QA sidecar + Interactive UI QA + red-hat pentest protocol): [Feature testing environment blueprint](superpowers/specs/2026-07-29-feature-testing-environment-blueprint.md). Product-agnostic extract for other Cursor projects: [Cursor QA environment design](superpowers/specs/2026-07-29-cursor-qa-environment-design.md).

## CA release checklist

> **Docs gate:** every user-facing change updates the relevant guide **and** adds a benefit-led `### Highlights` entry to `CHANGELOG.md`, meeting [DOCS_STYLE.md](DOCS_STYLE.md). Docs are a first-class deliverable, checked in every PR.

For the full maintainer/agent ship path (version bump, GitHub release, Docker Hub), see **[RELEASE.md](RELEASE.md)**. The table below is the CA test gate that feeds that runbook.

Run these layers before tagging a Community Applications release. Default CI and local discover paths need **no** live Plex / Radarr / Sonarr / Seerr / LLM secrets.

| Layer | Command | Secrets? |
|-------|---------|----------|
| Backend unit + CA edge | `.venv/bin/python -m unittest discover -s tests -v` (or `pytest tests/ -v`) | No |
| Explore / neighbors value suite | `pytest tests/test_explore_wave3.py tests/test_title_neighbors_api.py -v` | No |
| Focused CA suite | `.venv/bin/python -m unittest tests.test_ca_release -v` | No |
| Frontend unit | `cd frontend && npm run test:unit` (includes theme prefs + matchScore) | No |
| Mocked Playwright | `npm run test:e2e` | No |
| Release page-speed budgets | `npm run test:release-perf` (before Hub; see [RELEASE.md](RELEASE.md)) | No |
| Security pentest checklist (optional) | `python3 scripts/security/pentest/run-checklist.py` | No |
| Live service ping (optional) | `PROJECTIONIST_LIVE_INTEGRATION=1 …` (below) | Yes |
| Live stack Playwright (optional) | `npm run test:e2e:live-stack` | Running server |

### Still impossible without a real Plex account / OAuth

Even with live flags and API keys, these flows stay out of automated CA gates:

- Full **Plex OAuth PIN** browser sign-in (tv.plex.tv pin dance) — e2e uses mocked `POST /api/auth/plex` + pasted token UI instead
- Writing real library ratings / collections against a production Plex (unit tests mock the client)
- End-to-end LLM chat quality (chat e2e echoes mocked `/api/chat`)
- Seerr member request path with a linked Plex user identity from a live OAuth session

## CA / release unit tests

Before Community Applications release, run the non-e2e suites (no live Plex/LLM required):

```bash
# Backend (from repo root, with venv activated or via .venv)
.venv/bin/python -m unittest discover -s tests -v

# Frontend unit tests
cd frontend && npm run test:unit
```

Optional focused CA edge suite:

```bash
.venv/bin/python -m unittest tests.test_ca_release -v
```

These cover auth-disabled bootstrap, empty library stats/sync start, optional_int float ratings,
message feedback/reviews/webhooks error paths, Seerr/multi-user-off API safety, and arr confirm
friendly errors.

### API authz regression (multi-user) — `tests/test_api_authz.py`

Regression suite for multi-user API enforcement (`tests/test_api_authz.py`). When
`features.multi_user_enabled` is **on**, unauthenticated clients must not hit the control plane.

| Expectation | Request (no session cookie) | Expected |
|-------------|----------------------------|----------|
| Settings read gated | `GET /api/settings` | **401** |
| Settings write gated | `PUT /api/settings` | **401** |
| Chat gated | `POST /api/chat` | **401** |
| Action confirm gated | `POST /api/actions/confirm` | **401** |
| Allowlist still public | Exhaustive handshake in [SECURITY.md](SECURITY.md) (`PUBLIC_HANDSHAKE_EXACT`: health, features, curators, access-requests, invite validate/redeem, local login, Plex PIN + poll, Plex login, OIDC, logout, mail unsubscribe, Apple TV pair issue/rotate + pending poll, browser device-code issue + poll). Engine playback and Live Antenna playlist/segment URLs are separate pattern matches: the path token is the credential, and a guess is **404**. Not `/api/auth/*` prefix. Claim, throw, opening a playback session, and member routes stay session-gated. | **200** / 4xx from the handler — never **401** |
| Closed by default | `GET /api/auth/me`, `POST /api/auth/local/register`, `GET /api/guest/tour` | **401** / **403** / **404** |
| Webhook allowlist | `POST /api/webhooks/plex` (with valid secret when required) | Not forced through session auth |

When multi-user is **off**, preserve trusted-LAN single-owner behavior (bootstrap owner; existing
`tests/test_ca_release.py` must stay green). Full finding list: [SECURITY.md](SECURITY.md).

Live integration tests (`tests/test_live_integrations.py`) are **skipped** during discover unless
`PROJECTIONIST_LIVE_INTEGRATION=1` is set — see [Live service integrations](#live-service-integrations-optional).

## Quick start

From the repo root with Python dependencies installed (`pip install -e ".[web]"`):

```bash
bash scripts/run-e2e.sh
```

### After renaming the Python package (CuratorX → Projectionist)

Editable installs and Docker `COPY . .` can ghost-resolve the old package name. After any `curatorx/` → `projectionist/` tree rename (or when imports mysteriously still resolve `curatorx`), purge and reinstall:

```bash
pip uninstall -y curatorx projectionist 2>/dev/null || true
rm -rf curatorx.egg-info projectionist.egg-info build dist .eggs
find . -type d -name '__pycache__' -not -path './node_modules/*' -not -path './.git/*' -exec rm -rf {} + 2>/dev/null || true
find . -type f -name '*.pyc' -not -path './node_modules/*' -delete 2>/dev/null || true
pip install -e ".[web,dev]"
python -c "import projectionist; print(projectionist.__file__)"
python -c "import curatorx" 2>/dev/null && echo "WARNING: Stale curatorx import still resolving!" || echo "Clean: curatorx package isolated."
```

`.dockerignore` must exclude `*.egg-info/`, `*.egg`, `build/`, `dist/`, `.eggs/`, `__pycache__/`, and `*.pyc` so host build artifacts never leak into image layers. See also [DOCKER.md](DOCKER.md).

On **Windows (PowerShell)** without WSL:

```powershell
.\scripts\run-e2e.ps1
```

Playwright starts the temp server with `node scripts/start-e2e-server.mjs` (see `playwright.config.ts`).


Or step by step:

```bash
cd frontend && npm install && npm run build && cd ..
npm install
npx playwright install chromium
npm run test:e2e
```

Tests start a temporary Projectionist server on **http://127.0.0.1:8799** (override with `E2E_PORT` / `E2E_BASE_URL`).

### Port 8788 trap (do not use for mocked e2e)

**Never point default Playwright / mocked e2e at `localhost:8788`.** On many developer machines that port is an **SSH tunnel to production** (or Docker). With `reuseExistingServer`, Playwright will happily talk to that live/old UI instead of your local build — confusing failures and wasted debugging.

| Port | Use |
|------|-----|
| **8799** (default) | Mocked / temp e2e server Playwright starts |
| **8788** | App / Docker / Unraid host mapping; only for intentional live-stack tests via `E2E_BASE_URL` |

```bash
# Explicit free port (same as default):
E2E_PORT=8799 npm run test:e2e
```

## What is covered (mocked e2e)

| Suite | Coverage |
|-------|----------|
| `e2e/app-shell.spec.ts`, `e2e/bell-panel.spec.ts` | Brand v2 top bar, mobile bottom bar, Bell (`For you` + `Activity`) and Account menu |
| `e2e/explore.spec.ts`, `e2e/library.spec.ts`, `e2e/search.spec.ts` | Explore hub, 5-tab Library hub, Search, Related titles, Tags |
| `e2e/chat.spec.ts`, `e2e/chat-full.spec.ts` | Ask the curator (`/chat`), threads, cards, composer |
| `e2e/watch.spec.ts`, `e2e/watch-native-play.spec.ts`, `e2e/warmup-screen.spec.ts` | Watch theater, Native Play sessions, audio/quality/subtitle menus, warm-up screen |
| `e2e/live-studio-*.spec.ts`, `e2e/live-antenna.spec.ts`, `e2e/weather-channel.spec.ts` | Live Studio, Live Antenna, blended guide, Weather Channel |
| `e2e/courses-findable.spec.ts`, `e2e/course-view.spec.ts`, `e2e/year-in-review.spec.ts` | Courses and Year in Review |
| `e2e/auth-*.spec.ts`, `e2e/login.spec.ts`, `e2e/config-wizard.spec.ts` | Setup bootstrap wizard, first-run setup, sign-in doors, device codes, TOTP |
| `e2e/admin-*.spec.ts`, `e2e/settings-*.spec.ts` | Admin groups and Settings screens |
| `e2e/ca-release.spec.ts` | Health + app load, sync progress friendly label/%, no Phase labels |
| `e2e/live.spec.ts` | Opt-in real-stack smoke (`PROJECTIONIST_E2E_LIVE=1`) |
| `e2e/mobile-native.spec.ts` | Playwright **mobile** project (Chromium + iPhone 12 viewport 390×844): member living-room + admin chrome (bottom bar, 44px taps, no 100vw overflow, title sheet, Live, notifications, Overview / Libraries / Live). Mocked on **8799** only |
| `e2e/playback-fixtures.spec.ts` | Google Chrome playback of generated clips through the fixture media source. Not part of `npm run test:e2e`. See [Playback fixtures](testing/playback-fixtures.md) |

Playwright projects: `chromium` (Desktop Chrome, ignores `mobile-native.spec.ts`) and `mobile` (Chromium + iPhone 12 390×844, only `e2e/mobile-native.spec.ts`). Interactive UI QA phone IDs live under tag `mobile` in `.cursor/skills/interactive-ui-qa/reference.md` (dual-role member + owner). QA sidecar is **`:8792`** (ephemeral); never point these suites at prod `:8788` or the `:8790` app.

Playback fixtures (`npm run test:e2e:playback`) are a separate Playwright config on the same **8799** port. They generate clips with ffmpeg and play them in Google Chrome. HEVC and Safari stay on the manual checklist in [playback-fixtures.md](testing/playback-fixtures.md). Pull requests that touch playback run that job. The default `npm run test:e2e` ignores that spec.

Mocked suites intercept `/api/chat`, `/api/setup/test/*`, `/api/plex/sections`, `/api/features`,
`/api/auth/*`, `/api/setup/status`, and (for sync UI) `/api/jobs` so CI passes without Anthropic or
Plex credentials. Wizard/setup-banner suites use `setForceWizardIncomplete` so a shared e2e server
that already finished onboarding still shows the wizard (the API preserves `onboarding_complete`).

## Live service integrations (optional)

Python suite that **pings real** Plex / Radarr / Sonarr / Seerr using the same connection helpers
as Configuration → Test. Skipped unless explicitly enabled:

```bash
# From repo root; load secrets from environment and/or .env / config/settings.json
export PROJECTIONIST_LIVE_INTEGRATION=1
# Optional: DATA_DIR=./config  (defaults to ./config)
# Required per service you want exercised:
#   PLEX_URL + PLEX_TOKEN
#   RADARR_URL + RADARR_API_KEY
#   SONARR_URL + SONARR_API_KEY
#   SEERR_URL + SEERR_API_KEY

.venv/bin/python -m unittest tests.test_live_integrations -v
```

CI with repository secrets:

```bash
PROJECTIONIST_LIVE_INTEGRATION=1 \
  PLEX_URL="$PLEX_URL" PLEX_TOKEN="$PLEX_TOKEN" \
  RADARR_URL="$RADARR_URL" RADARR_API_KEY="$RADARR_API_KEY" \
  SONARR_URL="$SONARR_URL" SONARR_API_KEY="$SONARR_API_KEY" \
  SEERR_URL="$SEERR_URL" SEERR_API_KEY="$SEERR_API_KEY" \
  .venv/bin/python -m unittest tests.test_live_integrations -v
```

Unset `PROJECTIONIST_LIVE_INTEGRATION` (or leave it unset) for normal discover — every live case skips cleanly.
Individual services also skip when that service’s URL/key pair is missing.

## Live Playwright against a real stack (optional)

Two related switches:

| Env | Effect |
|-----|--------|
| `E2E_MOCK_APIS=0` | Disable route mocks; browser hits the real API (`npm run test:e2e:live`) |
| `PROJECTIONIST_E2E_LIVE=1` | Run `e2e/live.spec.ts` smoke against a running server (`npm run test:e2e:live-stack`; legacy `CURATORX_E2E_LIVE=1` also accepted) |

```bash
# Stack already up (Docker or local web):
docker compose up -d
PROJECTIONIST_E2E_LIVE=1 E2E_MOCK_APIS=0 E2E_BASE_URL=http://127.0.0.1:8788 npm run test:e2e:live-stack
```

Without `PROJECTIONIST_E2E_LIVE=1`, `e2e/live.spec.ts` skips so default `npm run test:e2e` stays green offline.

Multi-role GUI / auth-ON sidecar tooling is **maintainer-local only** (not in this repo). Keep personal runbooks on the host deploy kit under `projectionist-qa-scripts` on `$PROJECTIONIST_DEPLOY_HOST` (`:8792` only — never prod `:8788`, never the `:8790` app):

| Host path | Contents |
|-----------|----------|
| `/Volumes/appdata/projectionist-qa-scripts/qa-runs/QA-LIFECYCLE.md` | Config, volumes, spin-up / spin-down, idle policy |
| `/Volumes/appdata/projectionist-qa-scripts/qa-runs/QA-REDEPLOY.md` | Path A/B/C WIP / Hub recreate |
| `/Volumes/appdata/projectionist-qa-scripts/.env.qa` | Secrets + seed persona env vars (do not commit) |

Default idle = QA stopped; spin up for tests; after a Hub publish, spin down unless a campaign is active ([RELEASE.md](RELEASE.md)). Do not turn production auth off or mount production `/config` for role testing.

## CI / full test suite

GitHub Actions runs Python unit tests, frontend build, and Playwright E2E on every push/PR to `main`.

Run the same locally:

```bash
npm test
```

This executes `python -m unittest discover`, `frontend` production build, and Playwright.

For CA release readiness without Playwright (or when no browser deps are installed), prefer the **CA / release unit tests** section above.

## Screenshot baseline (maintainer-only)

Maintainer-only, stored privately. The screenshot baseline for the UI redo (`npm run test:visual` to compare, `npm run test:visual:update` to refresh) reads its images from `VISUAL_BASELINE_DIR`, which defaults to `../projectionist-program/visual/baseline`. The images are never committed to this repo: `e2e/visual/baseline/` is ignored, and CI fails on any image under `e2e/visual/` (`scripts/security/check-public-tree.py`). Without the private folder, `npm run test:visual` stops and says so. Contributors can still run `npm run test:visual:update` to make a local baseline of their own.

## Maintenance

Adversarial UI standard (unit / Playwright / axe, hostility, races, visual triad):
[UI & Testing Architecture](../.cursor/rules/ui-testing-architecture.mdc).

- **New** Playwright tests: semantic locators only (`getByRole`, `getByLabel`). Do not add
  CSS class, internal id, or DOM-path selectors. Existing `data-testid` coverage and
  `e2e/fixtures/selectors.ts` CSS helpers are legacy — do not mass-rewrite in the same change.
- Shared mocks live in `e2e/fixtures/api-mocks.ts`.
- Page helpers: `e2e/fixtures/helpers.ts`, `e2e/fixtures/selectors.ts`.
