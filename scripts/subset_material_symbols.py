#!/usr/bin/env python3
"""Build the Material Symbols Outlined subset the app ships.

The full font has about 4,000 glyphs; the app renders a small set of icons by
ligature name (`<span class="material-symbols-outlined">play_arrow</span>`).
This keeps only those icons plus the letters, digits and underscore the
ligatures are typed with.

Usage (needs `pip install fonttools brotli`, and `npm ci` in `frontend/`):

    python3 scripts/subset_material_symbols.py

Add an icon by adding its name to ICONS below, then re-run the script and
commit the new woff2. Names are the Material Symbols ligature names.
"""

from __future__ import annotations

import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
SOURCE = (
    ROOT
    / "frontend/node_modules/@fontsource-variable/material-symbols-outlined/files"
    / "material-symbols-outlined-latin-full-normal.woff2"
)
OUT = ROOT / "frontend/src/assets/fonts/material-symbols-outlined-subset.woff2"

ICONS = sorted(
    {
        "add_circle",
        # Live Studio (design/boards/live-studio)
        "celebration",
        "check_box",
        "check_box_outline_blank",
        "event",
        "list",
        "movie_filter",
        "fiber_new",
        "push_pin",
        "refresh",
        "swap_horiz",
        "tune",
        "undo",
        "upload",
        "video_library",
        # Bell panel (design/specs/system.md §1)
        "person_add",
        "shield_person",
        "thumb_up",
        "calendar_month",
        "admin_panel_settings",
        "archive",
        "arrow_forward",
        "auto_awesome",
        "bookmark_add",
        "brightness_auto",
        "build",
        "chat",
        "check",
        "check_circle",
        "chevron_left",
        "chevron_right",
        "close",
        "content_copy",
        "dark_mode",
        "data_object",
        "delete",
        "description",
        "download",
        "edit",
        "edit_note",
        "expand_less",
        "expand_more",
        "explore",
        "forum",
        "group",
        "group_add",
        "groups",
        "help",
        "ios_share",
        "light_mode",
        "live_tv",
        # Live · Antenna (design/specs/live-antenna.md)
        "settings_input_antenna",
        "dns",
        "lock",
        "more_horiz",
        "more_vert",
        "movie",
        "notifications",
        "open_in_new",
        "play_arrow",
        "play_circle",
        "print",
        "progress_activity",
        "psychology",
        "qr_code_2",
        "rate_review",
        "report",
        "restart_alt",
        "schedule",
        "search",
        "settings",
        "timelapse",
        "toggle_off",
        "toggle_on",
        "visibility",
        "visibility_off",
        "warning",
        # Watch controls (design/specs/watch.md)
        "arrow_back",
        "forward_10",
        "forward_30",
        "fullscreen",
        "fullscreen_exit",
        "pause",
        "picture_in_picture_alt",
        "remove",
        "replay_10",
        "replay_30",
        "skip_next",
        "speed",
        "subtitles",
        "volume_off",
        "volume_up",
        "add",
        # Episode and Person (design/specs/episode.md, person.md)
        "replay",
        "shuffle",
        "travel_explore",
        # Live Guide (design/specs/live-guide.md): share rendered as a letter "S" without it
        "info",
        "share",
        # Live watch controls (design/boards/live-guide/desktop-live-watch)
        "grid_view",
        "keyboard_arrow_down",
        "keyboard_arrow_up",
        "campaign",
        "sync",
        "error",
        "link",
        "flag",
        "cloud_off",
        "arrow_upward",
        "tv",
        "block",
        "send",
        "drag_indicator",
        "logout",
        # Auth sign-in (design/boards/auth/auth-sign-in)
        "badge",
        "devices",
        "mail",
        "passkey",
        "password",
        # Explore tag pages (design/boards/more/explore-tag)
        "sort",
        # Phone Remote (design/boards/more/remote-phone)
        "keyboard_arrow_left",
        "keyboard_arrow_right",
        # Title detail rating picker (design/boards/title-detail/episodes-dates-watched)
        "star",
        # Title & Episode watched actions (design/boards/title-detail/episodes-dates-watched)
        "done_all",
        "playlist_add_check",
        "remove_done",
    }
)


def main() -> int:
    if not SOURCE.exists():
        print(f"Missing {SOURCE}. Run `npm ci` in frontend/ first.", file=sys.stderr)
        return 1
    font = TTFont(str(SOURCE))
    cmap = font.getBestCmap()
    order = set(font.getGlyphOrder())
    missing = [name for name in ICONS if name not in order]
    if missing:
        print(f"Not in the Material Symbols font: {', '.join(missing)}", file=sys.stderr)
        return 1
    # Ligatures are typed with these characters, so their glyphs must stay.
    typed = {ch for name in ICONS for ch in name}
    keep = set(ICONS)
    # Keep `.fill` alternates explicitly so FILL=1 via GSUB FeatureVariations
    # works without enabling layout_closure (which would pull in every icon
    # spelled from the retained ASCII letters).
    keep.update(f"{name}.fill" for name in ICONS if f"{name}.fill" in order)
    keep.update(cmap[ord(ch)] for ch in typed if ord(ch) in cmap)
    options = subset.Options()
    options.layout_features = ["liga", "rlig", "calt", "rclt", "rvrn"]
    options.layout_closure = False
    options.glyph_names = True
    options.notdef_outline = True
    options.name_IDs = [1, 2, 3, 4, 6]
    options.flavor = "woff2"
    subsetter = subset.Subsetter(options)
    subsetter.populate(glyphs=sorted(keep))
    subsetter.subset(font)
    axes = {a.axisTag for a in font["fvar"].axes} if "fvar" in font else set()
    required_axes = {"FILL", "GRAD", "opsz", "wght"}
    if not required_axes.issubset(axes):
        print(
            f"Subset dropped required variation axes: missing {sorted(required_axes - axes)}",
            file=sys.stderr,
        )
        return 1
    font.flavor = "woff2"
    font.save(str(OUT))
    print(f"Wrote {OUT.relative_to(ROOT)} with {len(ICONS)} icons ({OUT.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
