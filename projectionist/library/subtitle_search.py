"""Find more subtitles: list what a search finds, then fetch the one a person picks.

The automatic path (``subtitle_cache``) stops when a title already has a track.
This one always searches, because the reason to ask is that the track on screen
is wrong. OpenSubtitles is asked by exact ID and Plex by its own search; a file
whose name is for another title is left out (``subtitle_match``).

A result carries an opaque ``id``. The provider's file number or path stays on
the server, so only a file from this title's own search can be chosen.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from projectionist.library import subtitle_cache, subtitle_state
from projectionist.library.subtitle_match import SubtitleTitle, release_matches

logger = logging.getLogger(__name__)

#: Plex downloads in the background. How long to wait for the file, and how often to look.
PLEX_WAIT_S = 20.0
PLEX_POLL_S = 1.0
MAX_RESULTS = 40
#: How long a result can be chosen without searching again.
_KEEP_S = 3600.0
_KEEP_TITLES = 100

NONE_FOUND = "No subtitle files for this title were found."
SEARCH_FAILED = "Couldn’t search for subtitles right now. Try again in a moment."
NOT_SET_UP = "Neither Plex nor OpenSubtitles is connected, so there’s nowhere to search."
UNKNOWN_RESULT = "That file is no longer in the search results. Search again."
FETCH_FAILED = "Couldn’t get that file. Try another one."
UNREADABLE = "That file has no readable subtitles. Try another one."
QUOTA = "OpenSubtitles’ download limit is reached. Try again after it resets."
PLEX_WORKING = "Plex is still getting that file. Choose it again in a moment."

#: rating_key -> (expires_at, {result id: result with its private fields}). Memory only.
_searches: Dict[str, tuple[float, Dict[str, Dict[str, Any]]]] = {}
_lock = threading.Lock()


def forget_searches() -> None:
    with _lock:
        _searches.clear()


def _remember(key: str, results: List[Dict[str, Any]]) -> None:
    now = time.monotonic()
    with _lock:
        for old in [k for k, (expires, _) in _searches.items() if expires <= now]:
            del _searches[old]
        # Two people can be looking at one title: keep the results both were shown.
        earlier = _searches.pop(key, (0.0, {}))[1]
        while len(_searches) >= _KEEP_TITLES:
            del _searches[next(iter(_searches))]
        _searches[key] = (now + _KEEP_S, {**earlier, **{row["id"]: row for row in results}})


def _recall(key: str, result_id: str) -> Optional[Dict[str, Any]]:
    with _lock:
        expires, rows = _searches.get(key, (0.0, {}))
        return rows.get(result_id) if expires > time.monotonic() else None


def _opensubtitles(settings: Any) -> Optional[subtitle_cache.OpenSubtitlesClient]:
    """The OpenSubtitles client, or ``None`` when no key is set."""
    if not subtitle_cache.opensubtitles_api_key(settings):
        return None
    return subtitle_cache.opensubtitles_client(settings)


def _plex(settings: Any) -> Any:
    from projectionist.library import subtitles

    return subtitles.plex_client_from_settings(settings)


def _title(client: Any, key: str, ctx: Mapping[str, Any]) -> Optional[SubtitleTitle]:
    """What a file's name is checked against: Plex's own titles, else the library's."""
    if client is not None:
        try:
            title = client.subtitle_title(key)
        except Exception as error:  # noqa: BLE001
            logger.info("Plex title lookup for subtitles failed for %s: %s", key, error)
        else:
            if title is not None:
                return title
    if ctx.get("media_type") == "episode":
        if not ctx.get("show_title"):
            return None
        return SubtitleTitle((str(ctx["show_title"]),), None, ctx.get("season"), ctx.get("episode"), str(ctx["title"]))
    return SubtitleTitle((str(ctx["title"]),), ctx.get("year")) if ctx.get("title") else None


def _name(names: List[str], hash_match: bool, title: Optional[SubtitleTitle]) -> str:
    """The name to show, or "" when nothing says the file is for this title."""
    known = [name.strip() for name in names if name and name.strip()]
    fits = [name for name in known if title is not None and release_matches(name, title)]
    if fits:
        return fits[0]
    return known[0] if hash_match and known else ""


def _result(provider: str, ref: Any, name: str, language: str, source: str, sdh: bool, matched: bool) -> Dict[str, Any]:
    code = subtitle_cache.iso2(language)
    return {
        "id": hashlib.sha256(f"{provider}:{ref}".encode()).hexdigest()[:24],
        "name": name,
        "source": source,
        "language": subtitle_cache.language_label(code),
        "language_code": code,
        "hearing_impaired": sdh,
        "hash_match": matched,
        "_provider": provider,
        "_ref": ref,
    }


