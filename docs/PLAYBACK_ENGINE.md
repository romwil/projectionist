# Playback engine

How Projectionist plays a title from your library: one stream engine, owned by Projectionist, shared by every client — the web app, native apps, and anything that speaks the API. Plex is the first **media source**, not the player.

**Status:** **Native Play** (`features.native_play`, `projectionist/playback/`) shipped in **1.58.2–1.59.0** with a unified fallback chain (`copy → file → bounded 1080p transcode → plex`), automatic and player-reported decode-error failover across per-attempt run folders, beside-original `.projectionist` copies with next-episode pre-warm, SQLite session persistence (`playback_sessions`), and the **"How playback is going"** telemetry card on **Admin → Playback**. The earlier engine milestones (ENG-001 through ENG-004, ENG-007, ENG-011, ENG-012, ENG-013, and ENG-015 preroll warm-start + warm-up screen) are all shipped in the tree. When `features.native_play` is off, the web player uses an engine session only when the owner turns on `features.play_through_projectionist` (`PUT /api/playback/engine-setting`) and the client sends `engine_opt_in: true`. Still ahead: image-caption OCR (ENG-005), pre-optimized overnight copies (ENG-014), hardware video encode (ENG-006), and Jellyfin as a media source (ENG-010). Item IDs (`ENG-…`) are tracked in [docs/roadmap/](roadmap/README.md).
**Audience:** Developers / contributors, owners for the honest limits.
**Related:** [SHARED_SESSIONS.md](SHARED_SESSIONS.md) · [TIMELINE.md](TIMELINE.md) · [TRACKS.md](TRACKS.md) · [NATIVE_CLIENTS.md](NATIVE_CLIENTS.md) · [ARCHITECTURE.md](ARCHITECTURE.md)

