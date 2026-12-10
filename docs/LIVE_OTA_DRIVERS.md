# Live Antenna tuner drivers

Live Antenna reads broadcast channels from a tuner on the household network. A **driver** is the only code that talks to a device. It finds out what the device is, reads its channel list, starts a scan, reports tuner use and signal, and builds the stream URL the server reads. Drivers never decide what viewers see; the lineup merge in `projectionist/live_ota/store.py` does that.

Design: [2026-12-09-live-antenna-design.md](superpowers/specs/2026-12-09-live-antenna-design.md).

## Drivers in v1

| Driver | Devices | Scan | Signal |
|---|---|---|---|
| `hdhomerun` | SiliconDust HDHomeRun (CONNECT, FLEX, EXTEND, PRIME, SERVIO, SCRIBE). Detected by a valid SiliconDust device id and `hdhomerun*` firmware. | Yes | Yes |
| `hdhr_compatible` | Servers that answer the HDHomeRun HTTP API without being SiliconDust hardware: Threadfin, xTeVe, Dispatcharr, Tunarr, tvheadend's HDHomeRun emulation | No | No |
| `m3u` | Any M3U playlist, with XMLTV from `url-tvg` or a separate URL: Tvheadend, Channels DVR, Jellyfin and Emby exports | No | No |

## The interface

`projectionist/live_ota/drivers/base.py`:

```python
class TunerDriver(Protocol):
    kind: str
    supports_scan: bool
    supports_signal: bool
    def probe(self, base_url) -> DeviceInfo | None: ...
    def lineup(self, device) -> list[TunerChannel]: ...
    def start_scan(self, device, *, source="Antenna") -> None: ...
    def scan_status(self, device) -> ScanStatus: ...
    def tuner_status(self, device) -> list[TunerSlot]: ...
    def stream_url(self, device, channel) -> str: ...  # server side only
```

Rules every driver keeps:

- **Stay on the device.** Only call the adopted `base_url` (and, for M3U, the playlist URL and the stream URLs it lists). A lineup entry that names another host is refused (`hdhomerun`) or marked unavailable when the host is public (`m3u`).
- **Never expose stream URLs or secrets.** `stream_path` and `DeviceInfo.secret` stay on the server. The API returns `has_secret: true` instead.
- **Mark what can't play.** Set `encrypted` for DRM channels. A channel with AC-4 audio (ATSC 3.0) is unavailable too. Unavailable channels can't be turned on.
- **Return plain data.** Raise `DriverError` for a device that answers with something unusable. Return `None` from `probe` when the address isn't your kind of device.
- **Use the injected client.** Each driver takes a `client_factory` that returns an `httpx.Client`, so tests run against fakes without a network.

## Adding a driver

1. Add `projectionist/live_ota/drivers/<kind>.py` implementing the interface.
2. Register it in `default_drivers()` in `drivers/__init__.py`.
3. Add a fake device to `tests/fixtures/` (see `fake_hdhomerun.py`) and a case to `DriverContractTests` in `tests/test_live_ota.py`. The contract runs probe → lineup → stream URL → scan and status calls.
4. Use placeholder call signs and private example addresses in tests and docs.

## How discovery finds devices

`projectionist/live_ota/discovery.py` runs every method that can work and merges the results by device id:

| Method | Works in Docker bridge mode | Leaves the LAN |
|---|---|---|
| UDP broadcast (port 65001) | No (host or macvlan networking) | No |
| SSDP `M-SEARCH` | No (host or macvlan networking) | No |
| Subnet sweep: `GET /discover.json`, 64 at a time, 400 ms timeout, /22 cap | Yes | No |
| SiliconDust cloud discovery | Yes | One call, only when `live_ota.cloud_discovery` is on |
| Add by address | Yes | No |

Without a range from the owner, the sweep uses a /22 around the container's LAN address. Home networks are often wider than the /24 the host reports, so a narrower default can miss a tuner on the same LAN. In bridge mode the container's address is a Docker one, so the owner enters the range. One search runs at a time, at most once a minute.

## The stream hub

Drivers only hand back a stream URL. Playing it is the hub's job (`projectionist/live_ota/hub.py`):

