"""Record example responses for client-facing routes (NAT-004).

The bodies are what a test household returns: one film, pairing frozen to
stable ids, Plex fetches replaced with a short playlist, and weather read
from the checked-in Chicago forecast fixture. Nothing here is a live
household, and the Plex token never leaves the server.
"""

from __future__ import annotations

import base64
import importlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient

from projectionist.theater.weather_channel.sources.almanac import moon_phase as _live_moon_phase
from projectionist.web.client_contract import CLIENT_ROUTES

FIXTURE_DIR = Path("docs/api/fixtures")
JPEG = b"\xff\xd8\xff" + b"\x00" * 16
PLAYLIST = (
    "#EXTM3U\n"
    "#EXT-X-VERSION:7\n"
    "#EXT-X-PLAYLIST-TYPE:VOD\n"
    "#EXTINF:6.000,\n"
    "segment0.ts\n"
    "#EXT-X-ENDLIST\n"
)
SESSION_ID = "00000000-0000-4000-8000-000000000001"
# Moon age moves every day. The example almanac stays the one recorded here.
FIXTURE_MOON_AT = datetime(2026, 11, 21, 3, 30, tzinfo=timezone.utc)
PLEX = "http://127.0.0.1:32400"
TOKEN = "server-token"
FORBIDDEN = (TOKEN, "LEAKED", "/Users/", "/mnt/")


def fixture_slug(method: str, path: str) -> str:
    cleaned = (
        path.strip("/")
        .replace("/", "-")
        .replace("{", "")
        .replace("}", "")
        .replace(":", "-")
    )
    return f"{method.lower()}-{cleaned}.json"


_FROZEN_TIMES = {
    "created_at",
    "last_login_at",
    "updated_at",
    "first_seen",
    "last_seen",
    "last_seen_at",
    "generated_at",
    "completed_at_ms",
    "member_since",
}


_PATH_TOKEN = re.compile(r"/t/[^/]+/")
_NATIVE_MEDIA_TOKEN = re.compile(
    r"(/api/playback/sessions/[^/]+/)[^/]+(/)"
)


def _freeze_path_tokens(node: Any) -> None:
    """Path tokens are HMACs of the session secret. Examples use one stand-in."""
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if key == "media_token" and isinstance(value, str) and value:
                node[key] = "path-fixture-token"
            elif isinstance(value, str) and "/t/" in value:
                node[key] = _PATH_TOKEN.sub("/t/path-fixture-token/", value)
            elif isinstance(value, str) and "/api/playback/sessions/" in value:
                node[key] = _NATIVE_MEDIA_TOKEN.sub(r"\1native-fixture-token\2", value)
            else:
                _freeze_path_tokens(value)
    elif isinstance(node, list):
        for item in node:
            _freeze_path_tokens(item)


def _freeze_times(node: Any) -> None:
    """Test rows are inserted on the wall clock. Examples use one fixed instant."""
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if key in _FROZEN_TIMES and isinstance(value, (int, float)):
                node[key] = 1_700_000_000
            else:
                _freeze_times(value)
    elif isinstance(node, list):
        for item in node:
            _freeze_times(item)


def _envelope(
    method: str,
    path: str,
    response: Any,
    *,
    example_path: str | None = None,
    query: dict[str, str] | None = None,
) -> dict[str, Any]:
    content_type = response.headers.get("content-type", "").split(";")[0].strip()
    body: dict[str, Any] = {
        "method": method,
        "path": path,
        "status": response.status_code,
        "content_type": content_type,
    }
    if example_path:
        frozen_example = _PATH_TOKEN.sub("/t/path-fixture-token/", example_path)
        body["example_path"] = _NATIVE_MEDIA_TOKEN.sub(
            r"\1native-fixture-token\2", frozen_example
        )
    if query:
        body["query"] = query
    if "json" in content_type or response.content[:1] in (b"{", b"["):
        payload = response.json()
        _freeze_times(payload)
        _freeze_path_tokens(payload)
        body["body"] = payload
    elif (
        content_type.startswith("text/")
        or "mpegurl" in content_type
        or content_type.endswith("+json")
    ):
        frozen_text = _PATH_TOKEN.sub("/t/path-fixture-token/", response.text)
        body["body_text"] = _NATIVE_MEDIA_TOKEN.sub(
            r"\1native-fixture-token\2", frozen_text
        )
    else:
        body["body_base64"] = base64.b64encode(response.content).decode("ascii")
        body["byte_length"] = len(response.content)
    return body


def _token_urlsafe(nbytes: int = 32) -> str:
    if nbytes == 18:
        return "pending-fixture-1"
    return "credential-fixture"


_CODE_LETTERS = iter("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")


def _choice(_alphabet: str) -> str:
    return next(_CODE_LETTERS)


