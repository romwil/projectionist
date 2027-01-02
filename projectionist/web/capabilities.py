"""Client capability manifest (NAT-001).

A capability number is that feature's contract version: ``0`` absent, ``1`` the
first contract, ``2`` a breaking revision. Additive fields do not bump it.

``features.cached_art`` and ``capabilities.cached_art`` are one fact. The
signed-in feature flag is the boolean shipped with EXP-006. The capability is
``1`` while that flag is on and ``0`` when it is off.
"""

from __future__ import annotations

from typing import Any

# First published contract. Clients branch on this number and on capabilities,
# never on the server version string.
API_CONTRACT = 3

# EXP-006 shipped in 1.41.1. Hub, title, and search art URLs point at the cache.
CACHED_ART_ENABLED = True


def client_capabilities(settings: Any = None) -> dict[str, int]:
    """Capability names a client may read on every ``GET /api/features``.

    ``native_play`` is present (``1``) only while ``features.native_play`` is on,
    so the manifest is unchanged while the switch is off.
    """
    capabilities = {
        "device_pairing": 1,
        "linked_accounts": 1,
        "passkeys": 1,
        "device_code": 1,  # 11h browser sign-in with a short code and /link approval
        "throw": 1,
        "send_targets": 1,  # Play in… list: shared screens, own devices, opted-in personal
        "browser_tab_host": 1,  # a signed-in tab can host Watch together
        "playback_engine": 1,  # ENG-003 session API, VOD fMP4 remux
        "preroll_warm_start": 1,  # ENG-015 prepare the film while a preroll plays
        "warmup_screen": 1,  # EXP-018 lines file and session step names
        "caption_tracks": 0,  # ENG-004
        "shared_sessions": 1,  # SES-004 live channel, command authorization, clock
        "timeline": 0,  # TML-005
        "timeline_files": 1,  # TML-001 fingerprint of size, mtime, and duration
        "timeline_dialogue": 1,  # TML-002 dialogue from the subtitle cache
        "tracks": 0,  # TRK-003
        "native_sign_in": 1,  # NAT-002 device credential on every web sign-in path
        # Step 2 after Plex or SSO (401 code_required, POST /api/auth/owner-code/step) and
        # owner_code on device approvals. auth.owner_code_mode decides whether it is asked.
        "owner_code": 1,
        "push": 0,  # Apple push waits on the relay (APL-074). Web Push is a browser channel.
        "approvals": 1,  # one approvals object; session joins use it
        "cached_art": 1 if CACHED_ART_ENABLED else 0,
        # Signed-in features publish addresses.home and addresses.away.
        # Playlist URLs stay relative. The number is public; the addresses are not.
        "household_addresses": 1,
        "holiday_shelves": 1,  # EXP-020 theme, roles, grounded notes, one holidays page
        "rooms": 1,  # SES-002 named screens; the list has no playback
        "session_object": 1,  # SES-003 owner, screen, position, level
        "session_join": 1,  # SES-005 code or owner approval, guest remote
        "youth_join": 1,  # SES-009 approval tightens the room; push waits
        "session_captions": 1,  # SES-006 handheld caption feed
        "session_handoff": 1,  # SES-007 same session, new screen
        "play_events": 1,  # clients report player events to POST /api/playback/events
        # Live Studio programme contract: tune ident/break/cut_at, guide layout and why,
        # PNG channel logos. features.live_studio says whether the household turned it on.
        "live_studio": 1,
    }
    features = getattr(settings, "features", None)
    if bool(getattr(features, "native_play", False)):
        # Native Play session contract: POST /api/playback/sessions with client and
        # profile, one master URL per session, seek/quality/audio/subtitles, stats.
        capabilities["native_play"] = 1
    try:
        from projectionist.web.exposure import app_door_reachable

        if app_door_reachable():
            capabilities["app_door"] = 1
    except Exception:
        pass
    return capabilities
