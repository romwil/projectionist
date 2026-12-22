# Release runbook

Step-by-step maintainer / agent guide for shipping a Projectionist version. Follow this document whenever you bump a version, edit `CHANGELOG.md` for a release, cut a GitHub release, or push Docker images. Do not rediscover the process from chat history.

**Audience:** developers and agents. Voice: direct and technical ([DOCS_STYLE.md](DOCS_STYLE.md) developer column).

**Related:** [DOCKER.md](DOCKER.md) (image publish details) · [TESTING.md](TESTING.md) (CA / e2e layers) · [DOCS_STYLE.md](DOCS_STYLE.md) (Highlights voice) · [ops/HOST.md](ops/HOST.md) (production LAN / version truth / QA teardown) · host-local QA lifecycle (`/Volumes/appdata/projectionist-qa-scripts/qa-runs/QA-LIFECYCLE.md`)

---

## Canonical ship path (Hub-first)

A version is **not released** until Docker Hub has `romwil/projectionist:X.Y.Z` (plus the script’s line / `latest` tags). GitHub merge alone, a local Unraid `docker build`, or a host-built QA sidecar is **not** a release.

| Step | What | Gate |
|------|------|------|
| **Candidate** | From `main` with every change merged and CI green: `./scripts/docker-release.sh X.Y.Z-rc1`. Pull it onto QA `:8792` (Path B) and do the **full QA pass** there | Doctor, signed-in smoke, browser smoke and a try of what is new all pass. Otherwise fix on `main` and publish `-rc2` |
| **0. Prepare** | Version bump + CHANGELOG + tests on a **PR branch** (branch protection → no direct push to `main`) | CI green; versions lockstep |
| **1. Hub** | `./scripts/docker-release.sh X.Y.Z` → `romwil/projectionist:X.Y.Z` (`--move-pointers` moves `:X.Y` and `:latest` after QA or production); then push the listing: `docker pushrm romwil/projectionist --file docs/DOCKERHUB.md` | `docker buildx imagetools inspect romwil/projectionist:X.Y.Z` succeeds; **Hub description pushed** (Hub page matches `docs/DOCKERHUB.md`, no `curatorx` link) |
| **2. GitHub** | Merge PR → `main`. `docker-release.sh` creates annotated tag `vX.Y.Z` after the changelog heading check, then `gh release create` | Tag + release match Hub version |
| **3. CA proof** | On the maintainer host (or equivalent), **pull** that Hub tag onto QA / a disposable container — same path Unraid CA will use. Doctor and smoke are enough when only version files and the changelog changed since the candidate; otherwise repeat the full QA pass | Running image digest matches Hub; **not** a Path A host `docker build` |
| **4. Prod** | `ssh "$PROJECTIONIST_DEPLOY_HOST" 'cd /mnt/user/appdata/projectionist && ./rollout.sh X.Y.Z'` (pull-only; not Mac mount) | LAN `http://<host>:8788/api/health` + `/app/.build-info` show `X.Y.Z` |

Order notes:

- **Candidates come first.** A version number is used once, after a candidate passes. Candidates never go to production and never move `:latest` or `:X.Y`.
- **A candidate still reports the last released version** in `/api/health`, About and the sign-in page, because the version files are only bumped in the release PR. Check which candidate is running from the image tag or `/app/.build-info`.
- **Per-PR delivery gate:** merge only after the required `main` CI checks are
  green; publish with `./scripts/docker-release.sh X.Y.Z`; prove that exact Hub
  tag on QA `:8792` through Path B; run prod `rollout.sh` only when the user
  explicitly asks. One release uses one PR and one Hub tag.
- Prepare (version files + CHANGELOG) **before** Hub publish — `docker-release.sh` embeds `PROJECTIONIST_VERSION` and requires the CHANGELOG heading for `X.Y.Z`.
- The Hub image revision must match the tag. `docker-release.sh` builds the commit `vX.Y.Z` points at, stamps `org.opencontainers.image.revision` with that commit, and exits if they differ.
- Hub may be published from the release PR branch **before** merge when the tree is release-ready and tag `vX.Y.Z` already points at the commit being published; do not merge and claim “shipped” if Hub still lacks `:X.Y.Z`.
- Skip step 4 until the user asks to promote production. Never stop prod while iterating on QA.