def _uuid4() -> UUID:
    return UUID("00000000-0000-4000-8000-000000000001")


def _fake_stream(url: str, *, headers: Any = None, timeout: int = 30, chunk_size: int = 64 * 1024):
    """Streaming twin of ``_fake_fetch`` for media segments."""
    body, content_type, status, _final = _fake_fetch(url, headers=headers, timeout=timeout)
    return iter([body]), content_type, status


def _fake_fetch(url: str, *, headers: Any = None, timeout: int = 30, method: str = "GET"):
    _ = (headers, timeout, method)
    if str(url).endswith(".ts"):
        return b"\x00\x01segment", "video/mp2t", 200, url
    return PLAYLIST.encode("utf-8"), "application/vnd.apple.mpegurl", 200, url


async def _fake_art(*_args: Any, **_kwargs: Any):
    return JPEG, "image/jpeg", 'W/"heat-poster"'


def _recorded_moon() -> dict[str, Any]:
    return _live_moon_phase(FIXTURE_MOON_AT)


def _weather_service(data_dir: Path):
    from projectionist.theater.weather_channel.http import FetchResult
    from projectionist.theater.weather_channel.service import WeatherService

    forecast = Path("tests/fixtures/weather/forecast_chicago.json")

    def fake_fetch(url: str, **_kwargs: Any) -> FetchResult:
        _ = url
        return FetchResult(forecast.read_bytes())

    return WeatherService(data_dir, fetch=fake_fetch, autostart=False)



def _record_native_session(client: Any, keep: Callable[..., None], data_dir: Path) -> None:
    """Native Play routes with the switch on, a canned file backend and a placeholder title.

    The switch goes back off afterwards; every fixture above was recorded with it off.
    """
    from projectionist.engine.probe import MediaStream, ProbeResult
    from projectionist.engine.routes import _db, _settings
    from projectionist.engine.source import MediaAsset
    import projectionist.playback.routes as native_routes
    from tests.playback_helpers import FakeBackend

    media = data_dir / "fixture-film.mkv"
    media.write_bytes(b"fixture")
    asset = MediaAsset(
        rating_key="movie-1",
        source_path="/media/fixture-film.mkv",
        local_path=str(media),
        readable=True,
        reason="",
        probe=ProbeResult(
            container="mkv",
            format_name="matroska,webm",
            duration_s=10_200.0,
            bitrate=8_000_000,
            size=100,
            streams=[
                MediaStream(
                    index=0, codec_type="video", codec="hevc", profile="Main 10", level="120",
                    bit_depth=10, bit_depth_known=True, hdr_known=True, width=1920, height=1080,
                ),
                MediaStream(index=1, codec_type="audio", codec="eac3", language="eng", channels=6, default=True),
                MediaStream(index=2, codec_type="audio", codec="aac", language="eng", channels=2, title="Commentary"),
            ],
        ),
    )
    made: list[Any] = []

    def backend(session: Any, step: Any, context: Any) -> Any:
        made.append(FakeBackend(step.kind, data_dir / "native-runs" / f"{len(made):03d}"))
        return made[-1]

    service = native_routes.NativePlayService(
        db_factory=_db,
        settings_factory=_settings,
        data_dir=data_dir,
        backend_factory=backend,
        clock=lambda: 1_700_000_000.0,
        first_segment_wait_s=0.0,
    )
    native_routes.set_service(service)
    profile = {
        "id": "reported",
        "containers": ["mp4", "hls-fmp4", "hls-ts"],
        "video": [
            {"codec": "hevc", "max_level": "5.1", "hdr": ["hdr10", "dolby-vision"], "bit_depth": 10},
            {"codec": "h264", "max_level": "5.2"},
        ],
        "audio": ["aac", "ac3", "eac3"],
        "captions": ["webvtt"],
        "max_channels": 6,
    }
    try:
        with (
            patch("projectionist.playback.routes.native_play_on", return_value=True),
            patch("projectionist.playback.session.secrets.token_urlsafe", return_value="native-fixture-token"),
            patch("projectionist.engine.routes.describe_title", return_value=asset),
            patch("projectionist.engine.routes.household_media_source", return_value=None),
            patch("projectionist.library.playback.resolve_episode_markers", return_value={}),
        ):
            keep(
                "POST",
                "/api/playback/prepare",
                client.post("/api/playback/prepare", json={"rating_key": "movie-1"}),
            )
            opened = client.post(
                "/api/playback/sessions",
                json={"rating_key": "movie-1", "client": "appletv", "profile": profile},
            )
            keep("POST", "/api/playback/sessions", opened)
            body = opened.json()
            sid = str(body.get("session_id") or "")
            base = f"/api/playback/sessions/{sid}"
            if made:
                made[-1].produce(4.0, 2)
            keep("GET", "/api/playback/sessions/{session_id}", client.get(base), example_path=base)
            master = str(body.get("master_url") or f"{base}/native-fixture-token/master.m3u8")
            keep(
                "GET",
                "/api/playback/sessions/{session_id}/{token}/{asset_path:path}",
                client.get(master),
                example_path=master,
            )
            for name, payload in (
                ("seek", {"position_ms": 600_000}),
                ("quality", {"quality": "720p", "offset_ms": 600_000}),
                ("audio", {"audio_stream_id": "2"}),
                ("subtitles", {"subtitle_id": None}),
                ("progress", {"time_ms": 601_000, "duration_ms": 10_200_000, "state": "playing"}),
                ("first-frame", {"arrived": True}),
                ("ping", {}),
            ):
                keep(
                    "POST",
                    f"/api/playback/sessions/{{session_id}}/{name}",
                    client.post(f"{base}/{name}", json=payload),
                    example_path=f"{base}/{name}",
                )
            keep("GET", "/api/playback/sessions/{session_id}/stats", client.get(f"{base}/stats"), example_path=f"{base}/stats")
            keep(
                "POST",
                "/api/playback/sessions/{session_id}/failed",
                client.post(f"{base}/failed", json={"position_ms": 601_000, "reason": "bufferAppendError"}),
                example_path=f"{base}/failed",
            )
            keep(
                "POST",
                "/api/playback/sessions/{session_id}/stop",
                client.post(f"{base}/stop", json={}),
                example_path=f"{base}/stop",
            )
    finally:
        native_routes.set_service(None)


