"""Text for the pictures: which font has a character, and how wide a line gets.

Every piece of text names its font file, and none of the system's fonts is
ever used. So what is planned here is exactly what comes out, everywhere.
"""

from __future__ import annotations

import os
import re
import struct
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

# Whoever starts the drawing says where they are; see core/fonts.py.
FONTS = Path(os.environ["READ_THE_ROOM_FONTS"])
# For characters a font does not have, in this order.
FALLBACK = ("Sans700", "Rest", "Hangul", "Signs", "Emoji")
Fonts = str | tuple[str, ...]
# Text is measured this large and scaled down.
MEASURE = 400
NO_START = frozenset("，。、；：！？）】》”’…,.!?;:)%～~·")
NO_END = frozenset("（【《“‘(")
WORD = re.compile(r"\d{1,3}(?:,\d{3})+|[A-Za-z0-9#+.\-_]+%?| +|.", re.S)


@lru_cache(None)
def _font(family: str) -> ImageFont.FreeTypeFont:
    path = str(FONTS / f"{family}.ttf")
    return ImageFont.truetype(path, MEASURE, layout_engine=ImageFont.Layout.BASIC)


@lru_cache(None)
def _covered(family: str) -> frozenset[int]:
    """The characters of a font; ours all have one table, in format 12."""
    data = (FONTS / f"{family}.ttf").read_bytes()
    tables = (struct.unpack_from(">4s4xI", data, 12 + 16 * i) for i in range(struct.unpack_from(">H", data, 4)[0]))
    at = next(offset for tag, offset in tables if tag == b"cmap")
    at += struct.unpack_from(">I", data, at + 8)[0]
    found: set[int] = set()
    for i in range(struct.unpack_from(">I", data, at + 12)[0]):
        first, last = struct.unpack_from(">II", data, at + 16 + 12 * i)
        found.update(range(first, last + 1))
    return frozenset(found)


def runs(text: str, fonts: Fonts) -> list[tuple[str, str]]:
    """Text cut wherever the font has to change.

    Args:
        text: The text; characters that no font has are left out.
        fonts: The font to use, or several in order of preference.

    Returns:
        Pieces of text with the font of each.
    """
    order = (*((fonts,) if isinstance(fonts, str) else fonts), *FALLBACK)
    out: list[tuple[str, str]] = []
    for ch in text:
        family = next((name for name in order if ord(ch) in _covered(name)), None)
        if family is None:
            continue
        if out and (out[-1][0] == family or (ch == " " and 32 in _covered(out[-1][0]))):
            out[-1] = (out[-1][0], out[-1][1] + ch)
        else:
            out.append((family, ch))
    return out


@lru_cache(20000)
def width(text: str, size: float, fonts: Fonts, spacing: float = 0.0) -> float:
    """How wide a line of text is."""
    total = sum(_font(family).getlength(part) for family, part in runs(text, fonts))
    return total * size / MEASURE + spacing * len(text)


def fit(text: str, size: float, fonts: Fonts, limit: float, spacing: float = 0.0) -> str:
    """The text, cut with an ellipsis when it is wider than allowed."""
    if width(text, size, fonts, spacing) <= limit:
        return text
    while text and width(text + "…", size, fonts, spacing) > limit:
        text = text[:-1]
    return text.rstrip() + "…"


def shrink(text: str, size: float, fonts: Fonts, limit: float, least: float = 0.6) -> float:
    """The size at which a text fits, but not below a share of the wanted one."""
    wide = width(text, size, fonts)
    return size * max(least, min(1.0, limit / wide)) if wide else size


def wrap(text: str, size: float, fonts: Fonts, limit: float, lines: int = 99) -> list[str]:
    """Break text into lines the way Chinese is set.

    Of all ways that need no more lines than necessary, the one with lines
    about equally long wins, and breaks after punctuation are preferred.
    """
    out = found = _broken(text, size, fonts, limit)
    if len(out) > lines:
        return [*out[: lines - 1], fit(out[lines - 1] + "……", size, fonts, limit)]

    def ragged(rows: list[str]) -> float:
        wide = [width(row, size, fonts) for row in rows]
        ends = sum(row[-1] in NO_START for row in rows[:-1])
        return 1 - min(wide) / max(wide) - 0.6 * ends / max(1, len(rows) - 1)

    while len(out) > 1 and len(found) == len(out):
        out = min(out, found, key=ragged)
        limit -= size / 2
        found = _broken(text, size, fonts, limit)
    return out


def settle(text: str, size: float, fonts: Fonts, limit: float, lines: int = 2) -> tuple[float, list[str]]:
    """Break text into a few lines, a little smaller if it needs more."""
    while len(_broken(text, size, fonts, limit)) > lines and size > 21:
        size -= 1
    return size, wrap(text, size, fonts, limit, lines)


def _broken(text: str, size: float, fonts: Fonts, limit: float) -> list[str]:
    out: list[str] = []
    line = ""
    for token in WORD.findall(text):
        if not line or token[0] in NO_START or width(line + token, size, fonts) <= limit:
            line += token
            continue
        carry = ""
        while line and line[-1] in NO_END:
            carry, line = line[-1] + carry, line[:-1]
        out.append(line.rstrip())
        line = carry + token.lstrip()
    return [*out, line] if line else out


def in_a_row(
    texts: Sequence[str], size: float, fonts: Fonts, limit: float, *, pad: float, gap: float, least: float = 0.8
) -> tuple[float, list[tuple[str, float]]]:
    """Labels next to each other: a little smaller if need be, or fewer of them.

    Args:
        texts: What to write; the last one stays, others may be left out.
        size: The wanted font size.
        fonts: The font.
        limit: The room there is.
        pad: Room around each text, in font sizes.
        gap: Room between two labels, in font sizes.
        least: How much smaller they may get.

    Returns:
        The font size, and each label with its whole width.
    """
    rows = list(texts)
    while True:
        wide = sum(width(text, 1, fonts) + 2 * pad for text in rows) + gap * (len(rows) - 1)
        if wide * size * least <= limit or len(rows) < 2:
            size = min(size, max(limit / wide, size * least))
            return size, [(text, (width(text, 1, fonts) + 2 * pad) * size) for text in rows]
        del rows[-2]
