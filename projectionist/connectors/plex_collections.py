"""Plex collection create/list/mutate helpers."""

from __future__ import annotations

import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import List, Optional, Sequence

from projectionist.connectors.http import request_empty, request_xml
from projectionist.connectors.plex import PlexClient, PLEX_LIBRARY_IDENTIFIER

_MEDIA_TYPE_TO_PLEX = {"movie": 1, "show": 2}


def _first_element(root, *paths: str):
    """Return the first element matched by ``paths``.

    ElementTree elements are falsy when they have no child elements, so
    ``root.find(a) or root.find(b)`` silently skips a childless ``<Directory/>``
    — which is exactly what Plex returns for a freshly created collection.
    """
    for path in paths:
        found = root.find(path)
        if found is not None:
            return found
    return None


@dataclass
class PlexCollection:
    rating_key: str
    title: str
    section_id: str
    media_type: str
    child_count: int = 0


def _plex_type(media_type: str) -> int:
    normalized = str(media_type or "").strip().lower()
    if normalized not in _MEDIA_TYPE_TO_PLEX:
        raise ValueError("media_type must be movie or show")
    return _MEDIA_TYPE_TO_PLEX[normalized]


def _metadata_uri(client: PlexClient, rating_keys: Sequence[str]) -> str:
    keys = [str(key).strip() for key in rating_keys if str(key).strip()]
    if not keys:
        raise ValueError("At least one rating_key is required")
    machine_id = client.machine_identifier()
    joined = ",".join(keys)
    return (
        f"server://{machine_id}/{PLEX_LIBRARY_IDENTIFIER}/library/metadata/{joined}"
    )


def _auth_url(client: PlexClient, path: str) -> str:
    separator = "&" if "?" in path else "?"
    return f"{client.base_url}{path}{separator}X-Plex-Token={urllib.parse.quote(client.token)}"


def list_collections(client: PlexClient, section_id: str) -> List[PlexCollection]:
    section = str(section_id or "").strip()
    if not section:
        raise ValueError("section_id is required")
    root = client._request_xml(
        f"/library/sections/{section}/collections?includeCollections=1"
    )
    collections: List[PlexCollection] = []
    for element in root.findall(".//Directory"):
        rating_key = str(element.attrib.get("ratingKey") or "").strip()
        if not rating_key:
            continue
        subtype = str(element.attrib.get("subtype") or element.attrib.get("type") or "movie")
        media_type = "show" if subtype in {"show", "2"} else "movie"
        collections.append(
            PlexCollection(
                rating_key=rating_key,
                title=str(element.attrib.get("title") or ""),
                section_id=section,
                media_type=media_type,
                child_count=_int_attr(element.attrib.get("childCount")),
            )
        )
    return collections


def _int_attr(value: object) -> int:
    try:
        return max(0, int(str(value or "0")))
    except ValueError:
        return 0


def find_collection_by_title(
    client: PlexClient,
    section_id: str,
    title: str,
) -> Optional[PlexCollection]:
    wanted = str(title or "").strip().casefold()
    if not wanted:
        return None
    for collection in list_collections(client, section_id):
        if collection.title.casefold() == wanted:
            return collection
    return None


@dataclass
class PlexCollectionItem:
    """One child of a Plex collection (movie/show) with stable ratingKey."""

    rating_key: str
    title: str
    thumb: str = ""
    media_type: str = ""


def list_collection_items(
    client: PlexClient,
    collection_rating_key: str,
    *,
    limit: int = 80,
) -> List[PlexCollectionItem]:
    """Return ratingKey + title (+ thumb) for items in a Plex collection."""
    key = str(collection_rating_key or "").strip()
    if not key:
        raise ValueError("collection_rating_key is required")
    cap = max(1, min(int(limit or 80), 200))
    root = client._request_xml(f"/library/collections/{key}/children")
    items: List[PlexCollectionItem] = []
    for element in list(root):
        rating_key = str(element.attrib.get("ratingKey") or "").strip()
        title = str(element.attrib.get("title") or "").strip()
        if not rating_key and not title:
            continue
        subtype = str(element.attrib.get("type") or element.attrib.get("subtype") or "")
        media_type = "show" if subtype in {"show", "2", "episode"} else "movie"
        items.append(
            PlexCollectionItem(
                rating_key=rating_key,
                title=title,
                thumb=str(element.attrib.get("thumb") or "").strip(),
                media_type=media_type,
            )
        )
        if len(items) >= cap:
            break
    return items


