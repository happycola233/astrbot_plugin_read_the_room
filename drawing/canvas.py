"""A picture under construction: an SVG, piece by piece, that becomes a PNG."""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from typing import Any

from .facts import Facts, data_uri
from .icons import ICONS, NAMES
from .shapes import Point
from .text import FONTS, Fonts, fit, runs, width


class Canvas:
    """Draws in pixels from the top left, later pieces over earlier ones.

    Args:
        facts: Whose faces are drawn.
        w: Width of the picture.
        h: Its height, which may still change while drawing.
        bg: The colour of the ground.
    """

    def __init__(self, facts: Facts, w: int = 1080, h: int = 100, bg: str = "#ffffff"):
        self.facts = facts
        self.w, self.h, self.bg = w, h, bg
        self.items: list[str] = []
        self.defs: list[str] = []
        self.count = 0

    # ---- pieces ----

    def add(self, piece: str) -> None:
        """Put a piece of SVG on top."""
        self.items.append(piece)

    def define(self, piece: str) -> str:
        """Define something to refer to, with ``{id}`` for its name; returns the reference."""
        self.count += 1
        self.defs.append(piece.replace("{id}", f"d{self.count}"))
        return f"url(#d{self.count})"

    def clip(self, inside: str) -> str:
        """Something to cut pieces off at the edge of a shape."""
        return self.define(f'<clipPath id="{{id}}">{inside}</clipPath>')

    def open(self, extra: str) -> None:
        """Start a group; everything up to ``close`` belongs to it."""
        self.add(f"<g {extra}>")

    def close(self) -> None:
        """End the group."""
        self.add("</g>")

    def rect(self, x: float, y: float, w: float, h: float, fill: str = "none", r: float = 0, extra: str = "") -> None:
        """A box, with round corners if ``r`` is given."""
        size = f'width="{max(0, w):.2f}" height="{max(0, h):.2f}" rx="{r:.2f}"'
        self.add(f'<rect x="{x:.2f}" y="{y:.2f}" {size} fill="{fill}" {extra}/>')

    def circle(self, x: float, y: float, r: float, fill: str = "none", extra: str = "") -> None:
        """A circle around a point."""
        self.add(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{max(0, r):.2f}" fill="{fill}" {extra}/>')

    def path(self, d: str, fill: str = "none", extra: str = "") -> None:
        """A shape from an SVG path."""
        self.add(f'<path d="{d}" fill="{fill}" {extra}/>')

    def line(self, x1: float, y1: float, x2: float, y2: float, stroke: str, w: float = 2, extra: str = "") -> None:
        """A straight line."""
        ends = f'x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}"'
        self.add(f'<line {ends} stroke="{stroke}" stroke-width="{w}" {extra}/>')

    def poly(self, points: Sequence[Point], fill: str = "none", extra: str = "") -> None:
        """A shape with straight sides."""
        self.add(f'<polygon points="{" ".join(f"{x:.2f},{y:.2f}" for x, y in points)}" fill="{fill}" {extra}/>')

    # ---- pictures ----

    def image(self, uri: str, x: float, y: float, w: float, h: float, clip: str = "", extra: str = "") -> None:
        """A picture that fills a box, cut off at ``clip``."""
        box = f'x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" preserveAspectRatio="xMidYMid slice"'
        piece = f'<image {box} href="{uri}" {extra}/>'
        self.add(f'<g clip-path="{clip}">{piece}</g>' if clip else piece)

    def disc(self, uri: str, x: float, y: float, r: float, extra: str = "") -> None:
        """A round picture around a point."""
        clip = self.clip(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r:.2f}"/>')
        self.image(uri, x - r, y - r, 2 * r, 2 * r, clip, extra)

    def tile(self, uri: str, x: float, y: float, w: float, h: float, r: float = 0) -> None:
        """A picture in a box with round corners."""
        clip = self.clip(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{r:.2f}"/>')
        self.image(uri, x, y, w, h, clip)

    def avatar(self, uid: str, x: float, y: float, r: float, extra: str = "") -> None:
        """Somebody's round avatar around a point."""
        self.disc(self.facts.avatar(uid, r * 2.2), x, y, r, extra)

    def face(self, name: str, x: float, y: float, size: float, fonts: Fonts = "Sans700", ink: str = "#333333") -> None:
        """A QQ face in a box; its name if there is no picture of it."""
        picture = self.facts.face(name)
        if picture is None:
            wide = width(name, 100, fonts)
            self.text(x + size / 2, y + size * 0.6, name, min(size * 0.4, 92 * size / wide), fonts, ink, "middle")
            return
        side = min(192, int(size * 1.5))
        self.image(data_uri(picture.resize((side, side)), "PNG"), x, y, size, size)

    # ---- text ----

    def text(
        self,
        x: float,
        y: float,
        text: Any,
        size: float,
        fonts: Fonts,
        fill: str = "#000000",
        anchor: str = "start",
        *,
        spacing: float = 0.0,
        limit: float = 0.0,
        extra: str = "",
    ) -> float:
        """Text on a baseline.

        Args:
            x: Where it starts, or its middle or end, see ``anchor``.
            y: The baseline.
            text: What to write.
            size: Font size.
            fonts: The font, or several in order of preference.
            fill: Colour.
            anchor: ``start``, ``middle`` or ``end``.
            spacing: Extra room after each character.
            limit: Cut the text with an ellipsis where it gets wider.
            extra: More attributes.

        Returns:
            How wide it is.
        """
        text = str(text)
        if limit:
            text = fit(text, size, fonts, limit, spacing)
        wide = width(text, size, fonts, spacing)
        at = x - {"start": 0.0, "middle": wide / 2, "end": wide}[anchor]
        look = f'font-size="{size:.2f}" fill="{fill}" xml:space="preserve" {extra}'
        if spacing:
            look += f' letter-spacing="{spacing:.2f}"'
        for family, part in runs(text, fonts):
            self.add(f'<text x="{at:.2f}" y="{y:.2f}" font-family="{family}" {look}>{html.escape(part)}</text>')
            at += width(part, size, family, spacing)
        return wide

    def lines(self, x: float, y: float, rows: Sequence[str], size: float, step: float, *args: Any, **kw: Any) -> float:
        """Several lines of text; returns the baseline after the last one."""
        for row in rows:
            self.text(x, y, row, size, *args, **kw)
            y += step
        return y

    def icon(self, name: str, x: float, y: float, size: float, color: str, weight: float = 2.2) -> None:
        """The icon of a title or a kind of picture, in a box."""
        look = f'fill="none" stroke="{color}" stroke-width="{weight}" stroke-linecap="round" stroke-linejoin="round"'
        self.add(f'<g transform="translate({x:.2f} {y:.2f}) scale({size / 24:.4f})" {look}>{ICONS[NAMES[name]]}</g>')

    # ---- the result ----

    def source(self) -> str:
        """The picture as SVG."""
        size = f'width="{self.w}" height="{round(self.h)}" viewBox="0 0 {self.w} {round(self.h)}"'
        ground = f'<rect width="{self.w}" height="{round(self.h)}" fill="{self.bg}"/>'
        defs, items = "".join(self.defs), "".join(self.items)
        return f'<svg xmlns="http://www.w3.org/2000/svg" {size}><defs>{defs}</defs>{ground}{items}</svg>'

    def png(self, wide: int = 0) -> bytes:
        """The picture as PNG, scaled down to a width if one is given."""
        import resvg_py

        source = self.source()
        used = set(re.findall(r'font-family="([^"]+)"', source))
        return bytes(
            resvg_py.svg_to_bytes(
                svg_string=source,
                skip_system_fonts=True,
                font_files=[str(FONTS / f"{family}.ttf") for family in used],
                zoom=wide / self.w if wide else None,
            )
        )
