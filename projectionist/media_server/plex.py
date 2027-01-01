"""Plex as a media server."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from projectionist.connectors.plex import PlexClient, PlexLibraryItem
from projectionist.media_server import PersonCredit, TitleFacts, art_address

# (Plex element, job, department), in the order people are listed.
_JOBS = (
    ("Director", "Director", "Directing"),
    ("Writer", "Writer", "Writing"),
    ("Producer", "Producer", "Production"),
    ("Role", "Actor", "Acting"),
)
PHOTO_HOST = "metadata-static.plex.tv"


def _photo(url: str) -> str:
    """Plex's own picture of a person. Some addresses point at TMDB: not those."""
    return url if (urlparse(url).hostname or "") == PHOTO_HOST else ""


_PICTURE = re.compile(r"/library/metadata/(\d+)/(thumb|art)(?:/(\d+))?")


def picture_owner(path: str) -> Optional[Tuple[str, str, str]]:
    found = _PICTURE.fullmatch(path)
    if found is None:
        return None
    return found[1], "poster" if found[2] == "thumb" else "backdrop", found[3] or ""


class PlexServer:
    name = "plex"

    def __init__(self, client: PlexClient) -> None:
        self.client = client

    def title(self, server_id: str) -> PlexLibraryItem:
        return self.client.get_metadata(server_id)

    def titles(self, server_ids: Sequence[str]) -> Dict[str, PlexLibraryItem]:
        return self.client.full_details(server_ids)

    def facts(self, item: PlexLibraryItem) -> TitleFacts:
        people: List[PersonCredit] = []
        for tag, job, department in _JOBS:
            for person in item.people:
                if person.kind == tag and person.name:
                    people.append(
                        PersonCredit(
                            name=person.name,
                            job=job,
                            department=department,
                            character=person.role,
                            photo_url=_photo(person.thumb),
                            server_id=person.key,
                        )
                    )
        # Plex shows TMDB's rating for most series. That one isn't ours to keep.
        rated_by_tmdb = item.audience_rating_image.startswith("themoviedb")
        return TitleFacts(
            summary=item.summary,
            tagline=item.tagline,
            genres=item.genres,
            countries=item.countries,
            studios=[item.studio] if item.studio else [],
            collection=item.collections[0] if item.collections else "",
            released=item.originally_available,
            rating=None if rated_by_tmdb else item.audience_rating,
            poster=art_address(self.name, item.thumb),
            backdrop=art_address(self.name, item.art),
            people=people,
        )
