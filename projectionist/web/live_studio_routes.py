"""Live Studio owner API: channels, pool, blocks, rules, programme, airings, specials, preview.

Owner only. Everything answers 404 while ``features.live_studio`` is off.
Edits that change what airs start a background rebuild of that channel (one
job per channel; the next six hours never move).
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple, Union

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from projectionist.config_store import Settings
from projectionist.live_channels import studio_store as store
from projectionist.live_channels.programme import (
    DAY_MS,
    FREEZE_MS,
    HOUR_MS,
    ORDERS,
    AiringError,
    add_special,
    edit_airing,
    preview,
    public_airing,
    rebuild_from_for,
    build_programme,
    local_tz,
    swap_options,
)
from projectionist.live_channels.studio_audience import can_watch
from projectionist.live_channels.studio_health import channel_health, tonight
from projectionist.live_channels.studio_look import (
    auto_logo_png,
    filler_folders,
    logo_path,
    missing_titles,
    save_logo,
)
from projectionist.live_ota.logos import MAX_UPLOAD_BYTES, LogoError, sniff
from projectionist.live_channels.studio_jobs import DEFAULT_REBUILD_AT, ChannelBusy, get_jobs, rebuild_channel
from projectionist.live_channels.studio_sources import resolve_source_pool
from projectionist.security_audit import audit
from projectionist.web.auth import get_current_user_dep, require_role

logger = logging.getLogger(__name__)

router = APIRouter(tags=["live-studio"])
PREFIX = "/api/admin/live-studio"

_settings_factory: Optional[Callable[[], Settings]] = None
_db_factory: Optional[Callable[[], Any]] = None
DATA_DIR: Optional[Path] = None


def _settings() -> Settings:
    if _settings_factory is None:
        raise RuntimeError("live_studio routes not registered")
    return _settings_factory()


def _db():
    if _db_factory is None:
        raise RuntimeError("live_studio routes not registered")
    return _db_factory()


def _require_enabled() -> Settings:
    settings = _settings()
    if not bool(getattr(settings.features, "live_studio", False)):
        raise HTTPException(status_code=404, detail="Live Studio is off.")
    return settings


def _now_ms() -> int:
    return int(time.time() * 1000)


def _channel_or_404(conn, channel_id: str) -> Dict[str, Any]:
    channel = store.get_channel(conn, channel_id)
    if channel is None:
        raise HTTPException(status_code=404, detail="No such channel.")
    return channel


def _rebuild_later(settings: Settings, channel_id: str) -> Dict[str, Any]:
    db = _db()
    return get_jobs().start(
        channel_id,
        lambda: rebuild_channel(db, settings, channel_id),
        kind="rebuild",
        coalesce=True,
    )


# ── Payloads ───────────────────────────────────────────────────────────────

Weight = Union[int, Literal["low", "normal", "high"]]


def _weight(value: Optional[Weight]) -> int:
    if value is None:
        return store.WEIGHTS["normal"]
    if isinstance(value, str):
        return store.WEIGHTS[value]
    if not 1 <= int(value) <= 10:
        raise HTTPException(status_code=400, detail="Weight is 1 to 10.")
    return int(value)


class Rules(BaseModel):
    """Channel rules (each source can override order, no_repeat_days and youth_max_rating)."""

    order: Optional[Literal["in_order", "rotate", "shuffle", "newest_first"]] = None
    no_repeat_days: Optional[float] = Field(default=None, ge=0, le=60)
    skip_watched_days: Optional[int] = Field(default=None, ge=0, le=365)
    youth_max_rating: Optional[str] = Field(default=None, max_length=12)
    pad_max_ms: Optional[int] = Field(default=None, ge=0, le=30 * 60 * 1000)
    rebuild_at: Optional[str] = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    # The owner's sentence for the channel; the Curator restocks and tunes within it.
    intent: Optional[str] = Field(default=None, max_length=500)
    # Curator restock when the channel runs thin: off, suggest (bell card) or auto (adds them).
    restock: Optional[Literal["off", "suggest", "auto"]] = None
    # Join the household's holidays: a takeover block from the holiday's lineup each evening it runs.
    holiday_takeover: Optional["HolidayTakeover"] = None
    # Between programmes (phase 4): a station ID card, the channel's filler, mid-programme breaks.
    station_ids: Optional["StationIds"] = None
    filler: Optional["FillerChoice"] = None
    breaks: Optional[Literal["none", "light", "classic"]] = None
    # Who can watch (phase 4): chosen members; no rule means everyone. Owners see every channel.
    audience: Optional["Audience"] = None


class Audience(BaseModel):
    user_ids: List[str] = Field(default_factory=list, max_length=200)


class StationIds(BaseModel):
    enabled: bool = True
    every: Literal["programme", "hour"] = "programme"


class FillerChoice(BaseModel):
    mode: Literal["clips", "card"] = "clips"
    # Filler folder names (never paths); None means every folder.
    folders: Optional[List[str]] = Field(default=None, max_length=50)
    trailers: bool = False


class HolidayTakeover(BaseModel):
    enabled: bool = True
    start_min: int = Field(default=18 * 60, ge=0, le=24 * 60 - 15)
    end_min: int = Field(default=22 * 60, ge=15, le=24 * 60)


Rules.model_rebuild()


class SourceIn(BaseModel):
    kind: Literal["list", "collection", "show", "filter", "items", "recently_added"]
    ref: str = Field(default="", max_length=200)
    label: str = Field(default="", max_length=120)
    weight: Optional[Weight] = None
    order: Optional[Literal["in_order", "rotate", "shuffle", "newest_first"]] = None
    media_scope: Optional[Literal["movies", "tv", "both"]] = None
    filters: Dict[str, Any] = Field(default_factory=dict)
    motif: str = Field(default="", max_length=120)
    rating_keys: List[str] = Field(default_factory=list, max_length=1000)
    season_from: Optional[int] = Field(default=None, ge=0)
    season_to: Optional[int] = Field(default=None, ge=0)
    skip_specials: bool = False
    no_repeat_days: Optional[float] = Field(default=None, ge=0, le=60)
    limit: Optional[int] = Field(default=None, ge=1, le=200)


class SourcePatch(BaseModel):
    ref: Optional[str] = Field(default=None, max_length=200)
    label: Optional[str] = Field(default=None, max_length=120)
    weight: Optional[Weight] = None
    position: Optional[int] = Field(default=None, ge=0)
    rules: Optional[Dict[str, Any]] = None


def _source_rules(payload: SourceIn) -> Dict[str, Any]:
    rules: Dict[str, Any] = {}
    for key in ("order", "media_scope", "season_from", "season_to", "no_repeat_days", "limit"):
        value = getattr(payload, key)
        if value is not None:
            rules[key] = value
    if payload.filters:
        rules["filters"] = payload.filters
    if payload.motif:
        rules["motif"] = payload.motif
    if payload.rating_keys:
        rules["rating_keys"] = [k.strip() for k in payload.rating_keys if k.strip()]
    if payload.skip_specials:
        rules["skip_specials"] = True
    return rules


def _source_row(channel_id: str, payload: SourceIn, index: int) -> Dict[str, Any]:
    return {
        "id": f"draft-{index}",
        "channel_id": channel_id,
        "kind": payload.kind,
        "ref": payload.ref.strip(),
        "label": payload.label.strip(),
        "weight": _weight(payload.weight),
        "rules": _source_rules(payload),
    }


def _validate_rules(rules: Dict[str, Any]) -> Dict[str, Any]:
    order = rules.get("order")
    if order is not None and order not in ORDERS:
        raise HTTPException(status_code=400, detail="Unknown order.")
    return rules


class BlockIn(BaseModel):
    days: str = Field(default=store.DAYS_ALL, pattern=r"^[01]{7}$")
    start_min: int = Field(ge=0, le=1439)
    end_min: int = Field(ge=0, le=1440)
    pattern: Literal["mix", "marathon", "pairs", "feature"] = "mix"
    source_ids: List[str] = Field(default_factory=list, max_length=50)
    position: Optional[int] = Field(default=None, ge=0)
    label: str = Field(default="", max_length=60)
    # Feature pattern: the opening movie comes from this source; the rest of the block from source_ids.
    feature_source_id: str = Field(default="", max_length=64)


class BlockPatch(BaseModel):
    days: Optional[str] = Field(default=None, pattern=r"^[01]{7}$")
    start_min: Optional[int] = Field(default=None, ge=0, le=1439)
    end_min: Optional[int] = Field(default=None, ge=0, le=1440)
    pattern: Optional[Literal["mix", "marathon", "pairs", "feature"]] = None
    source_ids: Optional[List[str]] = Field(default=None, max_length=50)
    position: Optional[int] = Field(default=None, ge=0)
    label: Optional[str] = Field(default=None, max_length=60)
    feature_source_id: Optional[str] = Field(default=None, max_length=64)


def _check_block(
    conn, channel_id: str, start_min: int, end_min: int, source_ids: List[str], feature_source_id: str = ""
) -> None:
    if start_min == end_min % 1440:
        raise HTTPException(status_code=400, detail="A block needs a start and a different end.")
    wanted = list(source_ids) + ([feature_source_id] if feature_source_id else [])
    if wanted:
        known = {s["id"] for s in store.list_sources(conn, channel_id)}
        unknown = [s for s in wanted if s not in known]
        if unknown:
            raise HTTPException(status_code=400, detail="A block can only use this channel's sources.")


class ChannelIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    number: Optional[int] = Field(default=None, ge=1, le=9999)
    icon_url: str = Field(default="", max_length=500)
    enabled: bool = True
    youth_safe: bool = False
    rules: Rules = Field(default_factory=Rules)
    look: Dict[str, Any] = Field(default_factory=dict)
    sources: List[SourceIn] = Field(default_factory=list, max_length=50)
    # Blocks name the new sources by position: "#0" is the first source above.
    blocks: List[BlockIn] = Field(default_factory=list, max_length=24)


class ChannelPatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    number: Optional[int] = Field(default=None, ge=1, le=9999)
    icon_url: Optional[str] = Field(default=None, max_length=500)
    enabled: Optional[bool] = None
    youth_safe: Optional[bool] = None
    rules: Optional[Rules] = None
    look: Optional[Dict[str, Any]] = None


def _rules_dict(rules: Rules) -> Dict[str, Any]:
    return {k: v for k, v in rules.model_dump().items() if v is not None}


# ── Channels ───────────────────────────────────────────────────────────────


def _channel_summary(conn, channel: Dict[str, Any], now: int) -> Dict[str, Any]:
    on_now = store.airing_at(conn, channel["id"], now)
    nxt = None
    if on_now is not None:
        later = store.airings_between(conn, channel["id"], int(on_now["ends_at_ms"]), int(on_now["ends_at_ms"]) + DAY_MS)
        nxt = next((a for a in later if a.get("kind") != "flex"), None)
    sources = conn.execute(
        "SELECT kind, label FROM live_sources WHERE channel_id = ? ORDER BY position, id", (channel["id"],)
    ).fetchall()
    blocks = store.list_blocks(conn, channel["id"])
    until = conn.execute("SELECT MAX(ends_at_ms) FROM live_airings WHERE channel_id = ?", (channel["id"],)).fetchone()[0]
    tz = local_tz()
    window = store.airings_between(conn, channel["id"], now - 7 * DAY_MS, now + 14 * DAY_MS)
    tonight_airing = tonight(window, now_ms=now, tz=tz)
    tonight_out = None
    if tonight_airing is not None:
        pattern = next((b["pattern"] for b in blocks if b["id"] == tonight_airing.get("block_id")), None)
        tonight_out = {**public_airing(tonight_airing), "block_pattern": pattern}
    return {
        **channel,
        "source_count": len(sources),
        "sources_brief": [{"kind": row[0], "label": row[1]} for row in sources[:3]],
        "block_count": len(blocks),
        "block_patterns": sorted({b["pattern"] for b in blocks}),
        "programme_until_ms": int(until or 0),
        "on_now": public_airing(on_now) if on_now else None,
        "up_next": public_airing(nxt) if nxt else None,
        "tonight": tonight_out,
        "health": channel_health(channel, window, now_ms=now, tz=tz),
        "job": get_jobs().status(channel["id"]),
    }


def _board_summary(channels: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The four cards above the Board: on air, built to, next rebuild, needs a look."""
    on_air = [c for c in channels if c.get("enabled")]
    built = [int(c["programme_until_ms"]) for c in on_air if c.get("programme_until_ms")]
    times = sorted({str((c.get("rules") or {}).get("rebuild_at") or DEFAULT_REBUILD_AT) for c in on_air})
    notes = [note for c in on_air for note in c["health"]["notes"]]
    return {
        "on_air": len(on_air),
        "total": len(channels),
        "built_to_ms": min(built) if built else 0,
        "next_rebuild_at": times[0] if times else DEFAULT_REBUILD_AT,
        "needs_a_look": notes,
    }


