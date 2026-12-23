"""Live Studio · Look & health: titles a channel's lists name but the library lacks, filler folders, logos.

Read-mostly helpers for the Studio's Look & health tab. Nothing here changes how the
programme is built; the logo upload only replaces the channel's ``icon_url``.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from projectionist.live_ota.logos import MAX_UPLOAD_BYTES, LogoError, sniff

MISSING_CAP = 200


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
    return row is not None


def _in_library(conn: sqlite3.Connection, item: Mapping[str, Any]) -> bool:
    if item["library_item_id"] is not None:
        row = conn.execute("SELECT 1 FROM library_items WHERE id = ?", (int(item["library_item_id"]),)).fetchone()
        if row is not None:
            return True
    for column, default in (("tmdb_id", "movie"), ("tvdb_id", "show")):
        if item[column] is not None:
            row = conn.execute(
                f"SELECT 1 FROM library_items WHERE media_type = ? AND {column} = ? LIMIT 1",
                (str(item["media_type"] or default), int(item[column])),
            ).fetchone()
            if row is not None:
                return True
    return False


def missing_titles(conn: Optional[sqlite3.Connection], sources: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Items on the channel's list sources that aren't in the library, with who owns each list."""
    if conn is None or not _table_exists(conn, "curated_list_items"):
        return []
    out: List[Dict[str, Any]] = []
    seen = set()
    for source in sources:
        if source.get("kind") != "list" or not source.get("ref"):
            continue
        list_id = str(source["ref"])
        owner = conn.execute("SELECT user_id FROM curated_lists WHERE id = ?", (list_id,)).fetchone()
        rows = conn.execute(
            """
            SELECT id, library_item_id, tmdb_id, tvdb_id, media_type, title
            FROM curated_list_items WHERE list_id = ? ORDER BY position ASC, created_at ASC
            """,
            (list_id,),
        ).fetchall()
        for item in rows:
            if item["id"] in seen or _in_library(conn, item):
                continue
            seen.add(item["id"])
            out.append(
                {
                    "item_id": str(item["id"]),
                    "list_id": list_id,
                    "source_id": str(source["id"]),
                    "source_label": str(source.get("label") or ""),
                    "title": str(item["title"] or ""),
                    "media_type": str(item["media_type"] or "movie"),
                    "tmdb_id": item["tmdb_id"],
                    "list_owner_id": (owner["user_id"] if owner is not None else None),
                }
            )
            if len(out) >= MISSING_CAP:
                return out
    return out


def filler_folders(settings: Any, data_dir: Path) -> Dict[str, Any]:
    """The server's filler folders by name only (never a path), with clip counts and minutes,
    and the trailers folder (the household's preroll trailers) when there is one."""
    from projectionist.live_channels.filler_pool import (
        clips_for_channel,
        filler_roots,
        get_filler_pool,
        trailer_root,
    )

    roots = filler_roots(settings)
    trailers = trailer_root()
    mounted = [r for r in roots if r.is_dir()]
    has_trailers = trailers is not None and trailers.is_dir()
    clips = get_filler_pool(settings, data_dir) if (mounted or has_trailers) else []
    folders = []
    for root in roots:
        mine = clips_for_channel(clips, settings, folders=[root.name]) if root.is_dir() else []
        folders.append(
            {
                "name": root.name or "filler",
                "mounted": root.is_dir(),
                "clips": len(mine),
                "minutes": round(sum(c.duration_ms for c in mine) / 60000),
            }
        )
    trailer_clips = (
        [c for c in clips_for_channel(clips, settings, folders=[], trailers=True)] if has_trailers else []
    )
    return {
        "configured": bool(roots),
        "folders": folders,
        "trailers": {"available": bool(trailer_clips), "clips": len(trailer_clips)},
    }


# ── Logos ──────────────────────────────────────────────────────────────────


def logo_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "live_studio" / "logos"


def save_logo(data_dir: Path, channel_id: str, data: bytes) -> str:
    """Store an owner's square logo (PNG, JPEG, GIF or WebP); return its file name."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise LogoError("Logos can be up to 512 KB.")
    kind = sniff(data)
    if kind is None:
        raise LogoError("Use a PNG, JPEG, GIF or WebP image.")
    folder = logo_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stem = hashlib.sha1(channel_id.encode()).hexdigest()[:12]
    for old in folder.glob(f"{stem}-*"):
        old.unlink(missing_ok=True)
    name = f"{stem}-{hashlib.sha1(data).hexdigest()[:8]}.{kind[0]}"
    (folder / name).write_bytes(data)
    return name


def logo_path(data_dir: Path, name: str) -> Optional[Path]:
    """The stored file for ``name``, refusing anything that isn't a plain file name in the folder."""
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    path = logo_dir(data_dir) / name
    return path if path.is_file() else None


