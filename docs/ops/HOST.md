# Maintainer host notes

Task-first notes for the Unraid host that runs a maintainer's production and QA sidecar. Audience: developers and agents working on a live stack. Not end-user install docs: see [wiki/Unraid.md](../wiki/Unraid.md) and [DOCKER.md](../DOCKER.md).

The maintainer's own host name, addresses and public hostname are private and are not in this repo. Scripts and agents read them from the environment (see [`.cursor/rules/environments.mdc`](../../.cursor/rules/environments.mdc)):

| Variable | Meaning |
|----------|---------|
| `PROJECTIONIST_PROD_URL` | Production on the LAN (`http://<host>:8788`) |
| `QA_BASE_URL` | The QA sidecar (`http://<host>:8792`) |
| `PROJECTIONIST_DEPLOY_HOST` | The SSH alias of the host |

Jump to: [LAN hosts](#lan-hosts-source-of-truth) · [Rollout](#rollout--appdata) · [Agent rollout](#agent-rollout-from-a-maintainer-mac) · [UI verification](#ui-verification) · [Ops UI](#ops-ui-newsletters--mail) · [QA lifecycle](#qa--release-lifecycle) · [See also](#see-also)

---

## LAN hosts (source of truth)

| Role | Base URL | Use for |
|------|----------|---------|
| **Production** | `http://<host>:8788` | Version, `/api/health`, admin UI, “is prod on X.Y.Z?” |
| **Prod lobby theater** | `http://<host>:8791` | Open LAN lightbox for **prod** (container `8791`) — do not reuse for QA |
| **Other app** | `http://<host>:8790` | Another app on the host. **Never stop it** for Projectionist QA. |
| **QA sidecar** (ephemeral) | `http://<host>:8792` | Interactive UI QA / Path B Hub pull only when a campaign is active |
| **QA lobby theater** | `http://<host>:8795` | QA lightbox when the sidecar is up (maps container `8791`) |
| **Public hostname** | `https://<public-hostname>` | Member-facing access only — **not** version or admin truth |

**Port contract (do not invert):** `:8788` = prod Projectionist. `:8790` = another app on the host. `:8792` = maintainer QA when it exists. Never bind `projectionist-qa` to `:8790`. Never park that app to steal that port. If QA is idle, leave it **stopped** — do not occupy `:8790`.

### Why the public URL is not truth

Agents (and humans) have concluded prod was still on an older build by hitting the public hostname or a random SSH tunnel while the household was already on a newer LAN build. Prefer a direct check:

```bash
# Authoritative prod version / health on production LAN
curl -s "$PROJECTIONIST_PROD_URL/api/health"
# Optional: confirm image build metadata inside the container (on Unraid SSH)
# docker exec -u 1000 projectionist cat /app/.build-info
```

**Gotchas**

- `localhost:8788` on a maintainer laptop is often an **SSH tunnel to prod**, not a local `python -m projectionist.web` or Docker Compose. Do not treat it as “my local build,” and never point Playwright e2e at it by default (see `.cursor/rules/e2e-port-8788.mdc`; mocked e2e uses **8799**).
- Do not invent alternate tunnels or reverse proxies as the version oracle when LAN is reachable.

---

## Public SSL / household perimeter

Members reach the household at `https://<public-hostname>`. That hostname is **TLS + reverse proxy**, not an extra auth layer. Treat every inbound packet as hostile; follow [SECURITY.md](../SECURITY.md).

| Topic | Note |
|-------|----------------|
| **Bind** | Prod listens on host `:8788` (theater `:8791`). QA, when up, listens on host `:8792` (theater `:8795`). **`:8790` is another app.** `172.17.0.1` is the bridge — **setup** pre-selects Public Household; **runtime WAN interlock** does **not** lock that peer (would brick Unraid single-owner). RFC 6598 `100.64.0.0/10` (Tailscale/CGNAT) is **not** a visible public peer — runtime WAN interlock and setup halt treat it as LAN. |
| **WAN lock** | Without a household login, blocks a visitor from outside, and any request passed on by a proxy that isn't named. Docker-bridge and Tailscale/CGNAT (`100.64.0.0/10`) peers are not WAN. Trusted `X-Forwarded-Proto: https` alone is not WAN. |
| **Proxy trust** | Set `PROJECTIONIST_TRUST_PROXY_HEADERS=1` (or the wizard TLS-edge confirm) **only** on the container behind Caddy/NPM. Never on a laptop tunnel. Also name the proxy, so visitors behind it are told apart: [SECURITY.md](../SECURITY.md#naming-the-proxy-in-front). |
| **Bare 8788** | Do not port-forward prod `:8788` to the internet. Public DNS should hit the proxy, not the app port. |
| **MCP** | Keep `/mcp` off the WAN hostname. |
| **SETUP_MODE** | Existing installs already have an owner → `setup_state=active`. Wizard endpoints 404. Do not re-run `/api/setup/commit` against prod. |
| **QA** | Glass-door `/login` / `/join`, honeypot, no `/tour`: Interactive UI QA on **`:8792` only** when the sidecar is up. Never `:8790` or prod `:8788`. |

---

## Rollout / appdata

| Path | Where |
|------|--------|
| Unraid kit | `/mnt/user/appdata/projectionist` |
| macOS mount (common) | `/Volumes/appdata/projectionist` |
| Canonical script in git | `scripts/unraid-rollout.sh` → sync to appdata as `rollout.sh` |

### Canonical prod appdata tree (user install — not a git clone)

Production appdata is a **rollout kit + live `/config` bind mount**, not a copy of this repository. Agents must **not** `git clone` into `/mnt/user/appdata/projectionist` (or the macOS SMB mirror).

```
/mnt/user/appdata/projectionist/
├── config/                  # DATA_DIR — SQLite, settings.json, theater cache, Tunarr, logs (KEEP; never wipe for rollout)
│   ├── projectionist.db
│   ├── settings.json
│   ├── jobs_state.json
│   ├── theater-poster-cache/
│   ├── tunarr/
│   └── …
├── rollout.sh               # from scripts/unraid-rollout.sh (pull-only Hub tag + recreate)
├── unraid-force-pull.sh     # from scripts/unraid-force-pull.sh (image refresh before Dockerman Force Update)
├── docker-compose.yml       # from docker-compose.unraid.yml (optional; plain docker also works on stock Unraid)
├── .env                     # optional host overrides (Plex/TMDB/LLM keys, TZ, media paths) — not in git. Do not set MOUNT_DOCKER_SOCK.
└── .env.example             # from scripts/unraid.env.example (placeholders only)

Prod media binds (read-write — Investigate Apply renames files; never `:ro`):

| Host | Container |
|------|-----------|
| `/mnt/user/data/media/tv` | `/tv` and same-path |
| `/mnt/user/data/media/movies` | `/movies` and same-path |

Env: `PROJECTIONIST_TV_MEDIA` / `PROJECTIONIST_MOVIE_MEDIA` (win over settings). After `rollout.sh`, confirm with `docker exec -u 1000 projectionist ls /tv /movies`.
```

**Do not place in prod appdata:** `.git/`, `frontend/`, `tests/`, `.venv`, CI caches, or any full source tree. Development belongs in a normal git checkout (e.g. maintainer laptop), not on Unraid appdata.

### Signed-in smoke credentials

`rollout.sh` signs in as the `smoke` member before it reports success. The username and password live only on the host:

| | |
|--|--|
| File | `/mnt/user/appdata/projectionist-secrets/smoke.env` |
| Directory | mode `700`, owner root |
| File | mode `600`, owner root |

That directory is a sibling of the Projectionist appdata kit. It is not the `/config` bind (`/mnt/user/appdata/projectionist/config`) and it is not in git. `rollout.sh` refuses to replace the container unless the directory is mode 700 and owned by root, and the file is mode 600 and owned by root.

The signed-in smoke asserts **member-visible** signals: `llm_configured` (chat available; not `llm_provider`, which older images omit), `live_channels_enabled` present, and a hub rail HTTP 200 with at least one poster. It retries for up to about 60 seconds. `./rollout.sh --smoke-only` runs that smoke against the **current** container and does not replace it. A normal roll runs the same smoke first as a baseline; if the current image fails, the script aborts before pull ("the check is broken, not the release"). A rollback passes `--no-baseline` to skip that baseline, because the image being replaced is the broken (or still-starting) one; the smoke after the replace still runs.

After the replace, `rollout.sh` waits up to `ROLLOUT_WAIT_SECS` (default 420) for the startup log line or a ready answer from `/api/ready`, printing progress every 30 seconds, and stops early if the container exits or restarts. Startup can take minutes because the entrypoint repairs `/config` ownership before the app starts. That sweep skips the app's own cache trees (`engine/sessions`, `engine/probes`, `engine/locations`, `live_ota/sessions`, `subtitles`, `trickplay`, `library-art-cache`, `theater-poster-cache`); set `PROJECTIONIST_OWNERSHIP_SWEEP=full` on the container to walk all of `/config`.

The file used to sit at `/boot/config/projectionist-smoke.env`. `/boot` is FAT32, so a mode of 600 is not enforced there, and Unraid Connect flash backup copies the flash. The credentials were moved off the flash for that reason. Do not put them back on `/boot`.

**Sync kit from repo after script changes** (does not restart prod):

```bash
cp scripts/unraid-rollout.sh /mnt/user/appdata/projectionist/rollout.sh
cp docker-compose.unraid.yml /mnt/user/appdata/projectionist/docker-compose.yml
cp scripts/unraid.env.example /mnt/user/appdata/projectionist/.env.example
cp scripts/unraid-force-pull.sh /mnt/user/appdata/projectionist/unraid-force-pull.sh
```

Legacy installs that never migrated may still use `/mnt/user/appdata/curatorx/` with the same layout (`config/` + rollout kit).

### Related maintainer paths (not prod appdata)

| Host path | Role | Git clone? |
|-----------|------|------------|
| `/mnt/user/appdata/projectionist-qa` | QA sidecar **DATA_DIR** only (`settings.json`, `projectionist.db`, …) | No — config volume |
| `/mnt/user/appdata/projectionist-qa-scripts` | QA compose template, `.env.qa`, `seed-qa-roles.sh`, `pentest/`, `qa-runs/` | No — host-local kit (see `qa-runs/QA-LIFECYCLE.md`) |
| `/mnt/user/appdata/projectionist-qa-build/` | Optional **Path A** rsync target (`src/`, `src-lobby/`, `src-theater/`) for host `docker build` on the maintainer host | Source trees only — **not** CA/release proof; prefer Hub pull (Path B) |

`rollout.sh` is **pull-only** from Docker Hub (`romwil/projectionist:X.Y.Z`). It does **not** build from a git tree. Prod promote is step 4 of the Hub-first ship path in [RELEASE.md](../RELEASE.md) — only after Hub publish + CA proof pull.

### Agent rollout (from a maintainer Mac)

Agents must **not** run `./rollout.sh` from the SMB mount (`/Volumes/appdata/…` has no host `docker.sock`) and must **not** SSH as `root@<host>` (key denied). Use the host alias and run on Unraid:

```bash
# Preferred one-shot from laptop / Cursor agent — pull + recreate; /config is never wiped
ssh "$PROJECTIONIST_DEPLOY_HOST" 'cd /mnt/user/appdata/projectionist && ./rollout.sh X.Y.Z'
# Verify on LAN (not VIP CDN)
curl -s "$PROJECTIONIST_PROD_URL/api/health"
```

Already on an Unraid shell: `cd /mnt/user/appdata/projectionist && ./rollout.sh X.Y.Z`. The macOS mount is for editing kit files / config, not for invoking Docker.

Keep the kit synced with the repo (`rollout.sh` ← `scripts/unraid-rollout.sh`, optional `unraid-force-pull.sh`, compose/env examples). Generic Force Update / 0 B pull pathology: [DOCKER.md](../DOCKER.md#unraid-force-update-pulls-0-b--stays-on-an-old-version). Cursor always-on summary: [`.cursor/rules/environments.mdc`](../../.cursor/rules/environments.mdc).

No tokens, Apprise URLs, or other secrets belong in this runbook — they live in `config/settings.json` on the host.

### Anti-patterns on the maintainer host

- **Do not** `docker build` on the maintainer host and treat that image as Unraid CA / release proof (Path A). CA installs pull Hub tags.
- **Do not** promote prod from a host-built or untagged WIP image — only `./rollout.sh X.Y.Z` after Hub has `:X.Y.Z`.
- **Do not** claim prod is on `X.Y.Z` from the public hostname; use LAN `:8788` (table above).
- **Do not** stop the `:8790` app or bind QA to `:8790`. QA is ephemeral on `:8792`. 
- **Do not** run `./rollout.sh` from the Mac SMB mount (`/Volumes/appdata/…`) — no host `docker.sock`. Use `ssh "$PROJECTIONIST_DEPLOY_HOST" '…'`.
- **Do not** SSH as `root@<host>` for rollout — use the **`$PROJECTIONIST_DEPLOY_HOST`** host alias.

---

## UI verification

When someone reports UI missing or broken — **especially after attaching a screenshot** — verify with a real browser against the **correct LAN host** (prod `:8788` or QA `:8792`), not from:

- grepping the built JS bundle for string presence, or
- arguing that the reporter “didn’t scroll.”

Trust a scrolled-to-bottom report plus screenshot. For authored Interactive UI QA campaigns (absolute baseline / delta), follow [`.cursor/skills/interactive-ui-qa/SKILL.md`](../../.cursor/skills/interactive-ui-qa/SKILL.md): target **QA `:8792`** (spin the sidecar up on that port if needed), never production `:8788`, never the `:8790` app.

---

## Ops UI (Letters vs Email & push)

| Surface | Route / nav | Job |
|---------|-------------|-----|
| **Letters** | **Admin → Letters & alerts → Letters** (`/admin/letters/letters`) | House letter, weekly newsletter, previews |
| **Year in review** | **Admin → Letters & alerts → Year in review** (`/admin/letters/year-in-review`) | Generate a year-to-date reel |
| **Email & push** | **Admin → Letters & alerts → Email & push** (`/admin/letters/email`) | SMTP / Resend / push **transport** only |
| **Owner alerts** | **Admin → Letters & alerts → Owner alerts** (`/admin/letters/owner-alerts`) | What goes out to the owner |

### Historical footgun (why Newsletters exists)

Before the Newsletters page, YIR / weekly controls lived on Mail. On **iPad Safari**, the sticky Save bar could push that content effectively off-screen even when Chromium still had the panels in the DOM — so owners (and agents arguing from DOM mounts) disagreed about whether YIR “existed.” Year in review now lives on **Admin → Letters & alerts → Year in review** so it stays reachable.

### Year in Review defaults

- Owner **admin test / generate** defaults to the **current calendar year, year-to-date (YTD)**.
- Generate-with-notify creates the same durable **inbox** notification shape as production delivery.
- The **scheduled January drop** still uses the **prior** calendar year (the year just completed).

Member-facing copy and owner API examples: in-app `/help` and [HELP.md](../HELP.md).

---

## QA / release lifecycle

Canonical ship order (full detail: [RELEASE.md](../RELEASE.md)):

0. **Candidate** — from `main`: `./scripts/docker-release.sh X.Y.Z-rc1`, pull it onto QA (Path B), full QA pass. Fix on `main` and publish `-rc2` if it fails.
   Then **prepare** on a PR branch: CHANGELOG `## [X.Y.Z]`, then `./scripts/patch-release.sh [--run-tests]` (lockstep bump + release-notes). That bumps the last number (a minor release); bump the middle one by hand for a major. See [Version numbers](../RELEASE.md#version-numbers).
1. **Hub** — `./scripts/docker-release.sh X.Y.Z` so `romwil/projectionist:X.Y.Z` exists.
2. **GitHub** — PR → `main` (branch protection — never bypass; use a PR even for hotfixes), then annotated tag + `gh release` **after merge** matching that version.
3. **CA proof** — pull Hub tag onto QA / disposable container (**Path B**). This is the Unraid CA install path. Doctor + smoke are enough if only version files changed since the candidate.
4. **Prod** — only when asked: `ssh "$PROJECTIONIST_DEPLOY_HOST" 'cd /mnt/user/appdata/projectionist && ./rollout.sh X.Y.Z'` (pull-only). Never stop prod while iterating on QA.

After a successful Docker Hub publish, **spin down** maintainer QA (`projectionist-qa` on `:8792`) unless an active QA/test campaign is in progress. **Never** stop production `projectionist` / port **`:8788`**. **Never** stop the `:8790` app.

### QA image paths (host `QA-REDEPLOY.md`)

| Path | What | Use for release / CA proof? |
|------|------|------------------------------|
| **B — Hub pull** | `docker pull romwil/projectionist:X.Y.Z` then recreate `projectionist-qa` | **Yes** — required for release-candidate UI QA |
| **A — host build** | `docker build` from a git tree on the maintainer host | **No** — WIP / debug only; not Unraid CA |
| **C — restart** | Restart existing container | **No** — no new image |

Agents must not write “CA / Unraid path verified” after a Path A recreate. Prefer Path B whenever the goal is “what members get from Community Applications.”

Maintainer QA scripts and dated run artifacts live on the host under `/Volumes/appdata/projectionist-qa-scripts/` (not in this git tree). Lifecycle notes there: `qa-runs/QA-LIFECYCLE.md` when present.

### Maintainer pentest (QA `:8792` only)

Authorized campaign against the maintainer’s own QA sidecar — not a general exploit pack, not prod, not other apps on the host.

```bash
# Sidecar is idle-stopped; recreate/start QA on :8792 only (never :8790)
ssh "$PROJECTIONIST_DEPLOY_HOST" 'docker start projectionist-qa'
cd /Volumes/appdata/projectionist-qa-scripts/pentest
./run.sh    # loads ../.env.qa; refuses :8788, :8790, and <your-domain>
```

In-process lab checklists remain in git: `python3 scripts/security/pentest/run-checklist.py`. The live kit expands handshake / honeypot / invite / IDOR / WAN-header coverage; reports go to `qa-runs/YYYY-MM-DD-maintainer-pentest/` (no passwords, cookies redacted).

---

## Watch identity attribution (Plex owner local account)

PMS history `accountID` / session `User.id` for the **server owner** is often the local `/accounts` id (commonly `1`), while Projectionist stores plex.tv `id` on `users.plex_user_id`. Shared users usually already use their plex.tv id as the PMS account id.

On startup and each history ingest, Projectionist aliases the local owner account (name match to the PLEX_TOKEN plex.tv username) and repairs NULL `user_id` on events/sessions/completions for mapped keys only. Shared accounts without a linked Projectionist user stay NULL (fail closed).

Owner one-shot (LAN prod, authenticated as owner):

```bash
curl -s -X POST -b "curatorx_session=…" \
  http://<host>:8788/api/admin/watch-tracker/repair-identities
```

Or wait for the next container start / history ingest after upgrading to **1.32.3+**. Do not wipe `watch_*` tables.

---

## See also

- `.cursor/rules/environments.mdc` — always-on agent summary of this runbook
- `.cursor/rules/e2e-port-8788.mdc` — mocked e2e uses **8799**, not tunnel/prod 8788
- `.cursor/rules/interactive-ui-qa.mdc` + skill — authored QA on `:8792` (never the `:8790` app)
- `.cursor/rules/release.mdc` · [RELEASE.md](../RELEASE.md) — version bump, Hub publish, QA teardown
- Maintainer pentest kit (host-local): `/Volumes/appdata/projectionist-qa-scripts/pentest/` — QA `:8792` only
- [UNRAID-API.md](UNRAID-API.md) — Unraid GraphQL (`:8081/graphql`): telemetry, container start/stop, honest limits (no Enable Docker / `docker.cfg` / rsync)
- [DOCKER.md](../DOCKER.md) · [wiki/Unraid.md](../wiki/Unraid.md) — generic Unraid install / Force Update
- [AGENTS.md](../../AGENTS.md) — Cursor Cloud / agent quickstart (links here)
