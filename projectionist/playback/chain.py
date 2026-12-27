"""The fallback chain for one play: always the cheapest tier that works.

copy → our file backend (direct, remux, try, audio) → our software transcode
(1080p H.264, never 4K or HDR) → Plex. Plex is always the last step: it has
no slot cap of ours. When nothing works, the session says so honestly.
"""

from __future__ import annotations

from typing import Any, Optional

from projectionist.engine.planner import plan_playback
from projectionist.engine.profiles import DeviceProfile
from projectionist.engine.source import MediaAsset
from projectionist.playback.backends.file import is_4k_or_hdr
from projectionist.playback.session import PlanStep

PLEX_REASON = "Plex transcodes it when nothing on this server can"
_FILE_PLANS = {"direct", "remux", "try", "audio"}


def plan_native(asset: MediaAsset, profile: DeviceProfile, **kwargs: Any) -> dict[str, object]:
    """``plan_playback`` with the Dolby Vision rule (its note leads the reason),
    judged on the audio track that will play."""
    planned = plan_playback(asset, profile, dolby_vision_rule=True, first_audio_only=True, **kwargs)
    answer = planned.get("profile_answer") or {}
    video = str(answer.get("video") or "") if isinstance(answer, dict) else ""
    note = next((part.strip() for part in video.split(";") if "Dolby Vision" in part), "")
    reason = str(planned.get("reason") or "")
    if note and note not in reason:
        planned = {**planned, "reason": f"{note}. {reason}".strip() if reason else note}
    return planned


def build_chain(
    asset: MediaAsset,
    profile: DeviceProfile,
    *,
    ready_copy: Optional[MediaAsset] = None,
    failed_tries: Optional[set[tuple[str, str]]] = None,
    replaced: bool = False,
    force_reason: str = "",
    source: Any = None,
) -> list[PlanStep]:
    """The plan chain for ``asset`` on ``profile``, first choice first.

    ``force_reason`` (captions only Plex can burn in) leaves Plex alone.
    """
    if force_reason:
        return [PlanStep("plex", "transcode", force_reason)]
    steps: list[PlanStep] = []
    if ready_copy is not None and ready_copy.local_path:
        copy_plan = plan_native(ready_copy, profile, source=source, failed_tries=failed_tries)
        if str(copy_plan.get("plan") or "") in {"direct", "remux"}:
            steps.append(
                PlanStep("copy", str(copy_plan["plan"]), f"A ready copy plays here: {copy_plan.get('reason', '')}".strip())
            )
    planned = plan_native(asset, profile, source=source, failed_tries=failed_tries, replaced=replaced)
    plan = str(planned.get("plan") or "")
    readable = bool(asset.readable and asset.local_path and asset.probe is not None)
    if readable and plan in _FILE_PLANS:
        steps.append(PlanStep("file", plan, str(planned.get("reason") or "")))
    if readable and plan not in {"direct", "remux"} and not is_4k_or_hdr(asset):
        steps.append(
            PlanStep(
                "file",
                "transcode",
                f"Transcoding to 1080p H.264 for {profile.id} ({planned.get('reason', '')})".strip(),
            )
        )
    ours = any(step.kind in {"file", "copy"} for step in steps)
    steps.append(PlanStep("plex", "transcode", PLEX_REASON if ours else str(planned.get("reason") or PLEX_REASON)))
    return _dedupe(steps)


def _dedupe(steps: list[PlanStep]) -> list[PlanStep]:
    seen: set[tuple[str, str]] = set()
    out: list[PlanStep] = []
    for step in steps:
        key = (step.kind, step.plan)
        if key in seen:
            continue
        seen.add(key)
        out.append(step)
    return out
