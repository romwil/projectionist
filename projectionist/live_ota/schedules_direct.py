"""Schedules Direct (JSON API 20141201) as an antenna guide provider.

The owner enters a username, password and postal code, picks the antenna
(``Antenna`` transport) lineup, and Projectionist turns the stations and
schedules into the same channel and programme records an XMLTV file gives.

Only the SHA-1 of the password is ever stored (that is what the API takes), and
it is encrypted at rest with ``secrets_crypto``. Programme art is kept as
``sd:<uri>``; the art route fetches it with a fresh token, so the token never
reaches a browser. Tests use a fake transport; they never call the real service.
"""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import httpx

from projectionist.live_ota.xmltv import GuideChannel, GuideProgramme

logger = logging.getLogger(__name__)

API_BASE = "https://json.schedulesdirect.org/20141201"
HOST = "json.schedulesdirect.org"
USER_AGENT = "Projectionist (+https://github.com/romwil/projectionist)"
TIMEOUT_S = 60.0
DAYS = 14
PROGRAM_BATCH = 5000
SCHEDULE_BATCH = 500
ART_BATCH = 500
MAX_ART_LOOKUPS = 2000

ClientFactory = Callable[[], httpx.Client]


class SchedulesDirectError(RuntimeError):
    """A Schedules Direct call failed. The message is safe to show the owner."""


def password_hash(password: str) -> str:
    return hashlib.sha1(password.encode("utf-8")).hexdigest()  # noqa: S324 - the API's own scheme


def _default_client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT_S, headers={"User-Agent": USER_AGENT}, follow_redirects=False)


def _rating(entries: Iterable[Dict[str, Any]]) -> str:
    """The US TV parental rating (``TV-PG``), else the first rating code."""
    codes: List[str] = []
    for entry in entries or []:
        code = str((entry or {}).get("code") or "").strip()
        if not code:
            continue
        body = str((entry or {}).get("body") or "")
        if "USA Parental" in body:
            return code if code.startswith("TV-") or not code.startswith("TV") else f"TV-{code[2:]}"
        codes.append(code)
    return codes[0] if codes else ""


