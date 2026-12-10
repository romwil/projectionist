"""AntennaSource: tune ``ota:`` channels through the stream hub."""

from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from projectionist.config_store import LiveOtaSettings, Settings
from projectionist.live_ota import store
from projectionist.live_ota.addresses import is_private_address
from projectionist.live_ota.drivers import TunerChannel, default_drivers
from projectionist.live_ota.hub import (
    QUALITIES,
    HubError,
    StreamHub,
    TuneTicket,
    TunerCandidate,
    TunerOffline,
    get_hub,
)


class AntennaForbidden(HubError):
    status_code = 403
    code = "forbidden"


def is_home_address(ip: str, lan_cidrs: Iterable[str] = ()) -> bool:
    """Private addresses and the household's extra LAN ranges count as home."""
    if is_private_address(ip):
        return True
    try:
        parsed = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for cidr in lan_cidrs:
        try:
            if parsed in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


def configure_hub(hub: StreamHub, cfg: LiveOtaSettings) -> None:
    hub.limits.max_encoders = cfg.max_concurrent_streams
    hub.limits.idle_stop_s = float(cfg.idle_stop_seconds)
    hub.limits.profile = cfg.profile
    hub.limits.remote_budget_mbps = float(cfg.remote_upload_budget_mbps)
    hub.limits.remote_streams_per_member = cfg.remote_streams_per_member


def candidates_for(db, channel_id: str, *, data_dir: Optional[Path] = None) -> List[TunerCandidate]:
    drivers = default_drivers()
    out: List[TunerCandidate] = []
    for row in store.stream_candidates(db, channel_id):
        driver = drivers.get(str(row["driver"]))
        if driver is None:
            continue
        device = store.device_info(row, data_dir=data_dir)
        channel = TunerChannel(
            guide_number=str(row["guide_number"]),
            guide_name=str(row.get("guide_name") or ""),
            stream_path=str(row["stream_path"]),
        )
        out.append(
            TunerCandidate(
                tuner_id=str(row["id"]),
                tuner_slots=int(row.get("tuner_count") or 1),
                guide_number=str(row["guide_number"]),
                url=driver.stream_url(device, channel),
                signal=row.get("last_signal"),
            )
        )
    return out


def youth_blocked(user: Any, settings: Settings) -> bool:
    """True when unrated antenna programmes are hidden from this (youth) account."""
    from projectionist.youth.rating_gate import youth_gate_active

    return youth_gate_active(user) and settings.live_ota.youth_unrated == "block"


def youth_rule(user: Any, settings: Settings) -> Optional[Dict[str, Any]]:
    """``{max_rating, block_unrated}`` for a youth account, else None."""
    from projectionist.youth.rating_gate import youth_ceiling_for, youth_gate_active

    if not youth_gate_active(user):
        return None
    return {"max_rating": youth_ceiling_for(user, settings), "block_unrated": youth_blocked(user, settings)}


def tune_antenna(
    db,
    settings: Settings,
    user: Any,
    channel_id: str,
    *,
    client_ip: str,
    quality: Optional[str] = None,
    data_dir: Path,
    hub: Optional[StreamHub] = None,
) -> Dict[str, Any]:
    """The tune response ``LivePlayer`` reads, for an antenna channel."""
    channel = store.get_channel(db, channel_id)
    if channel is None or not channel["enabled"]:
        raise TunerOffline("That channel is not in the lineup.")
    rule = youth_rule(user, settings)
    if rule is not None:
        from projectionist.live_ota.youth import check_channel

        reason = check_channel(db, channel, max_rating=rule["max_rating"], block_unrated=rule["block_unrated"])
        if reason:
            raise AntennaForbidden(reason)
    remote = not is_home_address(client_ip, settings.live_ota.lan_cidrs)
    wanted = quality if quality in QUALITIES else ("high" if not remote else settings.live_ota.remote_default_quality)
    hub = hub or get_hub(data_dir)
    configure_hub(hub, settings.live_ota)
    ticket: TuneTicket = hub.tune(
        channel_id,
        candidates_for(db, channel_id, data_dir=data_dir),
        user_id=str(getattr(user, "id", "") or ""),
        quality=wanted,
        remote=remote,
    )
    if rule is not None:
        from projectionist.live_ota.youth import YouthRule, youth_tokens

        youth_tokens.remember(
            ticket.token,
            YouthRule(
                user_id=str(getattr(user, "id", "") or ""),
                channel_id=channel_id,
                max_rating=rule["max_rating"],
                block_unrated=bool(rule["block_unrated"]),
            ),
        )
    return {
        "ok": True,
        "channel_id": channel_id,
        "source": "ota",
        "stream_url": ticket.playlist_path,
        "session_id": ticket.stream_id,
        "token": ticket.token,
        "engine_session": False,
        "playback_kind": "hls",
        "live_edge": True,
        "offset_ms": 0,
        "is_flex": False,
        "title": channel["name"],
        "ends_at": None,
        "next_title": None,
        "joined_existing": ticket.joined_existing,
        "quality": ticket.quality,
        "quality_stepped_down": ticket.stepped_down,
        "remote": ticket.remote,
        "number_display": channel["display_number"],
        "embedded_cea608": True,
    }