def list_collection_item_titles(
    client: PlexClient,
    collection_rating_key: str,
    *,
    limit: int = 80,
) -> List[str]:
    """Return title strings for items in a Plex collection (movies/shows)."""
    return [
        item.title
        for item in list_collection_items(
            client, collection_rating_key, limit=limit
        )
        if item.title
    ]


def collection_art_url(
    client: PlexClient,
    collection_rating_key: str,
) -> str:
    """Best-effort absolute thumb URL for a Plex collection (PMS-reachable)."""
    key = str(collection_rating_key or "").strip()
    if not key:
        return ""
    try:
        root = client._request_xml(f"/library/collections/{key}")
    except Exception:  # noqa: BLE001
        return ""
    element = _first_element(root, ".//Directory", ".//Collection")
    if element is None:
        element = root
    thumb = ""
    if element is not None:
        thumb = str(element.attrib.get("thumb") or element.attrib.get("art") or "").strip()
    if not thumb:
        return ""
    if thumb.startswith("http://") or thumb.startswith("https://"):
        return thumb
    path = thumb if thumb.startswith("/") else f"/{thumb}"
    return _auth_url(client, path)


def create_collection(
    client: PlexClient,
    *,
    section_id: str,
    title: str,
    media_type: str,
    rating_keys: Optional[Sequence[str]] = None,
) -> PlexCollection:
    section = str(section_id or "").strip()
    collection_title = str(title or "").strip()
    if not section:
        raise ValueError("section_id is required")
    if not collection_title:
        raise ValueError("title is required")

    params = {
        "sectionId": section,
        "title": collection_title,
        "type": str(_plex_type(media_type)),
        "smart": "0",
    }
    keys = [str(key).strip() for key in (rating_keys or []) if str(key).strip()]
    if keys:
        params["uri"] = _metadata_uri(client, keys)

    query = urllib.parse.urlencode(params)
    root = None
    try:
        root = request_xml(_auth_url(client, f"/library/collections?{query}"), method="POST")
    except ET.ParseError:
        # Plex accepted the POST but sent an unparseable/empty body — the
        # collection may exist already. Recover below instead of failing.
        root = None
    element = _first_element(root, ".//Directory", ".//Collection") if root is not None else None
    rating_key = str(element.attrib.get("ratingKey") or "").strip() if element is not None else ""
    if not rating_key:
        # The write already happened server-side; look the collection up by
        # title rather than reporting failure for something that now exists.
        existing = find_collection_by_title(client, section, collection_title)
        if existing is not None:
            return PlexCollection(
                rating_key=existing.rating_key,
                title=collection_title,
                section_id=section,
                media_type=str(media_type),
            )
        raise RuntimeError(
            "Plex did not return a collection rating key and no collection named "
            f"'{collection_title}' was found afterwards"
        )
    return PlexCollection(
        rating_key=rating_key,
        title=collection_title,
        section_id=section,
        media_type=str(media_type),
    )


def add_items_to_collection(
    client: PlexClient,
    collection_rating_key: str,
    rating_keys: Sequence[str],
) -> None:
    collection_key = str(collection_rating_key or "").strip()
    if not collection_key:
        raise ValueError("collection_rating_key is required")
    uri = _metadata_uri(client, rating_keys)
    query = urllib.parse.urlencode({"uri": uri})
    request_empty(
        _auth_url(client, f"/library/collections/{collection_key}/items?{query}"),
        method="PUT",
        timeout=client.timeout,
    )


def delete_collection(client: PlexClient, collection_rating_key: str) -> None:
    """Delete a Plex collection by rating key.

    Only call this for collections CuratorX marked as ephemeral — never for
    owner-named evergreen collections without a DB marker.
    """
    collection_key = str(collection_rating_key or "").strip()
    if not collection_key:
        raise ValueError("collection_rating_key is required")
    request_empty(
        _auth_url(client, f"/library/collections/{collection_key}"),
        method="DELETE",
        timeout=client.timeout,
    )


def is_ephemeral_collection_title(title: str, *, prefix: str) -> bool:
    """True when the title carries the CuratorX ephemeral prefix."""
    cleaned = str(title or "").strip()
    # Preserve trailing space in the marker (e.g. ``"[CuratorX] "``).
    marker = str(prefix or "").lstrip()
    if not cleaned or not marker:
        return False
    return cleaned.casefold().startswith(marker.casefold())


def apply_ephemeral_title_prefix(title: str, *, prefix: str) -> str:
    """Ensure ``title`` starts with the ephemeral prefix (no double-prefix)."""
    cleaned = str(title or "").strip()
    marker = str(prefix or "").lstrip()
    if not marker:
        return cleaned
    if is_ephemeral_collection_title(cleaned, prefix=marker):
        return cleaned
    return f"{marker}{cleaned}"
