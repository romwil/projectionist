# Live Antenna: over-the-air tuner channels in Live — design

**Status:** accepted · **Date:** 2026-12-09 · **Area:** Live (`/live`), Admin → Live, `projectionist/live_channels/`, new `projectionist/live_ota/`, engine (ffmpeg live HLS)
**Companion drop:** `docs/roadmap/accepted/2026-12-09-live-antenna.md`
**Builds on:** [Live Guide redesign](2026-11-29-live-guide-design.md) · [PLAYBACK_ENGINE](../../PLAYBACK_ENGINE.md) (ENG-009 facade)

## Summary

Projectionist Live gets a second source, **Antenna**: over-the-air (OTA) broadcast channels from a network tuner on the household LAN, blended into the same guide as the existing Projectionist stations and played through the same player. A source icon at the front of each row tells them apart, and a quick filter at the top narrows the guide to All, Projectionist, or Antenna. Browse, focus, Watch, channel up/down, the guide, captions and Share all work the way they work today.

The owner adds the tuner from Admin. They scan the network, adopt a tuner, run a channel scan, choose which channels to show, and attach a guide (XMLTV) source.

### Goals

- Admin can discover, adopt, scan and manage one or more network tuners without leaving Projectionist.
- Projectionist is open source, so it supports a wide range of tuners: every SiliconDust HDHomeRun, HDHomeRun-compatible servers, and anything that publishes an M3U playlist with XMLTV. Drivers are pluggable so the community can add more.
- Admin can map the channel lineup: turn channels on or off, rename, renumber, reorder, set logos, and remove duplicate channels.
- Admin can attach guide data from the tuner's own guide, Schedules Direct, broadcast PSIP, or any XMLTV URL or file, and match guide channels to tuner channels.
- Antenna channels appear in the one Live guide, next to Projectionist stations, as soon as one is enabled.
- Picking an antenna channel plays live TV within about 4 seconds of Watch, at the live edge, **at home or away from home from day one**.
- Two viewers on the same antenna channel at the same quality share one tuner and one transcode.

### Non-goals

- No DVR. No recording, no series passes, no pause-and-rewind buffer beyond the few seconds the HLS window already holds.
- No start-over. An antenna channel always joins at the live edge.
- No DRM-protected broadcasts. Encrypted ATSC 3.0 channels (A3SA) are listed as unavailable and cannot be enabled.
- No change to how Projectionist stations are built, scheduled or played.
- No Plex Live TV / DVR setup. Projectionist reads the tuner directly.
- No cable (CableCARD) or satellite sources in v1, though the driver interface leaves room for them.

### Success criteria

| Measure | Target |
| --- | --- |
| Watch to first frame, tuner idle | ≤ 4 s on the LAN, ≤ 6 s remote |
| Channel change inside Antenna | ≤ 4 s |
| Live latency behind broadcast | ≤ 10 s |
| Viewers per tuned channel | Unlimited, one tuner in total and one transcode per quality in use |
| Admin: tuner found to first channel playing | ≤ 5 minutes, no docs needed |
| Viewer UI difference from Projectionist Live | The source icon, the filter, the quality choice away from home, and the busy-tuner message |

## Current Live module

Live today is a single source of Projectionist-built stations that play library files at the scheduled offset. Antenna has to fit behind the same four calls the player already makes. Read from `main` at `6b406d4` (2026-12-09).

| Concern | Where it lives | How it works today |
| --- | --- | --- |
| Lineup store | `live_channels/native_schedule.py`, `{DATA_DIR}/live_lineup.json` | Channels and their week of programmes. Tunarr was seeded once and is no longer called. |
| Guide | `GET /api/live-channels/guide?hours=`, `guide_cache.py` | Stale-while-revalidate snapshot, 1–12 h. Rows are `{id, name, number:int, icon_url, now, next, programs[]}`. |
| On now | `GET /api/live-channels/on-now` | Now/next per channel, youth-filtered. |
| Tune | `POST /api/live-channels/tune` → `play_source_for_channel()` | Starts a library Play session at the elapsed offset. Returns `{ok, channel_id, stream_url, session_id, offset_ms, is_flex, ends_at, next_title, playback_kind:"hls", source:"projectionist"}`. |
| Stream | `stream_url` from the Play session (Plex HLS rewrite or engine fMP4 HLS) | `/api/live-channels/stream/...` is a legacy Tunarr proxy and now returns 404. |
| Player | `LivePlayer.tsx` (hls.js), `LiveWatchPage.tsx` | Calls `tuneLiveChannel()`, loads `stream_url`, handles flex/slate, captions, retries. |
| Guide UI | `LivePage.tsx`, `LiveGuide.tsx`, `LiveGuidePreview.tsx`, `LiveProgramSheet.tsx` | Selecting is not tuning; Watch tunes. Share uses `/live/watch?channel=<id>`. |
| Admin | `pages/admin/LiveChannelsSection.tsx`, `LiveChannelsStudio.tsx`, `/api/admin/live-channels/*` | Station building, publish, Plex attach. |
| Engine | `projectionist/engine/` (`session.py`, `remux.py`, `profiles.py`) | Session-scoped fMP4 HLS from ffmpeg. Path tokens, no auth header, 6 h token TTL. |
| Youth gate | `youth/rating_gate.py` | Blocks tune and playlist fetch when the programme is above the member's ceiling. |

### Constraints this spec has to respect