def collect_client_fixtures() -> dict[str, dict[str, Any]]:
    """Return ``METHOD path`` -> fixture envelope for every client route."""
    global _CODE_LETTERS
    _CODE_LETTERS = iter("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
    tmp = tempfile.TemporaryDirectory()
    data_dir = Path(tmp.name)
    saved_env = dict(os.environ)
    import random

    random.seed(0)
    keep = {
        "PATH",
        "HOME",
        "USER",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TMPDIR",
        "PYTHONPATH",
        "VIRTUAL_ENV",
        "PYTHONDONTWRITEBYTECODE",
    }
    os.environ.clear()
    os.environ.update({key: value for key, value in saved_env.items() if key in keep})
    os.environ["DATA_DIR"] = str(data_dir)
    os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
    os.environ["LLM_PROVIDER"] = "ollama"
    os.environ["PROJECTIONIST_SESSION_SECRET"] = "client-fixture-session-secret"
    os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
    try:
        (data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "plex_url": PLEX,
                    "plex_token": TOKEN,
                    "llm_provider": "ollama",
                    "onboarding_complete": True,
                }
            ),
            encoding="utf-8",
        )
        from projectionist.circuit_breaker import reset_host_circuits
        from projectionist.library.playback import reset_playback_sessions
        from projectionist.web.auth import clear_pin_bindings
        from projectionist.web.rate_limit import clear_rate_limits
        from projectionist.web.session_tokens import clear_session_secret_cache

        from projectionist.web.addresses import reset_observed_home

        reset_host_circuits()
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        reset_playback_sessions()
        reset_observed_home()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        app_mod.DATA_DIR = data_dir
        client = TestClient(app_mod.app)
        from tests.owner_claim_helpers import grant_owner_claim

        grant_owner_claim(client)
        db = jobs.get_job_manager().db
        db.upsert_library_item(
            {
                "rating_key": "movie-1",
                "media_type": "movie",
                "title": "Heat",
                "year": 1995,
                "content_rating": "R",
                "duration_ms": 10_200_000,
                "view_offset_ms": 0,
                "tmdb_id": 949,
                "poster_url": "https://image.tmdb.org/t/p/w500/heat.jpg",
                "backdrop_url": "https://image.tmdb.org/t/p/w780/heat-bg.jpg",
            }
        )
        weather = _weather_service(data_dir)
        recorded: dict[str, dict[str, Any]] = {}

        def keep(method: str, path: str, response: Any, **extra: Any) -> None:
            recorded[f"{method} {path}"] = _envelope(method, path, response, **extra)

        with (
            patch("projectionist.devices.pairing.time.time", return_value=1_700_000_000),
            patch("projectionist.profile_summary.time.time", return_value=1_700_000_000),
            patch("projectionist.devices.pairing.secrets.choice", side_effect=_choice),
            patch("projectionist.devices.pairing.secrets.token_urlsafe", side_effect=_token_urlsafe),
            # Worked out from the session secret, so the example shows a stand-in.
            patch(
                "projectionist.devices.pairing._device_credential",
                return_value="cxd_credential-fixture",
            ),
            patch("uuid.uuid4", side_effect=_uuid4),
            patch("projectionist.sessions.shared.secrets.token_hex", return_value="abcd1234"),
            patch(
                "projectionist.connectors.plex.cached_machine_identifier",
                return_value="machine-1",
            ),
            patch("projectionist.library.playback.fetch_plex_bytes", side_effect=_fake_fetch),
            patch("projectionist.library.playback.open_plex_stream", side_effect=_fake_stream),
            patch(
                "projectionist.library.playback.read_playback_media_info",
                return_value={
                    "video": {},
                    "part_id": "9001",
                    "audio_tracks": [
                        {
                            "id": "101",
                            "language": "English",
                            "language_code": "eng",
                            "channels": 6,
                            "channel_layout": "5.1",
                            "codec": "eac3",
                            "title": "",
                            "display_title": "English (EAC3 5.1)",
                            "default": True,
                            "selected": True,
                        },
                        {
                            "id": "102",
                            "language": "English",
                            "language_code": "eng",
                            "channels": 2,
                            "channel_layout": "stereo",
                            "codec": "aac",
                            "title": "Director Commentary",
                            "display_title": "English (AAC Stereo)",
                            "default": False,
                            "selected": False,
                        },
                    ],
                },
            ),
            patch("projectionist.library.cached_art.load_cached_art", side_effect=_fake_art),
            patch(
                "projectionist.web.theater_delight_routes.get_weather_service",
                return_value=weather,
            ),
            patch(
                "projectionist.theater.weather_channel.sources.almanac.moon_phase",
                side_effect=lambda when=None: _recorded_moon(),
            ),
        ):
            keep("GET", "/api/health", client.get("/api/health"))
            keep("GET", "/api/features", client.get("/api/features"))
            keep("GET", "/api/playback/warmup-lines", client.get("/api/playback/warmup-lines"))
            # Sign-in routes in this household are not turned on. The example is
            # that answer, so the file never holds a device credential or a PIN nonce.
            keep(
                "POST",
                "/api/auth/plex/pin",
                client.post("/api/auth/plex/pin", json={}),
            )
            keep(
                "GET",
                "/api/auth/plex/pin/{pin_id}",
                client.get("/api/auth/plex/pin/1"),
                example_path="/api/auth/plex/pin/1",
            )
            keep(
                "POST",
                "/api/auth/local/login",
                client.post(
                    "/api/auth/local/login",
                    json={"username": "member", "password": "password123"},
                ),
            )
            keep(
                "POST",
                "/api/auth/local/register",
                client.post(
                    "/api/auth/local/register",
                    json={"username": "member", "password": "password123"},
                ),
            )
            keep("GET", "/api/auth/oidc/authorize", client.get("/api/auth/oidc/authorize"))
            keep(
                "POST",
                "/api/auth/oidc/authorize",
                client.post(
                    "/api/auth/oidc/authorize",
                    json={
                        "client": {"kind": "iphone", "label": "Phone"},
                        "code_challenge": "a" * 43,
                        "code_challenge_method": "S256",
                    },
                ),
            )
            keep(
                "GET",
                "/api/auth/oidc/callback",
                client.get("/api/auth/oidc/callback", params={"code": "none", "state": "none"}),
                query={"code": "none", "state": "none"},
            )
            keep(
                "POST",
                "/api/auth/oidc/exchange",
                client.post(
                    "/api/auth/oidc/exchange",
                    json={
                        "code": "a" * 32,
                        "code_verifier": "b" * 43,
                        "client": {"kind": "iphone", "label": "Phone"},
                    },
                ),
            )
            keep(
                "POST",
                "/api/auth/native/exchange",
                client.post(
                    "/api/auth/native/exchange",
                    json={
                        "code": "a" * 32,
                        "code_verifier": "b" * 43,
                        "client": {"kind": "iphone", "label": "Phone"},
                    },
                ),
            )
            keep(
                "POST",
                "/api/auth/owner-code/step",
                client.post(
                    "/api/auth/owner-code/step", json={"code": "000000", "step_token": "none"}
                ),
            )
            keep(
                "GET",
                "/api/invites/validate",
                client.get("/api/invites/validate", params={"token": "not-an-invite"}),
                query={"token": "not-an-invite"},
            )
            keep(
                "POST",
                "/api/invites/redeem/local",
                client.post(
                    "/api/invites/redeem/local",
                    json={
                        "token": "not-an-invite",
                        "username": "member",
                        "password": "password123",
                    },
                ),
            )
            keep(
                "POST",
                "/api/access-requests",
                client.post(
                    "/api/access-requests",
                    json={"display_name": "Neighbor", "message": "Could I join?"},
                ),
            )
            keep("GET", "/api/auth/me", client.get("/api/auth/me"))
            keep(
                "PATCH",
                "/api/auth/me",
                client.patch("/api/auth/me", json={"preferred_name": "Member"}),
            )
            keep("GET", "/api/me/profile", client.get("/api/me/profile"))
            keep(
                "PUT",
                "/api/me/title-prefs/{rating_key}",
                client.put(
                    "/api/me/title-prefs/movie-1",
                    json={"audio_track": "2", "subtitle_delay_s": 0.5},
                ),
                example_path="/api/me/title-prefs/movie-1",
            )
            keep(
                "GET",
                "/api/me/title-prefs/{rating_key}",
                client.get("/api/me/title-prefs/movie-1"),
                example_path="/api/me/title-prefs/movie-1",
            )
            me_user = (client.get("/api/auth/me").json().get("user") or {})
            this_sign_in = "00000000-0000-4000-8000-000000000098"
            other_sign_in = "00000000-0000-4000-8000-000000000099"
            fixture_user = str(me_user.get("id") or "bootstrap-owner")
            with db.connect() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO sign_in_clients (
                        id, user_id, kind, label, fingerprint, session_jti_hashes,
                        created_at, last_seen_at
                    ) VALUES (?, ?, 'browser', 'a browser', 'fixture-this-browser', '[]', ?, ?)
                    """,
                    (this_sign_in, fixture_user, 1_700_000_000, 1_700_000_000),
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO sign_in_clients (
                        id, user_id, kind, label, fingerprint, session_jti_hashes,
                        created_at, last_seen_at
                    ) VALUES (?, ?, 'browser', 'a browser', 'fixture-other-browser', '[]', ?, ?)
                    """,
                    (other_sign_in, fixture_user, 1_700_000_000, 1_700_000_000),
                )
            keep("GET", "/api/me/sign-ins", client.get("/api/me/sign-ins"))
            keep(
                "POST",
                "/api/me/sign-ins/{sign_in_id}/sign-out",
                client.post(f"/api/me/sign-ins/{other_sign_in}/sign-out"),
                example_path=f"/api/me/sign-ins/{other_sign_in}/sign-out",
            )
            setup = client.post("/api/devices/setup")
            setup_token = str((setup.json() or {}).get("token") or "")
            looked = client.post("/api/devices/setup/look", json={"token": setup_token})
            keep("POST", "/api/devices/setup/look", looked)
            issued = client.post("/api/devices/pair/issue", json={})
            keep("POST", "/api/devices/pair/issue", issued)
            pending_id = issued.json()["pending_id"]
            rotated = client.post(
                "/api/devices/pair/rotate", json={"pending_id": pending_id}
            )
            keep("POST", "/api/devices/pair/rotate", rotated)
            keep("POST", "/api/devices/pair/rotate", rotated)
            code = rotated.json()["code"]
            claimed = client.post("/api/devices/pair/claim", json={"code": code})
            keep(
                "GET",
                "/api/devices/pair/pending/{pending_id}",
                client.get(f"/api/devices/pair/pending/{pending_id}"),
                example_path=f"/api/devices/pair/pending/{pending_id}",
            )
            device_id = claimed.json()["device_id"]
            credential = str(
                recorded["GET /api/devices/pair/pending/{pending_id}"]["body"]["credential"]
            )
            bearer = {"Authorization": f"Bearer {credential}"}
            keep("GET", "/api/devices/send-targets", client.get("/api/devices/send-targets"))
            thrown = client.post(
                f"/api/devices/{device_id}/throw",
                json={
                    "kind": "title",
                    "media_type": "movie",
                    "item_id": "movie-1",
                    "id_type": "rating_key",
                },
            )
            keep(
                "POST",
                "/api/devices/{device_id}/throw",
                thrown,
                example_path=f"/api/devices/{device_id}/throw",
            )
            keep(
                "POST",
                "/api/devices/me/receive-sends",
                client.post(
                    "/api/devices/me/receive-sends",
                    headers=bearer,
                    json={"allowed": True},
                ),
            )
            keep(
                "POST",
                "/api/devices/me/intent/accept",
                client.post("/api/devices/me/intent/accept", headers=bearer),
            )
            keep(
                "GET",
                "/api/devices/me/intent",
                client.get("/api/devices/me/intent", headers=bearer),
            )
            client.post(
                f"/api/devices/{device_id}/throw",
                json={
                    "kind": "title",
                    "media_type": "movie",
                    "item_id": "movie-1",
                    "id_type": "rating_key",
                },
            )
            keep(
                "POST",
                "/api/devices/me/intent/play",
                client.post("/api/devices/me/intent/play", headers=bearer),
            )
            client.post(
                f"/api/devices/{device_id}/throw",
                json={
                    "kind": "title",
                    "media_type": "movie",
                    "item_id": "movie-1",
                    "id_type": "rating_key",
                },
            )
            keep(
                "POST",
                "/api/devices/me/intent/later",
                client.post("/api/devices/me/intent/later", headers=bearer),
            )
            client.post(
                f"/api/devices/{device_id}/throw",
                json={
                    "kind": "title",
                    "media_type": "movie",
                    "item_id": "movie-1",
                    "id_type": "rating_key",
                },
            )
            keep(
                "POST",
                "/api/devices/me/intent/decline",
                client.post("/api/devices/me/intent/decline", headers=bearer),
            )
            opened_tab = client.post("/api/screens/tabs", json={"label": "This browser"})
            keep("POST", "/api/screens/tabs", opened_tab)
            tab_id = str(opened_tab.json().get("id") or "")
            keep(
                "POST",
                "/api/screens/tabs/{tab_id}/heartbeat",
                client.post(f"/api/screens/tabs/{tab_id}/heartbeat"),
                example_path=f"/api/screens/tabs/{tab_id}/heartbeat",
            )
            keep(
                "DELETE",
                "/api/screens/tabs/{tab_id}",
                client.delete(f"/api/screens/tabs/{tab_id}"),
                example_path=f"/api/screens/tabs/{tab_id}",
            )
            keep("GET", "/api/rooms", client.get("/api/rooms"))
            from projectionist.sessions.shared import reset_shared_sessions

            reset_shared_sessions()
            opened = client.post(
                "/api/sessions",
                json={"screen_id": device_id, "rating_key": "movie-1", "level": "off"},
            )
            keep("POST", "/api/sessions", opened)
            shared_id = opened.json()["id"]
            keep(
                "GET",
                "/api/sessions/{session_id}/queued-sends",
                client.get(f"/api/sessions/{shared_id}/queued-sends"),
                example_path=f"/api/sessions/{shared_id}/queued-sends",
            )
            keep(
                "POST",
                "/api/sessions/{session_id}/queued-sends",
                client.post(
                    f"/api/sessions/{shared_id}/queued-sends",
                    json={"decision": "keep", "send_id": "missing"},
                ),
                example_path=f"/api/sessions/{shared_id}/queued-sends",
            )
            keep(
                "GET",
                "/api/sessions/{session_id}",
                client.get(f"/api/sessions/{shared_id}"),
                example_path=f"/api/sessions/{shared_id}",
            )
            keep(
                "PATCH",
                "/api/sessions/{session_id}",
                client.patch(
                    f"/api/sessions/{shared_id}",
                    json={"position_ms": 12000, "state": "paused"},
                ),
                example_path=f"/api/sessions/{shared_id}",
            )
            keep(
                "GET",
                "/api/sessions/{session_id}/code",
                client.get(f"/api/sessions/{shared_id}/code"),
                example_path=f"/api/sessions/{shared_id}/code",
            )
            keep(
                "POST",
                "/api/rooms/{room_id}/join",
                client.post(f"/api/rooms/{device_id}/join", json={}),
                example_path=f"/api/rooms/{device_id}/join",
            )
            keep(
                "GET",
                "/api/sessions/{session_id}/join-requests",
                client.get(f"/api/sessions/{shared_id}/join-requests"),
                example_path=f"/api/sessions/{shared_id}/join-requests",
            )
            keep(
                "POST",
                "/api/sessions/{session_id}/join-requests/{request_id}",
                client.post(
                    f"/api/sessions/{shared_id}/join-requests/missing",
                    json={"decision": "not_now"},
                ),
                example_path=f"/api/sessions/{shared_id}/join-requests/missing",
            )
            keep(
                "DELETE",
                "/api/sessions/{session_id}/guests/me",
                client.delete(f"/api/sessions/{shared_id}/guests/me"),
                example_path=f"/api/sessions/{shared_id}/guests/me",
            )
            keep("GET", "/api/session-approvals", client.get("/api/session-approvals"))
            keep(
                "POST",
                "/api/session-approvals/{approval_id}",
                client.post(
                    "/api/session-approvals/missing",
                    json={"decision": "not_now"},
                ),
                example_path="/api/session-approvals/missing",
            )
            keep(
                "GET",
                "/api/sessions/{session_id}/captions",
                client.get(f"/api/sessions/{shared_id}/captions"),
                example_path=f"/api/sessions/{shared_id}/captions",
            )
            keep(
                "POST",
                "/api/sessions/{session_id}/handoff",
                client.post(
                    f"/api/sessions/{shared_id}/handoff",
                    json={"screen_id": device_id},
                ),
                example_path=f"/api/sessions/{shared_id}/handoff",
            )
            keep(
                "DELETE",
                "/api/sessions/{session_id}",
                client.delete(f"/api/sessions/{shared_id}"),
                example_path=f"/api/sessions/{shared_id}",
            )
            keep("GET", "/api/library/feeds/hub", client.get("/api/library/feeds/hub"))
            keep(
                "GET",
                "/api/library/feeds/tonight-table",
                client.get("/api/library/feeds/tonight-table"),
            )
            keep(
                "GET",
                "/api/library/query",
                client.get("/api/library/query", params={"query": "Heat"}),
                query={"query": "Heat"},
            )
            keep(
                "GET",
                "/api/title/{media_type}/{item_id}",
                client.get(
                    "/api/title/movie/949",
                    params={"id_type": "tmdb", "enrich": "false"},
                ),
                example_path="/api/title/movie/949",
                query={"id_type": "tmdb", "enrich": "false"},
            )
            keep(
                "GET",
                "/api/library/art/{media_type}/{item_id}",
                client.get(
                    "/api/library/art/movie/949",
                    params={"id_type": "tmdb", "kind": "poster"},
                ),
                example_path="/api/library/art/movie/949",
                query={"id_type": "tmdb", "kind": "poster"},
            )
            started = client.post(
                "/api/library/playback/start",
                json={"rating_key": "movie-1"},
            )
            keep("POST", "/api/library/playback/start", started)
            session_id = started.json().get("session_id", SESSION_ID)
            keep(
                "POST",
                "/api/library/playback/{session_id}/seek",
                client.post(
                    f"/api/library/playback/{session_id}/seek",
                    json={"offset_ms": 1000},
                ),
                example_path=f"/api/library/playback/{session_id}/seek",
            )
            keep(
                "POST",
                "/api/library/playback/{session_id}/progress",
                client.post(
                    f"/api/library/playback/{session_id}/progress",
                    json={"state": "playing", "time_ms": 1000, "duration_ms": 10_200_000},
                ),
                example_path=f"/api/library/playback/{session_id}/progress",
            )
            keep(
                "POST",
                "/api/library/playback/{session_id}/subtitles",
                client.post(
                    f"/api/library/playback/{session_id}/subtitles",
                    json={"subtitle_stream_id": "", "offset_ms": 1000},
                ),
                example_path=f"/api/library/playback/{session_id}/subtitles",
            )
            keep(
                "POST",
                "/api/library/playback/{session_id}/audio",
                client.post(
                    f"/api/library/playback/{session_id}/audio",
                    json={"audio_stream_id": "102", "offset_ms": 1000},
                ),
                example_path=f"/api/library/playback/{session_id}/audio",
            )
            keep(
                "POST",
                "/api/library/playback/{session_id}/quality",
                client.post(
                    f"/api/library/playback/{session_id}/quality",
                    json={"quality": "720p", "offset_ms": 1000},
                ),
                example_path=f"/api/library/playback/{session_id}/quality",
            )
            keep(
                "GET",
                "/api/library/playback/{session_id}/index.m3u8",
                client.get(f"/api/library/playback/{session_id}/index.m3u8"),
                example_path=f"/api/library/playback/{session_id}/index.m3u8",
            )
            keep(
                "GET",
                "/api/library/playback/{session_id}/master.m3u8",
                client.get(f"/api/library/playback/{session_id}/master.m3u8"),
                example_path=f"/api/library/playback/{session_id}/master.m3u8",
            )
            keep(
                "GET",
                "/api/library/playback/{session_id}/{path:path}",
                client.get(f"/api/library/playback/{session_id}/segment0.ts"),
                example_path=f"/api/library/playback/{session_id}/segment0.ts",
            )
            token_url = str(started.json().get("token_stream_url") or "")
            token = "path-fixture-token"
            if "/t/" in token_url:
                token = token_url.split("/t/", 1)[1].split("/", 1)[0]
            keep(
                "GET",
                "/api/library/playback/{session_id}/t/{token}/{path:path}",
                client.get(f"/api/library/playback/{session_id}/t/{token}/index.m3u8"),
                example_path=f"/api/library/playback/{session_id}/t/{token}/index.m3u8",
            )
            keep(
                "POST",
                "/api/playback/events",
                client.post(
                    "/api/playback/events",
                    json={
                        "events": [
                            {
                                "event_id": "event-0001",
                                "session_id": session_id,
                                "client": "appletv",
                                "profile_id": "profile-a",
                                "rating_key": "movie-1",
                                "path": "plex",
                                "kind": "first_frame",
                                "at": 1_700_000_000.0,
                                "value_ms": 1200,
                                "detail": {},
                            }
                        ]
                    },
                ),
            )
            keep(
                "POST",
                "/api/library/playback/{session_id}/stop",
                client.post(
                    f"/api/library/playback/{session_id}/stop",
                    json={"time_ms": 1000, "duration_ms": 10_200_000},
                ),
                example_path=f"/api/library/playback/{session_id}/stop",
            )
            _record_native_session(client, keep, data_dir)
            keep("GET", "/api/live-channels/on-now", client.get("/api/live-channels/on-now"))
            keep(
                "GET",
                "/api/live-channels/guide",
                client.get("/api/live-channels/guide", params={"hours": "12"}),
                query={"hours": "12"},
            )
            keep(
                "POST",
                "/api/live-channels/tune",
                client.post("/api/live-channels/tune", json={"channel_id": "station-a"}),
            )
            keep(
                "GET",
                "/api/live-channels/stream/{channel_id}/t/{token}/{path:path}",
                client.get("/api/live-channels/stream/station-a/t/path-fixture-token/index.m3u8"),
                example_path="/api/live-channels/stream/station-a/t/path-fixture-token/index.m3u8",
            )
            keep("GET", "/api/live/sources", client.get("/api/live/sources"))
            ota_stream = "0" * 16
            keep(
                "POST",
                "/api/live-ota/streams/{stream_id}/leave",
                client.post(f"/api/live-ota/streams/{ota_stream}/leave", json={"token": "example-token"}),
                example_path=f"/api/live-ota/streams/{ota_stream}/leave",
            )
            weather_response = client.get("/api/live/weather")
            keep("GET", "/api/live/weather", weather_response)
            audio_name = "a" * 32 + ".opus"
            image_id = "b" * 32
            if weather_response.status_code == 200:
                payload = weather_response.json()
                scripts = (payload.get("scripts") or {}).get("current") or []
                if scripts and scripts[0].get("audio_url"):
                    audio_name = str(scripts[0]["audio_url"]).rsplit("/", 1)[-1]
                frames = ((payload.get("maps") or {}).get("radar") or {}).get("frames") or []
                if frames and frames[0].get("url"):
                    image_id = str(frames[0]["url"]).rsplit("/", 1)[-1]
            keep(
                "GET",
                "/api/live/weather/audio/{name}",
                client.get(f"/api/live/weather/audio/{audio_name}"),
                example_path=f"/api/live/weather/audio/{audio_name}",
            )
            keep(
                "GET",
                "/api/live/weather/image/{image_id}",
                client.get(f"/api/live/weather/image/{image_id}"),
                example_path=f"/api/live/weather/image/{image_id}",
            )
            weather_token = "path-fixture-token"
            if weather_response.status_code == 200:
                weather_token = str(weather_response.json().get("media_token") or weather_token)
            keep(
                "GET",
                "/api/live/weather/t/{token}/audio/{name}",
                client.get(f"/api/live/weather/t/{weather_token}/audio/{audio_name}"),
                example_path=f"/api/live/weather/t/{weather_token}/audio/{audio_name}",
            )
            keep(
                "GET",
                "/api/live/weather/t/{token}/image/{image_id}",
                client.get(f"/api/live/weather/t/{weather_token}/image/{image_id}"),
                example_path=f"/api/live/weather/t/{weather_token}/image/{image_id}",
            )
        missing = {f"{method} {path}" for method, path in CLIENT_ROUTES} - set(recorded)
        if missing:
            listed = ", ".join(sorted(missing))
            raise RuntimeError(f"Client fixtures were not recorded: {listed}")
        return recorded
    finally:
        tmp.cleanup()
        os.environ.clear()
        os.environ.update(saved_env)


