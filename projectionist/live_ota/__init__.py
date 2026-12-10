"""Live Antenna: over-the-air channels from a network tuner, blended into Live.

Design: ``docs/superpowers/specs/2026-12-09-live-antenna-design.md``.
Everything here sits behind ``features.live_ota_enabled`` (off by default).
"""

OTA_ID_PREFIX = "ota:"


def is_ota_channel_id(channel_id: object) -> bool:
    return str(channel_id or "").startswith(OTA_ID_PREFIX)
