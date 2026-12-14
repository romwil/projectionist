# Live Channels — Deferred & discoveries (historical / parked)

**Date seeded:** 2026-07-29  
**Status:** **Sunset / parked (2026-10-20)** — Tunarr-era parking lot. Native Live (**1.37.51+**) plays from `DATA_DIR/live_lineup.json` + library Play. **Do not schedule** HDHomeRun / XMLTV attach, Tunarr Docker orchestration, daypart / `schedule_slots` Chaos wiring, newspaper EPG against Tunarr, or a Plex tuner rebuild. Living product truth: [PRODUCT.md](../../PRODUCT.md).  
**Related (historical):** [implementation plan](./2026-07-29-live-channels-tunarr.md) · [product spec](../specs/2026-07-29-live-channels-tunarr.md)

This file keeps mid-build discoveries for archaeology. Bullets below that still say `deferred` / `in_progress` about Tunarr HDHR, XMLTV, Docker lifecycle, OpenAPI pins, or Plex attach are **parked non-goals** unless product intent reverses — flip them only to record history, do not reopen as a shipping checklist.

**Hygiene reconciliation 2026-09-24** (vs CHANGELOG through **1.35.5**): HELP/CHANGELOG Task 7, mocked e2e `FeatureFlags` + on-now (`e2e/on-now-live-guide.spec.ts`), ready-nudge reset on disable (`reset_live_channels_ready_nudge`), and the former Plex XMLTV attach path (**1.29.10+**, Tunarr-era) were shipped in that stack — do not re-open them as native-Live work. Delight Phase 6 / 1.36 is absorbed into **1.37**; sequencing lives in [PRODUCT.md](../../PRODUCT.md), not here.

---

## How to append

When you discover a gap mid-build (API missing, Tunarr OpenAPI surprise, UX dead-end, host ops finding):