Jump to: [Native Play](#native-play-shipped-in-158x159x) · [Why](#why-own-the-stream) · [Plex fallback](#the-plex-transcode-path-fallback) · [Engine design](#the-engine-architecture) · [Stream plans](#stream-plans) · [Captions](#captions) · [Devices](#device-profiles) · [Playability report](#library-playability-report) · [Sources](#media-sources) · [QA baseline](#qa-baseline-2026-11-21) · [Playlist 401](#playlist-401-on-a-device-credential-2026-11-21) · [Limits](#honest-limits) · [Items](#roadmap-items) · [Open decisions](#open-decisions)

---

## Native Play (shipped in 1.58.x–1.59.x)

Native Play (`projectionist/playback/`) turns the engine into a single managed session service (`NativePlayService`, `SessionStore`, `SessionRuntime`) behind `features.native_play` (`capabilities.native_play: 1` on `GET /api/features`). When the switch is off, `/api/playback/sessions` behaves as before and the Native Play-only child routes return `404`. When the switch is on, `/api/playback/sessions` handles playback directly and legacy `/api/library/playback/*` becomes a thin shim onto the same service.

### Fallback chain (`projectionist/playback/chain.py`)

For every play, `build_chain(asset, profile, ...)` builds a deduplicated, cheapest-first chain of `PlanStep(kind, plan, reason)` entries:

1. **`copy` (`direct` or `remux`)** — if a ready pre-optimized copy exists locally (a `<name>.projectionist` file beside the original) and fits the device profile.
2. **`file` (`direct`, `remux`, `try`, or `audio`)** — Projectionist reads the mapped file directly via `projectionist/playback/backends/file.py`, applying the Dolby Vision rule (`plan_native`).
3. **`file` (`transcode`)** — bounded software **1080p H.264** transcode on this server when the file is readable, is not already `direct`/`remux`, and is **not 4K or HDR** (`is_4k_or_hdr(asset)`). When nobody chose a quality, a 1080p file converts at **20 Mbps on the home network and 12 Mbps elsewhere** (`convert_quality` in `engine/quality.py`), never above what the original is worth and never below 8 Mbps. A VPN such as Tailscale, and a visitor the server can't place, count as elsewhere. While another film is converting, a new one starts at 8 Mbps.
4. **`plex` (`transcode`)** — always the final step, with no slot cap of ours. When captions require Plex burn-in (`force_reason`), the chain starts directly at `plex:transcode`.

### Epochs, run folders, failover, and pre-warm

- **SQLite session store (`playback_sessions`, migration 97):** `SessionStore` persists active sessions so a server restart mid-play respawns the backend seamlessly on the next playlist/segment read.
- **Epoch and run isolation (`e{N}/r{M}/`):** Seeks and audio/quality changes start a new epoch (`e{N}`). Each failover attempt within an epoch writes into its own run folder (`r{M}`), so a stopped packer's partial playlist never collides with the next attempt. Only our own transcode, which starts exactly where it is asked to, joins an epoch that already has a run. Plex and copied pictures can begin many seconds early, so they start a new epoch at the viewer's place (`_starts_exactly`). The old epoch's playlist then answers 404: read the session again and load its master at the playhead.
- **Automatic and player-reported failover:** `SessionRuntime` waits up to `FIRST_SEGMENT_WAIT_S` (30 s) for a starting run's first segment. If a run exits fatally or stalls without producing a segment — or if the player reports media it cannot decode or parse via `POST /api/playback/sessions/{id}/failed` (`position_ms`, `reason`) — `NativePlayService` advances to the next `PlanStep` in the chain (for example `file:audio → file:transcode → plex:transcode`), emits a `fallback` event with a discontinuity and fresh init segment, and stops the failed child process cleanly.
- **Next-episode pre-warm and beside copies (`projectionist/playback/prewarm.py`, `projectionist/engine/beside_copies.py`):** Opening an episode plans the next episode in order for the same device profile at idle CPU/disk priority. Direct play reads the start of the file ahead; `remux`, `audio`, and `try` plans save an MP4 copy beside the original as `<name>.projectionist` (adding `*.projectionist` to `.plexignore`, removing copies when the original changes or is deleted, and pruning least-recently-played copies within budget). Titles needing a video transcode or Plex are skipped.
- **Resume without a question:** the web player opens with `?resume=1` (every Play link) or `?start_over=1`, and takes it out of the address once the session is open. A bare address asks first: `POST /api/playback/prepare` answers `resume` (the member's saved place, or null) and wakes the disk, so the question comes before a session is opened. With Native Play off it answers only `ok`, and the player asks after opening, as before.
- **Prepared files play without ffmpeg (`projectionist/engine/prepared_file.py`, `projectionist/playback/backends/prepared.py`):** A `.projectionist` copy is one fragmented MP4, cut at pictures a decoder can start on, with each sound track in stretches of its own. `DATA_DIR/engine/beside-copies/<rating_key>.idx` says where each stretch is. The session's playlist is the whole film from the first request (`start_offset_ms` 0, `EXT-X-START` at the resume point), and a segment is the picture's stretch plus the chosen language's, read from the file. So a start, a skip and a language it carries start no process, and a server restart changes nothing for the player. It carries the default sound track plus the languages members chose, as AAC stereo. A track it lacks, or a file that disappears, moves the session to the next step at the viewer's position (`audio_unavailable`, `backend_dead`). A copy in use isn't deleted or replaced. An open-GOP H.264 film with no usable cut points can't be prepared and plays from the original.
- **Header-free media URLs:** Playlist and segment URLs live at `/api/playback/sessions/{id}/{token}/master.m3u8` (and relative `e{N}/r{M}/…` paths) so AirPlay, picture-in-picture, and system players can fetch media without an `Authorization` header. Authenticated session routes enforce ownership (403 for another member's session); an invalid media token returns 404.

### Session routes & telemetry

| Route | Purpose |
|-------|---------|
| `POST /api/playback/sessions` | Open a session for a `rating_key`, client (`web` / `appletv` / `iphone` / `ipad` / `mac`), and device profile |
| `GET /api/playback/sessions/{id}/{token}/master.m3u8` | Header-free master playlist (`compose_master`), media playlists, WebVTT tracks, and segments |
| `POST /api/playback/sessions/{id}/seek` | Start a new epoch at a target offset |
| `POST /api/playback/sessions/{id}/failed` | Report undecodable/unparsable media (`position_ms`, `reason`) to advance down the fallback chain in a new epoch |
| `POST /api/playback/sessions/{id}/subtitles` | Switch active subtitle track on the session |
| `POST /api/playback/sessions/{id}/ping` | Heartbeat / playhead update (renews token TTL and reports timeline to Plex) |
| `GET /api/playback/sessions/{id}/stats` | Current plan, epoch, failover count, backend status, and number of processes |
| `GET /api/playback/copies` | Overnight switch, queue, disk budget, and the `.projectionist` copies beside the originals |
| `GET /api/admin/playback/sessions` | Owner-only list of active sessions across the household |

Client and server playback events (`play_events`, migration 92) roll up into the owner's **"How playback is going"** card on **Admin → Watching → How it plays** (`/admin/watching/how-it-plays`), showing start times, plan mix, and fallback rates.

---

## Why own the stream

Every playback pain the web player has fought traces to one root: the stream belongs to Plex’s transcoder, and Projectionist draws around it.

| Symptom today | Root cause |
|---------------|------------|
| Captions are a DOM overlay; image captions (PGS / VobSub) fall back to **burn-in**, which restarts the transcode and drops timing controls | Captions are not tracks in the stream |
| iPhone Safari fullscreen loses captions and custom controls | `webkitEnterFullscreen()` hands the `<video>` to the system player, which cannot see the overlay |
| Seeks feel heavy | `seek_playback` usually restarts the Plex transcode at the new offset |
| Hold-to-2× is unreliable on iPad Safari | Live-like Plex HLS playlists; the element ignores `playbackRate` |
| Plex is required to play anything | The only stream path is `/video/:/transcode/universal` |

When Projectionist produces the HLS itself — caption tracks inside the playlist, a seekable VOD playlist, video copied rather than re-encoded where the device allows — those symptoms disappear on every client at once, and Plex becomes optional. Projectionist already knows every file path and its streams (library sync, `episode_investigate/ffmpeg.py`), and the container already ships `ffmpeg` + `ffprobe` (see `Dockerfile`).

---

## The Plex transcode path (fallback)

The legacy and last-resort fallback path (`projectionist/library/playback.py`):

1. `POST /api/library/playback/start` opens a Plex universal session: `protocol=hls`, `directPlay=0`, `directStream=1`, `directStreamAudio=1`, `copyts=1`, `subtitles=none` (or `burn` with `advancedSubtitles=burn` for the last-resort image-caption path).
2. Projectionist rewrites the playlist onto `/api/library/playback/{session_id}/…`, so the Plex token never reaches a client.
3. The web player plays it with **hls.js** (`TheaterPlayer.tsx`, `LivePlayer.tsx`); captions come from `/api/library/items/{key}/subtitles/{id}/file` (WebVTT; a track inside the video file is read from the file by `engine/caption_on_demand.py`, because Plex answers 501 for it, and the route answers 202 with `Retry-After` until it is ready) and are drawn as an overlay (`lib/subtitleCues.ts`), with the element’s own text tracks muted.

Under Native Play this path serves as the final `plex:transcode` step in the fallback chain; when `features.native_play` is off it remains the default unless the client opts into an engine session.

### Known defect: Safari stops after one burst (QA 1.41.1)

Seen on QA 1.41.1, on this Plex path. The master playlist advertised `BANDWIDTH=3410779` (the file’s average bitrate plus 25%). Safari fetched `00000.ts` through `00009.ts` and then stopped. Several segments still ran at about 4.7–5.1 Mbps, above that advertisement. In HLS, `BANDWIDTH` is the peak segment bitrate and `AVERAGE-BANDWIDTH` is the average.

The write-up is `docs/specs/2026-11-20-safari-playback-stall.md`. Safari stops requesting the next segment when a segment’s bitrate exceeds the variant `BANDWIDTH`.

**Shipped in 1.41.2.** `BANDWIDTH` is the measured peak segment bitrate plus 10 percent. `AVERAGE-BANDWIDTH` is the container average. Plex start parameters are unchanged. **Still to prove:** a feature film plays in Safari on QA for 15 minutes, with seeking, in a fresh session.

---

## The engine architecture

```
             ┌────────────────────────────────────────────────┐
 client ───► │ POST /api/playback/sessions                     │
 (+ device   │   title, start offset, device profile,          │
  profile,   │   engine_opt_in                                 │
  opt-in)    └───────────────┬────────────────────────────────┘
                             ▼
                 ┌───────────────────────┐
                 │ Planner               │  probe (ffprobe, cached per file)
                 │  source × profile ⇒   │  + device profile ⇒ stream plan
                 │  stream plan          │
                 └──────────┬────────────┘
                            ▼
   ┌──────────────┬─────────────────┬───────────────────┬────────────────┐
   │ direct       │ remux           │ audio transcode   │ full transcode │
   │ (file as-is) │ (copy → fMP4    │ (copy video,      │ (last resort,  │
   │              │  HLS)           │  encode audio)    │  HW if present)│
   └──────────────┴─────────────────┴───────────────────┴────────────────┘
                            ▼
      /api/playback/sessions/{id}/{token}/master.m3u8
        ├─ video rendition(s)
        ├─ audio renditions (languages, commentary)
        └─ SUBTITLES group: WebVTT renditions (text + OCR’d image tracks)
```

Principles:

- **Copy before you encode.** Most libraries are H.264 / HEVC with AAC / AC-3 / E-AC-3. Repackaging into fragmented-MP4 HLS (`ffmpeg -c copy`) costs a little I/O and almost no CPU, so a homelab box can serve several rooms at once.
- **A real VOD playlist.** Segments are planned from the file’s keyframes up front, so the playlist covers the whole title. Seeking is the client’s job inside a complete playlist, not a server restart.
- **Captions are tracks.** Every usable caption is a WebVTT rendition in the master playlist’s `SUBTITLES` group. Players switch them natively; the system player keeps them in fullscreen and picture-in-picture.
- **The token boundary holds.** Clients only ever see `/api/playback/sessions/{id}/…`. No file paths, Plex tokens, or source URLs cross the API — the same rule `library_privacy.py` enforces for browse.
- **Playlist URLs stay relative.** The master URL, rendition URIs, and segment names have no scheme and no host, including when the owner has set an away address. Clients join them to `addresses.home` or `addresses.away` from [shared sessions](SHARED_SESSIONS.md#home-and-away).
- **Session URLs work without headers.** Playlist and segment URLs carry a short-lived, unguessable session token in the path, scoped to one session. Starting a session needs the member’s credential and `engine_opt_in: true`. Fetching its segments does not need an `Authorization` header — AirPlay receivers, picture-in-picture, and some system players cannot send one. When the household has accounts, the gate lets that playlist and segment path through and the route checks the token. A wrong token is 404. Progress and stop still need the member credential.
- **Opt-in is the client’s choice.** `playback_engine` means this server can open an engine session. A request without `engine_opt_in` gets `plan: "library"`, `playable: false`, and an empty `master_url`, whatever the household switch says. The client then uses `POST /api/library/playback/start`. The web sends the opt-in only from Play through Projectionist.
- **Source-agnostic.** The planner asks a **media source** for a readable file and its streams. Plex is one source; a local path map is another; Jellyfin can be a third.

---

## Stream plans

The planner picks the cheapest plan the device can play, in this order:

| Plan | When | Cost | Notes |
|------|------|------|-------|
| **Direct** | Container + codecs already playable (e.g. MP4/H.264/AAC on Safari) | ~0 | Byte-range file serving behind the session URL. Captions still ship as WebVTT sidecar tracks |
| **Remux** | Codecs playable, container is not (e.g. MKV with HEVC + E-AC-3 on Apple TV) | Low (I/O) | `-c copy` into fMP4 HLS. The common case for Apple clients |
| **Audio transcode** | Video playable, audio is not (e.g. DTS / TrueHD on a browser) | Low–moderate | Copy video, encode AAC. The media playlist is published while ffmpeg is still encoding. Surround is a named 5.1, or stereo when the profile's channel cap is lower. 5.1(side) is not left unnamed |
| **Full transcode** | Video codec unsupported (e.g. HEVC on desktop Chrome without HEVC decode, AV1 on old devices) | High | Uses hardware encode (VAAPI / QSV / NVENC / VideoToolbox) when the owner enables it; otherwise CPU with a conservative ladder |
| **Plex fallback** | The engine cannot read the file (no path mapping) or the owner turned the engine off | Plex’s | Today’s path, unchanged |

Each plan is recorded on the session (`plan`, `reason`) so Admin and the client can say *why* a title is transcoding — honest provenance applied to playback.

**Example (owner):** inspect what the engine would do for a title on an Apple TV without starting playback.

```bash
# Proposed endpoint (ENG-002) — dry-run plan for a device profile
curl -s -H "Authorization: Bearer YOUR_DEVICE_CREDENTIAL" \
  "http://your-host:8788/api/playback/plan?rating_key=12345&profile=apple-tv-4k-3" \
  | python3 -m json.tool
# → {"plan": "remux", "reason": "MKV container; HEVC Main10 + E-AC-3 playable on profile",
#    "captions": [{"id": "cached-en", "kind": "text", "lang": "en"},
#                 {"id": "s3", "kind": "image-ocr", "lang": "fr", "ready": false}]}
```

---

## Captions

One caption model for every client:

1. **Text tracks** (SRT, ASS/SSA, mov_text, WebVTT) are converted to WebVTT and segmented into the playlist’s `SUBTITLES` group. ASS styling is flattened to plain cues with positioning where WebVTT can express it. The one-minute pieces are built in memory when a player asks and are never written to disk.
2. **The household cache comes first.** `DATA_DIR/subtitles/{rating_key}/{language}.srt` (from `library/subtitle_cache.py`, filled by the idle *subtitle enrichment* task) is always offered as the default household-language track, so captions never wait on a download. It is filled from the film's own dialogue track when the title arrives or is opened (`engine/own_captions.py`), which also replaces a copy the server downloaded. OpenSubtitles is asked only when the film has no such track. A file a person picked is never replaced, and forced, signs or commentary tracks don't count.
3. **Image tracks** (PGS / VobSub / DVB) are converted to text once by an **OCR job** (jobs engine, off the request loop), cached beside the household file, and then behave like any text track. Until the job finishes, the track is listed with `ready: false` and the client offers the honest line: *“These captions are being prepared.”* Burn-in remains a last resort for a viewer who needs that track immediately.
4. **Timing offset** is a per-viewer client setting (the web’s existing delay control). The server never rewrites cue times per person.

ENG-004 ships the text half of that model. A file at `DATA_DIR/subtitles/{rating_key}/{language}.srt` becomes one WebVTT rendition in the master playlist’s `SUBTITLES` group, ahead of any embedded text track in a language the cache already covers. The playlist is a single VTT inside a one-segment VOD subtitle playlist. An embedded text track (SRT, ASS, mov_text, WebVTT) is extracted to WebVTT **before Play**, by the jobs engine, and cached beside that household file at `DATA_DIR/subtitles/{rating_key}/prepared/`. A new arrival, Continue Watching, For you, or opening the title page queues the title. A library scan does not enqueue every title. The title being played is extracted first. One ffmpeg runs at a time, at low priority, and a restart continues the queue. Play does not run ffmpeg and does not use the old 20-second limit. A track that is already WebVTT goes straight into the session. A text track that is not ready yet still uses the Plex path, the session records *“These captions are not ready yet, so this title stays on the Plex path.”*, and the extraction keeps running so the next play can be direct. That sentence is not a path-mapping error. Picture tracks are not converted here. A title that needs captions and has only those still uses the Plex path, and the session records *“These captions are not ready as WebVTT, so this title stays on the Plex path.”* The playability report can count those two sentences apart: captions still being prepared, and captions that are pictures.

Why it matters: captions you can switch in the system player, in fullscreen, in picture-in-picture, on a phone in your hand ([SHARED_SESSIONS.md](SHARED_SESSIONS.md#handheld-captions)), and as a time-coded text source for the curator ([TIMELINE.md](TIMELINE.md)).

---

## Device profiles

A client declares what it can decode; the planner never guesses from a user-agent string.

```jsonc
// Sent with POST /api/playback/sessions (ENG-003)
{
  "engine_opt_in": true,             // without this, the answer is the library path
  "profile": {
    "id": "apple-tv-4k-3",           // stable name, or "custom"
    "containers": ["mp4", "hls-fmp4", "hls-ts"],
    "video": [{"codec": "hevc", "max_level": "5.1", "bit_depth": 10, "hdr": ["hdr10", "dolby-vision-8.1"]},
              {"codec": "h264", "max_level": "5.2"}],
    "audio": ["aac", "ac3", "eac3", "alac", "flac"],
    "max_bitrate_kbps": null,        // null = LAN, no cap
    "captions": ["webvtt"]
  }
}
```

- Native Apple clients send an accurate profile from `AVURLAsset.isPlayableExtendedMIMEType`. HDR is the `hdr` list on the HEVC video row. The client sends `hdr: ["hdr10"]` when `AVPlayer.eligibleForHDRPlayback` is true. An empty or omitted list means that device did not report HDR, and HDR10 is not a try. That client call is later; the server already accepts the field.
- The web app builds the same profile at play time. It asks `canPlayType`, `MediaSource.isTypeSupported`, and `MediaCapabilities.decodingInfo` about HEVC (`hvc1`, 8-bit and 10-bit), AV1, AC-3, E-AC-3, FLAC (`audio/mp4; codecs="flac"`), Opus, and ALAC. Any yes is a yes, so Safari can report HEVC when Media Source does not list it. The level and bit depth are the rows that passed. FLAC, Opus, and ALAC have no level: a yes on that mp4 codec string includes the codec, and a yes on the bare container (`audio/flac`, `audio/ogg`) does not. A named profile that omits `bit_depth` does not reject 10-bit. Safari also asks `matchMedia('(dynamic-range: high)')`. When that matches and the codec probe found HEVC, the HEVC row includes `hdr: ["hdr10"]`. Chrome does not send that list from the display query. Chrome 157.0.8103.79 on this Mac, launched headless with its own profile, accepted `hvc1` and `hev1` Main (`1.6`) and Main 10 (`2.4`) through level 6.2 (`L186.B0`) from `canPlayType`, Media Source, and `decodingInfo`. It rejected bare `hvc1`, bare `hev1`, and `hvc1.2.4.L999.B0`. The named Chrome profile and the probe ladder stop at 6.2. A file above that is a try. Chrome does not report HDR from this check.
- The plan records that answer in `profile_answer` (`hevc up to 5.1, 10-bit`, `hevc not in profile`, `eac3`, `eac3 not in profile`, `flac`, `flac not in profile`). The session reason includes the same words. A browser that does not report HEVC gets plan `source-transcode`, with a reason, and plays on the media source's own path. H.264 + FLAC remuxes when the browser reports FLAC, and stays audio-only when it does not.
- Profiles are capped by a **network hint** (`lan` / `remote` + measured throughput) so a remote phone gets a sensible bitrate ladder.

---

## Library playability report

ENG-011 is a dry run. It runs only when the owner refreshes Admin → Household → Playback. Opening that page, starting the server, scanning the library, and the jobs-engine timer do not start it. The first result is the planner applied to the stream metadata Plex already returns: container, codecs, profile, level, and bit depth. Shares appear then. ffprobe confirms each file afterwards, one at a time and at low priority, and a restart continues instead of starting over. While that confirmation runs, Household → Playback polls progress only: how many titles were planned from Plex metadata, how many ffprobe has confirmed, the message, and each profile’s shares. Title names load one page at a time when an owner opens a tier (`profile` and `tier` on the same route). The file on disk still holds every title, so a restart can continue. A Play that needs ffprobe does not wait on that walk or on caption extraction, and it does not run at idle priority. Refresh can also send this browser’s profile, the same object a session already accepts. The report does not transcode, remux, or extract captions.

For one title the row is the planner’s plan, the tier an owner should read, and the reason. Captions that are text but not WebVTT yet stay apart from picture captions. A video codec the profile cannot play is “ask the media source to transcode.” A file the engine cannot read is “not playable through the engine.”

| Tier | What the owner sees | Planner plan |
|------|---------------------|--------------|
| `direct` | Serve the file | `direct` |
| `remux` | Remux | `remux` |
| `try` | Try the remux | `try` |
| `audio` | Audio-only | `audio` |
| `captions-pending` | These captions are not ready yet | would have been direct, remux, or audio |
| `needs-ocr` | Picture captions that are not text yet | would have been direct, remux, or audio |
| `source-transcode` | Ask the media source to transcode | `source-transcode` |
| `not-playable` | Not playable through the engine | `plex-fallback` |

Shares count those tiers. `hardware` says how many titles on that profile need a video transcode: “A GPU with Quick Sync would let N titles play without Plex.” Audio-only and picture captions are not in that count. Each profile also has `source_breakdown`. `codecs` names the video codec of each title in that bucket. `codec`, `level`, and `bit_depth` are why the planner asked for a video transcode. `resolution` counts how many of those titles are above 1080p, from the frame size on the library listing. `hdr` counts how many of them carry HDR. `level` is null when a codec the device can play had no level to compare, because the planner then skips that check and a zero would hide it. `hdr` is null when those titles were not flagged and neither the stored media analysis nor ffprobe said whether they are HDR. `bit_depth` is null only when the profile limits bit depth and the file's depth was never read. A profile that states no bit-depth limit keeps zero, which means bit depth was not the reason. Null means not confirmed yet. Zero means the files were checked and none matched. The section listing supplies the container, the codecs, the profile name, the frame size, the watch count, and the file size. It does not carry an HDR attribute. HDR is read from Plex's stored media rows when `PLEX_LIBRARY_DATABASE` points at that database: color transfer `smpte2084` is HDR10 and `arib-std-b67` is HLG. Any other recorded transfer is a checked picture with neither. An empty transfer stays blank. Each title row keeps `watch_count` and `file_size` from that metadata. `copy_ahead` then ranks the Safari or Apple TV video-transcode set: titles above 1080p first, then the most-watched of the rest, with `disk_bytes` as the sum of those file sizes. The ranking does not make the copies and does not transcode. An unfinished report that does not yet keep a watch count and a file size is planned again from that listing. A report that already has them continues with ffprobe. Level and bit depth still come from the per-title stream or from ffprobe. `gpu` is the video-transcode count for Safari and for Apple TV. Those two numbers are the GPU decision. The report still does not transcode. ENG-012 serves the audio-only tier when a client opts in. ENG-013 records the video-transcode ask as plan `source-transcode`, with `source_reason` (`codec`, `level`, or `bit_depth`) and `provider` (Plex today). The engine does not start ffmpeg for it. A member still plays on that source's existing path, because `playable` is false. OCR, pre-optimized copies, and our own video transcode are not started. The breakdown names the codecs in that bucket for each device. Our own video transcode is still not started.

A source-transcode plan. `playable` is false, so the member's player uses the source's existing playback. No file path is included.

```json
{
  "plan": "source-transcode",
  "playable": false,
  "reason": "HEVC video is not playable on web (hevc level is above profile hevc 5.1)",
  "source_reason": "level",
  "provider": "plex",
  "profile_answer": {"video": "hevc level is above profile hevc 5.1", "audio": "aac"}
}
```

```bash
# Owner: progress and shares, without every title row. No file paths.
curl -s -H "Authorization: Bearer YOUR_OWNER_CREDENTIAL" \
  "http://your-host:8788/api/playback/playability?view=progress" \
  | python3 -m json.tool

# One page of title names for a tier. `limit` is capped at 40.
curl -s -H "Authorization: Bearer YOUR_OWNER_CREDENTIAL" \
  "http://your-host:8788/api/playback/playability?profile=safari&tier=remux" \
  | python3 -m json.tool
```

One title row. The saved report keeps it inside `profiles[].titles`. A title page returns the same fields:

```json
{
  "rating_key": "remux",
  "title": "Remux Feature",
  "tier": "remux",
  "label": "Remux",
  "plan": "remux",
  "reason": "MKV container; H.264 + AAC playable on safari (h264 up to 5.2; aac)",
  "profile_answer": {"video": "h264 up to 5.2", "audio": "aac"},
  "watch_count": 2,
  "file_size": 1400000000,
  "hdr": ""
}
```

How it works: Refresh from Settings posts this browser’s profile and stores the result under `DATA_DIR/engine/playability.json`. The same planner as `GET /api/playback/plan` runs on Plex’s stream list first. `planned_from_plex`, `confirmed_by_ffprobe`, and `running` are on that document while ffprobe is still going. The jobs-engine task `playability_report` stays registered and disabled so an older install stops walking on a timer.

Honest limits: the named Safari and Chrome profiles are the dry-run shortcuts, not a measurement of one household’s browser. The browser profile on Refresh is the measurement. The report does not play anything and does not transcode. Audio-only playback is a separate session, started only when a client opts in.

---

## Media sources

The engine reads files through a small adapter interface. The automated playback test can point the process at a fixture directory (`PROJECTIONIST_FIXTURE_MEDIA_DIR`). That source reads generated clips and never calls Plex. It is not a household source. What each clip asserts, and the manual HEVC and Safari checklist, are in [playback fixtures](testing/playback-fixtures.md).

Every adapter answers the same three questions:

| Question | Plex source (first) | Path-map source | Jellyfin source (future) |
|----------|--------------------|------------------|--------------------------|
| Where is the file for this title? | Plex part path → owner’s container path mapping | Library sync path | Jellyfin item path |
| What streams does it have? | `ffprobe` (cached per file + mtime) | same | same |
| What is the identity? | `rating_key` ↔ TMDB / IMDB | TMDB / IMDB from sync | Jellyfin id ↔ TMDB / IMDB |

Owners map Plex’s paths to the container’s mounts once. The longest prefix wins, and a prefix only matches a directory boundary (`/data/media` does not claim `/data/media-extra`). A file Plex already names with a path this container can read needs no mapping. The media intelligence stays keyed on TMDB / IMDB identity, so a future source does not fork the knowledge graph.

`GET /api/playback/media/{rating_key}` tells a signed-in member whether the engine can read that title and which streams `ffprobe` found. The response has codecs, duration, and TMDB / IMDB identity. It never includes a file path, a Plex token, or a source URL.

```bash
# Owner: map Plex's movie folder onto the container mount.
# Saving mappings is owner-only.
curl -s -X PUT -H "Authorization: Bearer YOUR_OWNER_CREDENTIAL" \
  -H "Content-Type: application/json" \
  -d '{"mappings":[{"plex_prefix":"/data/media/movies","container_prefix":"/movies"}]}' \
  "http://your-host:8788/api/playback/path-mappings"
```

Probes are cached under the data directory by file path, size, and modification time. Replacing the file probes it again. A failed probe does not invent streams.

---

## The web player adopts the engine

The web app benefits as much as any native client:

- **Desktop browsers and iPad Safari** keep element fullscreen, so Projectionist’s own controls, hold-to-2×, caption styling, and curator overlays ([TRACKS.md](TRACKS.md)) stay on screen in fullscreen.
- **iPhone Safari** still hands fullscreen to the system player (an Apple rule). The difference: the system player now has real caption tracks and a VOD playlist, so fullscreen stops being a downgrade. Projectionist overlays do not show there; the native iPhone app is the premium path.
- `lib/subtitleCues.ts` overlay drawing becomes the **styling layer** on top of native text tracks rather than the only caption path.
- A playable engine session reports `state`: `preparing` while ffmpeg has not published the media playlist, `ready` once that playlist exists, and `failed` when ffmpeg exits without it. The web player leaves immediately on `failed`, and on a fatal player error. Once the session is `ready`, segment bytes or playhead movement keep it on the engine. About 10 seconds with no segment bytes and no playhead movement stops the engine session and starts the library session once. A session that stays `preparing` still stops at about 30 seconds. The browser console records the reason. A second failure stays on the library session. The resume prompt and the movie bumper do not start that clock.
- A plan of `try` is that same remux, used when HEVC is above the level the profile advertises, or when the picture is HDR10 and the device reported HDR. It is not a claim that the title will play, and it is not a video transcode. The server remembers, per title and device profile, whether the first frame arrived (`POST /api/playback/sessions/{id}/first-frame`). A try whose master playlist was fetched and whose media playlist was never requested is remembered as a miss when that session stops, so a player that rejects the master is not tried again. A miss is not tried again: the next plan is the media source. An arrival is recorded and does not by itself promote the title to a sure remux. A device that did not report HDR does not get an HDR try.

---

## QA baseline (2026-11-21)

First playability sample on QA, image `romwil/projectionist:1.42.0`, digest `sha256:ddc59f71969e1d9d682d9cf5305dad7a79fbe60959432fe49e6cdd04d52e02a0`, revision `6f5f9256`. The library was mounted read-only at the same container paths production uses: movies `/movies`, television `/tv`, preroll `/preroll`. The owner path map was `/data/media/movies` → `/movies`, `/data/media/tv` → `/tv`, `/data/media/preroll` → `/preroll`. Production mounts were not changed. Play through Projectionist was on for the owner only, then turned off.

| Client | Title | Container / codec | Plan | Result |
|---|---|---|---|---|
| Chrome | Example Direct Film | MP4, H.264, AAC | direct | Resumed near 7:30. Seek past the buffer (about 10:23 to 25:23) played. Pause and resume worked. Still the engine path after 18 minutes. |
| Safari | Example Direct Film | MP4, H.264, AAC | direct | After reload, resumed at 25:55. One far seek waited until the full playlist was present (933 segments). The next seek, to about 53:20, played. Pause and resume worked. 15 minutes 49 seconds after that seek. |
| Chrome and Safari | The Swan Princess: Escape from Castle Mountain | MKV, H.264, AAC | remux | Playable session. |
| Chrome and Safari | Example HEVC Film | MKV, HEVC | full | Not playable. HEVC is above what the web profile accepts. |
| Chrome and Safari | Peep Show “Local Zero” | MKV, H.264, AAC | remux | Playable, and the session wrote a WebVTT rendition. |
| Chrome profile | The Dick Van Dyke Show S3E16 | MKV, H.264, E-AC-3 | audio | Playable. The video is copied and E-AC-3 is encoded to the profile's audio, usually AAC. |
| Safari profile | The Dick Van Dyke Show S3E16 | MKV, H.264, E-AC-3 | remux | Playable, with a WebVTT rendition. |
| Chrome and Safari | Example Subtitled Film | MKV, English SubRip | plex-fallback | Captions were not ready as WebVTT within 20 seconds. |
| Chrome and Safari | 13 Assassins | picture captions only | plex-fallback | Captions are not ready as WebVTT. |

Apple TV, same run: an engine session opened, the playlist returned 401, and playback did not fall back to the library session. That 401 is the next section. This table is the failure, recorded before the fix.

Direct MP4 H.264/AAC, MKV H.264/AAC remux, and WebVTT for a text caption all stay. Every case the engine cannot serve falls back to Plex and records the reason. That part of the run is the baseline to keep.

Text captions are now extracted before Play, off the 20-second limit that stopped *Example Subtitled Film* on this image. A text track that is already WebVTT plays through the engine. One that is still being prepared falls back and records that the captions are not ready yet, which is not a path error. *13 Assassins* still falls back because its captions are pictures.

The HEVC row is what a profile without an HEVC answer planned, including a Safari-shaped body whose id was `web`. The web player now asks the browser at play time. *Example HEVC Film* is HEVC Main 10, level 186 (6.2), 10-bit, HDR10, 1920×1032. Where the profile lists HEVC only up to 5.1, the first plan is `try`. A remembered miss is `source-transcode` with reason `level`, and Play uses the Plex path. A file whose level and bit depth fit, on a device that did not report HDR, stays a remux. HDR10 on a device that reported HDR is a try even when the level fits. E-AC-3 remuxes only when the profile lists it. When the profile does not list the audio and the video is playable, the session copies the video and encodes the profile's audio. A video the profile cannot play is `source-transcode` and stays on the Plex path. The engine does not encode that picture.

## Playlist 401 on a device credential (2026-11-21)

On that QA image, with `playback_engine` at 1 and accounts turned on, a paired Apple TV opened an engine session for *Example Direct Film*. `POST /api/playback/sessions` returned 200. The playlist request then returned 401 twice. The preroll played. The film did not. The app did not open a library session.

The post succeeded because the household gate accepts `Authorization: Bearer` with the device credential. The session’s `master_url` is `/api/playback/sessions/{id}/{token}/master.m3u8`. The playlist route (`playback_session_media`) authenticates that path token with `session_for_token` and does not read `Authorization`. The player requested the URL with neither the device bearer nor a `curatorx_session` cookie. That is the header-free shape AirPlay and picture-in-picture need. With accounts on, `multi_user_api_auth_middleware` still required a bearer or a session cookie for every `/api/` path that was not a public handshake, and this playlist path was not one, so the gate returned 401 `Authentication required` before the route could check the token. A wrong path token would have been 404 from the route, not 401. The player retried the playlist, which is the second 401. The preroll is a separate library request that sends the device bearer, so the gate allowed it. The app had already accepted the playable engine session, so a later playlist failure did not start library playback. Chrome and Safari on the same run played, because the video element sends the session cookie and that cookie satisfies the same gate. Single-owner mode never applies the gate.

The fix on main, not in the 1.42.0 image: a client gets a playable engine session only when it sends `engine_opt_in: true`. The playlist and segment paths are now a handshake pattern, the route still rejects a bad token with 404, and a device credential can fetch the playlist and an fMP4 `.m4s` segment with no `Authorization` header and no session cookie. A test opens a session with a device credential and reads both with no header and no cookie. Progress, stop, and opening a session stay behind the member credential.

## Honest limits

- **Browsers decode less than Apple devices.** The web profile is this browser's codec checks, not a fixed Chrome or Safari list. A browser that does not report HEVC does not get that video as a remux or an audio-only transcode. A browser that does not report FLAC, Opus, ALAC, E-AC-3, AC-3, DTS, or TrueHD, and can play the video, gets an audio-only transcode: the video is copied and the audio is encoded to the first codec on that profile.
- **Full transcodes are expensive.** Without hardware encode, a 4K HEVC → H.264 transcode can saturate a homelab CPU. The planner limits concurrent full transcodes (owner setting) and says so: *“This title needs a full transcode; another room is already using it.”*
- **Dolby Vision profile 7** (dual-layer UHD rips) cannot be passed through to Apple devices as-is; the plan falls back to HDR10 base layer or transcode, and says which.
- **OCR is not perfect.** Image-caption OCR can misread italics and stylized fonts. OCR’d tracks are labeled as such in the caption menu.
- **The engine needs file access.** If Projectionist cannot read the media (no mount, no mapping), the Plex fallback plan remains the path.
- **Live Studio & Live Antenna:** the engine may replace the *stream* under existing household stations (`ENG-009`); Plex DVR virtual-tuner attach stays parked. Reading a real antenna tuner is shipped through Live Antenna (`projectionist/live_ota/`, [LIVE_OTA_DRIVERS.md](LIVE_OTA_DRIVERS.md)), which has its own shared stream hub and encoders.

---

## Prepare the film during the preroll

ENG-015 is shipped. The playback-start fixes it follows shipped in 1.45.2: one title's transcode-start timeout does not open the shared circuit, a playlist waits while ffmpeg is starting and is a 404 only for an unknown or expired session, and a session can say `preparing`, `ready`, or `failed`. The web player loads the film as soon as the session is ready, holds it paused at its first picture under the preroll, and the warm-up screen shipped with EXP-018 (`capabilities.warmup_screen: 1`).

**Why.** A preroll is time the member is already watching. The server can wake the disk, probe, extract text captions, and start the engine or the library transcode during those seconds, so the first frame is ready when the preroll ends. The warm-up screen ([EXP-018](EXPERIENCE.md#warm-up-screen)) is then the rare case.

**Done when.**

- With prerolls on, Play creates the film session immediately. `GET /api/playback/sessions/{session_id}` reports `state: preparing` while the preroll plays and `state: ready` once the first segments exist.
- A library-plan film that used to time out as the preroll ended is already started, and the picture begins at the hand-off or within a few seconds of it.
- Back during the preroll stops that preparation within a few seconds. No ffmpeg is left running, and the media source shows no leftover transcode. The work counts toward the same concurrency caps as any other session.
- The session record keeps how long preparation took and whether the film was ready at hand-off (`ready_at_handoff`).
- A fixture covers the preroll plus the film hand-off against a slowed source.
- On the web, the player preloads the film during the last few seconds of the preroll and switches with no gap. If the film is not ready, the warm-up screen bridges the gap.

**Depends on.** ENG-003. It uses the `preparing`, `ready`, and `failed` states from the work already running. Text captions during preparation use ENG-004.

**Client contract.** `preroll_warm_start` is `1` on `GET /api/features`. A missing name means clients keep today's order. No new route. Play still uses `POST /api/playback/sessions`. Send `preroll: true` when a bumper will play; preparation starts at the resume point on that post. The session read includes `state` (`preparing`, `ready`, `failed`), `prepare_ms`, and `ready_at_handoff`. `GET /api/playback/sessions/{session_id}?handoff=true` records the hand-off once. Stop stays `POST /api/playback/sessions/{session_id}/stop` and also stops a library transcode this session started. The first-frame fallback clock starts at the hand-off, not at Play. If engine preparation fails during the preroll, the same session moves to plan `library` and starts the library transcode at the resume point.

Opening a title, or resting on a Continue Watching item for about two seconds, may wake the disk, probe, and queue caption extraction. That pre-warm never starts ffmpeg or a library transcode. A device keeps at most one, and moving on drops it.

Clients preload the film playlist and the first segments during the last few seconds of the preroll and switch with no gap. The web player does that in this repository. Other clients get the contract in [the outbox handoff](roadmap/outbox/2026-11-22-ENG-015-apple.md).

```bash
# ENG-015 adds no route. preroll starts preparation during the bumper.
curl -s -b 'curatorx_session=YOUR_SESSION' \
  -H 'Content-Type: application/json' \
  -d '{"rating_key":"RATING_KEY","engine_opt_in":true,"preroll":true,"profile":{}}' \
  http://your-host:8788/api/playback/sessions
```

**Honest limits.** Preparation shares the audio-encode and library-transcode caps. A preroll that is off, or a title that does not take one, starts the film the way it does today. This is on-demand playback, not a new Live channel type (PRD-007 schedule/lineup work is separate).

**Privacy.** Preparation time stays on the household session record. Nothing new leaves the house.

**Status.** Shipped in production (`preroll_warm_start` is `1`, `warmup_screen` is `1`).

---

## Roadmap items

| ID | Item | Depends on |
|----|------|------------|
| ENG-001 | Media source interface + Plex path mapping + cached `ffprobe` (**shipped**) | — |
| ENG-002 | Planner (`direct` / `remux` / `try` / `audio` / `source-transcode` / `plex-fallback`) with recorded reason; dry-run `GET /api/playback/plan` (**shipped**) | ENG-001 |
| ENG-003 | Session API `POST /api/playback/sessions` with device profiles; VOD fMP4 HLS remux; session-scoped segment URLs (**shipped**) | ENG-002 |
| ENG-004 | WebVTT caption renditions in the master playlist (household cache first; background pre-extraction of embedded text streams before Play; picture captions stay on Plex until ENG-005) (**shipped**) | ENG-003 |
| ENG-005 | Image-caption OCR job (jobs engine, cached, labeled). Picture captions stay on the Plex path until this exists (*ahead*) | ENG-004 |
| ENG-006 | Own video transcode. Native Play phase 1 (1.58.2) ships bounded software 1080p H.264 transcode (never 4K or HDR) inside the fallback chain. Hardware encode (VAAPI/QSV/NVENC) and startup benchmark detection (`playback_hardware`) remain *ahead* | ENG-003, ENG-011 |
| ENG-007 | Web player adoption, with runtime browser capability probing (`canPlayType`, `MediaSource.isTypeSupported`, `MediaCapabilities.decodingInfo`) (**shipped**) | ENG-003 |
| ENG-011 | Library playability report on Admin → Playback, including quality ceiling and per-tier drilldown (**shipped**) | ENG-001, ENG-002 |
| ENG-012 | Audio-only transcode tier (copy video, encode profile audio) (**shipped**) | ENG-003, ENG-011 |
| ENG-013 | Source-transcode tier (`source_reason`: `codec`, `level`, or `bit_depth`) (**shipped**) | ENG-003 |
| ENG-014 | Pre-optimized versions (overnight 1080p copies saved beside the originals as `.projectionist` files, inside the owner disk budget; `copy` tier is wired in `build_chain`) (**shipped**; idle until the owner turns on Make copies overnight) | ENG-011 |
| ENG-015 | Prepare the film while the preroll plays + warm-up screen (**shipped**) | ENG-003 |
| ENG-008 | Scrub thumbnails: media-source index files or idle sprite sheets (**shipped** in 1.49.0) | ENG-003 |
| ENG-009 | Live Studio stations on engine sessions (same stations, new stream; Plex DVR virtual-tuner attach stays parked) | ENG-003; ARCH-007 |
| ENG-016 | Native Play: one session with `copy`, `file`, and `plex` backends (`features.native_play`, off by default). Phases 0 and 1 **shipped**. *Ahead:* keyframe index, short first segment, transcode scheduler, copy ordering, on by default | ENG-003, ENG-014 |
| ENG-010 | Jellyfin media source, including the Jellyfin side of the source-transcode tier, ahead of any public community launch | ENG-001 |

## Open decisions

- **Client order (decided 2026-11-20):** Apple clients and web both speak `/api/playback/sessions` and declare runtime device profiles. Native Play (`features.native_play`, shipped in 1.58.2) makes the fallback chain the unified path on the server.
- **Path naming (decided):** `/api/playback/sessions/*` is the canonical session namespace; `/api/library/playback/*` stays as a thin compatibility shim when Native Play is on (or the legacy Plex path when off).
- **Segment cache:** on-the-fly remux per session vs. a short-lived on-disk segment cache under `DATA_DIR` shared by concurrent viewers. *Current:* per-session run folders (`e{N}/r{M}/`); shared disk cache only if measurements demand it.
- **HDR on the web:** whether to tone-map or refuse HDR → SDR on browsers without HDR support (Native Play's software transcode never touches 4K or HDR, handing those to Plex).
- **Browser audio vs remux:** browsers that lack AC-3 / E-AC-3 / DTS / TrueHD / FLAC get `audio` transcode (copy video, encode profile audio).
- **Caption packaging (ENG-004):** household `DATA_DIR/subtitles/{rating_key}/{lang}.srt` and pre-extracted embedded text tracks become WebVTT renditions in the master `SUBTITLES` group. Picture captions stay on Plex until ENG-005.
- **Playback tiers (cheapest first):** `copy` → `file` (`direct` / `remux` / `try` / `audio`) → bounded software 1080p H.264 `file:transcode` (never 4K or HDR) → `plex:transcode`. Next ahead: Native Play phase 2 (ENG-016), image-caption OCR (ENG-005), hardware video encode (ENG-006), and Jellyfin (ENG-010).

## See also

- [SHARED_SESSIONS.md](SHARED_SESSIONS.md) — sessions as shared objects: owner, guests, remote, handheld captions
- [TIMELINE.md](TIMELINE.md) — the time-coded layer that captions feed
- [NATIVE_CLIENTS.md](NATIVE_CLIENTS.md) — device credentials, capabilities, API contract
- [DESIGN.md](DESIGN.md) — player behavior on the web today (hold-to-2×, fullscreen)