@router.get(f"{PREFIX}/channels")
def studio_list_channels(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    now = _now_ms()
    with store.connect(settings, db=_db()) as conn:
        channels = [_channel_summary(conn, ch, now) for ch in store.list_channels(conn)]
    return {"channels": channels, "count": len(channels), "board": _board_summary(channels)}


@router.post(f"{PREFIX}/import")
def studio_import(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    from projectionist.live_channels.studio_import import import_lineup

    db = _db()
    with store.connect(settings, db=db) as conn:
        report = import_lineup(conn, settings, db=db)
    audit(db, "live_studio.import", actor_id=user.id, imported=len(report["imported"]))
    return {
        "imported": report["imported"],
        "skipped": report["skipped"],
        "built": len(report["built"]),
    }


def _insert_channel(conn, settings: Settings, payload: ChannelIn) -> Tuple[str, int]:
    """Create the channel, its sources and its blocks (``#n`` source refs resolved) in ``conn``."""
    number = payload.number
    if number is None:
        base = int(getattr(getattr(settings, "tunarr", None), "channel_number_base", 100) or 100)
        number = store.next_free_number(conn, base)
    elif store.number_taken(conn, number):
        raise HTTPException(status_code=409, detail=f"Channel {number} is taken.")
    cid = store.insert_channel(
        conn,
        number=number,
        name=payload.name.strip(),
        icon_url=payload.icon_url.strip(),
        enabled=payload.enabled,
        youth_safe=payload.youth_safe,
        rules=_rules_dict(payload.rules),
        look=payload.look,
    )
    ids: List[str] = []
    for index, source in enumerate(payload.sources):
        row = _source_row(cid, source, index)
        ids.append(
            store.insert_source(
                conn, cid, kind=row["kind"], ref=row["ref"], label=row["label"],
                weight=row["weight"], rules=row["rules"], position=index,
            )
        )

    def resolve(ref: str) -> str:
        if ref.startswith("#"):
            try:
                return ids[int(ref[1:])]
            except (ValueError, IndexError):
                raise HTTPException(status_code=400, detail="A block names a source that isn't there.") from None
        raise HTTPException(status_code=400, detail="A new channel's blocks name sources as #0, #1, ….")

    for position, block in enumerate(payload.blocks):
        source_ids = [resolve(ref) for ref in block.source_ids]
        feature = resolve(block.feature_source_id) if block.feature_source_id else ""
        _check_block(conn, cid, block.start_min, block.end_min, source_ids, feature)
        store.insert_block(
            conn, cid, days=block.days, start_min=block.start_min, end_min=block.end_min,
            pattern=block.pattern, source_ids=source_ids, position=position,
            label=block.label.strip(), feature_source_id=feature,
        )
    return cid, number


@router.post(f"{PREFIX}/channels")
def studio_create_channel(payload: ChannelIn, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        cid, number = _insert_channel(conn, settings, payload)
    audit(db, "live_studio.channel_create", actor_id=user.id, target_id=cid)
    job = _rebuild_later(settings, cid)
    return {"id": cid, "number": number, "job": job}


class DraftIn(BaseModel):
    sentence: str = Field(min_length=3, max_length=2000)


def build_draft(settings: Settings, db: Any, *, user_id: str, sentence: str) -> Dict[str, Any]:
    """Draft a channel from a sentence and preview its first day. Raises DraftError; saves nothing.

    Shared by the Studio's draft route and the Curator's ``draft_live_channel`` tool. The result is
    kept for an hour under ``id`` so a chat link can open the same draft in the Studio.
    """
    from projectionist.live_channels.studio_draft import (
        DraftError,
        build_catalogue,
        draft_channel,
        household_llm,
        remember,
    )

    catalogue = build_catalogue(settings, db, owner_user_id=user_id)
    result = draft_channel(sentence, catalogue, household_llm(settings, db, user_id=user_id))
    draft = result["draft"]
    try:
        channel = ChannelIn(
            name=draft["name"],
            enabled=False,
            youth_safe=draft["youth_safe"],
            rules=Rules(**{**draft["rules"], "intent": sentence.strip()[:500].strip()}),
            look={"summary": draft["summary"]} if draft["summary"] else {},
            sources=[SourceIn(**s) for s in draft["sources"]],
            blocks=[BlockIn(**b) for b in draft["blocks"]],
        )
    except ValidationError as error:
        logger.warning("live studio draft didn't fit a channel: %s", error)
        raise DraftError("The curator's channel didn't fit Live Studio. Try a simpler description.") from error
    response = {
        "sentence": sentence.strip(),
        "channel": channel.model_dump(exclude_none=True),
        "summary": draft["summary"],
        "warnings": result["warnings"],
        "source": result["source"],
        "airings": _preview_new_channel(channel, settings, db),
    }
    response["id"] = remember(user_id, response)
    return response


@router.post(f"{PREFIX}/draft")
def studio_draft(payload: DraftIn, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """The Curator drafts a channel from one sentence. Nothing is saved: the owner accepts or tweaks it."""
    settings = _require_enabled()
    db = _db()
    from projectionist.live_channels.studio_draft import DraftError

    try:
        response = build_draft(settings, db, user_id=str(user.id), sentence=payload.sentence)
    except DraftError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    audit(db, "live_studio.draft", actor_id=user.id, source=response["source"])
    return response


@router.get(f"{PREFIX}/draft/{{draft_id}}")
def studio_get_draft(draft_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """A draft the Curator made in chat, for the Studio to show (an hour, then it's gone)."""
    _require_enabled()
    from projectionist.live_channels.studio_draft import recall

    found = recall(str(user.id), draft_id)
    if found is None:
        raise HTTPException(status_code=404, detail="That draft has expired. Ask the curator again.")
    return found


def _preview_new_channel(channel: ChannelIn, settings: Settings, db: Any, hours: int = 24) -> List[Dict[str, Any]]:
    """Insert the draft inside a savepoint, plan its first ``hours``, roll it all back."""
    now = _now_ms()
    with store.connect(settings, db=db) as conn:
        conn.execute("SAVEPOINT studio_draft")
        try:
            cid, _number = _insert_channel(conn, settings, channel.model_copy(update={"number": None}))
            airings = preview(conn, cid, settings=settings, db=db, now_ms=now, hours=hours) or []
            return [public_airing(a) for a in airings]
        finally:
            conn.execute("ROLLBACK TO studio_draft")
            conn.execute("RELEASE studio_draft")


@router.get(f"{PREFIX}/channels/{{channel_id}}")
def studio_get_channel(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        channel = _channel_or_404(conn, channel_id)
        summary = _channel_summary(conn, channel, _now_ms())
        sources = store.list_sources(conn, channel_id)
        blocks = store.list_blocks(conn, channel_id)
        specials = store.list_specials(conn, channel_id)
    sources = [_with_stats(settings, db, channel, source) for source in sources]
    return {**summary, "sources": sources, "blocks": blocks, "specials": specials}


def _public_source_rules(rules: Dict[str, Any]) -> Dict[str, Any]:
    """Hide the imported cycle snapshot (it can be long); keep everything an owner edits."""
    out = {k: v for k, v in rules.items() if k not in {"sequence", "snapshot"}}
    if rules.get("sequence"):
        out["imported_order"] = True
    return out


def _match_stats(settings: Settings, db: Any, channel: Dict[str, Any], source: Dict[str, Any]) -> Dict[str, Any]:
    """How much a source can air: titles, total minutes and a few examples."""
    try:
        pool = resolve_source_pool(
            source,
            settings=settings,
            db=db,
            channel_name=str(channel.get("name") or ""),
            youth_safe=bool(channel.get("youth_safe")),
        )
    except Exception:  # noqa: BLE001 - a count never breaks the page
        logger.exception("Live Studio match count failed for source %s", source.get("id"))
        pool = []
    minutes = sum(int(p.get("duration_ms") or 0) for p in pool) // 60000
    sample = []
    for program in pool[:5]:
        show = str(program.get("show_title") or "")
        sample.append(
            {
                "title": str(program.get("title") or ""),
                "show_title": show,
                "season": program.get("season"),
                "episode": program.get("episode"),
                "year": program.get("year"),
            }
        )
    return {"match_count": len(pool), "match_minutes": int(minutes), "sample": sample}


def _with_stats(settings: Settings, db: Any, channel: Dict[str, Any], source: Dict[str, Any]) -> Dict[str, Any]:
    stats = _match_stats(settings, db, channel, source)
    source["match_count"] = stats["match_count"]
    source["match_minutes"] = stats["match_minutes"]
    source["rules"] = _public_source_rules(source["rules"])
    return source


@router.patch(f"{PREFIX}/channels/{{channel_id}}")
def studio_patch_channel(channel_id: str, payload: ChannelPatch, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    fields: Dict[str, Any] = {}
    with store.connect(settings, db=db) as conn:
        channel = _channel_or_404(conn, channel_id)
        sent = payload.model_fields_set
        if "number" in sent and payload.number is not None:
            if store.number_taken(conn, payload.number, except_id=channel_id):
                raise HTTPException(status_code=409, detail=f"Channel {payload.number} is taken.")
            fields["number"] = payload.number
        for key in ("name", "icon_url", "enabled", "youth_safe"):
            if key in sent and getattr(payload, key) is not None:
                value = getattr(payload, key)
                fields[key] = value.strip() if isinstance(value, str) else value
        if "rules" in sent and payload.rules is not None:
            merged = {**channel["rules"], **_rules_dict(payload.rules)}
            # A rule sent as null goes back to its default (e.g. pad_max_ms for "Start on the quarter hour").
            for key in payload.rules.model_fields_set:
                if getattr(payload.rules, key) is None:
                    merged.pop(key, None)
            fields["rules"] = merged
        if "look" in sent and payload.look is not None:
            fields["look"] = {**channel["look"], **payload.look}
        store.update_channel(conn, channel_id, fields)
    audit(db, "live_studio.channel_update", actor_id=user.id, target_id=channel_id, fields=sorted(fields))
    job = None
    if {"rules", "youth_safe", "enabled"} & set(fields):
        job = _rebuild_later(settings, channel_id)
    return {"ok": True, "job": job}


class RulesPut(Rules):
    pass


@router.put(f"{PREFIX}/channels/{{channel_id}}/rules")
def studio_put_rules(channel_id: str, payload: RulesPut, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        channel = _channel_or_404(conn, channel_id)
        keep = {k: v for k, v in channel["rules"].items() if k == "imported_from"}
        store.update_channel(conn, channel_id, {"rules": {**keep, **_rules_dict(payload)}})
    audit(db, "live_studio.rules_update", actor_id=user.id, target_id=channel_id)
    return {"ok": True, "job": _rebuild_later(settings, channel_id)}


@router.delete(f"{PREFIX}/channels/{{channel_id}}")
def studio_delete_channel(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    if get_jobs().busy(channel_id):
        raise HTTPException(status_code=409, detail="That channel is rebuilding; try again in a moment.")
    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
        store.delete_channel(conn, channel_id)
    audit(db, "live_studio.channel_delete", actor_id=user.id, target_id=channel_id)
    return {"ok": True}


class ReorderPayload(BaseModel):
    ids: List[str] = Field(min_length=1, max_length=500)
    renumber: bool = False
    start_number: Optional[int] = Field(default=None, ge=1, le=9999)


@router.post(f"{PREFIX}/channels/reorder")
def studio_reorder(payload: ReorderPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        channels = {c["id"]: c for c in store.list_channels(conn)}
        if set(payload.ids) != set(channels) or len(payload.ids) != len(channels):
            raise HTTPException(status_code=400, detail="Send every channel exactly once.")
        # Renumber: with ``start_number``, count up from it; without, the channels keep
        # today's numbers as slots and take them in the new order (the Board's drag).
        if payload.start_number is not None:
            numbers = [payload.start_number + i for i in range(len(payload.ids))]
        else:
            numbers = sorted(int(c["number"]) for c in channels.values())
        if payload.renumber:
            if numbers and numbers[-1] > 9999:
                raise HTTPException(status_code=400, detail="Those numbers run past 9999.")
            # Two steps so the UNIQUE number never collides mid-way.
            for index, cid in enumerate(payload.ids):
                conn.execute("UPDATE live_channels SET number = ? WHERE id = ?", (-(index + 1), cid))
        for index, cid in enumerate(payload.ids):
            fields: Dict[str, Any] = {"sort_order": index}
            if payload.renumber:
                fields["number"] = numbers[index]
            store.update_channel(conn, cid, fields)
    audit(db, "live_studio.reorder", actor_id=user.id, renumber=payload.renumber)
    return {"ok": True}


@router.post(f"{PREFIX}/channels/{{channel_id}}/duplicate")
def studio_duplicate(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        channel = _channel_or_404(conn, channel_id)
        number = store.next_free_number(conn, int(channel["number"] or 100))
        cid = store.insert_channel(
            conn,
            number=number,
            name=f"{channel['name']} copy"[:60],
            icon_url=channel.get("icon_url") or "",
            enabled=False,
            youth_safe=bool(channel.get("youth_safe")),
            rules={k: v for k, v in channel["rules"].items() if k != "imported_from"},
            look=channel["look"],
        )
        mapping: Dict[str, str] = {}
        for source in store.list_sources(conn, channel_id):
            mapping[source["id"]] = store.insert_source(
                conn, cid, kind=source["kind"], ref=source["ref"], label=source["label"],
                weight=source["weight"], rules=source["rules"], position=source["position"],
            )
        for block in store.list_blocks(conn, channel_id):
            store.insert_block(
                conn, cid, days=block["days"], start_min=block["start_min"], end_min=block["end_min"],
                pattern=block["pattern"], source_ids=[mapping[s] for s in block["source_ids"] if s in mapping],
                position=block["position"], label=block.get("label") or "",
                feature_source_id=mapping.get(block.get("feature_source_id") or "", ""),
            )
    audit(db, "live_studio.channel_duplicate", actor_id=user.id, target_id=cid, from_id=channel_id)
    return {"id": cid, "number": number, "enabled": False, "job": _rebuild_later(settings, cid)}


@router.post(f"{PREFIX}/channels/{{channel_id}}/rebuild")
def studio_rebuild(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
    try:
        job = get_jobs().start(channel_id, lambda: rebuild_channel(db, settings, channel_id), kind="rebuild")
    except ChannelBusy:
        raise HTTPException(status_code=409, detail="That channel is already rebuilding.") from None
    audit(db, "live_studio.rebuild", actor_id=user.id, target_id=channel_id)
    return {"job": job}


@router.post(f"{PREFIX}/rebuild-all")
def studio_rebuild_all(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        ids = [c["id"] for c in store.list_channels(conn, enabled_only=True)]
    started: List[str] = []
    busy: List[str] = []
    for cid in ids:
        try:
            get_jobs().start(cid, lambda cid=cid: rebuild_channel(db, settings, cid), kind="rebuild")
            started.append(cid)
        except ChannelBusy:
            busy.append(cid)
    audit(db, "live_studio.rebuild_all", actor_id=user.id, started=len(started))
    return {"started": started, "busy": busy}


@router.get(f"{PREFIX}/channels/{{channel_id}}/job")
def studio_job(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    _require_enabled()
    return get_jobs().status(channel_id)


# ── Sources ────────────────────────────────────────────────────────────────


@router.get(f"{PREFIX}/channels/{{channel_id}}/sources")
def studio_list_sources(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        channel = _channel_or_404(conn, channel_id)
        sources = store.list_sources(conn, channel_id)
    return {"sources": [_with_stats(settings, db, channel, source) for source in sources]}


@router.post(f"{PREFIX}/channels/{{channel_id}}/sources")
def studio_add_source(channel_id: str, payload: SourceIn, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        channel = _channel_or_404(conn, channel_id)
        row = _source_row(channel_id, payload, 0)
        sid = store.insert_source(
            conn, channel_id, kind=row["kind"], ref=row["ref"], label=row["label"],
            weight=row["weight"], rules=row["rules"],
        )
    audit(db, "live_studio.source_add", actor_id=user.id, target_id=channel_id, kind=payload.kind)
    stats = _match_stats(settings, db, channel, row)
    return {
        "id": sid,
        "match_count": stats["match_count"],
        "match_minutes": stats["match_minutes"],
        "job": _rebuild_later(settings, channel_id),
    }


@router.post(f"{PREFIX}/channels/{{channel_id}}/sources/probe")
def studio_probe_source(channel_id: str, payload: SourceIn, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Live match count for a source that isn't saved yet (the Add source picker, rule edits)."""
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        channel = _channel_or_404(conn, channel_id)
    return _match_stats(settings, db, channel, _source_row(channel_id, payload, 0))


@router.get(f"{PREFIX}/picker/shows")
def studio_picker_shows(
    q: str = Query(default="", max_length=120),
    genre: str = Query(default="", max_length=60),
    limit: int = Query(default=60, ge=1, le=200),
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Shows in the library for the Add source picker: seasons, episodes and hours."""
    settings = _require_enabled()
    from projectionist.live_channels.curator_channel import _library_connection

    shows: List[Dict[str, Any]] = []
    genres: Dict[str, int] = {}
    with _library_connection(settings, db=_db()) as conn:
        if conn is None:
            return {"shows": [], "genres": []}
        cols = {row[1] for row in conn.execute("PRAGMA table_info(library_items)").fetchall()}
        has_genres = "genres" in cols
        rows = conn.execute(
            f"""
            SELECT i.id, i.rating_key, i.title, i.year, {"i.genres" if has_genres else "''"} AS genres,
                   COUNT(e.id) AS episodes,
                   COUNT(DISTINCT CASE WHEN e.season_number > 0 THEN e.season_number END) AS seasons,
                   GROUP_CONCAT(DISTINCT e.season_number) AS season_list,
                   COALESCE(SUM(COALESCE(e.duration_ms, e.runtime_minutes * 60000, 0)), 0) AS total_ms
            FROM library_items i
            LEFT JOIN library_episodes e ON e.show_item_id = i.id
            WHERE i.media_type = 'show' AND i.rating_key IS NOT NULL AND i.rating_key != ''
            GROUP BY i.id
            ORDER BY i.title COLLATE NOCASE
            """
        ).fetchall()
    needle = q.strip().casefold()
    wanted = genre.strip().casefold()
    for row in rows:
        raw = str(row["genres"] or "")
        names = [g.strip() for g in raw.replace("|", ",").split(",") if g.strip()]
        for name in names:
            genres[name] = genres.get(name, 0) + 1
        if needle and needle not in str(row["title"] or "").casefold():
            continue
        if wanted and wanted not in {n.casefold() for n in names}:
            continue
        if len(shows) >= limit:
            continue
        seasons = sorted({int(x) for x in str(row["season_list"] or "").split(",") if x.strip().lstrip("-").isdigit()})
        shows.append(
            {
                "rating_key": str(row["rating_key"]),
                "title": str(row["title"] or ""),
                "year": row["year"],
                "genres": names,
                "season_count": int(row["seasons"] or 0),
                "seasons": [n for n in seasons if n > 0],
                "has_specials": 0 in seasons,
                "episode_count": int(row["episodes"] or 0),
                "minutes": int(row["total_ms"] or 0) // 60000,
            }
        )
    top = sorted(genres.items(), key=lambda kv: (-kv[1], kv[0].casefold()))[:12]
    return {"shows": shows, "genres": [name for name, _ in top]}


@router.get(f"{PREFIX}/picker/titles")
def studio_picker_titles(
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=12, ge=1, le=40),
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Movies whose title matches ``q`` (a special's one title)."""
    settings = _require_enabled()
    if len(q.strip()) < 2:
        return {"titles": []}
    from projectionist.live_channels.programme import _library_title_matches

    titles = [
        {
            "rating_key": str(p["plex_rating_key"]),
            "title": p.get("title") or "",
            "year": p.get("year"),
            "duration_ms": int(p.get("duration_ms") or 0),
            "content_rating": p.get("content_rating") or "",
        }
        for p in _library_title_matches(settings, _db(), q.strip(), limit)
    ]
    return {"titles": titles}


@router.patch(f"{PREFIX}/channels/{{channel_id}}/sources/{{source_id}}")
def studio_patch_source(
    channel_id: str, source_id: str, payload: SourcePatch, user=Depends(require_role("owner"))
) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
        source = store.get_source(conn, channel_id, source_id)
        if source is None:
            raise HTTPException(status_code=404, detail="No such source.")
        fields: Dict[str, Any] = {}
        sent = payload.model_fields_set
        for key in ("ref", "label", "position"):
            if key in sent and getattr(payload, key) is not None:
                fields[key] = getattr(payload, key)
        if "weight" in sent and payload.weight is not None:
            fields["weight"] = _weight(payload.weight)
        if "rules" in sent and payload.rules is not None:
            fields["rules"] = _validate_rules({**source["rules"], **payload.rules})
        store.update_source(conn, channel_id, source_id, fields)
    audit(db, "live_studio.source_update", actor_id=user.id, target_id=channel_id, fields=sorted(fields))
    return {"ok": True, "job": _rebuild_later(settings, channel_id)}


@router.delete(f"{PREFIX}/channels/{{channel_id}}/sources/{{source_id}}")
def studio_delete_source(channel_id: str, source_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
        if store.get_source(conn, channel_id, source_id) is None:
            raise HTTPException(status_code=404, detail="No such source.")
        store.delete_source(conn, channel_id, source_id)
        for block in store.list_blocks(conn, channel_id):
            if source_id in block["source_ids"]:
                store.update_block(
                    conn, channel_id, block["id"], {"source_ids": [s for s in block["source_ids"] if s != source_id]}
                )
    audit(db, "live_studio.source_delete", actor_id=user.id, target_id=channel_id)
    return {"ok": True, "job": _rebuild_later(settings, channel_id)}


# ── Blocks ─────────────────────────────────────────────────────────────────


@router.get(f"{PREFIX}/channels/{{channel_id}}/blocks")
def studio_list_blocks(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    with store.connect(settings, db=_db()) as conn:
        _channel_or_404(conn, channel_id)
        return {"blocks": store.list_blocks(conn, channel_id)}


@router.post(f"{PREFIX}/channels/{{channel_id}}/blocks")
def studio_add_block(channel_id: str, payload: BlockIn, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
        _check_block(
            conn, channel_id, payload.start_min, payload.end_min, payload.source_ids, payload.feature_source_id
        )
        bid = store.insert_block(
            conn, channel_id, days=payload.days, start_min=payload.start_min, end_min=payload.end_min,
            pattern=payload.pattern, source_ids=payload.source_ids, position=payload.position,
            label=payload.label.strip(), feature_source_id=payload.feature_source_id,
        )
    audit(db, "live_studio.block_add", actor_id=user.id, target_id=channel_id)
    return {"id": bid, "job": _rebuild_later(settings, channel_id)}


@router.patch(f"{PREFIX}/channels/{{channel_id}}/blocks/{{block_id}}")
def studio_patch_block(
    channel_id: str, block_id: str, payload: BlockPatch, user=Depends(require_role("owner"))
) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
        block = next((b for b in store.list_blocks(conn, channel_id) if b["id"] == block_id), None)
        if block is None:
            raise HTTPException(status_code=404, detail="No such block.")
        fields = {k: v for k, v in payload.model_dump().items() if k in payload.model_fields_set and v is not None}
        if "label" in fields:
            fields["label"] = str(fields["label"]).strip()
        merged = {**block, **fields}
        _check_block(
            conn, channel_id, int(merged["start_min"]), int(merged["end_min"]), list(merged["source_ids"]),
            str(merged.get("feature_source_id") or ""),
        )
        store.update_block(conn, channel_id, block_id, fields)
    audit(db, "live_studio.block_update", actor_id=user.id, target_id=channel_id)
    return {"ok": True, "job": _rebuild_later(settings, channel_id)}


@router.delete(f"{PREFIX}/channels/{{channel_id}}/blocks/{{block_id}}")
def studio_delete_block(channel_id: str, block_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
        store.delete_block(conn, channel_id, block_id)
    audit(db, "live_studio.block_delete", actor_id=user.id, target_id=channel_id)
    return {"ok": True, "job": _rebuild_later(settings, channel_id)}


# ── Curator: restock (phase 3) ─────────────────────────────────────────────


def _suggestion_out(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    return {
        "id": row["id"],
        "kind": row["kind"],
        "status": row["status"],
        "created_at": row["created_at"],
        **(row.get("payload") or {}),
    }


@router.get(f"{PREFIX}/channels/{{channel_id}}/curator")
def studio_curator_state(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """The channel's restock mode, whether it runs thin, and the Curator's latest restock."""
    del user
    settings = _require_enabled()
    from projectionist.live_channels import studio_curator as cur

    with store.connect(settings, db=_db()) as conn:
        channel = _channel_or_404(conn, channel_id)
        latest = cur.latest_suggestion(conn, channel_id, "restock")
        tuneup = cur.latest_suggestion(conn, channel_id, "tuneup")
        reason = cur.needs_restock(cur._health(conn, channel, _now_ms()))
        week = cur.week_watch_stats(conn, channel_id, now_ms=_now_ms())
    return {
        "restock_mode": cur.restock_mode(channel),
        "runs_thin": reason,
        "restock": _suggestion_out(latest),
        "tuneup": _suggestion_out(tuneup),
        "week": {"aired": week["aired"], "watched": week["watched"]},
    }


@router.post(f"{PREFIX}/channels/{{channel_id}}/restock")
def studio_restock_now(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Ask the Curator for restock picks now (a suggestion; nothing is added until applied)."""
    settings = _require_enabled()
    db = _db()
    from projectionist.live_channels.studio_curator import run_restock

    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
    if get_jobs().status(channel_id).get("state") == "running":
        raise HTTPException(status_code=409, detail="That channel is rebuilding; try again in a moment.")
    made = run_restock(settings, db, channel_id, force=True)
    audit(db, "live_studio.restock_ask", actor_id=user.id, target_id=channel_id)
    if made is None:
        return {"restock": None, "message": "The library has nothing new that fits this channel."}
    return {"restock": made}


class SuggestionApply(BaseModel):
    rating_keys: Optional[List[str]] = Field(default=None, max_length=50)


def _suggestion_or_404(conn, suggestion_id: str) -> Dict[str, Any]:
    from projectionist.live_channels.studio_curator import get_suggestion

    row = get_suggestion(conn, suggestion_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such suggestion.")
    return row


@router.post(f"{PREFIX}/suggestions/{{suggestion_id}}/apply")
def studio_apply_suggestion(
    suggestion_id: str, payload: SuggestionApply, user=Depends(require_role("owner"))
) -> Dict[str, Any]:
    """Apply a suggestion: restock picks (all, or the ones chosen) or a tune-up's weight changes."""
    settings = _require_enabled()
    db = _db()
    from projectionist.live_channels.studio_curator import apply_restock, apply_tuneup, resolve_suggestion

    out: Dict[str, Any] = {"ok": True, "added": 0, "changed": 0}
    with store.connect(settings, db=db) as conn:
        row = _suggestion_or_404(conn, suggestion_id)
        if row["status"] != "pending":
            raise HTTPException(status_code=409, detail="That suggestion was already handled.")
        channel_id = row["channel_id"]
        body = row.get("payload") or {}
        if row["kind"] == "tuneup":
            out["changed"] = apply_tuneup(conn, channel_id, body.get("changes") or [])
        else:
            picks = [p["rating_key"] for p in body.get("picks") or []]
            wanted = picks if payload.rating_keys is None else [k for k in picks if k in set(payload.rating_keys)]
            if not wanted:
                raise HTTPException(status_code=400, detail="Pick at least one title.")
            out["source_id"] = apply_restock(conn, channel_id, wanted)
            out["added"] = len(wanted)
        resolve_suggestion(conn, suggestion_id, "applied")
    audit(
        db, f"live_studio.{row['kind']}_apply", actor_id=user.id, target_id=channel_id,
        count=out["added"] or out["changed"],
    )
    return {**out, "job": _rebuild_later(settings, channel_id)}


@router.post(f"{PREFIX}/suggestions/{{suggestion_id}}/dismiss")
def studio_dismiss_suggestion(suggestion_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    from projectionist.live_channels.studio_curator import resolve_suggestion

    with store.connect(settings, db=db) as conn:
        row = _suggestion_or_404(conn, suggestion_id)
        if row["status"] == "pending":
            resolve_suggestion(conn, suggestion_id, "dismissed")
    audit(db, "live_studio.suggestion_dismiss", actor_id=user.id, target_id=row["channel_id"])
    return {"ok": True}


# ── Look & health ──────────────────────────────────────────────────────────


def _data_dir() -> Path:
    if DATA_DIR is None:
        raise RuntimeError("live_studio routes not registered")
    return Path(DATA_DIR)


def _seerr_ready(settings: Settings) -> bool:
    return bool(settings.features.seerr_enabled and settings.seerr.url and settings.seerr.api_key)


@router.get(f"{PREFIX}/channels/{{channel_id}}/look-health")
def studio_look_health(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """What the Look & health tab needs beyond the channel: missing list titles and filler folders."""
    settings = _require_enabled()
    db = _db()
    from projectionist.live_channels.curator_channel import _library_connection

    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
        sources = store.list_sources(conn, channel_id)
    with _library_connection(settings, db=db) as lib:
        missing = missing_titles(lib, sources)
    for item in missing:
        owner = item.pop("list_owner_id")
        item["can_remove"] = owner is None or owner == user.id
    return {
        "missing": missing,
        "seerr": _seerr_ready(settings),
        "filler": filler_folders(settings, _data_dir()),
    }


@router.get(f"{PREFIX}/channels/{{channel_id}}/insights")
def studio_insights(
    channel_id: str,
    days: int = Query(default=30, ge=1, le=90),
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Who watches this channel, when, and where they leave (Look & health → Viewing)."""
    del user
    settings = _require_enabled()
    from projectionist.live_channels.studio_insights import channel_insights

    with store.connect(settings, db=_db()) as conn:
        _channel_or_404(conn, channel_id)
        return channel_insights(conn, channel_id, days=days)


class MissingIn(BaseModel):
    item_ids: List[str] = Field(min_length=1, max_length=200)


def _missing_for(channel_id: str, item_ids: List[str], settings: Settings, db: Any) -> List[Dict[str, Any]]:
    from projectionist.live_channels.curator_channel import _library_connection

    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
        sources = store.list_sources(conn, channel_id)
    with _library_connection(settings, db=db) as lib:
        missing = missing_titles(lib, sources)
    wanted = set(item_ids)
    return [m for m in missing if m["item_id"] in wanted]


@router.post(f"{PREFIX}/channels/{{channel_id}}/missing/request")
def studio_request_missing(channel_id: str, payload: MissingIn, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Ask Seerr for the channel's missing list titles (those with a TMDB id)."""
    settings = _require_enabled()
    if not _seerr_ready(settings):
        raise HTTPException(status_code=400, detail="Seerr isn't connected.")
    from projectionist.connectors.seerr import SeerrClient

    db = _db()
    client = SeerrClient(settings.seerr.url, settings.seerr.api_key)
    requested, failed = [], []
    for item in _missing_for(channel_id, payload.item_ids, settings, db):
        if item.get("tmdb_id") is None:
            failed.append(item["item_id"])
            continue
        show = item["media_type"] == "show"
        try:
            client.create_request("show" if show else "movie", int(item["tmdb_id"]), seasons="all" if show else None)
            requested.append(item["item_id"])
        except Exception:  # noqa: BLE001 - one failed request shouldn't stop the rest
            failed.append(item["item_id"])
    audit(db, "live_studio.missing_request", actor_id=user.id, target_id=channel_id, count=len(requested))
    return {"requested": requested, "failed": failed}


@router.post(f"{PREFIX}/channels/{{channel_id}}/missing/remove")
def studio_remove_missing(channel_id: str, payload: MissingIn, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Take missing titles off the owner's own lists (never someone else's)."""
    settings = _require_enabled()
    db = _db()
    removed = []
    for item in _missing_for(channel_id, payload.item_ids, settings, db):
        owner = item.get("list_owner_id")
        if owner is not None and owner != user.id:
            continue
        if db.delete_curated_list_item(item["list_id"], item["item_id"], user_id=owner):
            removed.append(item["item_id"])
    audit(db, "live_studio.missing_remove", actor_id=user.id, target_id=channel_id, count=len(removed))
    return {"removed": removed, "job": _rebuild_later(settings, channel_id) if removed else None}


@router.post(f"{PREFIX}/channels/{{channel_id}}/logo")
async def studio_upload_logo(
    channel_id: str, file: UploadFile = File(...), user=Depends(require_role("owner"))
) -> Dict[str, Any]:
    """A square logo (PNG, JPEG, GIF or WebP, up to 512 KB); the auto logo stays as the fallback."""
    settings = _require_enabled()
    db = _db()
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    with store.connect(settings, db=db) as conn:
        channel = _channel_or_404(conn, channel_id)
        try:
            name = save_logo(_data_dir(), channel_id, data)
        except LogoError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        icon_url = f"/api/live-studio/logos/{channel_id}?v={name.split('-')[-1].split('.')[0]}"
        store.update_channel(
            conn, channel_id, {"icon_url": icon_url, "look": {**channel["look"], "logo_file": name}}
        )
    audit(db, "live_studio.logo_upload", actor_id=user.id, target_id=channel_id)
    return {"ok": True, "icon_url": icon_url}


@router.delete(f"{PREFIX}/channels/{{channel_id}}/logo")
def studio_delete_logo(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Back to the auto logo."""
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        channel = _channel_or_404(conn, channel_id)
        look = {k: v for k, v in channel["look"].items() if k != "logo_file"}
        store.update_channel(conn, channel_id, {"icon_url": "", "look": look})
    audit(db, "live_studio.logo_delete", actor_id=user.id, target_id=channel_id)
    return {"ok": True}


@router.get("/api/live-studio/channels/{channel_id}/airings/{airing_id}/why")
def studio_airing_why(channel_id: str, airing_id: str, user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    """Why an airing is on, expanded by the Curator ("Airing because …"), for anyone who can see it."""
    settings = _require_enabled()
    db = _db()
    from projectionist.live_channels.studio_curator import explain_airing
    from projectionist.live_channels.studio_draft import household_llm
    from projectionist.youth.rating_gate import content_rating_allowed, resolve_youth_max_rating, youth_gate_active

    with store.connect(settings, db=db) as conn:
        channel = store.get_channel(conn, channel_id)
        airing = store.get_airing(conn, channel_id, airing_id) if channel else None
        if channel is None or airing is None or not channel.get("enabled") or not can_watch(channel, user):
            raise HTTPException(status_code=404, detail="That airing isn't in the guide.")
        if youth_gate_active(user):
            ceiling = resolve_youth_max_rating(settings)
            if not channel.get("youth_safe") or not content_rating_allowed(
                airing.get("content_rating"), max_rating=ceiling
            ):
                raise HTTPException(status_code=404, detail="That airing isn't in the guide.")
        block = next((b for b in store.list_blocks(conn, channel_id) if b["id"] == airing.get("block_id")), None)
        source = (
            store.get_source(conn, channel_id, str(airing["source_id"]))
            if airing.get("source_id") and not str(airing["source_id"]).startswith("special:")
            else None
        )
    because, by = explain_airing(
        channel,
        airing,
        block_label=str((block or {}).get("label") or ""),
        source_label=str((source or {}).get("label") or ""),
        llm=household_llm(settings, db, user_id=str(getattr(user, "id", "") or "")),
    )
    return {"airing_id": airing_id, "why": airing.get("why") or "", "because": because, "by": by}


@router.get("/api/live-studio/logos/{channel_id}")
def studio_logo(
    channel_id: str,
    size: int = Query(default=256, ge=16, le=1024),
    user=Depends(get_current_user_dep),
) -> FileResponse:
    """The channel's logo for anyone signed in (the guide and the Apple apps show it):
    the uploaded one, else the auto logo rendered to a square PNG (64, 128, 256 or 512 px)."""
    settings = _require_enabled()
    with store.connect(settings, db=_db()) as conn:
        channel = store.get_channel(conn, channel_id) if conn is not None else None
    if channel is None or not can_watch(channel, user):
        raise HTTPException(status_code=404, detail="No logo.")
    headers = {"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"}
    path = logo_path(_data_dir(), str(channel.get("look", {}).get("logo_file") or ""))
    if path is not None:
        kind = sniff(path.read_bytes()[:16])
        return FileResponse(path, media_type=kind[1] if kind else "application/octet-stream", headers=headers)
    try:
        auto = auto_logo_png(_data_dir(), channel, size)
    except (OSError, ImportError) as error:
        logger.warning("Live Studio auto logo could not be drawn: %s", error)
        raise HTTPException(status_code=404, detail="No logo.") from error
    return FileResponse(auto, media_type="image/png", headers=headers)


# ── Programme and airings ──────────────────────────────────────────────────


@router.get(f"{PREFIX}/channels/{{channel_id}}/programme")
def studio_programme(
    channel_id: str,
    start: Optional[int] = Query(default=None, alias="from"),
    end: Optional[int] = Query(default=None, alias="to"),
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    settings = _require_enabled()
    now = _now_ms()
    lo = int(start) if start is not None else now
    hi = int(end) if end is not None else lo + DAY_MS
    if hi <= lo or hi - lo > 15 * DAY_MS:
        raise HTTPException(status_code=400, detail="Ask for up to 15 days at a time.")
    with store.connect(settings, db=_db()) as conn:
        _channel_or_404(conn, channel_id)
        airings = [public_airing(a) for a in store.airings_between(conn, channel_id, lo, hi)]
    # Airings starting before this stay as people already saw them in the guide.
    return {"from": lo, "to": hi, "airings": airings, "locked_until_ms": now + FREEZE_MS}


@router.get(f"{PREFIX}/channels/{{channel_id}}/airings/{{airing_id}}/swap-options")
def studio_swap_options(
    channel_id: str,
    airing_id: str,
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=12, ge=1, le=40),
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """What could take this airing's slot: same source first, then any title matching ``q``."""
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
        try:
            return swap_options(conn, channel_id, airing_id, query=q, limit=limit, settings=settings, db=db)
        except AiringError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error


class AiringAction(BaseModel):
    rating_key: str = Field(default="", max_length=64)


@router.post(f"{PREFIX}/channels/{{channel_id}}/airings/{{airing_id}}/{{action}}")
def studio_airing_action(
    channel_id: str,
    airing_id: str,
    action: Literal["pin", "unpin", "skip", "swap", "air-next"],
    payload: Optional[AiringAction] = None,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    jobs = get_jobs()

    def _do() -> Dict[str, Any]:
        with store.connect(settings, db=db) as conn:
            _channel_or_404(conn, channel_id)
            return edit_airing(
                conn, channel_id, airing_id, action.replace("-", "_"),
                rating_key=(payload.rating_key if payload else ""), settings=settings, db=db,
            )

    try:
        result = jobs.run(channel_id, _do, kind=action)
    except ChannelBusy:
        raise HTTPException(status_code=409, detail="That channel is rebuilding; try again in a moment.") from None
    except AiringError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit(db, f"live_studio.airing_{action.replace('-', '_')}", actor_id=user.id, target_id=channel_id)
    return result


# ── Specials ───────────────────────────────────────────────────────────────


class SpecialIn(BaseModel):
    kind: Literal["airing", "takeover"]
    starts_at_ms: int = Field(ge=0)
    ends_at_ms: Optional[int] = Field(default=None, ge=0)
    notify: bool = False
    rating_key: str = Field(default="", max_length=64)
    title: str = Field(default="", max_length=120)
    why: str = Field(default="", max_length=200)
    pattern: Literal["mix", "marathon", "pairs", "feature"] = "mix"
    source_ids: List[str] = Field(default_factory=list, max_length=50)


class SpecialPatch(BaseModel):
    notify: Optional[bool] = None
    title: Optional[str] = Field(default=None, max_length=120)
    why: Optional[str] = Field(default=None, max_length=200)


def _special_payload(payload: SpecialIn) -> Dict[str, Any]:
    if payload.kind == "airing":
        return {"rating_key": payload.rating_key.strip(), "title": payload.title, "why": payload.why}
    return {"title": payload.title, "pattern": payload.pattern, "source_ids": payload.source_ids}


@router.get(f"{PREFIX}/channels/{{channel_id}}/specials")
def studio_list_specials(channel_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    with store.connect(settings, db=_db()) as conn:
        _channel_or_404(conn, channel_id)
        return {"specials": store.list_specials(conn, channel_id)}


@router.post(f"{PREFIX}/channels/{{channel_id}}/specials")
def studio_add_special(channel_id: str, payload: SpecialIn, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    now = _now_ms()
    if payload.starts_at_ms < now - HOUR_MS:
        raise HTTPException(status_code=400, detail="A special can't start in the past.")

    def _do() -> Dict[str, Any]:
        with store.connect(settings, db=db) as conn:
            _channel_or_404(conn, channel_id)
            if payload.kind == "takeover":
                _check_block(conn, channel_id, 0, 1, payload.source_ids)
            return add_special(
                conn, channel_id, kind=payload.kind, starts_at_ms=payload.starts_at_ms,
                ends_at_ms=payload.ends_at_ms, payload=_special_payload(payload), notify=payload.notify,
                settings=settings, db=db, now_ms=now,
            )

    try:
        result = get_jobs().run(channel_id, _do, kind="special")
    except ChannelBusy:
        raise HTTPException(status_code=409, detail="That channel is rebuilding; try again in a moment.") from None
    except AiringError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit(db, "live_studio.special_add", actor_id=user.id, target_id=channel_id, kind=payload.kind)
    if payload.notify:
        result = {**result, "notified": _notify_special(settings, db, channel_id, result.get("id"), user)}
    return result


@router.patch(f"{PREFIX}/channels/{{channel_id}}/specials/{{special_id}}")
def studio_patch_special(
    channel_id: str, special_id: str, payload: SpecialPatch, user=Depends(require_role("owner"))
) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    with store.connect(settings, db=db) as conn:
        special = store.get_special(conn, channel_id, special_id)
        if special is None:
            raise HTTPException(status_code=404, detail="No such special.")
        fields: Dict[str, Any] = {}
        newly_notify = bool(payload.notify) and not special.get("notify")
        if payload.notify is not None:
            fields["notify"] = payload.notify
        body = dict(special["payload"])
        for key in ("title", "why"):
            value = getattr(payload, key)
            if value is not None:
                body[key] = value
        fields["payload"] = body
        store.update_special(conn, channel_id, special_id, fields)
        if special["kind"] == "airing" and payload.why is not None:
            conn.execute(
                "UPDATE live_airings SET why = ? WHERE channel_id = ? AND source_id = ?",
                (payload.why, channel_id, f"special:{special_id}"),
            )
    audit(db, "live_studio.special_update", actor_id=user.id, target_id=channel_id)
    notified = 0
    if newly_notify and int(special["starts_at_ms"]) > _now_ms():
        notified = _notify_special(settings, db, channel_id, special_id, user)
    return {"ok": True, "notified": notified}


def _notify_special(settings: Settings, db: Any, channel_id: str, special_id: Any, user: Any) -> int:
    """Tell the household about a special (members who can see the channel); failures only log."""
    from projectionist.live_channels.studio_curator import notify_special

    if not special_id:
        return 0
    try:
        with store.connect(settings, db=db) as conn:
            channel = store.get_channel(conn, channel_id)
            special = store.get_special(conn, channel_id, str(special_id))
            airing = conn.execute(
                "SELECT content_rating FROM live_airings WHERE channel_id = ? AND source_id = ? LIMIT 1",
                (channel_id, f"special:{special_id}"),
            ).fetchone()
        if channel is None or special is None:
            return 0
        return notify_special(
            db, settings, channel, special, sender_id=str(getattr(user, "id", "") or ""),
            content_rating=str(airing["content_rating"] or "") if airing is not None else "",
        )
    except Exception:  # noqa: BLE001 - the special is saved; the bell card is best effort
        logger.warning("live studio: telling the household about a special failed", exc_info=True)
        return 0


@router.delete(f"{PREFIX}/channels/{{channel_id}}/specials/{{special_id}}")
def studio_delete_special(channel_id: str, special_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    now = _now_ms()

    def _do() -> Dict[str, Any]:
        with store.connect(settings, db=db) as conn:
            special = store.get_special(conn, channel_id, special_id)
            if special is None:
                raise HTTPException(status_code=404, detail="No such special.")
            store.delete_special(conn, channel_id, special_id)
            start = max(now, rebuild_from_for(conn, channel_id, int(special["starts_at_ms"])))
            return build_programme(conn, channel_id, settings=settings, db=db, now_ms=now, rebuild_from_ms=start)

    try:
        get_jobs().run(channel_id, _do, kind="special")
    except ChannelBusy:
        raise HTTPException(status_code=409, detail="That channel is rebuilding; try again in a moment.") from None
    audit(db, "live_studio.special_delete", actor_id=user.id, target_id=channel_id)
    return {"ok": True}


# ── Preview and parity ─────────────────────────────────────────────────────


class AiringEditIn(BaseModel):
    airing_id: str = Field(min_length=1, max_length=64)
    action: Literal["pin", "unpin", "skip", "swap", "air-next"]
    rating_key: str = Field(default="", max_length=64)


class PreviewPayload(BaseModel):
    channel: Optional[ChannelPatch] = None
    sources: Optional[List[SourceIn]] = Field(default=None, max_length=50)
    blocks: Optional[List[BlockIn]] = Field(default=None, max_length=100)
    hours: int = Field(default=24, ge=1, le=168)
    # Programme edits not saved yet (the Programme tab's save bar), replayed and rolled back.
    airing_edits: Optional[List[AiringEditIn]] = Field(default=None, max_length=50)
    specials: Optional[List[SpecialIn]] = Field(default=None, max_length=10)


def _preview_programme_edits(channel_id: str, payload: PreviewPayload, settings: Any, db: Any) -> Dict[str, Any]:
    """Apply unsaved airing edits and specials inside a savepoint, read the programme, roll back."""
    if payload.channel is not None or payload.sources is not None or payload.blocks is not None:
        raise HTTPException(status_code=400, detail="Preview programme edits on their own.")
    now = _now_ms()
    end = now + payload.hours * HOUR_MS

    def _do() -> List[Dict[str, Any]]:
        with store.connect(settings, db=db) as conn:
            _channel_or_404(conn, channel_id)
            conn.execute("SAVEPOINT studio_preview")
            try:
                for edit in payload.airing_edits or []:
                    edit_airing(
                        conn, channel_id, edit.airing_id, edit.action.replace("-", "_"),
                        rating_key=edit.rating_key, settings=settings, db=db, now_ms=now,
                    )
                for special in payload.specials or []:
                    add_special(
                        conn, channel_id, kind=special.kind, starts_at_ms=special.starts_at_ms,
                        ends_at_ms=special.ends_at_ms, payload=_special_payload(special), notify=False,
                        settings=settings, db=db, now_ms=now,
                    )
                return [public_airing(a) for a in store.airings_between(conn, channel_id, now, end)]
            finally:
                conn.execute("ROLLBACK TO studio_preview")
                conn.execute("RELEASE studio_preview")

    # Not a job: a preview mustn't replace the channel's last rebuild status. It only waits its turn.
    if get_jobs().status(channel_id).get("state") == "running":
        raise HTTPException(status_code=409, detail="That channel is rebuilding; try again in a moment.")
    try:
        rows = _do()
    except AiringError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"airings": rows, "hours": payload.hours}


@router.post(f"{PREFIX}/channels/{{channel_id}}/preview")
def studio_preview(channel_id: str, payload: PreviewPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    db = _db()
    if payload.airing_edits or payload.specials:
        return _preview_programme_edits(channel_id, payload, settings, db)
    edits: Dict[str, Any] = {}
    if payload.channel is not None:
        patch = {k: v for k, v in payload.channel.model_dump().items() if k in payload.channel.model_fields_set and v is not None}
        if "rules" in patch:
            patch["rules"] = {k: v for k, v in patch["rules"].items() if v is not None}
        edits["channel"] = patch
    if payload.sources is not None:
        edits["sources"] = [_source_row(channel_id, s, i) for i, s in enumerate(payload.sources)]
    if payload.blocks is not None:
        if payload.sources is not None:
            known = {f"draft-{i}" for i in range(len(payload.sources))}
        else:
            known = None
        blocks = []
        for index, block in enumerate(payload.blocks):
            if known is not None and any(s not in known for s in block.source_ids):
                raise HTTPException(status_code=400, detail="With draft sources, blocks name them as draft-0, draft-1…")
            if block.start_min == block.end_min % 1440:
                raise HTTPException(status_code=400, detail="A block needs a start and a different end.")
            blocks.append({**block.model_dump(), "id": f"draft-block-{index}"})
        edits["blocks"] = blocks
    with store.connect(settings, db=db) as conn:
        _channel_or_404(conn, channel_id)
        rows = preview(conn, channel_id, edits, settings=settings, db=db, hours=payload.hours)
    return {"airings": rows or [], "hours": payload.hours}


@router.get(f"{PREFIX}/channels/{{channel_id}}/parity")
def studio_parity(
    channel_id: str, hours: int = Query(default=24, ge=1, le=72), user=Depends(require_role("owner"))
) -> Dict[str, Any]:
    """The old loop vs Live Studio for the next ``hours`` (titles in order). For the QA pass."""
    settings = _require_enabled()
    from projectionist.live_channels.studio_import import parity_report

    with store.connect(settings, db=_db()) as conn:
        _channel_or_404(conn, channel_id)
        report = parity_report(conn, settings, channel_id, hours=hours)
    return {k: v for k, v in report.items() if k not in {"old", "new"}}


def register_live_studio_routes(app, *, settings_factory, db_factory, data_dir) -> None:
    global _settings_factory, _db_factory, DATA_DIR
    _settings_factory = settings_factory
    _db_factory = db_factory
    DATA_DIR = data_dir
    app.include_router(router)