def _plain_name(name: Any) -> str:
    """A release name without its punctuation or file ending, to compare two spellings of it."""
    return re.sub(r"[\W_]+", "", re.sub(r"\.(?:srt|vtt|ass|ssa)$", "", str(name or "").lower()))


_PUBLIC = ("id", "name", "source", "language", "language_code", "hearing_impaired", "hash_match")


def _from_opensubtitles(
    os_client: Any, plex: Any, settings: Any, key: str, ctx: Mapping[str, Any], languages: List[str],
    title: Optional[SubtitleTitle],
) -> List[Dict[str, Any]]:
    moviehash = subtitle_cache._media_moviehash(settings, plex, key)
    found: Dict[Any, tuple[int, Dict[str, Any]]] = {}
    for query in subtitle_cache.opensubtitles_queries(ctx, moviehash):
        for row in os_client.search({**query, "languages": ",".join(sorted(languages))}):
            attrs = row.get("attributes")
            if not isinstance(attrs, Mapping) or attrs.get("foreign_parts_only"):
                continue
            if subtitle_cache.iso2(attrs.get("language")) not in languages:
                continue
            matched = bool(attrs.get("moviehash_match"))
            for item in attrs.get("files") or []:
                if not isinstance(item, Mapping) or item.get("file_id") is None or item["file_id"] in found:
                    continue
                file_name = str(item.get("file_name") or "")
                if not subtitle_cache.is_text_subtitle_name(file_name):
                    continue
                name = _name([str(attrs.get("release") or ""), file_name], matched, title)
                if not name:
                    continue
                found[item["file_id"]] = (
                    int(attrs.get("download_count") or 0),
                    _result(
                        "opensubtitles", item["file_id"], name, str(attrs.get("language") or ""),
                        "opensubtitles", bool(attrs.get("hearing_impaired")), matched,
                    ),
                )
    return [result for _, result in sorted(found.values(), key=lambda pair: -pair[0])]


def _from_plex(client: Any, key: str, languages: List[str], title: Optional[SubtitleTitle]) -> List[Dict[str, Any]]:
    from projectionist.library.subtitles import subtitle_is_renderable

    out: List[Dict[str, Any]] = []
    for code in languages:
        for stream in client.search_subtitles(key, language=code):
            if not stream.key or stream.forced or not subtitle_is_renderable(stream):
                continue
            name = _name([stream.title, stream.display_title], stream.hash_match, title)
            if name:
                row = _result(
                    "plex", stream.key, name, stream.language_code or code, stream.resolved_source(),
                    stream.hearing_impaired, stream.hash_match,
                )
                out.append({**row, "_title": stream.title})
    return out


def _search(settings: Any, key: str, db: Any) -> tuple[List[Dict[str, Any]], str]:
    """Every result with its private fields, and why there may be none ("" when all went well)."""
    plex, os_client = _plex(settings), _opensubtitles(settings)
    if plex is None and os_client is None:
        return [], "not_set_up"
    languages = subtitle_cache.household_languages(settings)
    ctx = subtitle_cache.title_subtitle_context(db, key)
    title = _title(plex, key, ctx)
    lookups: List[tuple[str, Callable[[], List[Dict[str, Any]]]]] = []
    if os_client is not None:
        lookups.append(
            ("OpenSubtitles", lambda: _from_opensubtitles(os_client, plex, settings, key, ctx, languages, title))
        )
    if plex is not None:
        lookups.append(("Plex", lambda: _from_plex(plex, key, languages, title)))
    found: List[Dict[str, Any]] = []
    problem = ""
    with ThreadPoolExecutor(max_workers=len(lookups), thread_name_prefix="subtitle-search") as pool:
        for where, future in [(where, pool.submit(run)) for where, run in lookups]:
            try:
                found.extend(future.result())
            except subtitle_cache.OpenSubtitlesQuota:
                problem = problem or "quota"
            except Exception as error:  # noqa: BLE001 — the other place may still answer
                logger.info("%s subtitle search failed for %s: %s", where, key, error)
                problem = "error"
    rank = {code: index for index, code in enumerate(languages)}
    found.sort(key=lambda row: (not row["hash_match"], rank.get(row["language_code"], len(rank))))
    unique: Dict[tuple, Dict[str, Any]] = {}
    for row in found:
        unique.setdefault((_plain_name(row["name"]), row["language_code"], row["hearing_impaired"]), row)
    results = list(unique.values())[:MAX_RESULTS]
    # Every file, not only the ones listed: a copy hidden this time may have been shown before a restart.
    _remember(key, found)
    return results, problem


