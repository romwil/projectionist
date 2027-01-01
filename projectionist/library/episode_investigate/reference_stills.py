"""The published still of an episode, to compare a file's own frames with."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, List, Mapping, Sequence

from projectionist.connectors.http import request_bytes

logger = logging.getLogger(__name__)


def download(catalog: Sequence[Mapping[str, Any]], season: int, episode: int, dest: Path) -> List[Path]:
    url = next(
        (str(e.get("still_url") or "") for e in catalog if (e.get("season"), e.get("episode")) == (season, episode)),
        "",
    )
    if not url:
        return []
    try:
        picture = request_bytes(url, timeout=20, max_bytes=5_000_000)
    except RuntimeError as error:
        logger.info("episode still unavailable: %s", error)
        return []
    Path(dest).mkdir(parents=True, exist_ok=True)
    out = Path(dest) / "reference-0.jpg"
    out.write_bytes(picture)
    return [out]
