"""Make copied Opus sound playable in Chrome.

An Opus track notes the sample rate of the recording it was made from. That
is information only: Opus always plays at 48 kHz (RFC 7845, 5.1). ffmpeg copies
the note into the fMP4 header (``dOps`` InputSampleRate) and Chrome refuses the
whole stream when it differs from the track's 48000: "Opus AudioSampleEntry
sample rate mismatches OpusSpecificBox".
"""

from __future__ import annotations

import struct

OPUS_RATE = 48_000
# Box size (4), "dOps" (4), version, channel count (1 each), pre-skip (2), then InputSampleRate (4).
_RATE_AT = 8
_SMALLEST_BOX = 19


def with_playable_opus(header: bytes) -> bytes:
    """An fMP4 header whose Opus tracks all say 48 kHz. The same bytes when they already do."""
    out: bytearray | None = None
    at = header.find(b"dOps")
    while at != -1:
        size = struct.unpack(">I", header[at - 4 : at])[0] if at >= 4 else 0
        end = at - 4 + size
        if size >= _SMALLEST_BOX and end <= len(header) and header[at + 4] == 0:
            rate = at + _RATE_AT
            if struct.unpack(">I", header[rate : rate + 4])[0] != OPUS_RATE:
                out = out or bytearray(header)
                out[rate : rate + 4] = struct.pack(">I", OPUS_RATE)
        at = header.find(b"dOps", at + 4)
    return bytes(out) if out is not None else header
