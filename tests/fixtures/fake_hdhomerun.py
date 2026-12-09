"""A fake HDHomeRun (or HDHomeRun-compatible server) for Live Antenna tests.

``make_app(FakeTuner(...))`` serves ``discover.json``, ``lineup.json``,
``lineup_status.json``, ``lineup.post``, ``status.json`` and ``/auto/v<n>``.
Use it through ``fastapi.testclient.TestClient`` (an ``httpx.Client``), or run it
with uvicorn for e2e. Placeholder call signs only (core is public).

Knobs: ``busy`` (every stream request returns 503 / 805), ``scan_steps`` (how many
``lineup_status`` polls a scan takes), ``weak_signal``, ``emulator`` (answer with a
non-SiliconDust identity, like Threadfin), ``lineup`` (the channels).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

# A DeviceID that passes SiliconDust's checksum, and one that doesn't.
REAL_DEVICE_ID = "10A0B0C4"
EMULATOR_DEVICE_ID = "12345678"


def default_lineup() -> List[Dict[str, object]]:
    return [
        {"GuideNumber": "6.1", "GuideName": "WAAA-HD", "VideoCodec": "MPEG2", "AudioCodec": "AC3", "HD": 1},
        {"GuideNumber": "6.2", "GuideName": "WAAA-SD", "VideoCodec": "MPEG2", "AudioCodec": "AC3"},
        {"GuideNumber": "10.1", "GuideName": "WBBB", "VideoCodec": "MPEG2", "AudioCodec": "AC3", "HD": 1},
        {"GuideNumber": "10.4", "GuideName": "SHOP", "VideoCodec": "MPEG2", "AudioCodec": "AC3"},
        {"GuideNumber": "35.1", "GuideName": "WCCC", "VideoCodec": "HEVC", "AudioCodec": "AC4", "HD": 1},
        {"GuideNumber": "40.1", "GuideName": "WDDD", "VideoCodec": "HEVC", "AudioCodec": "AC3", "HD": 1, "DRM": 1},
    ]


@dataclass
class FakeTuner:
    host: str = "10.0.0.40"
    emulator: bool = False
    tuner_count: int = 2
    busy: bool = False
    weak_signal: bool = False
    scan_steps: int = 2
    lineup: List[Dict[str, object]] = field(default_factory=default_lineup)
    scan_lineup: Optional[List[Dict[str, object]]] = None
    # state
    scan_polls_left: int = 0
    scans_started: int = 0
    streams_opened: List[str] = field(default_factory=list)
    in_use: Dict[str, str] = field(default_factory=dict)

    @property
    def base_url(self) -> str:
        return f"http://{self.host}"


def make_app(tuner: FakeTuner) -> FastAPI:
    app = FastAPI()

    @app.get("/discover.json")
    def discover() -> Dict[str, object]:
        if tuner.emulator:
            return {
                "FriendlyName": "Emulated tuner",
                "ModelNumber": "HDTC-2US",
                "FirmwareName": "emulator",
                "FirmwareVersion": "1.0",
                "DeviceID": EMULATOR_DEVICE_ID,
                "BaseURL": tuner.base_url,
                "LineupURL": f"{tuner.base_url}/lineup.json",
                "TunerCount": tuner.tuner_count,
            }
        return {
            "FriendlyName": "HDHomeRun TEST",
            "ModelNumber": "HDHR-TEST",
            "FirmwareName": "hdhomerun5_atsc",
            "FirmwareVersion": "20260326",
            "DeviceID": REAL_DEVICE_ID,
            "DeviceAuth": "fake-device-auth",
            "UpgradeAvailable": "20261204",
            "BaseURL": tuner.base_url,
            "LineupURL": f"{tuner.base_url}/lineup.json",
            "TunerCount": tuner.tuner_count,
        }

    @app.get("/lineup.json")
    def lineup() -> List[Dict[str, object]]:
        rows = []
        for row in tuner.lineup:
            item = dict(row)
            item["URL"] = f"http://{tuner.host}:5004/auto/v{row['GuideNumber']}"
            rows.append(item)
        return rows

    @app.post("/lineup.post")
    def lineup_post(scan: str = "", source: str = "") -> Response:
        if tuner.emulator:
            return Response(status_code=404)
        if scan == "start" and source:
            tuner.scans_started += 1
            tuner.scan_polls_left = tuner.scan_steps
            tuner.in_use.clear()
            return Response(status_code=200)
        return Response(status_code=400)

    @app.get("/lineup_status.json")
    def lineup_status() -> Dict[str, object]:
        if tuner.scan_polls_left > 0:
            tuner.scan_polls_left -= 1
            done = tuner.scan_steps - tuner.scan_polls_left
            if tuner.scan_polls_left == 0 and tuner.scan_lineup is not None:
                tuner.lineup = tuner.scan_lineup
            return {
                "ScanInProgress": 1,
                "Progress": int(100 * done / max(1, tuner.scan_steps)),
                "Found": len(tuner.lineup),
            }
        return {"ScanInProgress": 0, "ScanPossible": 1, "Source": "Antenna"}

    @app.get("/status.json")
    def status() -> List[Dict[str, object]]:
        if tuner.emulator:
            return JSONResponse(status_code=404, content={})  # type: ignore[return-value]
        rows: List[Dict[str, object]] = []
        for index in range(tuner.tuner_count):
            resource = f"tuner{index}"
            channel = tuner.in_use.get(resource)
            if not channel:
                rows.append({"Resource": resource})
                continue
            strength = 45 if tuner.weak_signal else 90
            rows.append(
                {
                    "Resource": resource,
                    "VctNumber": channel,
                    "VctName": "PLACEHOLDER",
                    "SignalStrengthPercent": strength,
                    "SignalQualityPercent": strength,
                    "SymbolQualityPercent": 100 if not tuner.weak_signal else 50,
                    "TargetIP": "10.0.0.2",
                }
            )
        return rows

    @app.get("/auto/v{number}")
    def stream(number: str, request: Request) -> Response:
        del request
        if tuner.busy or len(tuner.in_use) >= tuner.tuner_count:
            return Response(status_code=503, headers={"X-HDHomeRun-Error": "805 All Tuners In Use"})
        tuner.streams_opened.append(number)
        return Response(content=b"\x47" + b"\xff" * 187, media_type="video/mp2t")

    return app
