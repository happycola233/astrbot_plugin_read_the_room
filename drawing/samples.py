"""A tiny impression of every look, so that members see what they can ask for."""

from __future__ import annotations

from . import STYLES
from .canvas import Canvas
from .shapes import shape, slant
from .text import Fonts


def sample(s: Canvas, x: float, y: float, w: float, h: float, fonts: Fonts, ink: str) -> None:
    """All looks next to each other with their names below.

    Args:
        s: The picture to draw on.
        x: Left edge.
        y: Upper edge.
        w: The room for all of them.
        h: How high one is.
        fonts: The font of the names.
        ink: The colour of the names.
    """
    gap = w * 0.02
    wide = (w - gap * (len(STYLES) - 1)) / len(STYLES)
    for i, name in enumerate(STYLES):
        left = x + i * (wide + gap)
        clip = s.clip(f'<rect x="{left:.1f}" y="{y:.1f}" width="{wide:.1f}" height="{h:.1f}" rx="{wide * 0.13:.1f}"/>')
        s.open(f'clip-path="{clip}"')
        DRAWN[name](s, left, y, wide, h)
        s.close()
        if name == s.facts.data.get("style"):
            # This is the look of the picture itself.
            ring = f'stroke="{ink}" stroke-width="5"'
            s.rect(left - 9, y - 9, wide + 18, h + 18, "none", wide * 0.13 + 9, ring)
        s.text(left + wide / 2, y + h + 44, name, 32, fonts, ink, "middle")


def _bubbles(s: Canvas, x: float, y: float, w: float, h: float) -> None:
    s.rect(x, y, w, h, "#e9f6ff")
    s.rect(x, y + h * 0.8, w, h * 0.2, "#a9d6fb")
    for dx, dy, r, color in (
        (0.36, 0.33, 0.25, "#ff9dbd"),
        (0.72, 0.53, 0.19, "#7cc4ff"),
        (0.3, 0.68, 0.13, "#b3a9ff"),
        (0.76, 0.22, 0.1, "#ffd98a"),
    ):
        s.circle(x + dx * w, y + dy * h, r * w, color)
        s.circle(x + dx * w, y + dy * h, r * w - 2.5, "none", 'stroke="#fff" stroke-width="5"')


def _letters(s: Canvas, x: float, y: float, w: float, h: float) -> None:
    s.rect(x, y, w, h, "#1f3cff")
    for row, parts in enumerate(
        (
            ((0, 0.5, 0), (0.56, 0.24, 1)),
            ((0, 0.3, 1), (0.36, 0.44, 0)),
            ((0, 0.62, 0),),
            ((0, 0.2, 0), (0.26, 0.5, 1)),
            ((0, 0.4, 0),),
        )
    ):
        for start, long, bright in parts:
            s.rect(
                x + w * (0.1 + start),
                y + h * (0.12 + row * 0.16),
                w * long,
                h * 0.09,
                "#ffffff" if bright else "#8494ff",
                4,
            )


def _cards(s: Canvas, x: float, y: float, w: float, h: float) -> None:
    s.rect(x, y, w, h, "#3b2c96")
    s.rect(x + w * 0.16, y + h * 0.1, w * 0.68, h * 0.8, "#ffcf5c", 9)
    s.rect(x + w * 0.21, y + h * 0.14, w * 0.58, h * 0.44, "#9a86e8", 5)
    s.rect(x + w * 0.21, y + h * 0.6, w * 0.58, h * 0.26, "#fff1c9", 5)
    for i in range(5):
        s.circle(x + w * (0.3 + i * 0.1), y + h * 0.6, w * 0.043, "#ffb21a", 'stroke="#7a4a00" stroke-width="2"')


def _match(s: Canvas, x: float, y: float, w: float, h: float) -> None:
    s.rect(x, y, w, h, "#131a3a")
    s.poly(slant(x - w * 0.3, y + h * 0.08, w * 1.6, h * 0.34, h * 0.06), "#ffd60a")
    s.poly(slant(x + w * 0.5, y + h * 0.04, w * 0.4, h * 0.42, h * 0.07), "#ff4d5e")
    for i, long in enumerate((0.8, 0.6, 0.42)):
        s.poly(slant(x + w * 0.08, y + h * (0.5 + i * 0.15), w * long, h * 0.1, h * 0.02), "#4a5aa0")


def _manga(s: Canvas, x: float, y: float, w: float, h: float) -> None:
    s.rect(x, y, w, h, "#ffffff")
    pen = 'stroke="#111014" stroke-width="5"'
    dots = "".join(
        f"M{x + 12 + i * 9 + (j % 2) * 4.5:.1f} {y + h * 0.1 + j * 8:.1f}h0.1"
        for j in range(9)
        for i in range(int(w / 9) - 2)
    )
    s.path(dots, extra='stroke="#111014" stroke-width="4.6" stroke-linecap="round"')
    top = [(x + 6, y + 6), (x + w - 6, y + 6), (x + w - 6, y + h * 0.42), (x + 6, y + h * 0.54)]
    s.path(shape(top), extra=pen)
    s.poly(
        [(x + 6, y + h * 0.61), (x + w * 0.5, y + h * 0.54), (x + w * 0.42, y + h - 6), (x + 6, y + h - 6)], "#111014"
    )
    s.path(
        shape(
            [(x + w * 0.58, y + h * 0.53), (x + w - 6, y + h * 0.49), (x + w - 6, y + h - 6), (x + w * 0.5, y + h - 6)]
        ),
        extra=pen,
    )
    s.rect(x + w * 0.2, y + h * 0.17, w * 0.6, h * 0.15, "#ff4326", 4, 'stroke="#fff" stroke-width="6"')


def _tiles(s: Canvas, x: float, y: float, w: float, h: float) -> None:
    s.rect(x, y, w, h, "#ffffff")
    gap, side = w * 0.05, (w - w * 0.05 * 3) / 2
    s.rect(x + gap, y + gap, w - 2 * gap, h * 0.32, "#2b5bff", 9)
    tall = (h - h * 0.32 - 4 * gap) / 2
    for i, color in enumerate(("#ffe08a", "#ffc4d4", "#a9ecca", "#d3c1ff")):
        s.rect(x + gap + (i % 2) * (side + gap), y + h * 0.32 + 2 * gap + (i // 2) * (tall + gap), side, tall, color, 9)


DRAWN = {"泡泡": _bubbles, "大字": _letters, "抽卡": _cards, "结算": _match, "漫画": _manga, "格子": _tiles}