def search_title_subtitles(settings: Any, rating_key: str, *, db: Any = None) -> Dict[str, Any]:
    """Subtitle files for this movie or episode, best first. Downloads nothing."""
    key = str(rating_key or "").strip()
    results, problem = _search(settings, key, db)
    reason = "" if results else (problem or "none_found")
    messages = {"": "", "none_found": NONE_FOUND, "not_set_up": NOT_SET_UP, "quota": QUOTA}
    return {
        "ok": reason in {"", "none_found"},
        "rating_key": key,
        "results": [{field: row[field] for field in _PUBLIC} for row in results],
        "reason": reason,
        "message": messages.get(reason, SEARCH_FAILED),
    }


def _plex_file(client: Any, key: str, wanted: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The attached track for the chosen file, asking Plex to get it when it isn't there yet."""
    from projectionist.library.subtitles import language_matches

    title = _plain_name(wanted["_title"] or wanted["name"])

    def same_file(stream: Any) -> bool:
        if not stream.key or stream.forced or not language_matches(stream, wanted["language_code"]):
            return False
        return _plain_name(stream.title or stream.display_title) == title

    before = client.list_subtitle_streams(key)
    for stream in before:
        # A release often has a plain and an SDH file under one name.
        if same_file(stream) and stream.hearing_impaired == wanted["hearing_impaired"]:
            return stream.to_dict()
    client.download_subtitle(key, str(wanted["_ref"]))
    known = {stream.id for stream in before}
    deadline = time.monotonic() + PLEX_WAIT_S
    while True:
        # Someone else's download can finish while we wait: only the chosen file will do.
        new = [stream for stream in client.list_subtitle_streams(key) if stream.id not in known and same_file(stream)]
        for stream in new:
            if stream.hearing_impaired == wanted["hearing_impaired"]:
                return stream.to_dict()
        if time.monotonic() >= deadline:
            # The right name, but Plex may not have kept the SDH mark.
            return new[0].to_dict() if new else None
        time.sleep(PLEX_POLL_S)


def fetch_chosen_subtitle(
    settings: Any, rating_key: str, result_id: str, *, db: Any = None, data_dir: Optional[Path] = None
) -> Dict[str, Any]:
    """Get one search result and save it as the household file for its language.

    The household keeps one file per language, so this replaces the one that was
    there and everyone who opens the title next gets the chosen file.
    """
    from projectionist.library.subtitles import list_item_subtitles

    key, wanted_id = str(rating_key or "").strip(), str(result_id or "").strip()

    def answer(ok: bool, reason: str, message: str = "", stream_id: str = "") -> Dict[str, Any]:
        listed = list_item_subtitles(settings, key, db=db, data_dir=data_dir) if ok else {}
        return {
            "ok": ok,
            "rating_key": key,
            "stream_id": stream_id,
            "streams": listed.get("streams") or [],
            "preferred_languages": listed.get("preferred_languages") or [],
            "reason": reason,
            "message": message,
        }

    wanted = _recall(key, wanted_id)
    if wanted is None:
        # The server restarted, or the list was left open for a long time.
        _search(settings, key, db)
        wanted = _recall(key, wanted_id)
    if wanted is None:
        return answer(False, "unknown_result", UNKNOWN_RESULT)

    source, fps_adjusted = wanted["source"], None
    try:
        if wanted["_provider"] == "opensubtitles":
            os_client = _opensubtitles(settings)
            if os_client is None:
                return answer(False, "unknown_result", UNKNOWN_RESULT)
            text = subtitle_cache._decode(os_client.download(wanted["_ref"])[0])
        else:
            client = _plex(settings)
            if client is None:
                return answer(False, "unknown_result", UNKNOWN_RESULT)
            attached = _plex_file(client, key, wanted)
            if attached is None:
                return answer(True, "download_started", PLEX_WORKING)
            source, fps_adjusted = attached["source"], attached["fps_adjusted"]
            text = subtitle_cache._fetch_plex_text(client, attached)
    except subtitle_cache.OpenSubtitlesQuota:
        return answer(False, "quota", QUOTA)
    except Exception as error:  # noqa: BLE001
        logger.info("Could not get the chosen subtitle file for %s: %s", key, error)
        return answer(False, "error", FETCH_FAILED)

    code = wanted["language_code"]
    saved = subtitle_cache.write_cached(
        key,
        code,
        text,
        data_dir=data_dir,
        source=source,
        hash_match=wanted["hash_match"],
        fps_adjusted=fps_adjusted,
        chosen=True,
    )
    if saved is None:
        return answer(False, "unreadable", UNREADABLE)
    if db is not None:
        subtitle_state.record_cached(db, key, code, source=source)
    return answer(True, "", stream_id=subtitle_cache.cached_stream_id(code))