# ── Auto logos, rendered to PNG ────────────────────────────────────────────

# The six source colours (tokens --pj-src-1…6, Lights Down) and the ink on them.
SOURCE_COLOURS = ("#ff843d", "#5fb3a8", "#a98bd6", "#e0788f", "#d9b45a", "#7f9cc4")
LOGO_INK = "#1a120c"
LOGO_SIZES = (64, 128, 256, 512)
_FONT_FILE = "big-shoulders-display-latin-700-normal.woff2"
_REPO = Path(__file__).resolve().parents[2]
_FONT_DIRS = (_REPO / "frontend" / "dist" / "fonts", _REPO / "frontend" / "public" / "fonts")


def channel_colour(channel: Mapping[str, Any]) -> int:
    """The channel's 1…6 colour: its saved ``look.colour``, else one picked from its id (as the web does)."""
    look = channel.get("look") if isinstance(channel.get("look"), Mapping) else {}
    try:
        saved = int(look.get("colour"))  # type: ignore[union-attr, arg-type]
    except (TypeError, ValueError):
        saved = 0
    if 1 <= saved <= len(SOURCE_COLOURS):
        return saved
    value = 0
    for ch in str(channel.get("id") or ""):
        value = (value * 31 + ord(ch)) & 0xFFFFFFFF
    return value % len(SOURCE_COLOURS) + 1


def logo_text(channel: Mapping[str, Any]) -> str:
    """The saved logo text, else the initials of the first two words ("Friday Noir" → "FN")."""
    look = channel.get("look") if isinstance(channel.get("look"), Mapping) else {}
    saved = str((look or {}).get("logo_text") or "").strip()
    if saved:
        return saved[:4].upper()
    words = "".join(c if (c.isalnum() or c.isspace()) else " " for c in str(channel.get("name") or "")).split()
    if not words:
        return "CH"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def auto_logo_key(channel: Mapping[str, Any]) -> str:
    """Changes whenever the auto logo would look different (the URL's cache buster)."""
    raw = f"{logo_text(channel)}|{channel.get('number')}|{channel_colour(channel)}"
    return hashlib.sha1(raw.encode()).hexdigest()[:10]


def _font(size: int) -> Any:
    from PIL import ImageFont

    for folder in _FONT_DIRS:
        path = folder / _FONT_FILE
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default(size)


def render_auto_logo(channel: Mapping[str, Any], size: int = 256) -> bytes:
    """The auto logo as a square PNG: logo text over the number, in Big Shoulders, on the
    channel colour with the board's corner radius (transparent outside it)."""
    from io import BytesIO

    from PIL import Image, ImageDraw

    side = max(16, min(1024, int(size)))
    scale = 4  # draw large, then shrink: smooth edges without anti-aliasing primitives
    big = side * scale
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (0, 0, big - 1, big - 1), radius=int(big * 6 / 44), fill=SOURCE_COLOURS[channel_colour(channel) - 1]
    )
    text = logo_text(channel)
    number = str(channel.get("number") or "").strip()
    title_font = _font(int(big * (17 / 44 if len(text) <= 2 else 13 / 44)))
    number_font = _font(int(big * 10 / 44))
    gap = int(big * 0.02)
    title_box = draw.textbbox((0, 0), text, font=title_font, anchor="lt")
    title_h = title_box[3] - title_box[1]
    number_h = 0
    if number:
        number_box = draw.textbbox((0, 0), number, font=number_font, anchor="lt")
        number_h = number_box[3] - number_box[1]
    total = title_h + (gap + number_h if number else 0)
    top = (big - total) // 2
    draw.text((big // 2, top), text, font=title_font, fill=LOGO_INK, anchor="mt")
    if number:
        r, g, b = (int(LOGO_INK[i : i + 2], 16) for i in (1, 3, 5))
        draw.text((big // 2, top + title_h + gap), number, font=number_font, fill=(r, g, b, 204), anchor="mt")
    out = BytesIO()
    image.resize((side, side), Image.Resampling.LANCZOS).save(out, format="PNG", optimize=True)
    return out.getvalue()


def auto_logo_png(data_dir: Path, channel: Mapping[str, Any], size: int = 256) -> Path:
    """The rendered auto logo, cached on disk by what it shows and its size."""
    side = min(LOGO_SIZES, key=lambda s: abs(s - int(size)))
    folder = logo_dir(data_dir) / "auto"
    path = folder / f"{auto_logo_key(channel)}-{side}.png"
    if not path.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(render_auto_logo(channel, side))
        tmp.replace(path)
    return path