### GitHub required checks (maintainer action)

Repository code cannot enable branch protection. A repository administrator must
protect `main` before the next release PR:

1. Open **Settings → Branches → Add branch protection rule** for `main`.
2. Enable **Require a pull request before merging** and **Require status checks
   to pass before merging**; enable **Require branches to be up to date before
   merging**.
3. Select the active workflow checks from `.github/workflows/ci.yml`,
   `.github/workflows/lint.yml`, and `.github/workflows/security.yml`:
   - `Runtime dependency lock`
   - `Frontend build, unit tests and contracts`
   - `Backend tests (1/4)` through `Backend tests (4/4)` and `Backend coverage (74% floor)`
   - `Browser tests (1/2)` and `Browser tests (2/2)`
   - `Health stays under 0.5s`
   - `Playback fixtures` (runs on playback-touching PRs)
   - `Backend (ruff + mypy)` and `Frontend (eslint + prettier)`
   - `Public tree`, `No Docker socket`, `gitleaks`, `pip-audit and npm audit`, and `semgrep`
4. Leave administrators subject to the rule; do not allow force pushes or
   deletions.

Docs-only pull requests skip the heavy `ci.yml` and `lint.yml` jobs automatically while still running `security.yml` (`Public tree`, `No Docker socket`, `gitleaks`, `pip-audit and npm audit`, `semgrep`).

Equivalent API call (run by that administrator with a `repo`-scoped `gh`
login) sets `required_status_checks.contexts` to the checks above alongside `enforce_admins: true`, `allow_force_pushes: false`, `allow_deletions: false`, and `required_conversation_resolution: true`.

### Anti-patterns (do not do)

| Anti-pattern | Why it fails |
|--------------|--------------|
| Merge / tag on GitHub and call it released **without** Hub `:X.Y.Z` | Unraid CA installs from Hub; GitHub alone does not ship the image |
| Version bump in tree **without** `./scripts/docker-release.sh X.Y.Z` | Numbering drifts from what CA / `rollout.sh` can pull |
| Claim “`X.Y.Z` is out” when `romwil/projectionist:X.Y.Z` is missing on Hub | False release; members and the maintainer host cannot pull it |
| Test a **host-built** QA image (Path A: `docker build` on the maintainer host from a git tree) as proof of the **Unraid CA** path | CA pulls Hub tags; Path A never exercises that path |
| Treat `docker compose up --build` / local laptop image as CA / Unraid proof | Same gap — not multi-arch Hub manifests |
| Push straight to `main` / skip the PR | Violates branch protection; bypasses review + CI |
| Promote production from a local build or untagged WIP | Prod must pull a published Hub tag via `rollout.sh` |
| Reuse an old version number for a new Hub push | Breaks digest expectations; always bump the version for a new ship |

### Version numbers

| Release | Number | What goes in it | Example |
|---------|--------|-----------------|---------|
| **Minor** | `x.x.Y` | The usual release: fixes, polish, speed, and additions to features that already exist | `1.59.4` → `1.59.5` |
| **Major** | `x.Y.0` | A headline new feature or a new area of the app | `1.59.5` → `1.60.0` |
| **Ultra major** | `Y.0.0` | A new generation of Projectionist, or a deliberate breaking change | `1.60.0` → `2.0.0` |

- **When in doubt, it is a minor release.** Several merged pull requests, a database migration or a new setting don't make a release major. The maintainer decides on every ultra major.
- A release that finishes or repairs a major feature is a minor release on that line.
- A problem found in a candidate changes only the candidate number (`-rc1` → `-rc2`), never the version.
- Always bump for a new Hub publish — never republish new bits under an already-shipped `X.Y.Z`.
- Keep GitHub tag `vX.Y.Z`, CHANGELOG heading, lockstep files, and Hub tags on the **same** number.

