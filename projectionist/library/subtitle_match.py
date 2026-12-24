"""Is a downloaded subtitle file for this title?

Plex's subtitle search matches loosely: for a film nobody has captioned it
answers with other films from the same year. The release name is the only thing
that says which film a file belongs to, so it has to start with this title and
agree on the year, or on the season and episode, when it gives one.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Optional, Sequence

_ARTICLES = {"a", "an", "the"}
_COUNTRIES = {"us", "uk", "au", "ca", "nz", "ie"}
# "Clockwork Machine, The" and the names given to other cuts of the same film.
_CUT_WORDS = _ARTICLES | set(
    "director directors s cut final theatrical extended special edition anniversary restored uncut redux version".split()
)
# What follows the title in a release name.
_RELEASE_WORDS = set(
    "4k uhd hdr hdr10 dv sdr bluray blu bdrip brrip bd dvd dvdrip dvdscr web webrip webdl hdtv pdtv hdrip tvrip vhsrip "
    "remux x264 x265 h264 h265 h 264 265 hevc avc av1 xvid divx pal ntsc ws proper repack internal limited unrated "
    "remastered imax criterion amzn nf dsnp hmax multi dubbed subbed "
    "en eng english es spa spanish fr fre fra french de ger deu german it ita italian pt por nl dut sv swe da dan no nor "
    "sdh hi cc nonhi forced srt vtt ass ssa sub subs cd1 cd2".split()
)
_EPISODE_RE = re.compile(
    r"\bs(?P<s>\d{1,2})[\W_]*e(?P<e>\d{1,3})(?P<more>(?:[\W_]*e\d{1,3}|-\d{1,3}\b)*)"
    r"|\b(?P<s2>\d{1,2})x(?P<e2>\d{1,3})\b"
    r"|\bseason[\W_]*(?P<s3>\d{1,2})[\W_]*episode[\W_]*(?P<e3>\d{1,3})\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SubtitleTitle:
    """What a file's name is checked against: a film, or one episode of a show."""

    names: tuple[str, ...]
    year: Optional[int] = None
    season: Optional[int] = None
    episode: Optional[int] = None
    episode_name: str = ""


def _number(value: Any) -> Optional[int]:
    text = str(value or "").strip()
    return int(text) if text.isdigit() else None


def title_from_plex(video: Any) -> Optional[SubtitleTitle]:
    """The film or episode in a Plex ``<Video>`` element."""
    if video is None:
        return None
    get = video.attrib.get
    if get("type") == "episode" or get("grandparentTitle"):
        names, year = (get("grandparentTitle"),), None
        season, episode, episode_name = _number(get("parentIndex")), _number(get("index")), str(get("title") or "")
    else:
        names, year = (get("title"), get("originalTitle")), _number(get("year"))  # type: ignore[assignment]
        season, episode, episode_name = None, None, ""
    known = tuple(str(name) for name in names if name)
    if not known:
        return None
    return SubtitleTitle(known, year, season, episode, episode_name)


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", str(text or "")).lower()
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    plain = re.sub(r"['’`]", "", plain).replace("&", " and ")
    words = re.findall(r"[^\W_]+", plain)
    while len(words) > 1 and words[0] in _ARTICLES:
        words = words[1:]
    return words


def _year(word: str) -> Optional[int]:
    return int(word) if re.fullmatch(r"(?:19|20)[0-3]\d|19\d\d", word) else None


def _after(words: Sequence[str], name: Sequence[str]) -> Optional[list[str]]:
    """The words left after ``name`` at the start of ``words`` ("spiderboy" is "spider boy")."""
    wanted, seen = "".join(name), ""
    if not wanted:
        return None
    for index, word in enumerate(words):
        seen += word
        if seen == wanted:
            return list(words[index + 1 :])
        if not wanted.startswith(seen):
            return None
    return None


def _same_year(found: int, wanted: Optional[int]) -> bool:
    return wanted is None or abs(found - wanted) <= 1


def _film_tail_ok(rest: list[str], year: Optional[int]) -> bool:
    while rest and rest[0] in _CUT_WORDS:
        rest = rest[1:]
    if rest and _year(rest[0]) is None and rest[0] not in _RELEASE_WORDS and not re.fullmatch(r"\d{3,4}[pi]", rest[0]):
        return False
    given = next((found for word in rest if (found := _year(word)) is not None), None)
    return given is None or _same_year(given, year)


def _show_tail_ok(rest: list[str], country: str, year: Optional[int]) -> bool:
    for word in rest:
        given = _year(word)
        if given is not None:
            if not _same_year(given, year):
                return False
        elif word not in _COUNTRIES or word != country:
            return False
    return True


def _episode_matches(release: str, title: SubtitleTitle) -> bool:
    marker = _EPISODE_RE.search(release)
    words = _words(release[: marker.start()] if marker else release)
    for name in title.names:
        # "Harbor Lights (US)" and "Harbor Lights (2005)": releases often drop the bracket.
        bracket = re.search(r"\((\w+)\)\s*$", name)
        extra = bracket.group(1).lower() if bracket else ""
        year = _year(extra)
        country = extra if extra in _COUNTRIES else ""
        rest = _after(words, _words(name[: bracket.start()] if bracket and (year or country) else name))
        if rest is None:
            continue
        if marker is None:
            wanted = _words(title.episode_name)
            if wanted and _after(_words(" ".join(rest)), wanted) is not None:
                return True
            continue
        if not _show_tail_ok(rest, country, year):
            continue
        season = int(marker["s"] or marker["s2"] or marker["s3"])
        first = int(marker["e"] or marker["e2"] or marker["e3"])
        last = max([first, *(int(number) for number in re.findall(r"\d+", marker["more"] or ""))])
        if season == title.season and title.episode is not None and first <= title.episode <= last:
            return True
    return False


def release_matches(release: str, title: SubtitleTitle) -> bool:
    """True when the file called ``release`` is for ``title``."""
    text = str(release or "").strip()
    if title.season is not None or title.episode is not None or title.episode_name:
        return _episode_matches(re.sub(r"^\s*\[[^\]]*\]", "", text), title)
    for name in title.names:
        for candidate in (text, re.sub(r"^\s*\[[^\]]*\]", "", text)):
            rest = _after(_words(candidate), _words(name))
            if rest is not None and _film_tail_ok(rest, title.year):
                return True
    return False


def track_is_for_title(stream: Any, title: Optional[SubtitleTitle]) -> bool:
    """False for a file Plex fetched, or offers to fetch, that is for something else.

    Tracks inside the video, files beside it, and files matched to the video by
    hash are always kept.
    """
    if title is None or stream.hash_match:
        return True
    provider = str(stream.provider_title or "").strip().lower()
    if not stream.searchable and provider in {"", "local media assets", "local", "sidecar"}:
        return True
    if not stream.title:
        # Nothing says what it is. Keep it when it is already attached; never go and get it.
        return not stream.searchable
    return release_matches(stream.title, title)
