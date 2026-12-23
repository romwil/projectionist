# Live Antenna: watch over-the-air TV from a network tuner in Live

**Date:** 2026-12-09 · **Area:** `/live` (guide, player), Admin → Live, `projectionist/live_channels/`, new `projectionist/live_ota/`, `projectionist/web/live_ota_routes.py`
**Spec:** [docs/superpowers/specs/2026-12-09-live-antenna-design.md](../../superpowers/specs/2026-12-09-live-antenna-design.md)
**Status:** accepted (2026-12-09), not started

## What it is

A household with an antenna and a network tuner (HDHomeRun, or anything HDHomeRun-compatible or M3U + XMLTV) sees its broadcast channels in the same Live guide as the Projectionist stations. A source icon on each row tells them apart, and a filter at the top shows All, Projectionist or Antenna. Watching works at home and away from home from the first release. There is no DVR.

## Order of work

Each phase ships behind `features.live_ota_enabled` (default off) and ends at a gate.

| Phase | Scope | Gate |
| --- | --- | --- |
| 0 · Spike | Real tuner → ffmpeg → live fMP4 HLS → hls.js in Chrome and Safari. Measure tune time, CPU per stream, and 608 captions in fMP4 (fall back to TS segments if not). Check the HDHomeRun guide entitlement. Check discovery from bridge and br0 networking. | Tune ≤ 4 s on the LAN; CPU per stream known; caption carriage chosen |
| 1 · Watch antenna TV | `LiveSource` facade (ARCH-007); drivers `hdhomerun`, `hdhr_compatible`, `m3u` with the contract test suite; discovery (broadcast, SSDP, subnet sweep, manual); adopt; channel scan; lineup editor; stream hub with per-quality encoders; remote quality and upload budget; tune routing by `ota:` id; blended guide with source icons and filter; `number_display` + `sort_key`; PSIP passive collection; `Live broadcast` cells | Watch 6.1 on iPad at home and on a phone away from home; two viewers share one tuner; High and Medium run together on one tuner |
| 2 · Guide | Providers: XMLTV URL and file, Schedules Direct, HDHomeRun guide; matching; `live_ota_guide_refresh` task; ratings into the youth gate; preview header art | 7 days of guide for every enabled channel; youth tests pass |
| 3 · Polish | Tvheadend native driver; PSIP idle sweeps; logos; failover across tuners; health cards and notifications; Streams panel; Full motion profile; hardware encode once ENG-006 lands; Help | `docs/RELEASE.md` checklist |

## Decisions already made

- One blended guide; no separate source toggle. Filter state per member, `F` cycles it, `/live?filter=ota`.
- Broad device support from v1 (every HDHomeRun, HDHomeRun-compatible servers, M3U + XMLTV). Encrypted channels (ATSC 3.0 A3SA) and ATSC 3.0 AC-4 audio are unavailable in v1.
- Away-from-home viewing from day one: High 720p / Medium 540p / Low 360p, one encoder per quality actually watched, `remote_upload_budget_mbps` default 10, 2 remote antenna streams per member.
- Youth accounts see antenna channels. A rating above the member's ceiling is blocked; unrated programmes are allowed (`youth_unrated: allow`). A fuller broadcast rating policy comes later.
- Guide: PSIP on by default; setup recommends Schedules Direct; the HDHomeRun guide is offered when the tuner is entitled. Community grabbers are supported through XMLTV URL or file, not bundled.
- 2 encoders by default with software encode.

## Acceptance

- Unit, mocked e2e and playback tests in the spec's Testing section, against `tests/fixtures/fake_hdhomerun.py`.
- Coverage floor (74%) holds; frontend lint 0 errors; `npm run build` passes.
- Device matrix before release: a real HDHomeRun, Threadfin or Dispatcharr in Docker, and a Tvheadend M3U export.

## Docs to update with the build

`docs/ARCHITECTURE.md` and `docs/PLAYBACK_ENGINE.md` (the "HDHomeRun orchestration stays parked" lines: reading a real tuner is now in scope; HDHomeRun emulation for Plex stays parked), `docs/DATA_MODEL.md`, `docs/CONFIGURATION.md`, `docs/HELP.md` (member: the filter; owner: setup and guide sources), `docs/PRIVACY.md` (the three opt-in outside calls), `docs/DOCKER.md` (bridge vs br0 discovery; proxies must not cache playlists), new `docs/LIVE_OTA_DRIVERS.md`.

## Still open

- Exact HDHomeRun model in the maintainer's rig and whether it is ATSC 3.0 capable.
- Watch Together on antenna channels: v1 or later.

---
## Processing note (agent, 2026-12-22)
- Created: none. All three phases shipped, in 1.52.2 and 1.53.0. The board lists them under Shipped without an item ID.
- Outbox: none.
- Needs the person: nothing for this filing. Watch Together on antenna channels stays open.