- **Channel numbers are integers.** `guide.py` casts `number` with `int()`. OTA channels are `6.1`, `6.2`, `29.4`, so the row needs a display number and a separate sort key.
- **Channel ids are flat strings.** Antenna ids need a namespace (`ota:` prefix) so `tune`, Share links and the player can route without guessing.
- **One playback session per viewer.** The Live Guide design forbids a second HLS session for a preview. Antenna keeps that rule.
- **The shipped compose files use Docker bridge mode** (`docker-compose.yml` maps `8788` and `8791`). UDP broadcast discovery does not cross the bridge. Installs on macvlan or \`br0\` (the maintainer's production) can use broadcast, so discovery must handle both (Admin → Find a tuner).
- **Architecture docs say HDHomeRun orchestration is parked** (`docs/ARCHITECTURE.md`, `docs/PLAYBACK_ENGINE.md`). That note is about using HDHomeRun emulation to feed Plex. This spec reads a real tuner directly and needs those two lines updated when it is accepted.
- **ffmpeg ships in the image** (Debian `ffmpeg`). Hardware encode detection (`playback_hardware`, ENG-006) is accepted but not started, so v1 must work with software encode.

## Viewer experience

Antenna channels and Projectionist stations share one guide. A small source icon at the front of each row and a filter at the top are the only new things a viewer sees.

### Blended guide

- **One grid.** The guide lists every enabled channel from both sources in a single grid, using the same component, scrolling, now-line and preview header as today.
- **Source icon.** Each row's channel column starts with a 16 px icon before the number: `settings_input_antenna` for Antenna, `live_tv` for a Projectionist station. The icon has an `aria-label` ("Antenna channel", "Projectionist channel") and is part of the cell's accessible name. The watch OSD shows the same icon beside `LIVE`.
- **Quick filter.** A compact segmented control at the top of the guide, `All · Projectionist · Antenna`, with the icon and a count on each (`Antenna 23`). It shows only when both sources have channels. With one source, Live looks exactly as it does today.
- **Filter state.** The choice is kept per member (`playback_prefs`, with `localStorage` for the first paint) and appears in the URL as `/live?filter=ota`. A Share link to a channel opens the guide on All, with that channel focused.
- **Keyboard.** `F` cycles the filter. It is added to the Live input map and to Help.

### Order and numbers

- Rows sort by number, so antenna `6.1` sits between station `6` and station `7`. The owner can change this in Admin → Live: **By number** (default), **Antenna first**, or **Projectionist first**.
- If a station and an antenna channel would show the same number, Admin flags it. Typing `6` on the remote jumps to station 6 if it exists, otherwise to `6.1`. Typing `6.1` or `61` jumps to 6.1.
- Channel up/down moves through the rows as filtered, so with the filter on Antenna it stays on antenna channels.

### What stays the same

| Action | Behaviour on an antenna channel |
| --- | --- |
| Focus vs Watch | Selecting never tunes. Watch, Enter, a double-click, or a second tap tunes. |
| Preview header and program sheet | Same layout. Art is the programme icon from the guide, else the channel logo. There is no Craft theme line; the network affiliate takes that spot (`ABC · KAAA`). |
| Warm-up screen | Same metadata: programme title, channel, ends-at. |
| Captions | The CC button reads the broadcast captions (608/708) carried into the stream. |
| Share | Same popover and QR. Link is `/live/watch?channel=ota:<channel-id>`, no token. |
| Youth accounts | Same gate, using the TV rating from the guide. |

### What is different, on purpose

- **Channel numbers** show as broadcast numbers (`6.1`).
- **No guide data.** A channel with no guide shows one bar across the grid labelled with the channel name and `Live broadcast`. It still plays.
- **Quality away from home.** Antenna streams start at a quality that suits the connection (Playback pipeline → Remote viewing). The player's existing quality menu lists `Auto · High 720p · Medium 540p · Low 360p`.
- **All tuners busy.** Watch on a channel nobody is tuned to, with every tuner in use, shows: `Both antenna tuners are in use. You can join a channel that's already on:` followed by those channels as buttons. Joining a channel someone is watching never needs a free tuner.
- **Weak signal.** If the tuner stops sending data, the player shows `The signal on 6.1 dropped. Trying again…` and retries the tune 3 times before showing an error with a Try again button.

## Architecture

A new package, `projectionist/live_ota/`, owns tuners, the antenna lineup, guide data and live stream sessions. The existing Live routes call a thin `LiveSource` facade, so the guide, tune and player code do not branch on hardware.

```mermaid
flowchart LR
  P[Live page + player<br/>guide · Watch · hls.js] --> R[Live routes<br/>/guide · /on-now · /tune]
  R --> F[LiveSource facade<br/>routes by ota: id prefix]
  F --> PS[ProjectionistSource<br/>stations · library Play]
  F --> AS[AntennaSource<br/>antenna lineup · tune]
  AS --> DB[(Lineup + guide<br/>ota_channels · ota_programs)]
  AS --> HUB[Stream hub<br/>one reader per channel,<br/>one encoder per quality]
  T[Network tuner on the LAN<br/>HDHomeRun · M3U] -- MPEG-2 TS --> HUB
  X[XMLTV guide providers<br/>PSIP · Schedules Direct · URL] -- every 6 h --> DB
  A[Admin → Live → Antenna<br/>discover · adopt · map] --> DB
  HUB -. fMP4 HLS, one token per viewer .-> P
```

The player never talks to the tuner. Every antenna stream goes through the hub, which runs one transcode per tuned channel and quality, and gives each viewer their own token.

### LiveSource facade

