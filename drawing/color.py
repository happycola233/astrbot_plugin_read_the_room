"""Colours as hex strings, mixed and chosen the way eyes see them (OKLCH)."""

from __future__ import annotations

import math


def rgb(value: str) -> tuple[int, int, int]:
    """The parts of ``#rrggbb``."""
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def to_hex(color: tuple[float, float, float]) -> str:
    """``#rrggbb`` from three parts between 0 and 255."""
    return "#" + "".join(f"{max(0, min(255, round(part))):02x}" for part in color)


def mix(one: str, other: str, amount: float) -> str:
    """A colour between two others, 0 being the first."""
    a, b = rgb(one), rgb(other)
    return to_hex((a[0] + (b[0] - a[0]) * amount, a[1] + (b[1] - a[1]) * amount, a[2] + (b[2] - a[2]) * amount))


def _linear(part: float) -> float:
    part /= 255
    return part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4


def _gamma(part: float) -> float:
    part = max(0.0, min(1.0, part))
    return 255 * (12.92 * part if part <= 0.0031308 else 1.055 * part ** (1 / 2.4) - 0.055)


def to_oklch(color: tuple[int, int, int]) -> tuple[float, float, float]:
    """Lightness, chroma and hue of a colour."""
    r, g, b = (_linear(part) for part in color)
    long = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    middle = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    short = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    lightness = 0.2104542553 * long + 0.7936177850 * middle - 0.0040720468 * short
    a = 1.9779984951 * long - 2.4285922050 * middle + 0.4505937099 * short
    b = 0.0259040371 * long + 0.7827717662 * middle - 0.8086757660 * short
    return lightness, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360


def lch(lightness: float, chroma: float, hue: float) -> str:
    """An OKLCH colour, with less chroma where screens cannot show it."""
    while True:
        a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
        long = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
        middle = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
        short = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
        parts = (
            4.0767416621 * long - 3.3077115913 * middle + 0.2309699292 * short,
            -1.2684380046 * long + 2.6097574011 * middle - 0.3413193965 * short,
            -0.0041960863 * long - 0.7034186147 * middle + 1.7076147010 * short,
        )
        if chroma <= 0.002 or all(-0.0005 <= part <= 1.0005 for part in parts):
            return to_hex((_gamma(parts[0]), _gamma(parts[1]), _gamma(parts[2])))
        chroma -= 0.002
