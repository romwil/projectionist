"""LiveSource facade (ARCH-007): Live routes ask this which source owns a channel.

``ota:`` ids go to Antenna (``projectionist/live_ota``); anything else is a
Projectionist station and keeps today's code path unchanged. The guide merge
across sources lands with the blended guide.
"""

from __future__ import annotations

from typing import Literal

from projectionist.live_ota import is_ota_channel_id

SourceId = Literal["projectionist", "ota"]


def source_for_channel(channel_id: object) -> SourceId:
    return "ota" if is_ota_channel_id(channel_id) else "projectionist"
