"""SPA HTML shell + public Vite assets.

Registered via ``register_spa_routes`` so app.py stays the composition root —
same pattern as ``live_channels_routes``.
"""

from __future__ import annotations

from pathlib import Path
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

router = APIRouter(tags=["spa"])

_frontend_dist: Path | None = None
_static_dir: Path | None = None


def _index_html() -> str:
    index = (_frontend_dist or Path()) / "index.html"
    if index.exists():
        return index.read_text(encoding="utf-8")
    fallback = (_static_dir or Path()) / "index.html"
    if fallback.exists():
        return fallback.read_text(encoding="utf-8")
    return "<h1>Projectionist</h1><p>Build the frontend with <code>npm run build</code>.</p>"


_NOINDEX_HEADERS = {"X-Robots-Tag": "noindex, nofollow"}


def _serve_index() -> HTMLResponse:
    from projectionist.web.nav_bootstrap import inject_nav_bootstrap, live_channels_nav_ready

    ready = False
    try:
        from projectionist.web.auth import _settings

        ready = live_channels_nav_ready(_settings())
    except Exception:
        ready = False
    # GRO-012: keep household shells out of search indexes even when a profile is public.
    return HTMLResponse(
        inject_nav_bootstrap(_index_html(), ready=ready),
        headers=_NOINDEX_HEADERS,
    )


def _frontend_public_file(*parts: str) -> Path | None:
    """Resolve a Vite public asset from dist (prod) or public/ (local pre-build).

    When both exist (common after generate-release-notes without a rebuild),
    prefer the newer file so About stays current during local development.
    """
    if _frontend_dist is None:
        return None
    candidates = [
        _frontend_dist.joinpath(*parts),
        _frontend_dist.parent.joinpath("public", *parts),
    ]
    existing = [candidate for candidate in candidates if candidate.is_file()]
    if not existing:
        return None
    return max(existing, key=lambda item: item.stat().st_mtime)


