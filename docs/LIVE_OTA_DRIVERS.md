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
