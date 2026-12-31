"""Dominant backdrop colour, darkened so cream title text stays readable.

The Explore hub reads a stored accent. Computing it happens when a backdrop is
written into the art cache, never while a hub request is in flight.
"""

from __future__ import annotations

from io import BytesIO
from typing import Optional, Tuple

# Lights Down cream (`--pj-text`). Title copy sits on the room light.
CREAM_TEXT = "#efe6da"
CREAM_CONTRAST = 4.5
_SAMPLE = 48


def _channel(value: int) -> float:
    scaled = value / 255.0
    if scaled <= 0.04045:
        return scaled / 12.92
    return ((scaled + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb: Tuple[int, int, int]) -> float:
    red, green, blue = rgb
    return 0.2126 * _channel(red) + 0.7152 * _channel(green) + 0.0722 * _channel(blue)


def contrast_ratio(first: Tuple[int, int, int], second: Tuple[int, int, int]) -> float:
    lighter = max(relative_luminance(first), relative_luminance(second))
    darker = min(relative_luminance(first), relative_luminance(second))
    return (lighter + 0.05) / (darker + 0.05)


def parse_hex_colour(value: str) -> Optional[Tuple[int, int, int]]:
    text = str(value or "").strip().lstrip("#")
    if len(text) != 6:
        return None
    try:
        return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        return None


def format_hex_colour(rgb: Tuple[int, int, int]) -> str:
    red, green, blue = (max(0, min(255, int(part))) for part in rgb)
    return f"#{red:02x}{green:02x}{blue:02x}"


def darken_for_cream(rgb: Tuple[int, int, int], *, cream: str = CREAM_TEXT) -> str:
    """Darken ``rgb`` until cream text on top meets 4.5:1."""
    cream_rgb = parse_hex_colour(cream) or (239, 230, 218)
    red, green, blue = rgb
    for _ in range(24):
        if contrast_ratio((red, green, blue), cream_rgb) >= CREAM_CONTRAST:
            return format_hex_colour((red, green, blue))
        red = int(red * 0.82)
        green = int(green * 0.82)
        blue = int(blue * 0.82)
    return format_hex_colour((red, green, blue))


def dominant_rgb(body: bytes) -> Optional[Tuple[int, int, int]]:
    """Most common colour in a small thumbnail of ``body``."""
    if not body:
        return None
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        image = Image.open(BytesIO(body))
        image.load()
        sample = image.convert("RGB")
        sample.thumbnail((_SAMPLE, _SAMPLE))
        quantized = sample.quantize(colors=8, method=2)
        palette = quantized.getpalette() or []
        counts = quantized.getcolors() or []
        if not counts or len(palette) < 3:
            pixel = sample.getpixel((0, 0))
            if isinstance(pixel, tuple) and len(pixel) >= 3:
                return int(pixel[0]), int(pixel[1]), int(pixel[2])
            return None
        _count, index = max(counts, key=lambda row: row[0])
        offset = int(index) * 3
        if offset + 2 >= len(palette):
            return None
        return int(palette[offset]), int(palette[offset + 1]), int(palette[offset + 2])
    except Exception:  # noqa: BLE001 — a bad picture simply has no accent
        return None


def accent_from_image_bytes(body: bytes) -> Optional[str]:
    """Hex accent for one backdrop, or None when the picture cannot be read."""
    rgb = dominant_rgb(body)
    if rgb is None:
        return None
    accent = darken_for_cream(rgb)
    cream = parse_hex_colour(CREAM_TEXT) or (239, 230, 218)
    parsed = parse_hex_colour(accent)
    if parsed is None or contrast_ratio(parsed, cream) < CREAM_CONTRAST:
        return None
    return accent
