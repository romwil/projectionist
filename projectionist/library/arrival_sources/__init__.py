"""Platform arrival sources that feed :mod:`projectionist.library.arrival_pipeline`."""

from projectionist.library.arrival_sources.plex_poll import (
    PLEX_POLL_CURSOR_KEY,
    PlexPollSource,
    poll_plex_arrivals,
)

__all__ = [
    "PLEX_POLL_CURSOR_KEY",
    "PlexPollSource",
    "poll_plex_arrivals",
]
