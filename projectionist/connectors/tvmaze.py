"""TVmaze: series and episodes, without a key (CC BY-SA: say where it came from).

Its limit is 20 calls in 10 seconds; an answer is kept for six hours."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping, Tuple

from projectionist.connectors.http import request_json

_BASE = "https://api.tvmaze.com"
_KEEP_SECONDS = 6 * 3600
_KEPT_ANSWERS = 512
_kept: Dict[str, Tuple[float, Any]] = {}


def forget() -> None:
    _kept.clear()


class TVmaze:
    def __init__(self, timeout: int = 10) -> None:
        self.timeout = timeout

    def _get(self, path: str) -> Any:
        found = _kept.get(path)
        if found and time.monotonic() - found[0] < _KEEP_SECONDS:
            return found[1]
        try:
            answer = request_json(f"{_BASE}{path}", timeout=self.timeout)
        except RuntimeError as error:
            if "HTTP 404" not in str(error):
                raise
            answer = None  # It doesn't know this one: worth keeping too.
        while len(_kept) >= _KEPT_ANSWERS:
            _kept.pop(next(iter(_kept)), None)
        _kept[path] = (time.monotonic(), answer)
        return answer

    def show(self, *, tvdb_id: int = 0, imdb_id: str = "") -> Mapping[str, Any]:
        for name, value in (("thetvdb", tvdb_id), ("imdb", imdb_id)):
            answer = self._get(f"/lookup/shows?{name}={value}") if value else None
            if isinstance(answer, dict):
                return answer
        return {}

    def episodes(self, show_id: int) -> List[Mapping[str, Any]]:
        answer = self._get(f"/shows/{int(show_id)}/episodes?specials=1")
        return [entry for entry in answer if isinstance(entry, dict)] if isinstance(answer, list) else []

    def guests(self, episode_id: int) -> Mapping[str, Any]:
        """An episode's ``guestcast`` and ``guestcrew``."""
        answer = self._get(f"/episodes/{int(episode_id)}?embed[]=guestcast&embed[]=guestcrew") or {}
        return answer.get("_embedded") or {}

    def upcoming(self) -> List[Dict[str, Any]]:
        """The next episode of every series TVmaze knows, soonest first. One call, a few MB."""
        found = _kept.get("upcoming")
        if found and time.monotonic() - found[0] < _KEEP_SECONDS:
            return list(found[1])
        answer = request_json(f"{_BASE}/schedule/full", timeout=max(self.timeout, 30))
        episodes = []
        for entry in answer if isinstance(answer, list) else []:
            ids = ((entry.get("_embedded") or {}).get("show") or {}).get("externals") or {}
            if entry.get("airdate") and ids.get("thetvdb"):
                episodes.append(
                    {
                        "air_date": str(entry["airdate"]),
                        "episode_name": str(entry.get("name") or ""),
                        "season_number": entry.get("season"),
                        "episode_number": entry.get("number"),
                        "tvdb_id": int(ids["thetvdb"]),
                    }
                )
        episodes.sort(key=lambda episode: episode["air_date"])
        _kept["upcoming"] = (time.monotonic(), episodes)
        return list(episodes)


def picture(entry: Mapping[str, Any]) -> str:
    image = entry.get("image") or {}
    return str(image.get("original") or image.get("medium") or "")