@router.get("/", response_class=HTMLResponse)
@router.get("/chat", response_class=HTMLResponse)
@router.get("/search", response_class=HTMLResponse)
@router.get("/inbox", response_class=HTMLResponse)
@router.get("/whisper", response_class=HTMLResponse)
@router.get("/my-journey", response_class=HTMLResponse)
@router.get("/setup", response_class=HTMLResponse)
@router.get("/join", response_class=HTMLResponse)
@router.get("/login", response_class=HTMLResponse)
@router.get("/sign-in/code", response_class=HTMLResponse)
@router.get("/link", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return _serve_index()


@router.get("/config", response_class=HTMLResponse)
def config_page() -> HTMLResponse:
    return _serve_index()


@router.get("/explore", response_class=HTMLResponse)
@router.get("/explore/tags", response_class=HTMLResponse)
@router.get("/explore/related", response_class=HTMLResponse)
@router.get("/explore/plot-lab", response_class=HTMLResponse)
@router.get("/explore/browse", response_class=HTMLResponse)
@router.get("/explore/engagement", response_class=HTMLResponse)
@router.get("/explore/section/{section_id}", response_class=HTMLResponse)
@router.get("/explore/tag/{kind}/{slug}", response_class=HTMLResponse)
def explore_page(section_id: str = "", kind: str = "", slug: str = "") -> HTMLResponse:
    del section_id, kind, slug
    return _serve_index()


@router.get("/watchlist", response_class=HTMLResponse)
def watchlist_page() -> HTMLResponse:
    return _serve_index()


@router.get("/library", response_class=HTMLResponse)
@router.get("/library/saved", response_class=HTMLResponse)
@router.get("/library/saved/{page_id}", response_class=HTMLResponse)
@router.get("/library/shelves/{list_id}", response_class=HTMLResponse)
@router.get("/library/collections/{list_id}", response_class=HTMLResponse)
def library_hub_page(page_id: str = "", list_id: str = "") -> HTMLResponse:
    del page_id, list_id
    return _serve_index()


@router.get("/live", response_class=HTMLResponse)
@router.get("/live/watch", response_class=HTMLResponse)
@router.get("/live/popout", response_class=HTMLResponse)
def live_page() -> HTMLResponse:
    return _serve_index()


@router.get("/watch/{rating_key}", response_class=HTMLResponse)
@router.get("/watch/{rating_key}/popout", response_class=HTMLResponse)
def library_watch_page(rating_key: str = "") -> HTMLResponse:
    del rating_key
    return _serve_index()


@router.get("/title/{media_type}/{item_id}", response_class=HTMLResponse)
def title_page(media_type: str, item_id: str) -> HTMLResponse:
    return _serve_index()


@router.get("/person/{tmdb_person_id}", response_class=HTMLResponse)
def person_page(tmdb_person_id: str) -> HTMLResponse:
    del tmdb_person_id
    return _serve_index()


@router.get("/tag/{tag_name}", response_class=HTMLResponse)
def tag_page(tag_name: str) -> HTMLResponse:
    del tag_name
    return _serve_index()


@router.get("/tour")
@router.get("/tour/")
def tour_page() -> RedirectResponse:
    """Guest tour is retired — cold hits must land on login, not JSON 404."""
    return RedirectResponse(url="/login", status_code=302)


@router.get("/privacy", response_class=HTMLResponse)
def privacy_page() -> HTMLResponse:
    return _serve_index()


@router.get("/about", response_class=HTMLResponse)
def about_page() -> HTMLResponse:
    return _serve_index()


@router.get("/year-in-review", response_class=HTMLResponse)
def year_in_review_index_page() -> HTMLResponse:
    return _serve_index()


@router.get("/year-in-review/{year}", response_class=HTMLResponse)
def year_in_review_page(year: str) -> HTMLResponse:
    del year
    return _serve_index()


@router.get("/help", response_class=HTMLResponse)
def help_page() -> HTMLResponse:
    return _serve_index()


@router.get("/release-notes.json")
def release_notes_json() -> FileResponse:
    """Serve release notes copied into dist (Docker) or public/ (local generate)."""
    path = _frontend_public_file("release-notes.json")
    if path is None:
        raise HTTPException(status_code=404, detail="Release notes not found")
    return FileResponse(
        path,
        media_type="application/json",
        headers={"Cache-Control": "public, max-age=60"},
    )


@router.get("/favicon.svg")
def favicon_svg() -> FileResponse:
    path = _frontend_public_file("favicon.svg")
    if path is None:
        raise HTTPException(status_code=404, detail="Favicon not found")
    return FileResponse(path, media_type="image/svg+xml")


@router.get("/og-card.png")
def og_card_png() -> FileResponse:
    """GRO-012: brand-only Open Graph card (no library or member data)."""
    path = _frontend_public_file("og-card.png")
    if path is None:
        raise HTTPException(status_code=404, detail="OG card not found")
    return FileResponse(
        path,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/manifest.webmanifest")
def web_manifest() -> FileResponse:
    path = _frontend_public_file("manifest.webmanifest")
    if path is None:
        raise HTTPException(status_code=404, detail="Web manifest not found")
    return FileResponse(
        path,
        media_type="application/manifest+json",
        headers={"Cache-Control": "public, max-age=3600"},
    )


def _public_file(name: str, media_type: str, cache_control: str) -> FileResponse:
    path = _frontend_public_file(name)
    if path is None:
        raise HTTPException(status_code=404, detail=f"{name} not found")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": cache_control})


@router.get("/sw.js")
def service_worker() -> FileResponse:
    """App shell worker. It must not be cached for long, so an update can replace it."""
    return _public_file("sw.js", "text/javascript", "no-cache")


@router.get("/installable-cache.mjs")
def installable_cache_module() -> FileResponse:
    return _public_file("installable-cache.mjs", "text/javascript", "no-cache")


@router.get("/offline.html")
def offline_page() -> FileResponse:
    return _public_file("offline.html", "text/html", "no-cache")


@router.get("/icon-192.png")
def icon_192() -> FileResponse:
    return _public_file("icon-192.png", "image/png", "public, max-age=86400")


@router.get("/icon-512.png")
def icon_512() -> FileResponse:
    return _public_file("icon-512.png", "image/png", "public, max-age=86400")


@router.get("/favicon.ico")
def favicon_ico() -> FileResponse:
    return _public_file("favicon.ico", "image/x-icon", "public, max-age=86400")


@router.get("/favicon-16.png")
def favicon_16() -> FileResponse:
    return _public_file("favicon-16.png", "image/png", "public, max-age=86400")


@router.get("/favicon-32.png")
def favicon_32() -> FileResponse:
    return _public_file("favicon-32.png", "image/png", "public, max-age=86400")


@router.get("/favicon-48.png")
def favicon_48() -> FileResponse:
    return _public_file("favicon-48.png", "image/png", "public, max-age=86400")


@router.get("/apple-touch-icon.png")
def apple_touch_icon() -> FileResponse:
    return _public_file("apple-touch-icon.png", "image/png", "public, max-age=86400")


@router.get("/icon-maskable-512.png")
def icon_maskable_512() -> FileResponse:
    return _public_file("icon-maskable-512.png", "image/png", "public, max-age=86400")


_SAFE_FONT_FILENAME = re.compile(r"^[A-Za-z0-9._-]+$")


@router.get("/fonts/{filename}")
def self_hosted_font(filename: str) -> FileResponse:
    """VIS-014 / PRIV-009: serve self-hosted Brand v2 woff2 fonts and OFL texts."""
    if not _SAFE_FONT_FILENAME.fullmatch(filename) or ".." in filename:
        raise HTTPException(status_code=404, detail="Font not found")
    lower = filename.lower()
    if lower.endswith(".woff2"):
        media_type = "font/woff2"
        cache_control = "public, max-age=31536000, immutable"
    elif lower.endswith(".txt"):
        media_type = "text/plain; charset=utf-8"
        cache_control = "public, max-age=86400"
    else:
        raise HTTPException(status_code=404, detail="Font not found")
    path = _frontend_public_file("fonts", filename)
    if path is None:
        raise HTTPException(status_code=404, detail="Font not found")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": cache_control})


@router.get("/og-card.jpg")
def og_card_jpg() -> FileResponse:
    return _public_file("og-card.jpg", "image/jpeg", "public, max-age=86400")


@router.get("/admin", response_class=HTMLResponse)
@router.get("/admin/{section:path}", response_class=HTMLResponse)
def admin_page(section: str = "") -> HTMLResponse:
    del section
    return _serve_index()


@router.get("/settings", response_class=HTMLResponse)
@router.get("/settings/{section}", response_class=HTMLResponse)
def settings_page(section: str = "") -> HTMLResponse:
    del section
    return _serve_index()


# API, assets, fonts, and MCP keep their own 404s so a broken fetch is not hidden by HTML.
_NON_DOCUMENT_PREFIXES = ("/api/", "/api", "/assets/", "/fonts/", "/static/", "/mcp")


def _wants_spa_shell(request: Request) -> bool:
    if request.method not in {"GET", "HEAD"}:
        return False
    path = request.url.path
    if any(path == prefix or path.startswith(prefix) for prefix in _NON_DOCUMENT_PREFIXES):
        return False
    # A missing file (``/release-notes.json``, ``/robots.txt``) is not a page.
    last_segment = path.rstrip("/").rsplit("/", 1)[-1]
    return "." not in last_segment


async def _spa_not_found(request: Request, exc: StarletteHTTPException):
    """Unknown pages boot the app so its not-found page can help (UX-008, ARCH-010).

    The status stays 404 and the shell is never cached, so a later client
    route that gains a server twin is picked up on the next load.
    """
    if exc.status_code == 404 and _wants_spa_shell(request):
        response = _serve_index()
        response.status_code = 404
        response.headers["Cache-Control"] = "no-cache"
        return response
    return await http_exception_handler(request, exc)


def register_spa_routes(app, *, frontend_dist: Path, static_dir: Path) -> None:
    """Attach SPA HTML + public asset routes to the FastAPI app."""
    global _frontend_dist, _static_dir
    _frontend_dist = frontend_dist
    _static_dir = static_dir
    app.include_router(router)
    app.add_exception_handler(StarletteHTTPException, _spa_not_found)
