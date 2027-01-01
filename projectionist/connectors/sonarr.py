"""Sonarr API client with read and write operations."""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, List, Mapping, Optional, Sequence

from projectionist.config_store import pick_arr_root_folder, root_folder_paths_from_api
from projectionist.connectors.arr_errors import ArrTitleExistsError, arr_exists_error_code
from projectionist.connectors.http import request_json


@dataclass
class SonarrSeries:
    id: int
    title: str
    year: Optional[int]
    tvdb_id: int
    tmdb_id: Optional[int]
    monitored: bool
    episode_file_count: int = 0
    total_file_size: int = 0
    status: str = ""
    network: str = ""
    last_aired: str = ""


class SonarrClient:
    def __init__(self, base_url: str, api_key: str, timeout: int = 30) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"X-Api-Key": self.api_key}

    def system_status(self) -> Mapping[str, Any]:
        return request_json(
            f"{self.base_url}/api/v3/system/status",
            headers=self._headers(),
            timeout=self.timeout,
        )

    def _series_from_api(self, item: Mapping[str, Any]) -> SonarrSeries:
        stats = item.get("statistics") or {}
        return SonarrSeries(
            id=int(item["id"]),
            title=str(item.get("title") or ""),
            year=item.get("year"),
            tvdb_id=int(item.get("tvdbId") or 0),
            tmdb_id=item.get("tmdbId"),
            monitored=bool(item.get("monitored")),
            episode_file_count=int(stats.get("episodeFileCount") or 0),
            total_file_size=int(stats.get("sizeOnDisk") or 0),
            status=str(item.get("status") or ""),
            network=str(item.get("network") or ""),
            last_aired=str(item.get("lastAired") or item.get("previousAiring") or "")[:10],
        )

    def series_items(self) -> List[Mapping[str, Any]]:
        """Raw series payloads, including seasons / monitored flags."""
        payload = request_json(
            f"{self.base_url}/api/v3/series",
            headers=self._headers(),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, list) else []

    def series_list(self) -> List[SonarrSeries]:
        series_items: List[SonarrSeries] = []
        for item in self.series_items():
            if isinstance(item, Mapping):
                series_items.append(self._series_from_api(item))
        return series_items

    def series_by_tvdb_id(self, tvdb_id: int) -> Optional[SonarrSeries]:
        payload = request_json(
            f"{self.base_url}/api/v3/series?tvdbId={tvdb_id}",
            headers=self._headers(),
            timeout=self.timeout,
        )
        if isinstance(payload, list):
            for item in payload:
                if int(item.get("tvdbId") or 0) == tvdb_id:
                    return self._series_from_api(item)
            return None
        if isinstance(payload, dict) and int(payload.get("tvdbId") or 0) == tvdb_id:
            return self._series_from_api(payload)
        return None

    def lookup(self, term: str) -> List[Mapping[str, Any]]:
        encoded = urllib.parse.quote(term)
        payload = request_json(
            f"{self.base_url}/api/v3/series/lookup?term={encoded}",
            headers=self._headers(),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, list) else []

    def lookup_tvdb(self, tvdb_id: int) -> Optional[Mapping[str, Any]]:
        results = self.lookup(f"tvdb:{tvdb_id}")
        for item in results:
            if int(item.get("tvdbId") or 0) == tvdb_id:
                return item
        return results[0] if results else None

    def add_series(
        self,
        tvdb_id: int,
        *,
        root_folder: str,
        quality_profile_id: int,
        monitored: bool = True,
        search_for_missing: bool = True,
        season_folder: bool = True,
    ) -> Mapping[str, Any]:
        cleaned_root = str(root_folder or "").strip()
        if not cleaned_root:
            raise RuntimeError(
                "Sonarr root folder path is not configured. "
                "Set sonarr_root_folder in Configuration → Advanced settings."
            )
        existing = self.series_by_tvdb_id(tvdb_id)
        if existing:
            raise ArrTitleExistsError(
                "Sonarr",
                title=existing.title,
                external_id=tvdb_id,
                arr_id=existing.id,
            )
        resolved_root = pick_arr_root_folder(
            cleaned_root,
            root_folder_paths_from_api(self.root_folders()),
            service="Sonarr",
        )
        lookup = self.lookup_tvdb(tvdb_id)
        if not lookup:
            raise RuntimeError(f"Sonarr could not lookup TVDB id {tvdb_id}")
        body = dict(lookup)
        body["rootFolderPath"] = resolved_root
        body["qualityProfileId"] = quality_profile_id
        body["monitored"] = monitored
        body["seasonFolder"] = season_folder
        body["addOptions"] = {"searchForMissingEpisodes": search_for_missing}
        if not str(body.get("path") or "").strip():
            body.pop("path", None)
        try:
            result = request_json(
                f"{self.base_url}/api/v3/series",
                method="POST",
                headers=self._headers(),
                body=body,
                timeout=self.timeout,
            )
        except RuntimeError as error:
            detail = str(error)
            body_text = detail.split(": ", 1)[-1] if ": " in detail else detail
            if arr_exists_error_code(body_text, movie=False):
                found = self.series_by_tvdb_id(tvdb_id)
                raise ArrTitleExistsError(
                    "Sonarr",
                    title=found.title if found else str(body.get("title") or ""),
                    external_id=tvdb_id,
                    arr_id=found.id if found else None,
                ) from error
            raise
        return result if isinstance(result, dict) else {}

    def series_by_id(self, series_id: int) -> Optional[Mapping[str, Any]]:
        """Return the raw Sonarr series payload (includes path / statistics)."""
        payload = request_json(
            f"{self.base_url}/api/v3/series/{int(series_id)}",
            headers=self._headers(),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, dict) else None

    def episode_files(self, series_id: int) -> List[Mapping[str, Any]]:
        """Return episode file records for a series (path + size)."""
        payload = request_json(
            f"{self.base_url}/api/v3/episodefile?seriesId={int(series_id)}",
            headers=self._headers(),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, list) else []

    def episodes(self, series_id: int) -> List[Mapping[str, Any]]:
        """Return episode records for a series (season/episode + episodeFileId)."""
        payload = request_json(
            f"{self.base_url}/api/v3/episode?seriesId={int(series_id)}",
            headers=self._headers(),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, list) else []

    def list_aired_missing_episodes(
        self,
        series_id: int,
        *,
        include_specials: bool = False,
        series: Optional[Mapping[str, Any]] = None,
        now: Optional[datetime] = None,
    ) -> List[dict[str, Any]]:
        """Aired, monitored episodes with no file for one series (specials opt-in)."""
        from projectionist.library.sonarr_missing import filter_aired_missing_episodes

        payload = series if isinstance(series, Mapping) else self.series_by_id(series_id)
        if not isinstance(payload, Mapping):
            payload = {"id": int(series_id), "title": "", "monitored": True, "seasons": []}
        seasons = payload.get("seasons") if isinstance(payload.get("seasons"), list) else None
        return filter_aired_missing_episodes(
            self.episodes(series_id),
            series_id=int(series_id),
            series_title=str(payload.get("title") or ""),
            series_monitored=bool(payload.get("monitored")),
            seasons=seasons,
            include_specials=include_specials,
            now=now,
        )

    def wanted_missing(self, page: int = 1, page_size: int = 100) -> Mapping[str, Any]:
        """Page of Sonarr Wanted/missing (compare-only; not the search path)."""
        params = urllib.parse.urlencode(
            {
                "page": max(1, int(page)),
                "pageSize": max(1, min(int(page_size), 250)),
                "sortKey": "airDateUtc",
                "sortDirection": "descending",
            }
        )
        payload = request_json(
            f"{self.base_url}/api/v3/wanted/missing?{params}",
            headers=self._headers(),
            timeout=self.timeout,
        )
        if isinstance(payload, dict):
            return payload
        return {"page": int(page), "pageSize": int(page_size), "totalRecords": 0, "records": []}

    def delete_episode_file(self, episode_file_id: int) -> None:
        """Delete one episode file from disk via Sonarr."""
        request_json(
            f"{self.base_url}/api/v3/episodefile/{int(episode_file_id)}",
            method="DELETE",
            headers=self._headers(),
            timeout=self.timeout,
        )

    def delete_episode_files(self, episode_file_ids: Sequence[int]) -> None:
        """Bulk-delete episode files when Sonarr supports the bulk endpoint."""
        ids = [int(value) for value in episode_file_ids if int(value) > 0]
        if not ids:
            return
        try:
            request_json(
                f"{self.base_url}/api/v3/episodefile/bulk",
                method="DELETE",
                headers=self._headers(),
                body={"episodeFileIds": ids},
                timeout=self.timeout,
            )
            return
        except RuntimeError:
            for file_id in ids:
                self.delete_episode_file(file_id)

    def delete_series(
        self,
        series_id: int,
        *,
        delete_files: bool = False,
        add_exclusion: bool = False,
    ) -> None:
        """Remove a series from Sonarr.

        ``delete_files`` removes media on disk. ``add_exclusion`` adds the title
        to Sonarr's import exclusion list so list syncs will not re-add it.
        """
        params = (
            f"deleteFiles={'true' if delete_files else 'false'}"
            f"&addImportListExclusion={'true' if add_exclusion else 'false'}"
        )
        request_json(
            f"{self.base_url}/api/v3/series/{series_id}?{params}",
            method="DELETE",
            headers=self._headers(),
            timeout=self.timeout,
        )

    def search_series(self, series_id: int) -> Mapping[str, Any]:
        """Ask Sonarr to search a managed series through its Commands API."""
        payload = request_json(
            f"{self.base_url}/api/v3/command",
            method="POST",
            headers=self._headers(),
            body={"name": "SeriesSearch", "seriesId": series_id},
            timeout=self.timeout,
        )
        return payload if isinstance(payload, dict) else {}

    def search_episodes(self, episode_ids: Sequence[int]) -> Mapping[str, Any]:
        """Ask Sonarr to search specific episodes (replacement after bad file delete)."""
        ids = [int(value) for value in episode_ids if int(value) > 0]
        if not ids:
            return {}
        payload = request_json(
            f"{self.base_url}/api/v3/command",
            method="POST",
            headers=self._headers(),
            body={"name": "EpisodeSearch", "episodeIds": ids},
            timeout=self.timeout,
        )
        return payload if isinstance(payload, dict) else {}

    def list_commands(self) -> List[Mapping[str, Any]]:
        """Queued, started, and recently finished Sonarr commands."""
        payload = request_json(
            f"{self.base_url}/api/v3/command",
            headers=self._headers(),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, list) else []

    def get_command(self, command_id: int) -> Mapping[str, Any]:
        payload = request_json(
            f"{self.base_url}/api/v3/command/{int(command_id)}",
            headers=self._headers(),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, dict) else {}

    def cancel_command(self, command_id: int) -> None:
        """Cancel a queued Sonarr command (DELETE). Started commands are left running."""
        request_json(
            f"{self.base_url}/api/v3/command/{int(command_id)}",
            method="DELETE",
            headers=self._headers(),
            timeout=self.timeout,
        )

    def quality_profiles(self) -> List[Mapping[str, Any]]:
        payload = request_json(
            f"{self.base_url}/api/v3/qualityprofile",
            headers=self._headers(),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, list) else []

    def root_folders(self) -> List[Mapping[str, Any]]:
        payload = request_json(
            f"{self.base_url}/api/v3/rootfolder",
            headers=self._headers(),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, list) else []

    def history_since(
        self,
        date: str | datetime,
        *,
        event_type: str = "downloadFolderImported",
    ) -> List[Mapping[str, Any]]:
        """Return history entries since ``date`` (default: ``downloadFolderImported``)."""
        if isinstance(date, datetime):
            dt = date.astimezone(timezone.utc) if date.tzinfo else date.replace(tzinfo=timezone.utc)
            date_str = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        else:
            date_str = str(date or "").strip()
        params = urllib.parse.urlencode(
            {
                "date": date_str,
                "eventType": event_type,
                "includeSeries": "true",
                "includeEpisode": "true",
            }
        )
        payload = request_json(
            f"{self.base_url}/api/v3/history/since?{params}",
            headers=self._headers(),
            timeout=self.timeout,
        )
        return [item for item in payload if isinstance(item, Mapping)] if isinstance(payload, list) else []