- **One tuner read per channel.** The first viewer opens one HTTP read of the device's MPEG-TS. Anyone else who tunes the same channel joins that read, so it costs no tuner and, at the same quality, no CPU.
- **One encoder per quality in use.** Each quality (high 720p, medium 540p, low 360p) is one ffmpeg writing live fMP4 HLS with 2 s segments. CEA-608/708 captions are carried into the H.264 stream (`-a53cc 1`). Balanced deinterlaces to 30p; Full motion keeps 60p.
- **Tuner choice.** Among tuners that carry the channel and have a free slot, the strongest signal goes first. A device that answers "all tuners in use" (HTTP 503 / `X-HDHomeRun-Error: 805`) is retried once after half a second, then the next tuner is tried.
- **Caps.** `max_concurrent_streams` caps encoders across the server (default 2, software encode is about 2 cores each). Viewers away from home share `remote_upload_budget_mbps`; a tune that would go over steps down a quality, then is refused. Each member is limited to `remote_streams_per_member` away-from-home streams.
- **Tokens.** Each viewer gets their own path token: `/api/live-ota/streams/{stream}/{token}/index.m3u8`. The token is the credential for the playlist and segments (like the engine's). Tune and Leave still need a signed-in member.
- **Stopping.** A viewer who hasn't fetched for `idle_stop_seconds` is dropped. An encoder with no viewers stops, and a stream with no encoders closes its read, which frees the tuner at once. A scan on a tuner first stops that tuner's streams. Streams also end on signal loss or after 8 hours. Session folders live under `DATA_DIR/live_ota/sessions/` and are removed on stop and at start-up.

## The blended guide

Live's existing endpoints return both sources in one list (`projectionist/live_ota/guide.py`):

- `GET /api/live/sources` lists the sources a household has (`id`, `label`, `icon`, `ready`, `channel_count`), for the guide filter. Antenna is listed only when the flag is on and a channel is enabled.
- `GET /api/live-channels/guide` and `/on-now` take `?sources=projectionist,ota`; the default is every source. Every row gains `number_display` (`"6.1"`), `sort_key` (`[6, 1]`), `source` and `affiliate`. `number` stays an integer (the major), so clients that don't know about Antenna still sort and tune these rows.
- Rows sort by number, so `6.1` sits between station 6 and station 7. On a tie the station comes first. `live_ota.guide_order` can put either source first. With no antenna rows, stations keep today's order.
- Antenna programmes come from `ota_programs`; when several providers cover the same slot, the higher-priority one (lower `priority` value) wins. Any gap, or a channel with no guide at all, is filled with a `Live broadcast` bar (`is_live_broadcast: true`). The channel still plays.
- Youth accounts use the same rating gate. Unrated antenna programmes follow `live_ota.youth_unrated` (`allow` by default; `block` hides antenna channels and refuses the tune).
- Admin's channel list includes `number_clashes`: antenna numbers a station also uses.

## Broadcast guide (PSIP)

Stations send their own guide in the signal (ATSC A/65 PSIP). Projectionist reads it so every antenna channel has some guide with no setup and no internet.

- **Why a sweep, not the viewer's stream.** An HDHomeRun's per-channel stream (`/auto/v<number>`) carries only that channel's video and audio. The guide tables (base PID `0x1FFB`) are only in the whole multiplex, `/auto/ch<Hz>`.
- **The sweep** (`live_ota/sweep.py`) runs every 4 hours while Antenna and `live_ota.psip_sweep` are on and nobody is watching antenna TV. One tuner reads each broadcast frequency for up to 25 s, stopping early once no new tables arrive for 8 s.
  - The first pass tries every US broadcast frequency (RF 2–36).
  - After that it reads only frequencies that answered.
  - A full pass runs again daily and after a channel scan.
  - Only `hdhomerun` tuners are swept. Emulators and M3U sources aren't real RF tuners.
- **Viewers always win.** A tune cancels a running sweep straight away. If the tuners are busy outside Projectionist (a DVR, the HDHomeRun app; error `805`), the sweep stops and tries again later.
- **The parser** (`live_ota/psip.py`) reads the MGT, TVCT, EIT, ETT and STT tables. It keeps title, start and stop, the extended text as the description, and the US TV rating from the content advisory descriptor. Text sent with A/65 Huffman compression is skipped.
- **Storage.** Programmes are saved as provider `psip` with `guide_channel_id = psip:<number>` and the lowest priority (`10000`). Any richer guide provider wins the same slot, and PSIP fills the gaps. No channel mapping is needed: the guide reads PSIP by broadcast number.
- **Admin.** `GET /api/admin/live-ota/streams` includes `psip_sweep` (last run, frequencies known per tuner). `POST /api/admin/live-ota/psip/sweep` runs one now.