def _parse_time(raw: object) -> Optional[float]:
    try:
        return datetime.strptime(str(raw), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


class SchedulesDirect:
    def __init__(self, username: str, password_sha1: str, *, client_factory: ClientFactory = _default_client) -> None:
        self.username = username
        self.password_sha1 = password_sha1
        self._client_factory = client_factory
        self._token = ""

    # ── transport ─────────────────────────────────────────────────────────

    def _call(self, client: httpx.Client, method: str, path: str, *, json_body: Any = None, auth: bool = True) -> Any:
        headers = {"User-Agent": USER_AGENT}
        if auth:
            headers["token"] = self.token(client)
        try:
            response = client.request(method, f"{API_BASE}{path}", json=json_body, headers=headers)
        except httpx.HTTPError as error:
            raise SchedulesDirectError("Schedules Direct didn't answer.") from error
        try:
            data = response.json()
        except ValueError as error:
            raise SchedulesDirectError(f"Schedules Direct answered {response.status_code}.") from error
        if isinstance(data, dict) and int(data.get("code") or 0) not in (0,) and response.status_code >= 400:
            raise SchedulesDirectError(str(data.get("message") or f"Schedules Direct error {data.get('code')}."))
        if response.status_code >= 400:
            raise SchedulesDirectError(f"Schedules Direct answered {response.status_code}.")
        return data

    def token(self, client: Optional[httpx.Client] = None) -> str:
        if self._token:
            return self._token
        own = client is None
        client = client or self._client_factory()
        try:
            data = self._call(
                client,
                "POST",
                "/token",
                json_body={"username": self.username, "password": self.password_sha1},
                auth=False,
            )
        finally:
            if own:
                client.close()
        token = str((data or {}).get("token") or "") if isinstance(data, dict) else ""
        if not token:
            raise SchedulesDirectError(str((data or {}).get("message") or "Schedules Direct refused the sign-in."))
        self._token = token
        return token

    # ── setup ─────────────────────────────────────────────────────────────

    def antenna_lineups(self, postal_code: str, country: str = "USA") -> List[Dict[str, str]]:
        """Antenna lineups for a postal code: ``[{lineup, name, location}]``."""
        with self._client_factory() as client:
            data = self._call(client, "GET", f"/headends?country={country}&postalcode={postal_code}")
        out: List[Dict[str, str]] = []
        for headend in data if isinstance(data, list) else []:
            if str(headend.get("transport") or "").lower() != "antenna":
                continue
            for lineup in headend.get("lineups") or []:
                out.append(
                    {
                        "lineup": str(lineup.get("lineup") or lineup.get("lineupID") or ""),
                        "name": str(lineup.get("name") or "Antenna"),
                        "location": str(headend.get("location") or ""),
                    }
                )
        return [row for row in out if row["lineup"]]

    def add_lineup(self, lineup: str) -> None:
        """Add the lineup to the account (Schedules Direct allows a few per account)."""
        with self._client_factory() as client:
            current = self._call(client, "GET", "/lineups")
            have = {str(item.get("lineup") or "") for item in (current or {}).get("lineups") or []} if isinstance(current, dict) else set()
            if lineup not in have:
                self._call(client, "PUT", f"/lineups/{lineup}")

    # ── refresh ───────────────────────────────────────────────────────────

    def fetch(self, lineup: str, *, now: Optional[float] = None, days: int = DAYS) -> Tuple[List[GuideChannel], List[GuideProgramme]]:
        ts = float(now if now is not None else time.time())
        with self._client_factory() as client:
            channels, station_ids = self._stations(client, lineup)
            schedules = self._schedules(client, station_ids, ts, days)
            program_ids = sorted({p["programID"] for items in schedules.values() for p in items})
            details = self._programs(client, program_ids)
            art = self._artwork(client, program_ids)
        programmes: List[GuideProgramme] = []
        for station_id, items in schedules.items():
            for item in items:
                start = _parse_time(item.get("airDateTime"))
                if start is None:
                    continue
                detail = details.get(item["programID"], {})
                title = _title(detail)
                if not title:
                    continue
                programmes.append(
                    GuideProgramme(
                        channel=station_id,
                        start=start,
                        stop=start + float(item.get("duration") or 0),
                        title=title,
                        subtitle=str(detail.get("episodeTitle150") or ""),
                        description=_description(detail),
                        episode_onscreen=_onscreen(detail),
                        categories=[str(g) for g in (detail.get("genres") or [])][:8],
                        rating_system="us-tv",
                        rating=_rating(item.get("ratings") or []) or _rating(detail.get("contentRating") or []),
                        icon_url=art.get(item["programID"][:10], ""),
                        is_new=bool(item.get("new")),
                        is_premiere=bool(item.get("premiere") or item.get("isPremiereOrFinale")),
                    )
                )
        return channels, programmes

    def _stations(self, client: httpx.Client, lineup: str) -> Tuple[List[GuideChannel], List[str]]:
        data = self._call(client, "GET", f"/lineups/{lineup}")
        stations = {str(s.get("stationID")): s for s in (data or {}).get("stations") or []}
        channels: List[GuideChannel] = []
        ids: List[str] = []
        for entry in (data or {}).get("map") or []:
            station_id = str(entry.get("stationID") or "")
            station = stations.get(station_id)
            if not station or station_id in ids:
                continue
            major, minor = entry.get("atscMajor"), entry.get("atscMinor")
            number = f"{major}.{minor}" if major is not None and minor is not None else str(entry.get("channel") or "")
            names = [n for n in (number, str(station.get("callsign") or ""), str(station.get("name") or "")) if n]
            if station.get("affiliate"):
                names.append(str(station["affiliate"]))
            logo = station.get("logo") or {}
            channels.append(GuideChannel(id=station_id, display_names=names, icon_url=str(logo.get("URL") or "")))
            ids.append(station_id)
        return channels, ids

    def _schedules(self, client: httpx.Client, station_ids: List[str], now: float, days: int) -> Dict[str, List[Dict[str, Any]]]:
        start = datetime.fromtimestamp(now, tz=timezone.utc).date()
        dates = [(start + timedelta(days=i)).isoformat() for i in range(days)]
        out: Dict[str, List[Dict[str, Any]]] = {}
        for i in range(0, len(station_ids), SCHEDULE_BATCH):
            body = [{"stationID": sid, "date": dates} for sid in station_ids[i : i + SCHEDULE_BATCH]]
            for entry in self._call(client, "POST", "/schedules", json_body=body) or []:
                sid = str(entry.get("stationID") or "")
                if not sid or entry.get("code"):
                    continue
                out.setdefault(sid, []).extend(p for p in entry.get("programs") or [] if p.get("programID"))
        return out

    def _programs(self, client: httpx.Client, program_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for i in range(0, len(program_ids), PROGRAM_BATCH):
            for item in self._call(client, "POST", "/programs", json_body=program_ids[i : i + PROGRAM_BATCH]) or []:
                if isinstance(item, dict) and item.get("programID"):
                    out[str(item["programID"])] = item
        return out

    def _artwork(self, client: httpx.Client, program_ids: List[str]) -> Dict[str, str]:
        """Series art per programme root (first 10 characters), as ``sd:<uri>``."""
        roots = sorted({pid[:10] for pid in program_ids})[:MAX_ART_LOOKUPS]
        out: Dict[str, str] = {}
        for i in range(0, len(roots), ART_BATCH):
            try:
                found = self._call(client, "POST", "/metadata/programs", json_body=roots[i : i + ART_BATCH]) or []
            except SchedulesDirectError:
                logger.info("live_ota: Schedules Direct artwork lookup failed; continuing without art")
                return out
            for item in found:
                images = item.get("data") if isinstance(item, dict) else None
                if not isinstance(images, list):
                    continue
                uri = _pick_image(images)
                if uri:
                    out[str(item.get("programID") or "")[:10]] = f"sd:{uri}"
        return out

    def image(self, uri: str) -> Tuple[bytes, str]:
        """Image bytes for an ``sd:`` art URI (server side only)."""
        path = uri if uri.startswith("http") else f"{API_BASE}/image/{uri}"
        if not path.startswith(f"https://{HOST}/"):
            raise SchedulesDirectError("Not a Schedules Direct image.")
        with self._client_factory() as client:
            try:
                response = client.get(path, headers={"token": self.token(client), "User-Agent": USER_AGENT})
            except httpx.HTTPError as error:
                raise SchedulesDirectError("Schedules Direct didn't answer.") from error
        if response.status_code >= 400:
            raise SchedulesDirectError(f"Schedules Direct answered {response.status_code}.")
        return response.content, str(response.headers.get("content-type") or "")


def _title(detail: Dict[str, Any]) -> str:
    for title in detail.get("titles") or []:
        text = str((title or {}).get("title120") or "").strip()
        if text:
            return text[:300]
    return ""


def _description(detail: Dict[str, Any]) -> str:
    descriptions = detail.get("descriptions") or {}
    for key in ("description1000", "description100"):
        for entry in descriptions.get(key) or []:
            text = str((entry or {}).get("description") or "").strip()
            if text:
                return text[:4000]
    return ""


def _onscreen(detail: Dict[str, Any]) -> str:
    for meta in detail.get("metadata") or []:
        gracenote = (meta or {}).get("Gracenote") or {}
        season, episode = gracenote.get("season"), gracenote.get("episode")
        if season and episode:
            return f"S{int(season)}E{int(episode)}"
    return ""


def _pick_image(images: List[Dict[str, Any]]) -> str:
    """A 16:9 banner or iconic image, mid-size, preferring series art."""
    best: Tuple[int, str] = (-1, "")
    for image in images:
        if not isinstance(image, dict):
            continue
        uri = str(image.get("uri") or "")
        if not uri:
            continue
        score = 0
        if str(image.get("aspect") or "") == "16x9":
            score += 4
        if str(image.get("category") or "") in {"Iconic", "Banner-L1", "Banner-L2"}:
            score += 2
        if str(image.get("tier") or "") in {"Series", "Season"}:
            score += 1
        try:
            width = int(image.get("width") or 0)
        except (TypeError, ValueError):
            width = 0
        if 640 <= width <= 1280:
            score += 1
        if score > best[0]:
            best = (score, uri)
    return best[1]
