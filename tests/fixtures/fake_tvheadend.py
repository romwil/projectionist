"""A fake Tvheadend server for Live Antenna driver tests.

``make_app(FakeTvheadend(...))`` serves the native API the ``tvheadend`` driver
reads: ``/api/serverinfo``, ``/api/channel/grid``, ``/api/status/inputs``,
``/api/mpegts/network/grid``, ``/api/mpegts/network/scan``, ``/xmltv/channels``
and ``/stream/channel/<uuid>``. Placeholder call signs only (core is public).

Knobs: ``auth`` (``""``, ``"basic"`` or ``"digest"``; the login is
``FakeTvheadend.username`` / ``password``), ``busy`` (streams answer 503, as
Tvheadend does with no free input), ``scan_steps`` and ``channels``.
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

REALM = "tvheadend"
NONCE = "fakenonce0123456789"


def default_channels() -> List[Dict[str, object]]:
    return [
        {"uuid": "a1b2c3d4e5f60718293a4b5c6d7e8f90", "name": "KAAA HD", "number": 6.1, "enabled": True,
         "icon_public_url": "imagecache/1"},
        {"uuid": "b1b2c3d4e5f60718293a4b5c6d7e8f90", "name": "KAAA SD", "number": 6.2, "enabled": True},
        {"uuid": "c1b2c3d4e5f60718293a4b5c6d7e8f90", "name": "WBBB", "number": 10, "enabled": True},
        {"uuid": "d1b2c3d4e5f60718293a4b5c6d7e8f90", "name": "Off channel", "number": 11, "enabled": False},
        {"uuid": "e1b2c3d4e5f60718293a4b5c6d7e8f90", "name": "No number", "number": 0, "enabled": True},
    ]


@dataclass
class FakeTvheadend:
    host: str = "10.0.0.60"
    port: int = 9981
    auth: str = ""
    username: str = "viewer"
    password: str = "s3cret pass"
    busy: bool = False
    scan_steps: int = 2
    inputs: int = 2
    channels: List[Dict[str, object]] = field(default_factory=default_channels)
    # state
    scan_polls_left: int = 0
    scans_started: List[str] = field(default_factory=list)
    streams_opened: List[str] = field(default_factory=list)
    tuned: Dict[int, str] = field(default_factory=dict)
    auth_failures: int = 0

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"


def _digest_ok(header: str, method: str, uri: str, tvh: FakeTvheadend) -> bool:
    fields: Dict[str, str] = {}
    for part in header[len("Digest "):].split(","):
        if "=" in part:
            key, value = part.strip().split("=", 1)
            fields[key] = value.strip('"')
    if fields.get("username") != tvh.username or fields.get("nonce") != NONCE:
        return False
    ha1 = hashlib.md5(f"{tvh.username}:{REALM}:{tvh.password}".encode()).hexdigest()
    ha2 = hashlib.md5(f"{method}:{fields.get('uri', uri)}".encode()).hexdigest()
    if fields.get("qop"):
        raw = f"{ha1}:{NONCE}:{fields.get('nc')}:{fields.get('cnonce')}:{fields.get('qop')}:{ha2}"
    else:
        raw = f"{ha1}:{NONCE}:{ha2}"
    return fields.get("response") == hashlib.md5(raw.encode()).hexdigest()


def make_app(tvh: FakeTvheadend) -> FastAPI:
    app = FastAPI()

    @app.middleware("http")
    async def login(request: Request, call_next):
        if tvh.auth:
            header = request.headers.get("authorization", "")
            uri = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            ok = False
            if tvh.auth == "basic" and header.startswith("Basic "):
                ok = base64.b64decode(header[6:]).decode() == f"{tvh.username}:{tvh.password}"
            elif tvh.auth == "digest" and header.startswith("Digest "):
                ok = _digest_ok(header, request.method, uri, tvh)
            if not ok:
                if header:
                    tvh.auth_failures += 1
                challenge = (
                    f'Digest realm="{REALM}", qop="auth", nonce="{NONCE}", opaque="x"'
                    if tvh.auth == "digest"
                    else f'Basic realm="{REALM}"'
                )
                return Response(status_code=401, headers={"WWW-Authenticate": challenge})
        return await call_next(request)

    @app.get("/api/serverinfo")
    def serverinfo() -> Dict[str, object]:
        return {"sw_version": "4.3-test", "api_version": 19, "name": "Tvheadend", "capabilities": ["tvadapters"]}

    @app.get("/api/channel/grid")
    def channel_grid() -> Dict[str, object]:
        return {"entries": tvh.channels, "total": len(tvh.channels)}

    @app.get("/api/status/inputs")
    def inputs() -> Dict[str, object]:
        entries = []
        for i in range(tvh.inputs):
            stream = tvh.tuned.get(i, "")
            entries.append(
                {
                    "uuid": f"input{i}",
                    "input": f"Test ATSC tuner #{i}",
                    "stream": stream,
                    "subs": 1 if stream else 0,
                    "signal": 52428 if stream else 0,
                    "signal_scale": 1,
                    "snr": 45875 if stream else 0,
                    "snr_scale": 1,
                    "unc": 0,
                    "cc": 0,
                }
            )
        return {"entries": entries, "totalCount": len(entries)}

    @app.get("/api/mpegts/network/grid")
    def networks() -> Dict[str, object]:
        queued = 3 if tvh.scan_polls_left > 0 else 0
        if tvh.scan_polls_left > 0:
            tvh.scan_polls_left -= 1
        return {
            "entries": [
                {"uuid": "net0", "networkname": "ATSC-T", "num_mux": 12, "num_svc": 30, "num_chn": 5,
                 "scanq_length": queued}
            ]
        }

    @app.post("/api/mpegts/network/scan")
    async def scan(request: Request) -> Dict[str, object]:
        form = await request.form()
        tvh.scans_started.append(str(form.get("uuid") or ""))
        tvh.scan_polls_left = tvh.scan_steps
        return {}

    @app.get("/xmltv/channels")
    def xmltv() -> Response:
        return Response('<?xml version="1.0"?><tv></tv>', media_type="application/xml")

    @app.get("/stream/channel/{uuid}")
    def stream(uuid: str, profile: Optional[str] = None) -> Response:
        if tvh.busy:
            return JSONResponse({"error": "No input source available"}, status_code=503)
        tvh.streams_opened.append(f"{uuid}?profile={profile}")
        return Response(b"\x47" + b"\x00" * 187, media_type="video/mp2t")

    return app