`projectionist/live_channels/sources.py` defines one interface with two implementations: the existing stations (`ProjectionistSource`, wrapping today's functions unchanged) and `AntennaSource`.

```python
class LiveSource(Protocol):
    id: str                      # "projectionist" | "ota"
    def status(self, settings) -> SourceStatus: ...          # ready, channel_count, label, icon
    def guide(self, settings, *, hours, youth_max_rating) -> GuideSnapshot: ...
    def on_now(self, settings, *, youth_max_rating) -> GuideSnapshot: ...
    def tune(self, db, settings, user, channel_id) -> TuneResult: ...
    def leave(self, user, channel_id, session_id) -> None: ...
```

Routing is by channel id. An id starting with `ota:` goes to `AntennaSource`; anything else goes to `ProjectionistSource`. This is the Live facade that ARCH-007 asks for, so ENG-009 can reuse it.

The guide and on-now endpoints ask every ready source for its snapshot and merge the rows into one list, sorted by the household's guide order. Each source keeps its own stale-while-revalidate cache, so a slow tuner or guide provider never holds up the Projectionist rows.

### Tuner drivers

`live_ota/drivers/` holds one driver per kind of device, behind a small interface:

```python
class TunerDriver(Protocol):
    kind: str
    def probe(self, address) -> DeviceInfo | None: ...        # id, model, firmware, tuner_count
    def lineup(self, device) -> list[TunerChannel]: ...
    def start_scan(self, device, *, source="Antenna") -> None: ...
    def scan_status(self, device) -> ScanStatus: ...
    def tuner_status(self, device) -> list[TunerSlot]: ...    # in use, channel, signal, SNR
    def stream_url(self, device, channel) -> str: ...          # server side only
    def native_guide(self, device) -> XmltvDoc | None: ...
```

| Driver | Devices and servers | Scan | Signal | v1 |
| --- | --- | --- | --- | --- |
| `hdhomerun` | Every SiliconDust HDHomeRun: CONNECT, CONNECT Duo/Quatro, FLEX Duo/4K, EXTEND, PRIME (cable), SCRIBE, SERVIO, and ATSC 3.0 4K models | Yes | Yes | Yes, first-class |
| `hdhr_compatible` | Servers that answer the HDHomeRun HTTP API without being SiliconDust hardware: Threadfin, xTeVe, Dispatcharr, Tunarr, tvheadend's HDHomeRun emulation | No (turned off) | No | Yes. Detected when `discover.json` answers but the device id or model isn't SiliconDust's. |
| `m3u` | Anything that publishes an M3U playlist, plus XMLTV (`url-tvg` or a separate URL): Tvheadend, Channels DVR, Jellyfin and Emby exports, Dispatcharr | No | No | Yes |
| `tvheadend` | Tvheadend's native API, which reaches USB, PCIe and DVB tuners Projectionist can't see directly | Yes | Yes | Phase 3 |
| `tablo` and others | Tablo, AirTV and similar closed devices | Depends | Depends | Community drivers, using the same interface and the fake-device test kit |

The driver interface, its contract tests and the fake tuner in `tests/fixtures/` are documented in `docs/LIVE_OTA_DRIVERS.md`. A new driver passes that suite before it merges. Encrypted channels (ATSC 3.0 A3SA, cable CableCARD copy-once) are always listed as unavailable whatever the driver.

### Stream hub

`live_ota/hub.py` keeps one `LiveStream` per tuned antenna channel, shared by every viewer on it.

1. Tune asks the hub for channel `ota:<id>`. If a `LiveStream` exists, the viewer joins it and gets its playlist URL.
2. If not, the hub picks an adopted, online tuner that carries the channel and has a free slot. It prefers the tuner with the best signal for that channel.
3. It opens one reader on the device's stream and fans the bytes out to one ffmpeg encoder per quality in use. Each encoder writes live fMP4 HLS into `{DATA_DIR}/live_ota/sessions/<stream-id>/`.
4. Viewers are tracked by their last playlist or segment fetch. When no viewer has fetched for 30 s, the hub stops ffmpeg, which frees the tuner, and deletes the folder.
5. A process-wide cap (`max_concurrent_streams`) protects the CPU even when the tuners have free slots.

The hub runs inside the single FastAPI process with the engine's locking style (`threading.Lock`, in-memory registry). No new service or queue is added.

## Admin: find, adopt and scan a tuner

Admin → Live gets an **Antenna** tab next to the station studio. On first use it opens as a five-step setup, and after that it is a management page. Only the owner can see it (`require_role("owner")`).

### Setup steps

1. **Find a tuner.** Runs discovery and lists each device: model, name, IP, tuner count, firmware, and whether it is already adopted. Also offers **Add by address** and **Add an M3U source**.
2. **Adopt.** Probes the device again, saves it, and names it (default: model + last 4 of the device id).
3. **Scan channels.** Starts the device's channel scan, shows progress and the number of channels found, and lets the owner skip a scan when the device already has a lineup.
4. **Choose channels.** The lineup editor (Channel lineup mapping, below).
5. **Add a guide.** The guide source picker (Guide data, below). It can be skipped; channels still play.

At the end: `Antenna is on Live. 23 channels, guide through Dec 23.` with a link to `/live?filter=ota`.

### Discovery

The Docker bridge blocks broadcast, so discovery runs every method that can work and merges the results by device id.

| Method | How | Works in bridge mode | Leaves the LAN |
| --- | --- | --- | --- |
| UDP broadcast | HDHomeRun discover packet to `255.255.255.255:65001` and each interface's broadcast address | Only with host or macvlan (`br0`) networking | No |
| SSDP | `M-SEARCH` for `urn:schemas-upnp-org:device:MediaServer:1`, keep replies whose description points at `discover.json` | Only with host or macvlan networking | No |
| Subnet sweep | `GET http://<ip>/discover.json` over a CIDR, 64 parallel, 400 ms timeout | Yes | No |
| SiliconDust cloud | `GET https://api.hdhomerun.com/discover`, then probe each `LocalIP` | Yes | Yes, one request. Off unless the owner turns it on. |
| Manual | Owner types an IP or hostname | Yes | No |

The subnet sweep defaults to the container host's LAN. Projectionist reads it from the default route inside the container when that is a LAN address. Otherwise it asks the owner for a CIDR and remembers it. A sweep is capped at a /22 (1,024 addresses) and takes about 10 s.

Discovery runs as a background job using the existing `job_progress` pattern. `POST` returns a job id, and the page polls it.

### Adopt rules

- Only private, link-local or loopback addresses (RFC 1918, RFC 4193, 169.254/16) are accepted. A public address needs an explicit `allow_public: true`, to keep this from becoming a request-forwarding hole.
- The device id is the identity. If a tuner moves to a new IP, the next discovery updates `base_url` and does not create a duplicate.
- Adopt stores the device's own name, model, firmware, tuner count, source type (antenna, cable), `DeviceAuth` (encrypted with `secrets_crypto`), and whether it is ATSC 3.0 capable.
- Removing a tuner stops its live streams, removes its channels from the antenna lineup, and keeps guide mappings for 30 days in case it comes back.

### Channel scan (HDHomeRun)

- Start: `POST http://<ip>/lineup.post?scan=start&source=Antenna`.
- Progress: poll `GET /lineup_status.json` every 2 s for `ScanInProgress`, `Progress` and `Found`.
- A scan takes every tuner on the device for 3–6 minutes. The page warns first: `Scanning uses every tuner on this device and stops anyone watching antenna TV on it.` Live streams on that device are stopped before the scan starts.
- When it finishes, Projectionist reads `GET /lineup.json` and runs the lineup merge (next section).

### Tuner health

The management page shows a card per tuner, refreshed every 10 s while it is open:

| Field | Source |
| --- | --- |
| Online, last seen | `discover.json` every 5 minutes from the scheduler |
| Tuners in use, and the channel on each | `status.json` (newer firmware), else the hub's own records |
| Signal strength, quality, symbol quality per busy tuner | `status.json` |
| Firmware, and whether an update exists | `discover.json` `UpgradeAvailable` |
| Who is watching | The hub's viewer list, members' display names, owner only |

## Channel lineup mapping

The antenna lineup is a household-level list of channels. Each channel points at one or more tuner channels, and the owner controls what viewers see. Tuner channels are raw scan results. Antenna channels are what Live shows.

### Two layers

| Layer | Key | Changes when | Owned by |
| --- | --- | --- | --- |
| Tuner channel | `(tuner_id, guide_number)` | Every scan | The device |
| Antenna channel | `ota:<slug>`, stable, for example `ota:6-1-wpvi` | Only when the owner edits it | The owner |

An antenna channel lists its tuner channels in priority order. With two tuners that both receive 6.1, the hub uses whichever has a free slot, preferring the stronger signal. That is how dedupe and failover work.

### Merge after a scan

1. New tuner channels whose guide number and call sign match an existing antenna channel are attached to it.
2. New channels that match nothing create an antenna channel. It is **on** if it is HD or a main channel (`.1`) and **off** for subchannels, so a scan doesn't add 40 shopping channels.
3. Tuner channels that disappeared are marked `missing`. Their antenna channel shows `Not found in the last scan` and is hidden from viewers until it comes back or the owner removes it.
4. Encrypted channels and channels with an audio or video codec Projectionist can't decode are listed as `unavailable` and cannot be turned on.
5. Owner edits (name, number, logo, order, on/off) are never overwritten by a scan.

### Lineup editor

A table with one row per antenna channel, sortable and filterable (On, Off, Missing, No guide):

| Column | Editable | Notes |
| --- | --- | --- |
| On | Toggle | Off channels never reach viewers. |
| Number | Yes | Default is the broadcast number. Free text such as `6.1` or `106`. The sort key is derived from it. |
| Name | Yes | Default is the station's short name (`KAAA-HD`). |
| Logo | Upload or URL | Default comes from the guide's `<icon>`, then a generated initials tile. Saved through the existing cached-art path. |
| Guide match | Pick list | The XMLTV channel it reads. Shows the matched channel and how it was matched. |
| Sources | Read-only | The tuner(s) carrying it, with the last signal reading. |
| Format | Read-only | `1080i MPEG-2 · AC-3 5.1` from the lineup and a probe. |
| Test | Button | Plays 10 s in an inline player and records tune time and signal. |

Bulk actions: turn on all HD, turn off all subchannels, turn off a network across subchannels, reset numbering to broadcast. Drag to reorder applies when the sort is set to Custom; otherwise the order follows the number.

### Number and sort key

`display_number` is a string. `sort_key` is a tuple: major and minor for `6.1` give `(6, 1)`, and a plain `106` gives `(106, 0)`. The guide payload adds `number_display` and `sort_key`, and keeps `number` as an integer (the major) so older clients still sort.

## Guide data

Every guide source is turned into XMLTV, parsed once, and stored as programme rows keyed by antenna channel. The Live guide reads those rows the same way it reads station programmes. A household can have several providers in priority order, and the first one with data for a channel and time wins.

### Providers

| Provider | What the owner enters | Typical depth | Cost | Notes |
| --- | --- | --- | --- | --- |
| Broadcast PSIP (ATSC 1.0) | Nothing | 12–72 h, set by each station; some subchannels send only now/next | Free, no internet | Stations carry their own guide in the signal. Projectionist reads it from streams people are watching, and from short idle-tuner sweeps (below). The only source that works fully offline. |
| HDHomeRun guide | Nothing; uses the adopted device's `DeviceAuth` | 14 days | HDHomeRun DVR subscription | `api.hdhomerun.com/api/xmltv`. A forum post from SiliconDust staff said non-subscribers get 2 days, but the current docs require the subscription. Projectionist checks at adopt time; a 403 means not entitled. |
| Schedules Direct | Username, password, postal code; then pick the OTA lineup | 14+ days | US$35 a year (7-day trial, or US$9 for 2 months) | Non-profit that licenses Gracenote data for open-source DVRs. JSON API, converted to XMLTV internally. Credentials stored with `secrets_crypto`. |
| XMLTV URL | URL, optional HTTP basic auth | Whatever the source has | Depends | The way to use community grabbers the owner runs themselves (next table). Accepts `.xml` and `.xml.gz`. |
| XMLTV file | Upload, or a path under `DATA_DIR` | Whatever the file has | Free | For grabbers that write a file on a schedule. The path is re-read on each refresh. |
| M3U source's own EPG | Comes with the M3U tuner (`url-tvg`) | Depends | — | Added automatically with an M3U source. Tvheadend and Channels DVR both publish one. |

Sources: [Schedules Direct](https://schedulesdirect.org) · [HDHomeRun XMLTV API](https://info.hdhomerun.com/info/dvr:xmltv) · [SiliconDust forum on 2-day guide](https://forum.silicondust.com/forum/viewtopic.php?p=354011) · [PSIP depth by network](https://old.tvheadend.org/boards/12/topics/6573?r=9967)

### Community grabbers (owner-run, through XMLTV URL or file)

Projectionist does not bundle these. Some scrape commercial listing sites, which can break without notice and may conflict with those sites' terms. Help lists them, and the XMLTV URL provider takes their output.

| Grabber | Data from | Notes |
| --- | --- | --- |
| [iptv-org/epg](https://github.com/iptv-org/epg) | Hundreds of listing sites, thousands of channels | Node app. Can serve `guide.xml` on the LAN for Projectionist to fetch. |
| [jef/zap2xml](https://github.com/jef/zap2xml) and gracenote2epg | Gracenote's public listings site (Zap2it's replacement) | US and Canada OTA by postal code. Zap2it [shut down](https://forum.jellyfin.org/t-replacement-for-zap2xml?pid=65540) and the older grabbers stopped working; these point at the new site. |
| [WebGrab+Plus](https://wiki.archlinux.org/title/WebGrab%2BPlus) | Many listing sites | Freeware, closed source. Strong outside North America. |
| XMLTV project grabbers (`tv_grab_*`) | Per-country sources, plus a [Schedules Direct grabber](https://www.mankier.com/1/tv_grab_zz_sdjson_sqlite) | The original Perl toolkit. |

**Not a guide source:** [TVmaze](https://www.tvmaze.com/api) has a free daily schedule by country, but by network, not by local station. It is useful for show art and descriptions only, so it is out of scope for v1.

### Default for a new install

PSIP is on automatically for antenna tuners, so every channel gets at least a short guide with no setup. The setup step then recommends Schedules Direct for a full 14-day guide. If the tuner is entitled to the HDHomeRun guide, that is offered too.

### PSIP collection

- **Passive.** While a stream is playing, the reader hands the PSIP tables (MGT, TVCT, EIT-0…EIT-3, ETT on PID `0x1FFB` and those the MGT points to) to a small A/65 parser in `live_ota/psip.py`. ffmpeg doesn't parse ATSC EIT, so this is new code (about 600 lines, plus fixture captures).
- **Idle sweep.** Every 4 hours, when a tuner is free and no one is watching, the hub tunes each RF frequency for 20 seconds to collect PSIP. A viewer's tune always pre-empts a sweep. The sweep is off for `hdhr_compatible` and `m3u` sources, because they aren't real RF tuners.
- PSIP programmes carry no art and often no rating, so when a richer provider has the same slot, that provider wins.

### Matching guide channels to antenna channels

Matching runs after each refresh and after each scan. It suggests matches and never overwrites a manual one.

1. **Explicit id.** The M3U `tvg-id` or a previously saved mapping.
2. **Number and call sign.** XMLTV `<display-name>` values that equal the broadcast number (`6.1`) and contain the call sign (`KAAA`).
3. **Call sign only.** Strip suffixes (`-HD`, `-DT`, `-LD`) and compare.
4. **Number only.** Used only when exactly one guide channel has that number.

Each match records its method and a confidence. Below high confidence it shows in the editor as a suggestion with Accept and Change. The **No guide** filter lists everything still unmatched.

### Refresh and storage

- A scheduled task, `live_ota_guide_refresh`, runs every 6 hours and once at startup. It is recorded in `scheduled_tasks` and `scheduled_task_runs` like the other jobs.
- The HDHomeRun guide is fetched every 20–28 hours at a random time, as SiliconDust asks, with a fresh \`DeviceAuth\` read each time because it expires within 24 hours. Each provider fetch has a 60 s timeout, a 200 MB uncompressed cap, and a streaming parser (`lxml.etree.iterparse`) so a large file never sits in memory whole.
- Programmes are upserted into `ota_programs`, and anything that ended more than 6 hours ago is pruned.
- If a refresh fails, the last good data stays. Admin shows `Guide refresh failed 2 hours ago: <reason>` and how many days of guide are left.
- The fields kept per programme are title, episode title, description, start and stop, `<episode-num>` (xmltv\_ns and onscreen), categories, rating (system and value), icon, `<new/>`, `<previously-shown/>`, and `<premiere/>`.

### Ratings and youth accounts

US broadcast ratings (`TV-Y`, `TV-Y7`, `TV-G`, `TV-PG`, `TV-14`, `TV-MA`) map onto the existing youth ceiling in `normalize_content_rating`. Youth accounts see antenna channels in v1. A programme with no rating follows a household setting, **Unrated antenna programmes for youth accounts**: `Allow (default) or Block`. A channel with no guide at all is treated as unrated.

## Playback pipeline

Broadcast TV is MPEG-2 video, usually 1080i or 720p, with AC-3 audio in an MPEG-TS stream. Browsers play neither codec, so every antenna stream is transcoded to H.264 and AAC in live fMP4 HLS. This is the one real cost of the feature, and it shapes the caps below.

### Source formats

| Source | Video | Audio | v1 handling |
| --- | --- | --- | --- |
| ATSC 1.0 main channel | MPEG-2, 1080i30 or 720p60 | AC-3 2.0/5.1 | Transcode video, AAC audio |
| ATSC 1.0 subchannel | MPEG-2, 480i | AC-3 2.0 | Transcode at native size |
| HDHomeRun EXTEND with `?transcode=` | H.264 (done on the tuner) | AAC | Copy video, so almost no server CPU |
| M3U source already H.264 | H.264 | AAC or AC-3 | Copy video; transcode audio only if needed |
| ATSC 3.0 | HEVC | AC-4 | Unavailable in v1. ffmpeg has no AC-4 decoder, and many stations are encrypted. |

### ffmpeg profile (Balanced, the default)

```bash
ffmpeg -hide_banner -nostdin -loglevel warning \
  -fflags +genpts+discardcorrupt -analyzeduration 1M -probesize 1M \
  -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 2 \
  -i "http://<tuner>:5004/auto/v6.1" \
  -map 0:v:0 -map 0:a:0 \
  -vf "bwdif=mode=send_frame:deint=interlaced,scale=-2:'min(720,ih)'" \
  -c:v libx264 -preset veryfast -tune zerolatency -crf 22 -maxrate 6M -bufsize 12M \
  -g 60 -keyint_min 60 -sc_threshold 0 -a53cc 1 \
  -c:a aac -b:a 160k -ac 2 \
  -f hls -hls_time 2 -hls_init_time 1 -hls_list_size 8 \
  -hls_segment_type fmp4 -hls_flags delete_segments+independent_segments \
  "<session-dir>/index.m3u8"
```

- **Deinterlace** with `bwdif` at frame rate (30p). A **Full motion** profile uses `send_field` for 60p, which suits sports but costs about twice the CPU.
- **Keyframe every 2 s** with scene-cut off, so every segment starts clean and hls.js can join at the live edge.
- **Captions.** CEA-608/708 caption data in the MPEG-2 stream is carried into H.264 SEI (`-a53cc 1`). hls.js and Safari render 608 from SEI. The spike confirms this with fMP4 segments; if it fails, antenna sessions use TS segments.
- **Audio.** AAC stereo for browsers. Apple profiles can keep AC-3 5.1 as a second rendition, as the engine already does for remux.
- **Hardware encode.** When ENG-006's `playback_hardware` capability lands, the profile swaps `libx264` for `h264_qsv`, `h264_vaapi` or `h264_nvenc` and uses the matching deinterlacer. Until then it is software only.

### Cost and caps

| Setting | Default | Why |
| --- | --- | --- |
| `max_concurrent_streams` | 2 | Software 1080i → 720p30 takes roughly 1.5–2.5 cores per stream on a host without an iGPU or NVIDIA card. The spike measures the real number. |
| Profile | Balanced (720p30) | Fine for news and most shows on a TV-sized window |
| Shares the engine's heavy-encode slot | No | A live stream can't wait in a queue. It has its own cap, and Admin shows both. |
| Idle stop | 30 s with no viewer fetch | Frees the tuner quickly when people channel-surf away |
| Hard stop | 8 h per stream | Guards against a viewer that never leaves |

### Tuner contention

| Situation | Result |
| --- | --- |
| Channel already streaming | Join. No tuner, no CPU. |
| A tuner is free and under the stream cap | Start a stream on the best tuner for that channel. |
| All tuners busy | `409 tuners_busy` with the list of channels already on. The player shows the busy message. |
| Stream cap reached, tuner free | `409 streams_busy`, same message with different wording. |
| Device says no tuner (HTTP 503 or an `X-HDHomeRun-Error` header) because something else, such as Plex DVR, is using it | Treated as busy. The hub tries the next tuner that carries the channel. |
| Device unreachable | Try the next tuner, then `502 tuner_offline`. |

No viewer ever takes a tuner from another viewer. There is no preemption in v1.

### Remote viewing

Watching antenna TV away from home works from day one, through the same public URL members already use for Projectionist. It adds three things: a quality ladder, a way to pick a quality per viewer, and limits that protect the home upload.

| Quality | Video | Audio | Total bitrate | Default for |
| --- | --- | --- | --- | --- |
| High | 720p30 H.264, 5 Mb/s cap | AAC 160 kb/s | about 5.5 Mb/s | Viewers on the LAN |
| Medium | 540p30, 2.5 Mb/s cap | AAC 128 kb/s | about 2.7 Mb/s | Viewers away from home |
| Low | 360p30, 1 Mb/s cap | AAC 96 kb/s | about 1.1 Mb/s | Phones on mobile data, or when Medium stalls |

- **One encoder per quality in use, not a fixed ladder.** A channel watched only at home runs one encoder. If a remote member joins at Medium, the hub adds a Medium encoder on the same tuner read. When the last Medium viewer leaves, that encoder stops. This keeps CPU close to what is actually watched. A full adaptive ladder would cost 2–3 encoders on every stream.
- **Choosing the starting quality.** The server marks a viewer as home or away by client address. RFC 1918 and the household's configured LAN ranges count as home; everything else, including traffic through a reverse proxy, uses `X-Forwarded-For` from trusted proxies only. The client can override with the quality menu, and its choice is saved per member and device.
- **Auto.** The player watches its own buffer. After 2 stalls in 60 seconds it re-tunes one step down, on the same tuner, and it never steps up on its own. Each master playlist lists a single quality, because hls.js does not re-read a master playlist mid-stream.
- **Upload protection.** A household setting, `remote_upload_budget_mbps` (default 10), caps the total bitrate of away-from-home streams. A request that would go over the budget is offered the next lower quality. A per-member cap of 2 simultaneous remote antenna streams stops one account from using every tuner.
- **Proxies and tunnels.** Live playlists change every 2 seconds. Responses send `Cache-Control: no-store` on `.m3u8` and `max-age=60, immutable` on segments. `docs/DOCKER.md` notes that a reverse proxy must not buffer or cache playlists. It also suggests checking a tunnel provider's terms before streaming video through it.
- **Sign-in.** Remote viewing uses the same member sign-in and per-viewer stream tokens as home viewing. Share links still carry no token, so anyone who scans one has to sign in.
- **Intended use.** Antenna TV is for a household watching its own tuner, wherever its members are. Projectionist doesn't offer public or anonymous antenna streams, and the docs say so.

### Stream URLs and tokens

Each viewer gets their own path token on a shared stream: `/api/live-ota/streams/<stream-id>/<viewer-token>/index.m3u8`. This follows the engine's rules: no `Authorization` header needed (so AirPlay and picture-in-picture work), an unknown token returns 404, and the token dies when the viewer leaves or the stream stops. The device URL never reaches a browser.

### Tune response

`POST /api/live-channels/tune` with an `ota:` id returns the shape `LivePlayer` already reads, with a few additions:

```json
{
  "ok": true,
  "channel_id": "ota:6-1-wpvi",
  "source": "ota",
  "stream_url": "/api/live-ota/streams/7f3c…/k9Qx…/index.m3u8",
  "session_id": "7f3c…",
  "engine_session": false,
  "playback_kind": "hls",
  "live_edge": true,
  "offset_ms": 0,
  "is_flex": false,
  "title": "Action News at 6",
  "ends_at": 1765324800,
  "next_title": "World News Tonight",
  "joined_existing": true
}
```

`live_edge: true` tells the player to skip offset seeking and the caption elapsed-time maths. The player calls `POST /api/live-ota/streams/<id>/leave` on channel change and unmount, and the 30 s idle timer covers a closed tab.

## Data model

Five new SQLite tables in `projectionist.db`, one ordered migration in `library/db/migrations.py` with the body in `_schema.py`, and one new settings block. Live streams and discovery results stay in memory. Nothing changes in `live_lineup.json`.

```sql
CREATE TABLE IF NOT EXISTS ota_tuners (
  id              TEXT PRIMARY KEY,          -- uuid
  driver          TEXT NOT NULL,             -- hdhomerun | hdhr_compatible | m3u | tvheadend
  device_id       TEXT,                      -- HDHomeRun DeviceID; NULL for m3u
  name            TEXT NOT NULL,
  model           TEXT, firmware TEXT,
  base_url        TEXT NOT NULL,             -- http://192.168.1.40
  lineup_url      TEXT,                      -- m3u playlist or lineup.json
  epg_url         TEXT,                      -- m3u url-tvg
  tuner_count     INTEGER NOT NULL DEFAULT 1,
  source_type     TEXT,                      -- antenna | cable
  atsc3           INTEGER NOT NULL DEFAULT 0,
  secret_enc      TEXT,                      -- DeviceAuth / m3u creds, secrets_crypto
  enabled         INTEGER NOT NULL DEFAULT 1,
  status          TEXT NOT NULL DEFAULT 'online',  -- online | offline | scanning
  last_seen_at    REAL, last_scan_at REAL, adopted_at REAL NOT NULL,
  UNIQUE (driver, device_id)
);

CREATE TABLE IF NOT EXISTS ota_tuner_channels (
  tuner_id        TEXT NOT NULL REFERENCES ota_tuners(id) ON DELETE CASCADE,
  guide_number    TEXT NOT NULL,             -- '6.1'
  guide_name      TEXT,                      -- 'KAAA-HD'
  stream_path     TEXT NOT NULL,             -- server-side only
  video_codec     TEXT, audio_codec TEXT, is_hd INTEGER,
  encrypted       INTEGER NOT NULL DEFAULT 0,
  state           TEXT NOT NULL DEFAULT 'present',  -- present | missing | unavailable
  last_signal     INTEGER, last_snr INTEGER, last_checked_at REAL,
  PRIMARY KEY (tuner_id, guide_number)
);

CREATE TABLE IF NOT EXISTS ota_channels (
  id              TEXT PRIMARY KEY,          -- 'ota:6-1-wpvi'
  display_number  TEXT NOT NULL,
  sort_major      INTEGER NOT NULL, sort_minor INTEGER NOT NULL DEFAULT 0,
  custom_order    INTEGER,
  name            TEXT NOT NULL,
  callsign        TEXT, affiliate TEXT,
  logo_url        TEXT,
  enabled         INTEGER NOT NULL DEFAULT 1,
  sources_json    TEXT NOT NULL,             -- [{tuner_id, guide_number}] in priority order
  guide_provider_id TEXT, guide_channel_id TEXT,
  match_method    TEXT, match_confidence REAL, match_locked INTEGER NOT NULL DEFAULT 0,
  edited_fields   TEXT NOT NULL DEFAULT '[]', -- fields a scan must not overwrite
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS ota_guide_providers (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,                        -- psip | hdhomerun | schedules_direct | xmltv_url | xmltv_file | m3u_epg
  name TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 100,
  config_json TEXT NOT NULL DEFAULT '{}', secret_enc TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  last_refresh_at REAL, last_status TEXT, last_error TEXT, guide_until REAL
);

CREATE TABLE IF NOT EXISTS ota_programs (
  provider_id TEXT NOT NULL, guide_channel_id TEXT NOT NULL,
  start REAL NOT NULL, stop REAL NOT NULL,
  title TEXT NOT NULL, subtitle TEXT, description TEXT,
  episode_ns TEXT, episode_onscreen TEXT,
  categories_json TEXT, rating_system TEXT, rating TEXT,
  icon_url TEXT, is_new INTEGER, is_premiere INTEGER,
  PRIMARY KEY (provider_id, guide_channel_id, start)
);
CREATE INDEX IF NOT EXISTS ota_programs_window ON ota_programs (guide_channel_id, stop, start);
```

### Settings

A new `live_ota` block in `settings.json` (`config_store.py`) and a feature flag `features.live_ota_enabled` (default `false`):

| Key | Default | Meaning |
| --- | --- | --- |
| `max_concurrent_streams` | 2 | Cap on live encoders across all channels and qualities |
| `profile` | `balanced` | `balanced` · `full_motion` (60p for sports) |
| `remote_default_quality` | `medium` | Starting quality away from home: `high` · `medium` · `low` |
| `remote_upload_budget_mbps` | 10 | Total bitrate allowed for away-from-home streams |
| `remote_streams_per_member` | 2 | Simultaneous away-from-home antenna streams per member |
| `lan_cidrs` | `[]` | Extra ranges that count as home, on top of RFC 1918 |
| `idle_stop_seconds` | 30 | Free the tuner after this long with no viewer |
| `guide_order` | `by_number` | `by_number` · `antenna_first` · `projectionist_first` |
| `psip_sweep` | `true` | Idle-tuner PSIP collection every 4 h |
| `discovery_cidrs` | `[]` | Remembered sweep ranges |
| `cloud_discovery` | `false` | Allows the SiliconDust discovery call |
| `youth_unrated` | `allow` | `block` · `allow` |
| `allow_public_addresses` | `false` | Allows adopting a tuner at a non-private address |

`DATA_MODEL.md` and `CONFIGURATION.md` get the new tables and keys. Backups (`backups.py`) already copy `projectionist.db` and `settings.json`, so no change is needed there. `ota_programs` is included in the backup's online database copy. That is harmless, since it is rebuilt on the next refresh.

## API surface

Viewers keep the existing Live endpoints, plus a `source` parameter and one new sources call. Admin endpoints live in a new router, `web/live_ota_routes.py`, registered the same way as `live_channels_routes.py`.

### Viewer (signed-in member)

| Method and path | Change | Notes |
| --- | --- | --- |
| `GET /api/live/sources` | New | `[{id, label, icon, ready, channel_count}]`. Feeds the guide filter and its counts. Antenna appears only when the flag is on and a channel is enabled. |
| `GET /api/live-channels/guide?hours=&sources=projectionist,ota` | `source``s filter added; default is every ready source, merged` | Same row shape, plus `number_display`, `sort_key`, `source`, `affiliate`. number stays an integer (the major), so native clients that don't know about Antenna still sort, list and tune these channels. |
| `GET /api/live-channels/on-now?sources=` | `source` added | Same shape. |
| `POST /api/live-channels/tune` | Routes by id prefix | Response above. 409 `tuners_busy` or `streams_busy` comes with `on_now: [channel_id…]`. |
| `GET /api/live-ota/streams/{stream_id}/{token}/{file}` | New | Playlist, init and segments. Token in the path, no auth header. |
| `POST /api/live-ota/streams/{stream_id}/leave` | New | Body `{token}`. Idempotent. Switching quality is a leave plus a new tune with quality. |
| `GET /api/live-channels/channels/{id}/subtitles` | Handles `ota:` ids | Returns `embedded_cea608: true`, with no sidecar files. |

### Admin (owner)

| Method and path | Purpose |
| --- | --- |
| `POST /api/admin/live-ota/discover` | Start discovery `{methods[], cidrs[]}` and return `{job_id}` |
| `GET /api/admin/live-ota/discover/{job_id}` | Progress and the devices found |
| `GET /api/admin/live-ota/tuners` | Adopted tuners with health |
| `POST /api/admin/live-ota/tuners` | Adopt `{address}` or `{driver:"m3u", lineup_url, epg_url}` |
| `PATCH /api/admin/live-ota/tuners/{id}` | Rename, enable or disable |
| `DELETE /api/admin/live-ota/tuners/{id}` | Remove |
| `POST /api/admin/live-ota/tuners/{id}/scan` | Start a device channel scan |
| `GET /api/admin/live-ota/tuners/{id}/scan` | Scan progress |
| `POST /api/admin/live-ota/tuners/{id}/refresh-lineup` | Re-read the lineup without a scan |
| `GET /api/admin/live-ota/channels` | Antenna lineup with sources, guide match and signal |
| `PATCH /api/admin/live-ota/channels` | Bulk edit `[{id, enabled?, name?, display_number?, logo_url?, custom_order?, guide_channel_id?}]` |
| `POST /api/admin/live-ota/channels/{id}/test` | 10 s test: tune time, signal, codecs, and a short preview URL |
| `GET /api/admin/live-ota/guide/providers` | List providers |
| `POST /api/admin/live-ota/guide/providers` | Add a provider |
| `PATCH /api/admin/live-ota/guide/providers/{id}` | Change a provider |
| `DELETE /api/admin/live-ota/guide/providers/{id}` | Remove a provider |
| `POST /api/admin/live-ota/guide/providers/schedules-direct/lineups` | Look up OTA lineups for a postal code (before saving) |
| `POST /api/admin/live-ota/guide/refresh` | Refresh now and return a job id |
| `GET /api/admin/live-ota/guide/matches` | Unmatched channels and suggestions |
| `GET /api/admin/live-ota/streams` | Live streams: channel, tuner, viewers, CPU, uptime |
| `DELETE /api/admin/live-ota/streams/{id}` | Stop a stream |
| `PATCH /api/admin/live-ota/settings` | The `live_ota` settings block |

All admin writes pass the existing origin check and audit logging (`security_audit.py`). The admin pages call these through new functions in `frontend/src/api/client.ts`, next to `tuneLiveChannel`. The MCP server gets read-only tools (`ota_on_now`, `ota_guide`) only if the household asks for them; they are not in v1.

## Failure modes, security and observability

### Failure modes

| Failure | Detection | What the viewer sees | What the owner sees |
| --- | --- | --- | --- |
| Tuner offline | Probe fails, or the stream connect fails | `Antenna TV isn't reachable right now.` Channels on that tuner are greyed out in the guide. | Tuner card marked Offline with last seen. A household notification after 15 minutes. |
| All tuners busy | Hub count, or device 503 | Busy message with the channels that are already on | Streams panel lists who holds each tuner |
| Signal drops during a show | No bytes for 5 s, or ffmpeg exits | `The signal dropped. Trying again…` and 3 retries | Signal history on the channel row |
| ffmpeg falls behind real time | Encode speed under 1.0× for 20 s | Buffering, then a stop with a message | `Live stream on 6.1 can't keep up (0.8×). Try the Low profile or turn on hardware encode.` |
| Guide refresh fails | Provider error | Last good guide; past its end, the `Live broadcast` bar | Provider card error and days remaining |
| Lineup changed (station moved) | Scan diff | Channel hidden until fixed | `3 channels not found in the last scan` |
| Container restart mid-stream | Streams are in memory | The player's existing retry re-tunes | Nothing; stale session folders are cleaned at startup |

### Security and privacy

- **Request forgery.** Tuner addresses are limited to private ranges unless the owner allows otherwise. The server only ever calls the stored `base_url`, `lineup_url` and stream paths. Device URLs never reach a client.
- **Sweep limits.** Discovery is owner-only, limited to 1 job at a time and 1 per minute, capped at a /22, and sends only `GET /discover.json`.
- **Secrets.** `DeviceAuth`, Schedules Direct credentials and M3U credentials are encrypted at rest with `secrets_crypto`. They are never returned by the API; the API returns `has_secret: true` instead.
- **XMLTV parsing.** `lxml` with entity resolution and network access off (`resolve_entities=False`, `no_network=True`), plus size and time caps, to stop XXE and decompression bombs.
- **Stream tokens.** Per viewer, unguessable (`secrets.token_urlsafe(24)`), cut off on leave, and checked on every playlist and segment fetch.
- **What leaves the house.** Nothing, by default. The SiliconDust cloud discovery call, the HDHomeRun guide and Schedules Direct each need the owner to turn them on, and Admin says which outside host each one calls. `PRIVACY.md` gets a short section on this.
- **Youth gate.** Checked on tune and on every playlist fetch (not segments), as Live does today, so a programme that changes to a higher rating stops the stream at the next playlist refresh.

### Observability

- `runtime_metrics`: active streams, viewers per stream, tune time (p50 and p95), encode speed, tuner-busy rejections, and guide refresh time.
- `health_summary`: one Antenna row (tuners online, guide days left, last error).
- `recordLivePlaybackDiag` gets `source: "ota"` and `joined_existing`, so the existing diagnostics split by source.
- ffmpeg stderr for each stream goes to a ring buffer shown in Admin → Streams, replacing the retired Tunarr logs panel.
- Every tune, leave, busy rejection and stream stop is logged with channel, tuner and member id. Member names appear only in the owner UI.

## Testing, delivery and open questions

### Testing

- **Fake tuner.** `tests/fixtures/fake_hdhomerun.py` is a small FastAPI app that serves `discover.json`, `lineup.json`, `lineup_status.json`, `status.json` and `/auto/v<n>`. The stream is a looping MPEG-TS made at test time with `ffmpeg -f lavfi testsrc2` encoded as MPEG-2 1080i with AC-3 and a 608 caption track. It can be set to return 503 busy, drop the stream after N seconds, or report weak signal. The mocked e2e server (`scripts/start-e2e-server.mjs`, port 8799) starts it next to the app.
- **Backend unit tests (pytest).** Discovery merge and dedupe; the private-address rule; the lineup merge (new, missing, unavailable, owner edits kept); number parsing and sort; XMLTV parsing, including gzip, huge files, XXE and bad dates; guide matching; youth gating with rated, unrated and no-guide programmes; hub join, idle stop, cap, busy and failover; token checks. These count toward the 74% coverage floor.
- **Playwright, mocked.** Filter hidden with one source; filter shown with both; `F` key; the deep link `/live?filter=ota`; guide renders `6.1` numbers and the source icons; focus does not tune; Watch tunes; channel up/down stays in source; busy message and joining an existing channel; the no-guide bar; the Admin setup wizard end to end against the fake tuner; axe on the lineup editor.
- **Playback config** (`playwright.playback.config.ts`). A real ffmpeg transcode from the fake tuner into hls.js in Chromium and WebKit, checking first frame, captions rendered and live latency.
- **Real hardware QA** on the `:8792` sidecar with the maintainer's 2-tuner HDHomeRun on br0, at home and over the public URL from a phone on mobile data: tune time, CPU per stream, a 1-hour soak, a signal drop, and a container restart mid-stream.

**Device matrix.** Before release, each driver is checked against at least one real or emulated device: an HDHomeRun (maintainer), Threadfin or Dispatcharr in Docker (`hdhr_compatible`), and a Tvheadend M3U export (`m3u`). Contributors with other hardware can run `scripts/ota-driver-check.py <address>` to produce a report for an issue.

### Delivery plan

Four phases, each shippable behind `features.live_ota_enabled`. Each phase ends at a gate.

| Phase | Scope | Gate to move on |
| --- | --- | --- |
| 0 · Spike (about 1 week) | ffmpeg from the real tuner to hls.js in Chrome and Safari. Measure tune time, CPU per profile, and 608 captions in fMP4. Confirm the HDHomeRun guide depth. Test discovery from the Unraid bridge. | Tune ≤ 4 s and CPU per stream known; caption carriage chosen (fMP4 or TS) |
| 1 · Watch antenna TV | Drivers (HDHomeRun, HDHomeRun-compatible, M3U) with the contract test suite, adopt by address and subnet sweep, scan, lineup editor (on/off, name, number), stream hub with per-quality encoders, remote quality selection and upload budget, tune routing, blended guide with source icons and filter, PSIP passive collection, `Live broadcast` bars | Will watches 6.1 from `/live` on iPad at home and on a phone away from home; two viewers share one tuner; Medium and High run together on one tuner |
| 2 · Guide | Providers (XMLTV URL and file, Schedules Direct, HDHomeRun native), matching, refresh task, ratings and youth gate, preview header art | 7 days of guide for every enabled channel; youth gate passes its tests |
| 3 · Polish | Tvheadend native driver, PSIP idle sweeps, logos, failover across tuners, health cards and notifications, Streams panel, Full motion and Low profiles, hardware encode once ENG-006 lands, Help and docs | Release checklist in `docs/RELEASE.md`; Hub publish |

### Decisions and open questions

**Decided (2026-12-09)**

| Topic | Decision |
| --- | --- |
| Guide layout | One blended guide, with a source icon on each row and an `All · Projectionist · Antenna` filter. The separate source toggle is dropped. |
| Device scope | Broad from v1: every HDHomeRun, HDHomeRun-compatible servers, and M3U + XMLTV. Tvheadend native in phase 3; other devices through community drivers. |
| Remote viewing | Required from day one, with per-viewer quality and an upload budget. |
| Maintainer test rig | HDHomeRun with 2 tuners; production Docker on `br0`, so broadcast discovery is tested there and bridge mode is tested on the QA sidecar. |
| Number format | `number_display` string plus `sort_key`; `number` stays an integer for older clients. |
| Youth accounts | Youth accounts see antenna channels in v1. A programme with a rating above the member's ceiling is still blocked; unrated programmes are allowed. A fuller rating policy for broadcast TV comes later. |
| Guide setup | PSIP on automatically; setup recommends Schedules Direct first, and offers the HDHomeRun guide when the tuner is entitled. |
| Encoder cap | 2 encoders by default with software encode; raised automatically once hardware encode (ENG-006) is detected. |

**Still open**

- [ ] Exact HDHomeRun model and whether it is ATSC 3.0 capable. This affects whether HEVC/AC-4 handling moves earlier.
- [ ] Watch Together (`sessions/shared.py`) on antenna channels: v1 or later? It fits the hub well, since everyone shares one stream.