def render_fixture_files(recorded: dict[str, dict[str, Any]]) -> dict[str, str]:
    files: dict[str, str] = {}
    index: list[dict[str, str]] = []
    for key in sorted(recorded):
        method, path = key.split(" ", 1)
        name = fixture_slug(method, path)
        files[name] = json.dumps(recorded[key], indent=2, sort_keys=True) + "\n"
        index.append({"method": method, "path": path, "file": name})
    files["index.json"] = json.dumps(index, indent=2) + "\n"
    return files


def read_fixture_files() -> dict[str, str]:
    files: dict[str, str] = {}
    if not FIXTURE_DIR.is_dir():
        return files
    for path in sorted(FIXTURE_DIR.glob("*.json")):
        files[path.name] = path.read_text(encoding="utf-8")
    return files


def main(argv: list[str] | None = None) -> int:
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    check = "--check" in args
    rendered = render_fixture_files(collect_client_fixtures())
    blob = "".join(rendered.values())
    for secret in FORBIDDEN:
        if secret in blob:
            sys.stderr.write(f"Client fixture contains {secret!r}\n")
            return 1
    if check:
        current = read_fixture_files()
        if current != rendered:
            changed = sorted(
                name for name in set(current) & set(rendered) if current[name] != rendered[name]
            )
            sys.stderr.write(
                "docs/api/fixtures does not match the client routes.\n"
                "Regenerate with scripts/export-fixtures.sh\n"
            )
            if changed:
                sys.stderr.write("Changed: " + ", ".join(changed) + "\n")
            return 1
        return 0
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in rendered.items():
        (FIXTURE_DIR / name).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