1. Add a dated bullet under the right section below (or **## New discoveries**).
2. Use the item format: **Status**, **Why / note**, **Suggested next phase**, **Owner surface**.
3. Flip status to `done` (leave the bullet; do not delete history) when the gap closes.
4. One-line pointer stays in the implementation plan — keep detail **here**, not scattered in chat.

Statuses: `deferred` | `in_progress` | `blocked` | `done`

---

## Explicitly later (product) — Tunarr-era; **parked / sunset**

### Full newspaper EPG / remote in Projectionist

- **Status:** `parked` (sunset with Tunarr dual-watch era)
- **Why / note:** Historical dual-watch spec (Projectionist `/live` + Plex Live TV). Native Live already ships Guide ↔ Watch; richer newspaper EPG is not scheduled. See also **2026-08-01 — Persona UX Phase 4 park**.
- **Suggested next phase:** None unless product intent reverses — see [PRODUCT.md](../../PRODUCT.md).
- **Owner surface:** household / product

### Daypart programming beyond shuffle / sequential

- **Status:** `parked` (Tunarr `schedule_slots` / daypart — sunset)
- **Why / note:** Was blocked on Tunarr OpenAPI dayparts. Native Live keeps sequential / shuffle / chaos recipes without Tunarr orchestration.
- **Suggested next phase:** None — no Tunarr daypart rebuild.
- **Owner surface:** backend / recipes

### Docker-less cloud AIO as first-class

- **Status:** `parked` (Tunarr sibling packaging — sunset)
- **Why / note:** BYO Tunarr URL / managed sibling are obsolete on the running path (**1.37.51+**).
- **Suggested next phase:** None.
- **Owner surface:** ops / product

### Replacing Plex Live TV chrome

- **Status:** `parked` (intent flipped)
- **Why / note:** Historical “Plex remains the watch surface.” Native Live watches in Projectionist via library Play. Plex Live TV / OTA stays owner-managed outside Projectionist — not a rebuild target.
- **Suggested next phase:** None — no Plex tuner rebuild.
- **Owner surface:** product

### Coax clone / in-app watch

- **Status:** `done` (superseded by native library Play on `/live`)
- **Why / note:** In-app Live watch shipped with native Live (**1.37.51+**); Coax remains vocabulary history only.
- **Suggested next phase:** None.
- **Owner surface:** product

---

## Known engineering gaps (post–Phase 1)

### Guided enable wizard (preflight → pull → wire → Plex attach)

- **Status:** `done` (core path; residual polish OK)
- **Why / note:** Owner Admin Live Channels guided checklist landed 2026-07-29: enable → preflight → lifecycle → publish starters → Plex attach (`POST …/preflight`, `…/lifecycle`, starters propose/publish, `GET …/plex-attach`, status health strip). Plex Pass still owner-confirm (intentional). **Not** first-run `WIZARD_STEPS` setup integration.
- **Suggested next phase:** Residual gaps in **New discoveries** (program IDs, docs, e2e flag type, the maintainer host pilot).
- **Owner surface:** wizard / frontend Config + backend routes

### Publish recipes → Tunarr programming (full path)

- **Status:** `done` (channel create + publish APIs + starter pack + `schedule_slots` client) / residual (richer taste→ID + publish-mode wiring)
- **Why / note:** Orchestrator exists (`live_channels/publish.py`): `POST …/starters/publish`, `POST …/channels/from-collection`, `last_publish_at` / `last_error` persistence, Plex media-source wire best-effort. Scanned program-ID fill landed **1.29.11**. `TunarrClient.schedule_slots` exists (`POST /channels/{id}/schedule-slots`). Residual: publish path still prefers content/manual fill over full shuffle/Chaos schedule-slots recipes; motif matching remains keyword-heuristic.
- **Suggested next phase:** Wire schedule-slots into shuffle/Chaos publish when the maintainer host OpenAPI confirms; tighter motif/genre filters.
- **Owner surface:** backend

### Full Docker / Unraid orchestration (exposed pull/start/stop)

- **Status:** `done` (owner API + Engine path) / `deferred` (the maintainer host hardening)
- **Why / note:** `TunarrDockerLifecycle` + `POST /api/admin/live-channels/lifecycle` (`pull` / `start` / `stop` / `ensure_running`) gated by orchestration settings/env; disable keeps volume. Unraid CA template exposes optional **Docker Socket** path (empty Default / `Required="false"` — off by default); owners enable host `/var/run/docker.sock` for managed Tunarr. Unraid CA / compose keep the socket opt-in (empty Default). Production rollout may mount `/var/run/docker.sock` when the owner asks (`MOUNT_DOCKER_SOCK=1` in appdata `.env` / `rollout.sh`). Remaining Unraid volume/network hardening and measured resource numbers still wait on Phase 0.
- **Suggested next phase:** Phase 0 ops pilot before declaring managed Docker “certified” on host.
- **Owner surface:** backend / ops

### Household on-now Dashboard / inbox nudges

- **Status:** `done` (core path + P0 residual trust)
- **Why / note:** Household delight landed 2026-07-29: `GET /api/live-channels/on-now` + `OnNowPanel` on Dashboard/Explore; ready nudge via `related_id=live-channels-ready`. **Closed residuals:** disable→re-enable clears ready-nudge dedupe; mocked e2e On now + `/live` guide smoke (`e2e/on-now-live-guide.spec.ts`). Tunarr guide field shapes still best-effort pending the maintainer host pilot. **Do not regress this status** when updating wizard/publish docs.
- **Suggested next phase:** Guide field-shape validation on the maintainer host pilot.
- **Owner surface:** household / frontend Dashboard + notifications

### OTA / existing Live TV coexistence (multi-tuner)

- **Status:** `done` (attach copy + soft detect + channel-number auto-avoid)
- **Why / note:** Plex supports multiple tuners. Attach checklist matches real Plex UI: Tuner Setup = discovery + ZIP gate; EPG Location never offers XMLTV (first screen or channel-mapping) — finish wizard with a temporary ZIP-code lineup. Tunarr streams work; guide titles stay wrong until XMLTV is attached via a working path. Verified on the maintainer host: Device Settings / DVR Settings / EPG dropdown have no XMLTV paste for HDHomeRun-style devices on this Plex build — do not claim DVR Settings → XMLTV. Soft probe via `/livetv/dvrs` and `/livetv/tuners` surfaces “Existing Live TV setup detected…” when PMS answers; failures stay `unknown`. **Channel-number collision auto-avoid:** craft/publish skip occupied OTA majors beyond the 100+ floor (`collect_plex_occupied_channel_numbers` + `next_channel_number(..., occupied=)`). **API attach landed in 1.29.10** (`POST …/plex-attach-guide`).
- **Suggested next phase:** the maintainer host pilot with real OTA + Tunarr to validate occupied-number probe shapes.
- **Owner surface:** Admin → Live Channels → Plex attach

### Reliable Plex Pass / Live TV entitlement detection

- **Status:** `done` (owner confirm in preflight) / `deferred` (auto-detect)
- **Why / note:** Preflight accepts `plex_pass_confirmed` and persists on Tunarr settings; auto-detection still returns `unknown` without a stable Plex signal.
- **Suggested next phase:** Detection if Plex exposes a reliable signal later.
- **Owner surface:** backend / wizard

### Tunarr always-transcodes + ~1GB image / GPU needs

- **Status:** `deferred` (constraint / discovery)
- **Why / note:** Spec + preflight soft-warn: ~1GB amd64 image, always-transcode, soft-transcode OK for one stream; GPU optional soft check only (`preflight.py` gpu check always `ok: true` with messaging). Ops pilot (the maintainer host) still unchecked for measured RAM/CPU.
- **Suggested next phase:** Phase 0 ops pilot numbers → keep preflight copy honest; no hard block for v1.
- **Owner surface:** ops / wizard

### Tunarr no admin auth → keep admin off LAN

- **Status:** `deferred` (constraint)
- **Why / note:** Documented on `TunarrClient`: no Tunarr admin auth — Projectionist must call on the trusted host network; admin UI not published to LAN. Must stay a hard product/ops rule, not a Tunarr UI escape hatch.
- **Suggested next phase:** Enforce in Docker port publishing / docs (Task 7).
- **Owner surface:** ops / backend

### OpenAPI stability / pin `1.3.x` + contract tests

- **Status:** `deferred`
- **Why / note:** Default image tag pinned to `chrisbenincasa/tunarr:1.3.9` (verified on Docker Hub; the maintainer host settings match). Client unit tests exist; **no** OpenAPI contract/snapshot tests. Digest pin + OpenAPI gap list still tied to the maintainer host Phase 0 (still unchecked).
- **Suggested next phase:** Phase 0 pilot → pin exact tag → add contract tests against recorded fixtures.
- **Owner surface:** backend / ops

### Zero-click Plex DVR attach not possible

- **Status:** `done` (wizard helpers) / `deferred` (zero-click — impossible)
- **Why / note:** `GET /api/admin/live-channels/plex-attach` + Config checklist with copy URLs + discovery probe. Zero-click attach remains unavailable via public Plex APIs — product constraint, not a missing wizard step.
- **Suggested next phase:** None for zero-click; keep copy honest in HELP.
- **Owner surface:** wizard

### Maintainer Unraid ops pilot

- **Status:** `deferred` / `blocked` (host access)
- **Why / note:** Plan Task 0 unchecked: pin Tunarr on the maintainer host, 2 channels → Plex, measure image/RAM/CPU, confirm OpenAPI coverage and HDHR/XMLTV acceptance. Deferred until maintainer runs pilot; host runbooks stay off the product tree.
- **Suggested next phase:** Phase 0 before declaring managed Docker “done.”
- **Owner surface:** ops

### Tunarr certified-service + setup test

- **Status:** `done`
- **Why / note:** `"tunarr"` is in `CERTIFIED_SERVICES`; `test_tunarr` reachability check exists in `setup.py` (version + channel count best-effort).
- **Suggested next phase:** None for v1 core; refresh messages if OpenAPI shapes change post-pilot.
- **Owner surface:** backend / wizard

### Collection → channel API + Admin Live Channels surface

- **Status:** `done` (core path; starter pack propose/publish shipped)
- **Why / note:** `POST /api/admin/live-channels/channels/from-collection` + starter pack propose/publish; Admin/Config Live Channels surface with status, preflight, lifecycle, publish, plex-attach. **2026-07-29 craft build:** custom craft form + `POST …/channels/publish`, collection one-tap, manage list with refill/delete, `GET …/craft-options`. Owner “re-run starter pack” additive polish still in Strong candidates (optional; core starter pack is done).
- **Suggested next phase:** Strong-candidate polish if capacity; otherwise ship docs.
- **Owner surface:** backend / wizard

### Custom craft (name / number / motif / rules) lagged behind starters

- **Status:** `done` (2026-07-29)
- **Why / note:** Starters existed but owner could not craft a custom station or manage/delete from Admin — felt “no way to craft/publish.” Landed: craft vocabulary form, collection publish UI, Your stations refill/delete, HELP owner steps.
- **Suggested next phase:** Wire schedule-slots into shuffle/Chaos publish + richer motif→ID matching (client method already landed).
- **Owner surface:** Admin → Live Channels

### Strong candidates (same release if capacity)

From the spec — park here so they are not forgotten if capacity allows after core delight:

| Item | Status | Owner surface |
|------|--------|---------------|
| Auto-refresh programming after library sync / arrivals | `deferred` | backend |
| Gap fillers from trailers/extras | `done` (1.29.19 — multi-path union filler list + attach + pad ≤15m + jump-start repair) | Installation / Stations |
| Channel number ranges (virtual 100+) vs OTA | `done` (copy + 100+ floor + occupied auto-avoid) | craft/publish skip Plex OTA majors via `collect_plex_occupied_channel_numbers` |
| Owner “re-run starter pack” (additive; no wipe) | `deferred` (core starter pack propose/publish is `done`) | wizard |
| Ephemeral “tonight’s queue” shelf | `deferred` | household |

---

## New discoveries

<!-- Agents: append dated bullets below. Example:

### 2026-07-29 — Example title
- **Status:** `deferred`
- **Why / note:** …
- **Suggested next phase:** …
- **Owner surface:** …
-->

### 2026-07-30 — Cold HLS / deep playhead → Plex “session has ended” (1.29.18)

- **Status:** `done` (the maintainer host evidence + code in **1.29.18**)
- **Why / note:** Guide titles were real (Flight 7500 / Alien³ / Bonhoeffer / Alice) but Plex play failed. From Plex container, cold Chaos `.ts` timed out at **0 bytes**; Tunarr logs showed `Stream not ready yet` / `No master playlist` while ffmpeg used huge mid-program `-ss` (Chaos **267m** into Bonhoeffer — past EOF). Plex: `Session appears to have died from under us`. **Fix:** `prepare_channels_for_playback` start-over when cold+deep or past EOF, aggressive media-playlist + MPEG-TS warm, keepalive scheduler (~3 min), hooked on publish / lifecycle / attach-guide + `POST …/prepare-playback`. After align+warm, all four channels delivered ~2.5 MB/10s from Plex container.
- **Suggested next phase:** Optional XMLTV programme-icon host rewrite (still `127.0.0.1` for posters; channel icons already LAN). Desktop Direct Stream remains Tunarr#718 secondary tip.
- **Owner surface:** Plex Live TV / publish / attach / Admin prepare-playback

### 2026-07-29 — `TunarrClient` schedule-slots gap

- **Status:** `done` (client method) / residual (publish wiring)
- **Why / note:** `TunarrClient.schedule_slots` now calls `POST /channels/{id}/schedule-slots`. Module docstring mapping for shuffle/Chaos is accurate for the client. Residual: Live Channels publish still fills via scanned program IDs / manual content more than full random-slot schedule recipes.
- **Suggested next phase:** Wire schedule-slots into shuffle/Chaos publish after the maintainer host OpenAPI confirmation.
- **Owner surface:** backend

### 2026-07-29 — Package docstring lag

- **Status:** `deferred` (docs hygiene)
- **Why / note:** `live_channels/__init__.py` may still describe earlier scaffolding; wizard/publish/on-now have landed. Refresh when exporting public API surface for shipping.
- **Suggested next phase:** Shipping PR / Task 7 hygiene.
- **Owner surface:** backend

### 2026-07-29 — Household delight residuals (post on-now land)

Household on-now / Dashboard / Explore / ready nudge is largely **done** (`GET /api/live-channels/on-now` + `OnNowPanel`; ready nudge once-ever via `related_id=live-channels-ready`). Admin guided wizard + publish is also **done** (core) — do not claim either incomplete when syncing. Residual gaps:

#### No e2e for on-now

- **Status:** `done` (mocked Playwright; **1.29.x** / Phase E stretch CHANGELOG)
- **Why / note:** `e2e/on-now-live-guide.spec.ts` + `mockLiveChannelsHousehold` + `FeatureFlags.live_channels_*` defaults shipped. Matches the household on-now “do not regress” note above. Live Tunarr field-shape certification is still the maintainer host Phase 0 (separate bullet).
- **Suggested next phase:** Optional wizard e2e when Admin Live craft needs UI coverage.
- **Owner surface:** household / e2e

#### Ready nudge does not reset on disable/re-enable

- **Status:** `done` (`reset_live_channels_ready_nudge` + `delete_notifications_by_related` on Live disable)
- **Why / note:** CHANGELOG Phase E stretch records disable→re-enable clearing the ready-nudge dedupe. Do not re-open this as a missing feature.
- **Suggested next phase:** None for v1 core.
- **Owner surface:** household / notifications

#### Tunarr guide field shapes best-effort

- **Status:** `deferred` / `blocked` (live Tunarr)
- **Why / note:** On-now parsing is best-effort against assumed guide shapes; needs live Tunarr validation on the maintainer host pilot before treating guide mapping as certified.
- **Suggested next phase:** Phase 0 the maintainer host pilot → adjust parsers / fixtures.
- **Owner surface:** backend / ops

#### HELP / CHANGELOG for Live Channels

- **Status:** `done` (Task 7 shipped across **1.29.x–1.35.x** Highlights)
- **Why / note:** Member `/live` HELP, owner Live Channels under `## For owners`, `CONFIGURATION.md` nest/flag/env, and many CHANGELOG Highlights (craft, attach, tune, job rail, phone admin) are on trunk through **1.35.5**. Residual docs belong with new work, not this parking-lot item.
- **Suggested next phase:** None — do not treat Task 7 as open.
- **Owner surface:** docs

### 2026-07-29 — Wizard/publish residuals (post enable-flow land)

Wizard agent completed guided Admin enable + publish APIs. Remaining gaps called out at handoff:

#### Full Tunarr programming still empty/manual until scanned program IDs

- **Status:** `done` (core path in **1.29.11**) / residual (richer taste→ID matching, TV-library wait)
- **Why / note:** the maintainer host root cause: wired Plex media source left libraries `enabled: false` → empty lineups → Plex “session has ended” + empty guide. **1.29.11** enables Movies/TV, kicks scan, fills `content` lineup rows from scanned program IDs (keyword/name fallback), defaults `fill_programming=true`, and surfaces `guide_index` in Admin status. Residual: TV scan may still be queued at first publish; taste/motif matching is keyword-heuristic not full Tunarr schedule-slots.
- **Suggested next phase:** Wire `schedule_slots` into shuffle/Chaos publish + tighter motif/genre filters; wait-for-scan UX.
- **Owner surface:** backend / publish / Admin status

#### HELP / CONFIGURATION / CHANGELOG Task 7 not fully shipped

- **Status:** `done` (CONFIGURATION + member/owner HELP dual-watch) / residual (CHANGELOG Highlights if not yet coupled to a release)
- **Why / note:** `CONFIGURATION.md` nest/flag/env is in. Member HELP documents `/live` (Guide / Watch / pop-out / Plex dual-watch); owner Live Channels section stays under `## For owners` (moved before Related so members do not see Tunarr craft). CHANGELOG `### Highlights` still couples to the shipping release that bumps Live UX.
- **Suggested next phase:** Release notes when Phase 1–2 Live UX ships.
- **Owner surface:** docs

#### Exact Tunarr 1.3.x pin + OpenAPI gap list tied to the maintainer host Phase 0

- **Status:** `deferred` / `blocked` (host access)
- **Why / note:** Default image tag is now `chrisbenincasa/tunarr:1.3.9` (Hub-verified; the maintainer host pinned the same). Digest pin, measured RAM/CPU, HDHR/XMLTV acceptance, and durable OpenAPI gap backlog still require the maintainer host Phase 0 pilot (Task 0) for full closure.
- **Suggested next phase:** Phase 0 the maintainer host ops pilot → pin + contract fixtures.
- **Owner surface:** ops / backend

#### e2e `FeatureFlags` type lacks `live_channels_enabled`

- **Status:** `done`
- **Why / note:** `e2e/fixtures/api-mocks.ts` exports `FeatureFlags` with `live_channels_enabled` / `live_channels_ready` (plus defaults in `mockFeatures` / `mockCuratorApis`). Mocked On now + Live guide smoke: `e2e/on-now-live-guide.spec.ts` + `mockLiveChannelsHousehold`.
- **Suggested next phase:** Optional wizard e2e when Admin Live craft needs UI coverage.
- **Owner surface:** e2e / frontend

### 2026-07-29 — Plex UI has no XMLTV paste for HDHomeRun/Tunarr (the maintainer host)

- **Status:** `done` (API attach **1.29.10**; later attach/repair honesty through **1.35.x**)
- **Why / note:** Owner screenshots on the maintainer host confirm Device Settings, DVR Settings, and Tuner Setup EPG Location have **no** XMLTV URL field for the Tunarr HDHomeRun-style device — only commercial ZIP lineups in the wizard. 1.29.9 owner tip (“DVR Settings → add/switch XMLTV”) was false; 1.29.10 corrects attach/HELP/Config copy and lands Admin Attach via PMS API (separate XMLTV DVR; OTA cloud DVR preserved). Verified on the maintainer host (DVR 8 cloud + DVR 12 XMLTV). Later releases added dead-tuner reregister and job-rail honesty — do not treat attach as unshipped.
- **Suggested next phase:** None for zero-click (still impossible). Residual: never Repair Plex from QA agents; Refresh stays the default.
- **Owner surface:** Admin → Live Channels → Plex attach / HELP

### 2026-07-30 — HDHR tune empty despite real guide titles

- **Status:** `done` (the maintainer host hotfix + code in **1.29.14**)
- **Why / note:** Guide/XMLTV showed real titles (Detective Dee / 2001 / etc.) but Plex play failed with “This live TV session has ended.” Root cause: Tunarr container had only `/config` — no `/data/media` mount matching Plex file paths. Cold `.ts` tune returned HTTP 200 with 0 bytes (`No master playlist found` → concat exit → session close) while ffmpeg tried mid-program `-ss` over `http://plex/library/parts/...`. Warm streams worked once HLS segments existed. **Fix:** mount host media at the same path Plex reports (`/mnt/user/data/media:/data/media:ro`); Projectionist `tunarr.media_binds` / `PROJECTIONIST_TUNARR_MEDIA_BINDS` + recreate-on-missing-binds. Residual: Plex **desktop** apps may still hit Tunarr#718 Direct Stream quirk — prefer web client or disable Direct Stream if needed.
- **Suggested next phase:** Optional GPU `/dev/dri` for soft-transcode; document client workaround in HELP.
- **Owner surface:** ops / docker lifecycle / Plex Live TV

### 2026-07-30 — Owner still “session has ended” after media binds (follow-up)

- **Status:** `done` (the maintainer host hotfix + code in **1.29.15**)
- **Why / note:** Post-bind, Tunarr MPEG-TS from Plex container was healthy (~2–5 MB / 18–25s on `:18765`). Owner failures were compounded by (1) Tunarr `plexStream.streamPath` still `network` (now forced `direct` when binds exist), (2) a **dead enabled** leftover grabber at `http://<host>:7007/api/channels.m3u` (empty deviceId) causing “3 Sources” / duplicate plexomat noise — deleted via `DELETE /media/grabbers/devices/10` (OTA + Tunarr kept), (3) Tunarr 1.3.9 HDHR is on the **HTTP** port (mapped `18765`), not container `5004`/`15004` (nothing listens there), (4) Plex grabber logs still show Tunarr#718-class Direct Stream / matroska AAC extradata deaths on desktop — HELP documents web client or disable Direct Stream.
- **Suggested next phase:** Optional stop publishing unused `5004→15004` remap; GPU soft-transcode.
- **Owner surface:** ops / plex_attach prune / Tunarr plex-settings / HELP

### 2026-07-29 — Tunarr airing / consumption progress

#### Airing progress derived from guide start/stop (landed)

- **Status:** `done`
- **Why / note:** Tunarr `TvGuideProgram` (`GET /channels/{id}/now_playing`, guide lineups) exposes `start` / `stop` / `duration` (ms) and optional `isPaused` / `timeRemaining` — **no** dedicated percent field. Projectionist now derives `started_at` / `ends_at` / `seconds_elapsed` / `seconds_remaining` / `percent` on on-now program objects; Admin status adds `airing[]` + `sessions` (`GET /sessions`) + `guide_status`. Household On now card and Admin health strip surface progress; Plex remains the watch surface.
- **Suggested next phase:** Validate field shapes on the maintainer host pilot (same as guide residuals).
- **Owner surface:** backend / household / Admin Config

#### Media-source library sync/scan progress not on public REST

- **Status:** `done` (basic poll in **1.29.11**)
- **Why / note:** Tunarr exposes `GET /media-sources/{ms}/{lib}/status` with `state` / `percentComplete`. Admin `guide_index.media_libraries` surfaces enabled count + scanning count; not a full progress bar UX yet.
- **Suggested next phase:** Optional richer progress UI while Movies/TV scan.
- **Owner surface:** backend / Admin only

#### Channel lineup-cycle “consumption” (startTime % duration)

- **Status:** `deferred`
- **Why / note:** Channel objects carry schedule anchor `startTime` + cycle `duration` (ms). That is how Tunarr places the playhead in the lineup, but it is not the same as “how far through the current program.” We expose **program** consumption; cycle-level progress was not product-useful for v1 on-now.
- **Suggested next phase:** Only if owners need “how deep into tonight’s loop” diagnostics.
- **Owner surface:** Admin / backend

#### Programming fill progress (how full is the lineup)

- **Status:** `deferred`
- **Why / note:** No first-class “lineup fill %” API. Closest signals are programming/lineup payloads and guide cache (`GET /guide/status` — lastUpdate / guideTimes / channelIds), which we surface on Admin status as `guide_status` but do not invent a fill percent from.
- **Suggested next phase:** After richer program-ID publish; optional heuristic from programming length vs target window.
- **Owner surface:** Admin / backend

---

## 2026-08-01 — Persona UX Phase 4 park (after Phase 1–2 polish)

Parked from the persona UX build plan. **Do not schedule these until Phase 1 (Live chrome + Admin Live IA/glossary) and Phase 2 (member HELP/README + On now coherence) have shipped.** They are delight / residual — not blockers for dual-watch or household Live.

### Newspaper EPG / remote chrome in Projectionist

- **Status:** `deferred` (parked behind persona UX Phase 1–2)
- **Why / note:** Richer newspaper EPG / remote chrome beyond the current Guide ↔ Watch gasp surface. Overlaps **Full newspaper EPG / remote in Projectionist** above; keep one product decision — Projectionist stays dual-watch with Plex, not a full EPG product replacement.
- **Suggested next phase:** Post–Phase 1–2 UX polish / roadmap residual delight.
- **Owner surface:** household `/live` / product

### Member weekly-rail Live slot

- **Status:** `deferred` (parked behind persona UX Phase 1–2)
- **Why / note:** Put a Live / On now slot into the member **For you** weekly rail (or adjacent delight) so “something’s on” shows up in the weekly habit loop — not only Explore’s On now strip. Requires Phase 2 On now language + ready nudges to feel coherent first.
- **Suggested next phase:** After Phase 2 On now / ready-nudge work.
- **Owner surface:** Explore / weekly rail / household

### Channel logo publish (end default Tunarr marks in Plex)

- **Status:** `done` (P0 residual trust)
- **Why / note:** LAN logo URL + per-station art landed **1.29.25**. Stock Tunarr `/images/tunarr.png` is no longer used as a fallback — `resolve_channel_icon_url` returns empty without preferred art, and `apply_station_icons` clears residual stock marks so Plex does not show default Tunarr logos.
- **Suggested next phase:** Optional richer collection/title art when Plex posters are LAN-unreachable.
- **Owner surface:** Admin Live Channels / publish / Plex guide

### First-run `WIZARD_STEPS` Live integration

- **Status:** `deferred` (parked behind persona UX Phase 1–2)
- **Why / note:** Soft “Put your library on the air” CTA after libraries map is Phase 1 (P1-O4). Hard-gating Live into the 3-step first-run wizard (`WIZARD_STEPS`) stays optional and later — must not block first boot.
- **Suggested next phase:** After Phase 1 soft CTA proves out; optional hard gate only if product wants it.
- **Owner surface:** first-run wizard / Admin onboarding

### Craft honesty edges (motif soft-caps messaging)

- **Status:** `done` (P0 residual trust)
- **Why / note:** Motif / taste / filtered craft still sample under a soft cap (~30–80) while collection/show full-run fills up to 1000. Admin craft preview + publish feedback now surface `fill_mode` / `soft_capped` / soft-cap honesty copy (`craft_soft_cap_honesty`, `craftSoftCapHonestyNote`).
- **Suggested next phase:** Optional gap→station handoff after craft honesty (Phase B Love).
- **Owner surface:** Admin Live Channels craft / publish feedback

---

## 2026-09-24 — Phase 6 hygiene (docs only)

Reconciled this living log against CHANGELOG through **1.35.5** as part of **v1.36.3** craft hygiene. No product behavior change.

- **Status:** `done` (docs reconciliation)
- **Why / note:** Several discovery bullets still said `deferred` / `open` after the feature shipped (mocked on-now e2e, ready-nudge reset, HELP/CHANGELOG Task 7, XMLTV attach). Flipped those to `done`. Residual Tunarr Phase 0 / schedule-slots items are **parked** (see banner) — not a 1.37 shipping checklist. Living roadmap: [PRODUCT.md](../../PRODUCT.md).
- **Suggested next phase:** None for Tunarr leftovers; do not schedule newspaper EPG or `WIZARD_STEPS` Live hard-gate.
- **Owner surface:** docs / coordinator

---

## 2026-10-20 — Native Live sunset pass (docs only)

- **Status:** `done` (park Tunarr-era deferred list)
- **Why / note:** Runtime is native Live (`live_lineup.json` + library Play). Marked HDHR/XMLTV/daypart/orchestration / Plex tuner rebuild as **sunset/parked**. Product sequencing moved to [PRODUCT.md](../../PRODUCT.md).
- **Suggested next phase:** Tranche B sunset pass for residual Tunarr copy in CONFIGURATION / UI strings (not this file).
- **Owner surface:** docs / product