### Minor (dot) release — quick path

A **minor release** bumps the last number only (`1.59.4` → `1.59.5`). This is the default. See [Version numbers](#version-numbers) for when to bump the middle one.

`scripts/patch-release.sh` codifies minor release prep for agents and maintainers.

| Kind | Example commit message | Version bump |
|------|------------------------|--------------|
| Minor | `v1.59.5: …` or `chore(release): 1.59.5` | last number +1 |
| Major | `v1.60.0: …` | middle number +1, last → 0 |

**Prep (PR branch, after a candidate passes, before Hub):**

1. Finish fixes on a **PR branch** (never direct `main`).
2. Write `## [X.Y.Z] — YYYY-MM-DD` in `CHANGELOG.md` (Highlights + technical + Verification).
3. Run the patch prep helper (bumps lockstep files + Unraid XML + `release-notes.json`):

   ```bash
   ./scripts/patch-release.sh --dry-run                    # preview next minor release (needs CHANGELOG heading)
   ./scripts/patch-release.sh 1.58.2 \
     --xml-summary "One-line Unraid <Changes> blurb" \
     --run-tests                                           # optional full gates
   ```

   Omit `1.58.2` to bump the last number of `projectionist.__version__`. `--check` validates CHANGELOG + lockstep without writing files.

4. Review diff; commit `vX.Y.Z: <Highlights-style title>` (or `chore(release): X.Y.Z` when version-only).

**Ship (when user asks)** — same Hub-first path as any release:

```bash
./scripts/docker-release.sh X.Y.Z
# PR merge → docker-release.sh creates vX.Y.Z after the changelog heading check → gh release create
# CA proof: pull Hub tag (Path B) — not a host build
# Prod if asked: ssh "$PROJECTIONIST_DEPLOY_HOST" 'cd /mnt/user/appdata/projectionist && ./rollout.sh X.Y.Z'
```


---

## Authority & coordination

- **Commit / push / tag / `gh release` / Docker Hub push** only when the user explicitly asks to ship a release (or clearly asks to commit/push those steps). Otherwise prepare files and stop.
- Do **not** bump versions or cut a release while another agent is mid-feature on the same branch unless the user coordinates it.
- **Require** a **PR into `main`** (branch protection). Do **not** push directly to `main`; never bypass protection — use a PR even for hotfixes. Expect a clean enough tree that release-only files are intentional; do not discard unrelated in-progress work.

---

## Preflight

1. Confirm the intended version `X.Y.Z` (see [Version numbers](#version-numbers) above) and which candidate passed QA.
2. Confirm no conflicting in-flight version bump on the branch (`git status`, recent `CHANGELOG.md` / `_version.py`).
3. Ensure Docker buildx + Hub login are available before the image step (`docker buildx version`, `docker info`). On Mac without Desktop, Colima must be running ([DOCKER.md](DOCKER.md)).

### Version parity (required)

Bump **all** of these to the same `X.Y.Z` (`tests/test_version.py` enforces every row except the README badge):

| File | Field / what to set |
|------|---------------------|
| `projectionist/_version.py` | `__version__` (runtime / imports; source of truth for the test) |
| `package.json` | `"version"` |
| `package-lock.json` | top-level `"version"` **and** `packages[""].version` |
| `frontend/package.json` | `"version"` |
| `frontend/package-lock.json` | top-level `"version"` **and** `packages[""].version` |
| `pyproject.toml` | `[project].version` |
| `templates/projectionist.xml` | HTML comment `Projectionist X.Y.Z`; leading `### X.Y.Z` under `<Changes>`; Description pin examples ``:`X.Y` / `:`X.Y.Z`` |
| `unraid/projectionist.xml` | **Identical** to `templates/projectionist.xml` (CA still uses both paths) |
| `README.md` | Version badge (`badge/version-X.Y.Z-…`) — keep in lockstep; not asserted by `test_version` |

Canonical Unraid Repository tag: `romwil/projectionist:latest`. Legacy `templates/curatorx.xml` / `unraid/curatorx.xml` stay as thin CA pointers (not version-lockstep).

Docker image identity does **not** come from those files at build time — `scripts/docker-release.sh` passes `PROJECTIONIST_VERSION` into OCI labels and `/app/.build-info`. The image revision must match the tag: the script builds the commit `vX.Y.Z` points at, sets `org.opencontainers.image.revision` to that commit, and exits if they differ.

---

## Tests (must pass before tag)

From repo root, with the project venv and frontend deps installed:

```bash
# Backend — local addopts enforce --cov-fail-under=74 (see pyproject.toml)
.venv/bin/python -m pytest tests/ -v

# Frontend unit (node --test)
cd frontend && npm run test:unit

# ESLint — 0 errors required; pre-existing warnings are OK
cd frontend && npm run lint

# Production build
cd frontend && npm run build
```

Optional CA / e2e layers: [TESTING.md](TESTING.md). CI (`.github/workflows/ci.yml`) runs frontend unit + build + pytest + Playwright with the same coverage floor as local (`--cov-fail-under=74`).

### Page speed (before Hub publish)

```bash
npm run test:release-perf
```

Runs on the mocked e2e server (port **8799**, lobby theater **8796** — not prod `:8791`, no live Plex). It measures About, Explore, Movies (`/search?media_type=movie`), Inbox, and Live: time to real content (heading or grid, not a full-page “Loading…”), largest contentful paint, cumulative layout shift, and server time for the document plus that page’s main JSON. Medians must stay within `frontend/perf/baseline.json`. The run writes `frontend/perf/last-run.json` (git revision + numbers). The same spec runs inside CI `npm run test:e2e` so the JSON shows up on the PR. A red Actions job does not block a human rollout — run this command before `./scripts/docker-release.sh`.

### Recommended (not CI-mandatory)

Run these before tagging when the ship matches the trigger. Lab / QA only — never prod `:8788`.

| Trigger | Recommended gate | Command / action |
|---------|------------------|------------------|
| Security-touching (authz, MCP, prompt fencing, sessions, webhooks, headers, packaging) | Pentest harness green | `python3 scripts/security/pentest/run-checklist.py` (disposable lab; see [security/pentests/README.md](security/pentests/README.md)) |
| Chrome / gating / role-shell ships | Interactive UI QA **delta** on `:8792` (Hub-pulled tag / Path B for release candidates) | `.cursor/skills/interactive-ui-qa` — open bugs + tagged IDs; never `:8788`; never the `:8790` app |
| Major chrome / periodic audit | Absolute baseline refresh | Same skill, mode `full` → host `qa-runs/ABSOLUTE_BASELINE.md` |

Layer map: [Feature testing environment blueprint](superpowers/specs/2026-07-29-feature-testing-environment-blueprint.md).

Record pass counts / coverage in the CHANGELOG `### Verification` section (match recent entries).

---

## CHANGELOG (two-part)

1. Move work out of `## [Unreleased]` into a new heading:

   ```markdown
   ## [X.Y.Z] — YYYY-MM-DD
   ```

   Use an em dash `—` (generator also accepts en dash / hyphen). Date is UTC calendar day of the ship.

2. One short summary paragraph (member/owner readable).

3. **`### Highlights`** — 2–4 benefit-led bullets (What’s New modal). No jargon. See [DOCS_STYLE.md](DOCS_STYLE.md#release-notes-highlights-convention).

4. Technical sections as needed: `### Added` / `### Changed` / `### Fixed` / `### Security` / `### Verification` (and others if useful).

5. Leave `## [Unreleased]` as an empty placeholder at the top.

Docs gate: user-facing behavior changes update the relevant guide **in the same change** ([DOCS_STYLE.md](DOCS_STYLE.md)).

---

## release-notes.json

```bash
./scripts/generate-release-notes.sh --require-version X.Y.Z
```

Writes `frontend/public/release-notes.json`. The Docker release script runs this again before `buildx`. Commit the regenerated JSON with the release.

`GET /release-notes.json` is served from `frontend/dist` or `frontend/public` (newer wins) — see `tests/test_release_notes_static.py`.

---

## Multi-arch Docker Hub

Canonical image: **`romwil/projectionist`**. Platforms: `linux/amd64,linux/arm64`.

```bash
./scripts/docker-release.sh X.Y.Z
# optional at publish:
# ./scripts/docker-release.sh X.Y.Z --date-tag        # also :latest-YYYYMMDD
# after QA passes, or after the version reaches production:
# ./scripts/docker-release.sh X.Y.Z --move-pointers   # moves :X.Y and :latest
```

Publish pushes `:X.Y.Z` only. `:X.Y` and `:latest` move with `--move-pointers` after that version passes QA or reaches production. `:latest-YYYYMMDD` is still the optional `--date-tag`. 1.46.3 already moved `:1.46` and `:latest`; the script refuses to move those pointers for 1.46.3 again.

The script sets `--provenance=false --sbom=false` so Unraid Dockerman sees Docker v2 **manifest lists** (not OCI attestation indexes). It builds the commit tag `vX.Y.Z` points at and stamps `org.opencontainers.image.revision` with that commit. The image revision must match the tag; the script exits if they differ. It prints Hub digests — paste into notes or keep for Unraid verify.

Full Unraid / Force Update caveats: [DOCKER.md](DOCKER.md).

---

## Commit / PR / tag / GitHub release

Only when the user asked to ship. Hub `:X.Y.Z` should already exist (or land in the same ship session) before calling the version released.

1. Stage release files + code for this version (do not mix unrelated WIP).
2. Commit on the **release PR branch** (message style below), push the branch, and open/update a **PR into `main`**.

   ```text
   vX.Y.Z: <short Highlights-style title>
   ```

   Body: 1–3 sentences of why / user impact.

   Do **not** push directly to `main`. Never bypass branch protection — use a PR even for hotfixes.

3. **After the PR is merged into `main`**, run `./scripts/docker-release.sh X.Y.Z` with `HEAD` on that merged commit. The script reads `CHANGELOG.md` from the commit it would tag. A missing `## [X.Y.Z] — YYYY-MM-DD` heading exits non-zero and does not create or push `vX.Y.Z`. When the tag is absent and the heading is present, the script creates the annotated tag on that commit, pushes it when `origin` exists, and builds the image from the tag. It does not move a tag that already exists. Do not create the tag by hand before the script.

---

## GitHub release

```bash
gh release create "vX.Y.Z" --title "vX.Y.Z" --notes "$(cat <<'EOF'
## Highlights
- **…** (copy from CHANGELOG ### Highlights)

See CHANGELOG.md for the full technical notes.
EOF
)"
```

Recent example: [v1.19.4](https://github.com/romwil/projectionist/releases/tag/v1.19.4). If `gh` reports the release already exists, update notes only when asked.

---

## CA path proof (pull Hub — not Path A)

Unraid Community Applications installs by **pulling** `romwil/projectionist:…` from Docker Hub. Before promoting production, prove that path:

```bash
# Hub tag exists
docker buildx imagetools inspect romwil/projectionist:X.Y.Z | head -30

# On the maintainer host — pull onto QA sidecar (preferred) or a disposable container.
# Exact recreate commands: host QA-LIFECYCLE / QA-REDEPLOY (Path B = Hub tag).
# Example shape (adjust per host runbook):
ssh "$PROJECTIONIST_DEPLOY_HOST" 'docker pull romwil/projectionist:X.Y.Z'
# Then recreate projectionist-qa from that tag (Path B) — NOT docker build from a git tree (Path A).
```

| Path | Meaning | Valid as CA / release proof? |
|------|---------|------------------------------|
| **B — Hub pull** | `docker pull romwil/projectionist:X.Y.Z` then run | **Yes** — matches Unraid CA |
| **A — host build** | `docker build` on the maintainer host from a checkout | **No** for release/CA proof (WIP / debug only) |
| **C — restart** | Restart existing container | **No** — no new bits |

Interactive UI QA may still use `:8792`, but for a release candidate the sidecar image must be the **Hub tag** (Path B). Document Path A only as secondary WIP iteration — never as “CA tested.” Never park the :8790 app or bind QA to `:8790`.

### Engine direct-play on the QA sidecar

An engine session plays a library file when the QA container can read that file.

Mount the media library **read-only** into `projectionist-qa` at the same container paths production uses for that library. Leave the production container, its mounts, and its settings unchanged. Do not mount production's config volume. Do not mount the Docker socket into QA.

| Library | Read-only container path |
|---------|--------------------------|
| Movies | `/movies` and `/mnt/user/data/media/movies` |
| Television | `/tv` and `/mnt/user/data/media/tv` |
| Preroll | `/preroll` and `/mnt/user/data/media/preroll` |

QA config stays `/mnt/user/appdata/projectionist-qa` → `/config`. Recreate only `projectionist-qa` (`-p 8792:8788`). Never bind `:8790`.

Then set the owner's engine path map so each Plex part path lands on one of those mounts. The Plex prefix and the container prefix have to be different paths; an identity map is rejected. The map is what makes the file readable. On the maintainer host, Plex reports movies under `/data/media/movies` and episodes under `/data/media/tv`, and those files are the library mounted at `/movies` and `/tv`.

```bash
# Owner session cookie. No restart. The next play uses the map.
curl -sS -b "$COOKIE" -X PUT "http://127.0.0.1:8792/api/playback/path-mappings" \
  -H "Content-Type: application/json" \
  -d '{"mappings":[
    {"plex_prefix":"/data/media/movies","container_prefix":"/movies"},
    {"plex_prefix":"/data/media/tv","container_prefix":"/tv"},
    {"plex_prefix":"/data/media/preroll","container_prefix":"/preroll"}
  ]}'
```

A config-only volume with an empty path map does not show the file at the Plex path. The session plan is `plex-fallback` and the reason is `No path mapping for this file`. Set the map before expecting an engine session to play.

## Spin down maintainer QA (after Hub publish)

After a successful Docker Hub publish (`scripts/docker-release.sh`), **spin down the maintainer QA container** (`projectionist-qa` on `:8792`) unless an active Interactive UI QA / Playwright role suite / agent probe is in progress. Spin up again when the next test pass needs `:8792`. Never stop the `:8790` app.

- **Do** stop only QA: `ssh "$PROJECTIONIST_DEPLOY_HOST" 'docker stop projectionist-qa'` (keeps image + volume for a fast `docker start`).
- **Do not** stop, rm, or recreate production `projectionist` / `:8788`.
- Full config / volumes / spin-up / spin-down runbook (host-local, not in this git tree): `/Volumes/appdata/projectionist-qa-scripts/qa-runs/QA-LIFECYCLE.md` (WIP recreate: same folder’s `QA-REDEPLOY.md`).

---

## Post-release verification

```bash
# Hub manifest list (expect docker.distribution.manifest.list.v2+json)
docker buildx imagetools inspect romwil/projectionist:X.Y.Z | head -30

# Digests for :X.Y.Z and :latest should match this ship
docker buildx imagetools inspect romwil/projectionist:X.Y.Z --format '{{.Manifest.Digest}}'
docker buildx imagetools inspect romwil/projectionist:latest --format '{{.Manifest.Digest}}'
# GitHub
gh release view "vX.Y.Z"

# Optional Unraid host (config preserved) — from laptop use ssh "$PROJECTIONIST_DEPLOY_HOST" (not Mac SMB mount)
# ssh "$PROJECTIONIST_DEPLOY_HOST" 'cd /mnt/user/appdata/projectionist && ./rollout.sh X.Y.Z'
# curl -s http://<host>:8788/api/health
# ssh "$PROJECTIONIST_DEPLOY_HOST" 'docker exec -u 1000 projectionist cat /app/.build-info'
```

Confirm About / What’s New shows the new version after the container runs the new image (`/release-notes.json` includes `X.Y.Z`).

A follow-up `chore: refresh release-notes.json timestamp for vX.Y.Z` commit sometimes appears when the generator is re-run after tag — avoid needless churn; one generate-and-commit with the release is enough.

---

## Common failure modes

| Symptom | Cause | Fix |
|---------|--------|-----|
| `generate-release-notes.sh` / docker-release fails on `--require-version`, or the script prints `Refusing to create or push` | Missing `## [X.Y.Z] — YYYY-MM-DD` in `CHANGELOG.md` on the commit that would be tagged | Add the heading (correct dash/date) and run the script again. The script exits before it creates or pushes the tag |
| Docker build: `release-notes.json missing` | Generator not run before image build | `./scripts/generate-release-notes.sh` (docker-release does this; bare `docker build` does not) |
| Unraid Force Update **0 B** / stale UI | Local `:latest` digest mapping not re-resolved | `docker pull` / `rollout.sh` / `unraid-force-pull.sh` — see [DOCKER.md](DOCKER.md) |
| Dockerman “not available” | OCI index with attestations | Always use `scripts/docker-release.sh` (provenance/sbom off) |
| `test_version` fails | Lockstep mismatch among `_version.py`, package.json(s), lockfiles, `pyproject.toml`, or Unraid XMLs | Align every file in the Version parity table (keep the two XML templates identical) |
| Coverage below 74% | Local pytest addopts / CI `--cov-fail-under=74` | Fix tests or coverage before tagging |
| ESLint errors | New violations | Fix to **0 errors** (warnings may remain) |
| buildx / push fails on Mac | No runtime / not logged in | Start Colima or Desktop; `docker login` |
| Agent cut a release unprompted | Violated commit policy | Stop; only ship when user asks |
| “Released” but CA / the maintainer host cannot pull `:X.Y.Z` | Hub publish skipped or failed | Run `./scripts/docker-release.sh X.Y.Z`; do not claim release until Hub inspect works |
| QA “passed” but prod Hub pull differs | QA ran Path A host-built image | Recreate QA from Hub tag (Path B); re-run smoke / UI QA |
| Direct push to `main` | Skipped PR / branch protection | Open a PR; do not force-push `main` |

---

## Agent checklist (copy)

```text
□ User explicitly asked to release / commit+push this ship
□ Version chosen: minor x.x.Y by default (./scripts/patch-release.sh), major x.Y.0 for a headline feature, ultra major Y.0.0 only when the maintainer says so
□ Candidate X.Y.Z-rcN published from main and passed the full QA pass on :8792 (doctor, smoke, browser smoke, what is new)
□ No conflicting WIP version bump; PR into main (no direct main push)
□ Versions aligned (_version.py, root + frontend package.json + lockfiles, pyproject.toml, both Unraid XMLs identical, README badge) — or run ./scripts/patch-release.sh after CHANGELOG
□ Tests: pytest (≥74% cov), npm run test:unit, npm run lint (0 errors), npm run build
□ Page speed before Hub: npm run test:release-perf (docs/RELEASE.md; Actions red does not block rollout)
□ CHANGELOG: release heading for X.Y.Z, Highlights + technical + Verification
□ Docs updated if user-facing
□ (Recommended) Security-touching: pentest harness green
□ Posters visible on Explore
□ ./scripts/generate-release-notes.sh --require-version X.Y.Z
□ 1. ./scripts/docker-release.sh X.Y.Z  → Hub has romwil/projectionist:X.Y.Z
□ 2. Merge PR → main (never direct-push/bypass); docker-release.sh creates and pushes vX.Y.Z only after the changelog heading is on that commit; gh release create with Highlights
□ 3. CA proof: pull Hub tag (Path B) — NOT host docker build (Path A); doctor + smoke if only version files and the changelog changed since the candidate
□ 4. Prod only if asked: ./rollout.sh X.Y.Z (pull-only)
□ Before that rollout, check the production data dir for a stray empty database file (a 0-byte projectionist.db next to the real database). Move it aside. Do not delete a non-empty database.
□ Spin down projectionist-qa (:8792) unless QA campaign still running — never touch prod :8788; never stop the :8790 app
□ Do NOT claim “X.Y.Z released” if Hub lacks :X.Y.Z
```
