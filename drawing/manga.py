"""漫画: members play the numbers on a manga page, in black, white and one more ink."""

from __future__ import annotations

import math
import random
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from .canvas import Canvas
from .color import mix, rgb
from .facts import Facts, comma, data_uri, hour_words
from .samples import sample
from .shapes import Point, nestle, shape
from .text import Fonts, fit, in_a_row, settle, shrink, width, wrap

INK, PAPER, SPOT, GREY = "#111014", "#ffffff", "#ff4326", "#55525c"
SHOUT, TALK, BOX, NOTE = ("Shout", "Sans900"), ("Round700",), ("Sans900",), ("Sans700",)
LEFT, RIGHT, WIDE = 40, 1040, 1000
# Pictures are printed this much finer and then scaled down.
SCALE = 2
# What somebody with a title says. Whoever writes long messages gets lines.
LINES = {
    "most": "我还能说！",
    "wanted": "都找我干嘛",
    "fan": "{bot}！{bot}！",
    "stickers": "表情包管够",
    "photos": "看图看图",
    "night": "还没睡呢",
    "early": "早啊各位",
    "questions": "为什么？？",
    "long": "",
    "row": "还有还有！",
    "repeats": "+1！+1！",
    "pokes": "戳你一下",
    "recalls": "你看到了吗",
}


def _step(value: Any, low: float, high: float) -> Any:
    """From 0 to 1 between two values, slow at both ends."""
    t = np.clip((value - low) / (high - low), 0, 1)
    return t * t * (3 - 2 * t)


@lru_cache(None)
def _screen(pitch: float, dark: float, light: float) -> Any:
    """One tile of the screen: how light a picture may be there to print black."""
    side = round(pitch * math.sqrt(2) * SCALE)
    yy, xx = np.mgrid[0:side, 0:side].astype(np.float32) / side
    u, v = xx + yy, xx - yy
    far = np.hypot(u - np.round(u), v - np.round(v))
    # Dots grow the darker it gets, until they flow together.
    return np.clip(light - (far - 0.1) / 0.46 * (light - dark), dark, light - 0.02)


def toned(
    image: Image.Image,
    w: int,
    h: int,
    *,
    pitch: float = 9.0,
    headroom: int = 0,
    legroom: int = 0,
    soft: bool = False,
    focus: float = 0.5,
    night: bool = False,
) -> str:
    """A picture as it would be printed: black, screen dots and paper.

    Args:
        image: A square picture.
        w: Width of the box it fills.
        h: Height of the box.
        pitch: How far the dots are apart.
        headroom: How far a speech bubble reaches down; the picture thins out
            towards it.
        legroom: How much a caption covers at the bottom. The face then sits
            in the middle between both.
        soft: Let it thin out at the sides as well.
        focus: Which part stays if it has to be cropped, 0 being the top.
        night: Print it darker.

    Returns:
        The picture for an SVG.
    """
    wide, high = w * SCALE, h * SCALE
    side = max(wide, high)
    top = -int((side - high) * focus)
    if headroom:
        # On an avatar the face is a little above the middle.
        middle = (headroom + h - legroom) / 2 * SCALE
        side = max(wide, math.ceil((high - middle) / 0.55))
        top = min(int(middle - 0.45 * side), headroom * SCALE)
    grey = ImageOps.autocontrast(image.convert("L").resize((side, side), Image.Resampling.LANCZOS), cutoff=(3, 6))

    def blurred(radius: float) -> Any:
        return np.asarray(grey.filter(ImageFilter.GaussianBlur(radius * SCALE)), dtype=np.float32) / 255

    g, around = np.asarray(grey, dtype=np.float32) / 255, blurred(24)
    # Lines stay lines where the picture is dark all over, but black stays black.
    g = np.clip(g + 0.42 * (0.56 - around) * _step(g, 0.02, 0.2), 0, 1)
    # A pale picture has no dark of its own, so its contours are drawn.
    if (g < 0.3).mean() < 0.05:
        pen = max(1.1, side / SCALE / 250)
        g = g * (1 - 0.95 * _step(blurred(pen * 2.6) - blurred(pen), 0.012, 0.04))
    left = -(side - wide) // 2
    page = np.ones((high, wide), np.float32)
    start = max(0, top)
    page[start:, :] = g[start - top : high - top, -left : wide - left]
    if headroom:
        keep = _step(np.arange(high, dtype=np.float32), start, start + 0.3 * side)
        page = 1 - (1 - page) * keep[:, None]
    if soft:
        x = np.arange(wide, dtype=np.float32)
        page = 1 - (1 - page) * (_step(x, 0, 0.16 * wide) * _step(wide - x, 0, 0.12 * wide))[None, :]
    screen = _screen(pitch, *((0.34, 0.84) if night else (0.2, 0.7)))
    size = len(screen)
    black = page < np.tile(screen, (high // size + 1, wide // size + 1))[:high, :wide]
    out = Image.fromarray(np.where(black, 0, 255).astype(np.uint8)).resize((w, h), Image.Resampling.LANCZOS)
    # Sixteen shades from ink to paper are plenty.
    out = Image.fromarray(np.asarray(out) >> 4)
    out.putpalette([part for i in range(16) for part in rgb(mix(INK, PAPER, i / 15))])
    return data_uri(out, "PNG")


def strip(y: float, h: float, shares: Sequence[float], lean: float = 26) -> list[list[Point]]:
    """Panels next to each other over the whole width, the gutters slanted.

    Args:
        y: Upper edge.
        h: Height.
        shares: How broad they are, compared with each other.
        lean: How far the gutters lean to the right at the top.

    Returns:
        The corners of each panel, clockwise from the upper left.
    """
    gap, x = 24, float(LEFT)
    room = WIDE - gap * (len(shares) - 1)
    panels = []
    for i, share in enumerate(shares):
        w = room * share / sum(shares)
        a, b = lean if i else 0, lean if i < len(shares) - 1 else 0
        panels.append([(x + a, y), (x + w + b, y), (x + w - b, y + h), (x - a, y + h)])
        x += w + gap
    return panels


class Page(Canvas):
    """A page with panels; what is drawn in one stays in its frame."""

    def __init__(self, facts: Facts, title: str = ""):
        super().__init__(facts, bg=PAPER)
        self.rnd = random.Random(7)
        if title:
            self.rect(LEFT, 40, WIDE, 132, INK)
            wide = self.text(76, 136, title, shrink(title, 88, SHOUT, 640), SHOUT, PAPER)
            room = 880 - wide
            size = shrink(facts.group, 30, BOX, room, 0.8)
            self.text(1008, 96, facts.group, size, BOX, "#b9b6c2", "end", limit=room)
            self.text(1008, 142, facts.dates, 36, BOX, PAPER, "end")

    @contextmanager
    def panel(self, points: Sequence[Point], fill: str = PAPER) -> Iterator[None]:
        """Whatever is drawn meanwhile stays inside this panel."""
        outline = shape(points)
        clip = self.clip(f'<path d="{outline}"/>')
        self.open(f'clip-path="{clip}"')
        self.path(outline, fill)
        yield
        self.close()
        self.path(outline, extra=f'stroke="{INK}" stroke-width="8" stroke-linejoin="miter"')

    def picture(self, image: Image.Image, x: float, y: float, w: float, h: float, **kw: Any) -> None:
        """A picture printed in dots."""
        self.image(toned(image, int(w), int(h), **kw), x, y, int(w), int(h))

    def rays(self, cx: float, cy: float, near: float, far: float = 1500, n: int = 110, squash: float = 0.7) -> None:
        """Speed lines that point at the middle."""
        d = []
        for i in range(n):
            a = (i + self.rnd.random() * 0.8) / n * math.tau
            start = near * (0.86 + 0.5 * self.rnd.random())
            half = 0.004 + 0.011 * self.rnd.random()
            tip = (cx + start * math.cos(a), cy + start * squash * math.sin(a))
            ends = [(cx + far * math.cos(b), cy + far * math.sin(b)) for b in (a - half, a + half)]
            d.append(shape([tip, *ends]))
        self.path("".join(d), INK)

    def dots(self, x: float, y: float, w: float, h: float, pitch: float, size: float, fade: float = 0) -> None:
        """A field of screen dots, thinning out downwards."""
        d, row, yy = [], 0, y
        while yy < y + h:
            r = size * (1 - (yy - y) / h * fade)
            if r > 0.4:
                xx = x + (pitch / 2 if row % 2 else 0)
                while xx < x + w:
                    d.append(
                        f"M{xx - r:.1f} {yy:.1f}a{r:.1f} {r:.1f} 0 1 0 {2 * r:.1f} 0a{r:.1f} {r:.1f} 0 1 0 {-2 * r:.1f} 0"
                    )
                    xx += pitch
            yy, row = yy + pitch / 2, row + 1
        self.path("".join(d), INK)

    # ---- talking ----

    def say(self, cx: float, cy: float, rows: Sequence[str], size: float, fonts: Fonts = TALK, ink: str = INK) -> None:
        """Lines of text around a point."""
        y = cy - (len(rows) - 1) * size * 0.62 + size * 0.36
        self.lines(cx, y, rows, size, size * 1.24, fonts, ink, "middle")

    def bubble(self, cx: float, cy: float, rx: float, ry: float, at: Point, reach: float = 64) -> None:
        """A speech bubble whose tail reaches towards whoever is speaking."""
        a = math.atan2((at[1] - cy) / ry, (at[0] - cx) / rx)
        edge = (cx + rx * math.cos(a), cy + ry * math.sin(a))
        far = math.hypot(at[0] - edge[0], at[1] - edge[1]) or 1
        go = min(1, reach / far)
        tip = (edge[0] + (at[0] - edge[0]) * go, edge[1] + (at[1] - edge[1]) * go)
        # The foot of the tail is as broad on a flat bubble as on a round one.
        spread = 19 / math.hypot(rx * math.sin(a), ry * math.cos(a))
        one, two = ((cx + rx * math.cos(a + d), cy + ry * math.sin(a + d)) for d in (-spread, spread))

        def bend(p: Point) -> str:
            x, y = ((p[i] + tip[i]) * 0.5 + (edge[i] - p[i]) * 0.34 for i in (0, 1))
            return f"{x:.1f} {y:.1f}"

        self.path(
            f"M{two[0]:.1f} {two[1]:.1f}A{rx:.1f} {ry:.1f} 0 1 1 {one[0]:.1f} {one[1]:.1f}"
            f"Q{bend(one)} {tip[0]:.1f} {tip[1]:.1f}Q{bend(two)} {two[0]:.1f} {two[1]:.1f}Z",
            PAPER,
            f'stroke="{INK}" stroke-width="6" stroke-linejoin="round"',
        )

    def shout(
        self, cx: float, cy: float, rx: float, ry: float, tail: float | None = None, spikes: int = 17, seed: int = 4
    ) -> None:
        """A bubble with spikes; the one in the direction of ``tail`` is longer."""
        rnd, points = random.Random(seed), []
        for i in range(spikes * 2):
            a = i / (spikes * 2) * math.tau - math.pi / 2
            out = 1.0 if i % 2 else 1.2 + 0.16 * rnd.random()
            if tail is not None and i % 2 == 0:
                off = (a - math.radians(tail) + math.pi) % math.tau - math.pi
                out = 1.78 if abs(off) < math.pi / spikes else out
            points.append((cx + rx * out * math.cos(a), cy + ry * out * math.sin(a)))
        self.path(
            shape(points), PAPER, f'stroke="{INK}" stroke-width="7" stroke-linejoin="miter" stroke-miterlimit="8"'
        )

    def sfx(
        self, x: float, y: float, text: str, size: float, fill: str = SPOT, turn: float = 0, anchor: str = "start"
    ) -> None:
        """Lettering that is part of the drawing: colour in paper in ink."""
        self.open(f'transform="rotate({turn} {x} {y})"')
        for color, rim in ((INK, 0.3), (PAPER, 0.16)):
            look = f'stroke="{color}" stroke-width="{size * rim:.1f}" stroke-linejoin="round"'
            self.text(x, y, text, size, SHOUT, color, anchor, extra=look)
        self.text(x, y, text, size, SHOUT, fill, anchor)
        self.close()

    def tag(
        self, x: float, y: float, text: str, size: float = 34, fill: str = INK, ink: str = PAPER, end: bool = False
    ) -> float:
        """A caption in a box; ``end`` puts its right edge at ``x``."""
        w = width(text, size, BOX) + size * 0.9
        x -= w if end else 0
        self.rect(x, y, w, size * 1.56, fill)
        self.text(x + size * 0.45, y + size * 1.14, text, size, BOX, ink)
        return w

    def scene(
        self,
        points: Sequence[Point],
        uid: str,
        line: str | None = None,
        caption: str = "",
        note: str = "",
        *,
        name: str = "",
        size: float = 36,
        **kw: Any,
    ) -> None:
        """Somebody in a panel who says something, with a caption below.

        Args:
            points: The panel, clockwise from the upper left.
            uid: Who it is.
            line: What they say; "" for a bubble full of lines.
            caption: The caption.
            note: A second, smaller line for it.
            name: Whose name stands in front of the note, cut if need be.
            size: Font size of the bubble.
            **kw: As for ``toned``.
        """
        (ax, y), (bx, _), (_, end), (dx, _) = points
        left, right = min(ax, dx), max(bx, points[2][0])
        room, middle = bx - ax, (ax + bx) / 2
        with self.panel(points):
            headroom, high = 0, (102 if note else 60) if caption else 0
            if line is not None:
                rows = [line]
                if line and width(line, size, TALK) > room - 74:
                    rows = wrap(line, size, TALK, room - 90, 2)
                    size *= min(1, (room - 84) / max(width(row, size, TALK) for row in rows))
                ry = 34 + size * 0.62 * len(rows)
                rx = min(room / 2 - 12, max([width(row, size, TALK) for row in rows]) / 2 + 40)
                rx = room * 0.4 if not line else max(rx, ry * 1.2)
                headroom = int(ry * 2 + 20)
            face = self.facts.portrait(uid)
            self.picture(face, left - 4, y, right - left + 8, end - y, headroom=headroom, legroom=high, **kw)
            if line is not None:
                cy = y + ry + 16
                self.bubble(middle, cy, rx, ry, (middle - 14, cy + ry + 90), 42)
                if line:
                    self.say(middle, cy, rows, size)
                else:
                    for i, part in enumerate((0.62, 0.78, 0.8, 0.68, 0.44)):
                        self.rect(middle - rx * part, cy - 32 + i * 14, rx * part * 2, 6, INK, 3)
            if caption:
                room = points[2][0] - dx - 34
                size, small = shrink(caption, 36, BOX, room), shrink(f"{name}  {note}", 27, NOTE, room, 0.8)
                if name:
                    note = f"  {note}"
                    note = fit(name, small, NOTE, room - width(note, small, NOTE)) + note
                wide = max(width(caption, size, BOX), min(room, width(note, small, NOTE))) + 36
                self.rect(dx - 4, end - high, wide + 4, high + 4, INK)
                self.text(dx + 18, end - high + 44, caption, size, BOX, PAPER, limit=room + 8)
                self.text(dx + 18, end - 20, note, small, NOTE, "#d6d3dd", limit=room + 8)

    def split(self, points: Sequence[Point], one: str, two: str, lean: float, pitch: float, low: float = 0) -> None:
        """Two faces in the open panel with a slash between them, down to ``low`` above its end."""
        x, right = points[0][0], points[1][0]
        y, end = min(points[0][1], points[1][1]), max(points[2][1], points[3][1]) - low
        w, h = right - x, end - y
        self.picture(self.facts.portrait(one), x, y, w * 0.6, h, pitch=pitch)
        top, bottom = x + w / 2 + lean, x + w / 2 - lean
        clip = self.clip(f'<path d="{shape([(top, y), (right + 10, y), (right + 10, end), (bottom, end)])}"/>')
        self.open(f'clip-path="{clip}"')
        self.picture(self.facts.portrait(two), x + w * 0.42, y, w * 0.6, h, pitch=pitch)
        self.close()
        for a, b, color in ((-11, 11, INK), (-5, 5, PAPER)):
            self.path(shape([(top + a, y), (top + b, y), (bottom + b, end), (bottom + a, end)]), color)

    def town(
        self, x: float, y: float, w: float, h: float, counts: Sequence[float], labels: Sequence[tuple[float, str]]
    ) -> Point:
        """A skyline at dusk: every hour is a house as high as the talk was loud.

        Args:
            x: Left edge.
            y: Upper edge.
            w: Width.
            h: Height.
            counts: One house for each.
            labels: What to write on the ground, and at which house.

        Returns:
            The roof of the highest house.
        """
        self.dots(x, y, w, h, 13, 5.6, 1.05)
        step, ground, top = w / len(counts), y + h - 56, h - 130
        most, wide = max(counts) or 1, step > 20
        lit = list(counts).index(max(counts))
        for i, count in enumerate(counts):
            tall = 14 + top * count / most
            self.rect(x + i * step, ground - tall, step + 0.6, tall, SPOT if i == lit else INK)
            level, high = (24, 11) if wide else (17, 7)
            columns = max(1, int((step - 6) // 11)) if wide else 1
            for floor in range(int(tall // level) - (0 if wide else 1)):
                for col in range(columns):
                    if self.rnd.random() < 0.52:
                        left = 7 + col * 11 if wide else 2.4
                        self.rect(
                            x + i * step + left, ground - tall + 9 + floor * level, 6 if wide else 3.6, high, PAPER
                        )
        self.rect(x, ground, w, 60, INK)
        for at, text in labels:
            self.text(x + at * step + 14, ground + 40, text, 32, BOX, PAPER)
        return x + (lit + 0.5) * step, ground - 14 - top

    def foot(self, y: float) -> Page:
        """What the next chapter could be about."""
        h = 182
        with self.panel([(LEFT, y), (RIGHT, y), (RIGHT, y + h), (LEFT, y + h)], INK):
            self.picture(self.facts.portrait(""), LEFT, y, h, h, pitch=7)
            self.rect(LEFT + h, y, 7, h, INK)
            at = LEFT + h + 34
            wide = self.text(at, y + 66, "下回预告", 50, SHOUT, SPOT)
            self.text(at + wide + 24, y + 63, f"想看哪个，跟{self.facts.bot}说", 32, NOTE, "#d6d3dd", limit=440)
            size, labels = in_a_row(self.facts.hints, 36, BOX, RIGHT - at - 26, pad=0.5, gap=0.42)
            for text, w in labels:
                self.rect(at, y + 98, w, 58, PAPER)
                self.text(at + w / 2, y + 127 + size * 0.36, text, size, BOX, INK, "middle")
                at += w + size * 0.42
        self.h = round(y + h + 40)
        return self


def _line(f: Facts, title: dict[str, Any]) -> str:
    return LINES[title["key"]].replace("{bot}", f.bot)


def _days(f: Facts) -> list[tuple[float, str]]:
    """The labels below the whole time, moved to the middle of their part."""
    marks, count = f.data["pulse"]["marks"], len(f.data["pulse"]["counts"])
    step = marks[1][0] - marks[0][0] if len(marks) > 1 else count
    # As broad as three characters.
    half = 48 / (WIDE / count)
    return [(min(at + step / 2, count - half) - half, text) for at, text in marks]


def overview(f: Facts) -> Canvas:
    """What happened, told in panels."""
    s = Page(f)
    first, *others = f.humans
    second = others[0] if others else None
    with s.panel([(40, 40), (1040, 40), (1040, 470), (40, 540)]):
        s.rays(560, 300, 330, squash=0.62)
        s.picture(f.portrait(""), 690, 96, 350, 420, pitch=8, headroom=70, soft=True)
        rim = f'stroke="{PAPER}" stroke-width="14" paint-order="stroke" stroke-linejoin="round"'
        s.text(76, 118, f.group, 38, BOX, INK, limit=600, extra=rim)
        s.tag(76, 142, f.dates, 34)
        total = comma(f.totals["messages"])
        size = min(230, 500 / width(total, 1, SHOUT))
        s.sfx(70, 404, total, size, turn=-4)
        s.sfx(90 + width(total, size, SHOUT), 360, "句！", 116, INK, turn=-4)
    split = [(640, 524), (560, 1130)] if second else [(1040, 496), (1040, 1130)]
    with s.panel([(40, 566), *split, (40, 1130)]):
        middle = 280 if second else 540
        s.rays(middle, 900, 330, 900, 60, squash=1)
        s.picture(f.portrait(first["uid"]), middle - 250, 520, 616, 616, headroom=70)
        s.shout(436, 672, 142, 74, tail=128)
        s.say(436, 672, [f"{first['messages']} 句！"], 52, SHOUT)
        s.tag(40, 1060, f"话痨  {fit(first['name'], 44, BOX, 340)}", 44)
    if second:
        with s.panel([(662, 522), (1040, 496), (1040, 1130), (582, 1130)]):
            s.picture(f.portrait(second["uid"]), 562, 500, 500, 630, headroom=150)
            ahead = first["messages"] - second["messages"]
            s.bubble(868, 602, 142, 80, (850, 770), 52)
            rows = ["就差", f"{ahead} 句……"] if ahead < first["messages"] * 0.3 else ["我下次", "一定……"]
            s.say(868, 602, rows, 42)
            s.tag(1040, 1060, fit(second["name"], 44, BOX, 330), 44, end=True)
    y, h = 1156, 316
    with s.panel([(40, y), (1040, y), (1040, y + h), (40, y + h)]):
        x, top = s.town(40, y, 1000, h, f.data["pulse"]["counts"], _days(f))
        text = f"{f.busiest['when']}，{f.busiest['count']} 句！"
        rx = width(text, 37, TALK) / 2 + 46
        side = -1 if x > 2 * rx + 130 else 1
        s.bubble(x + side * (rx + 78), y + 72, rx, 50, (x, top + 30), 62)
        s.say(x + side * (rx + 78), y + 72, [text], 37)
    y += h + 26
    shown = sorted((t for t in f.titles if t["key"] != "most"), key=lambda t: t["key"] not in ("fan", "night", "long"))[
        :3
    ]
    if shown:
        for points, title in zip(strip(y, 456, [1] * len(shown), 28), shown, strict=True):
            why = title["why"].replace(" 条", " 句")
            s.scene(points, title["uid"], _line(f, title), why, night=title["key"] == "night")
        y += 456 + 26
    if f.topics:
        at = 40 + s.text(40, y + 52, "都在聊", 42, BOX, SPOT) + 26
        for word in f.topics:
            wide = width(word["text"], 42, BOX)
            if at + wide > RIGHT:
                break
            s.text(at, y + 52, word["text"], 42, BOX, INK)
            at += wide + 26
        y += 92
    return s.foot(y)


def ranking(f: Facts) -> Canvas:
    """The more somebody says, the larger their panel."""
    s = Page(f, "谁话最多")
    people = f.humans[:10]
    if mine := next((person for person in f.humans[10:] if person["uid"] == f.me), None):
        people = [*people[:-1], mine]
    y, at = 198, 0
    rows = ((620, (1.45, 1), 30), (430, (1, 1, 1), -24), (360, (1, 1, 1, 1, 1), 18))
    for i, (h, shares, lean) in enumerate(rows):
        part = people[at : at + len(shares)]
        if not part:
            break
        # In the narrow panels a long number has no room for its unit.
        unit = " 句" if i < 2 or part[0]["messages"] < 1000 else ""
        for points, person in zip(strip(y, h, shares[: len(part)], lean), part, strict=True):
            (ax, _), (bx, _), (cx, _), (dx, _) = points
            top, name = person is people[0], person["name"]
            left, right = min(ax, dx), max(bx, cx)
            count, size = comma(person["messages"]) + unit, (124, 84, 62)[i]
            with s.panel(points):
                if top:
                    s.rays((left + right) / 2, y + 330, 300, 900, 70, squash=1)
                s.picture(f.portrait(person["uid"]), left - 4, y, right - left + 8, h, headroom=60 if top else 0)
                s.sfx(ax + size * 0.3, y + size * 1.02, str(person["rank"]), size, PAPER if i else SPOT)
                small = (46, 38, 30)[i]
                label = fit(name, small, BOX, cx - dx - small * 1.4)
                if person["uid"] == f.me:
                    label = fit(name, small, BOX, cx - dx - small * 3) + " 你"
                s.tag(dx, y + h - small * 1.56, label, small, SPOT if person["uid"] == f.me else INK)
                size *= min(1, (cx - dx - 54) / width(count, size, SHOUT))
                s.sfx(cx - 26, y + h - small * 1.56 - 30, count, size, SPOT if i == 0 else INK, -4 if top else 0, "end")
        y += h + 26
        at += len(shares)
    if len(f.humans) > 3:
        share = sum(person["messages"] for person in f.humans[:3]) / f.totals["messages"]
        s.text(
            40,
            y + 52,
            f"{f.phrase} {len(f.humans)} 个人说过话，前三名占了 {share * 100:.0f}%",
            40,
            BOX,
            INK,
            limit=WIDE,
        )
        y += 90
    return s.foot(y)


def bonds(f: Facts) -> Canvas:
    """The inseparable two on half a page, four more pairs below."""
    s = Page(f, "谁和谁形影不离")
    if not f.bonds:
        with s.panel([(40, 198), (1040, 198), (1040, 760), (40, 760)]):
            s.picture(f.portrait(""), 320, 330, 440, 440, headroom=40, soft=True)
            s.bubble(540, 300, 330, 70, (540, 470), 60)
            s.say(540, 300, ["大家还没怎么搭话"], 44)
        return s.foot(786)
    top, *others = f.bonds
    a, b = top["between"]
    points = [(40, 172), (1040, 172), (1040, 800), (40, 846)]
    with s.panel(points):
        s.split(points, a, b, 72, 10)
        s.tag(40, 192, fit(f.names[a], 50, BOX, 380), 50)
        s.tag(1040, 192, fit(f.names[b], 50, BOX, 380), 50, end=True)
        ways = (("reply", "引用 {} 次！"), ("at", "@ 了 {} 次！"), ("turn", "接话 {} 次！"))
        told = (
            next(text.format(top[key]) for key, text in ways if top[key])
            if any(top[k] for k, _ in ways)
            else "形影不离！"
        )
        s.sfx(540, 776, told, 112, turn=-3, anchor="middle")
    end = 846
    for i, bond in enumerate(others[:4]):
        one, two = bond["between"]
        x, w = 40 + (i % 2) * 510, 490
        y = (872, 848)[i % 2] if i < 2 else 1370
        low = 1346 if i < 2 else 1840
        tilt = 23 if i < 2 else 0
        points = [(x, y), (x + w, y - tilt), (x + w, low), (x, low)]
        with s.panel(points):
            s.split(points, one, two, 30, 8, 112)
            s.rect(x, low - 112, w, 120, PAPER)
            s.rect(x, low - 116, w, 7, INK)
            names = f"{fit(f.names[one], 42, BOX, 180)} 和 {fit(f.names[two], 42, BOX, 180)}"
            s.text(x + 24, low - 60, names, shrink(names, 42, BOX, 380), BOX, INK)
            ways = f"引用 {bond['reply']}  @ {bond['at']}  接话 {bond['turn']}"
            s.text(x + 24, low - 20, ways, shrink(ways, 31, NOTE, 368), NOTE, GREY)
            s.sfx(x + 470, low - 32, str(i + 2), 78, anchor="end")
        end = low
    return s.foot(end + 26)


def titles(f: Facts) -> Canvas:
    """A panel for every title, and what goes through its holder's head."""
    s = Page(f, "群友称号")
    hero = f.first_title
    if hero is None:
        with s.panel([(40, 198), (1040, 198), (1040, 760), (40, 760)]):
            s.picture(f.portrait(""), 320, 330, 440, 440, headroom=40, soft=True)
            s.bubble(540, 300, 360, 70, (540, 470), 60)
            s.say(540, 300, ["再聊一会儿就有了"], 44)
        return s.foot(786)
    y, h = 198, 640
    with s.panel([(40, y), (1040, y), (1040, y + h - 40), (40, y + h)]):
        s.rays(660, y + 330, 360, 1200, 80, squash=0.9)
        s.picture(f.portrait(hero["uid"]), 380, y, 664, h, headroom=60, night=hero["key"] == "night", soft=True)
        line = _line(f, hero) or "听我慢慢说"
        rx = width(line, 54, TALK) / 2 + 60
        s.bubble(70 + rx, y + 130, rx, 88, (560, y + 250), 80)
        s.say(70 + rx, y + 130, [line], 54)
        size = min(150, 560 / width(hero["name"], 1, SHOUT))
        s.sfx(74, y + 408, hero["name"], size, turn=-4)
        s.tag(40, y + 452, fit(f.names[hero["uid"]], 50, BOX, 400), 50)
        s.tag(40, y + 530, hero["why"], 38, PAPER, INK)
    y += h + 26
    others = [title for title in f.titles if title is not hero]
    rows = [others[i : i + 4] for i in range(0, len(others), 4)]
    for i, row in enumerate(rows):
        for points, title in zip(strip(y, 400, [1] * len(row), (22, -20)[i % 2]), row, strict=True):
            uid, night = title["uid"], title["key"] == "night"
            s.scene(
                points, uid, _line(f, title), title["name"], f.amount(title), name=f.names[uid], size=34, night=night
            )
        y += 400 + 24
    return s.foot(y + 2)


def topics(f: Facts) -> Canvas:
    """Everybody talks at once, and the words crowd above their heads."""
    s = Page(f, "都在聊什么")
    words = sorted(f.topics[:22], key=lambda word: -word["count"])
    y = 198
    if not words:
        with s.panel([(40, y), (1040, y), (1040, 760), (40, 760)]):
            s.picture(f.portrait(""), 320, 330, 440, 440, headroom=40, soft=True)
            s.bubble(540, 300, 360, 70, (540, 470), 60)
            s.say(540, 300, ["说得还太少，看不出来"], 44)
        return s.foot(786)
    most, sizes, spans = words[0]["count"], [], []
    for word in words:
        size = 36 + 66 * (word["count"] / most) ** 1.3
        size = min(size, 400 / width(word["text"], 1, TALK))
        sizes.append(size)
        rx, ry = width(word["text"], size, TALK) / 2 + size * 0.62, size * 1.02
        spans.append((rx, ry))
    # Bubbles are flat, so they are packed as circles and then pulled apart.
    flat = 1.75
    radii = [max(rx / flat, ry) for rx, ry in spans]
    order = sorted(range(len(words)), key=lambda i: -radii[i])
    spots = dict(zip(order, nestle([radii[i] for i in order], 5, 0.86), strict=True))
    reach = max(abs(spots[i][0]) * flat + spans[i][0] for i in order)
    zoom = min(1.3, 480 / reach)
    high = min((spots[i][1] - spans[i][1]) * zoom for i in order)
    low = max((spots[i][1] + spans[i][1]) * zoom for i in order)
    # Below them those who say these words most, each once.
    rows: list[dict[str, Any]] = []
    for word in words:
        if word["who"] and word["who"] not in {row["who"] for row in rows} and len(rows) < 3:
            rows.append(word)
    seats = [40 + (i + 0.5) * 1000 / len(rows) for i in range(len(rows))] or [540]
    h = round(low - high + 36 + 92)
    with s.panel([(40, y), (1040, y), (1040, y + h), (40, y + h)]):
        s.dots(40, y, 1000, h, 13, 5, 1.05)
        middle = y + 36 - high
        for i in reversed(order):
            cx, cy = 540 + spots[i][0] * flat * zoom, middle + spots[i][1] * zoom
            rx, ry = spans[i][0] * zoom, spans[i][1] * zoom
            if i == 0:
                s.shout(cx, cy, rx * 0.92, ry * 0.86)
            else:
                near = (min(seats, key=lambda x: abs(x - cx)), y + h + 60)
                # Only the lowest ones have room for a tail.
                free = all(
                    j == i or spots[j][1] <= spots[i][1] or abs(spots[j][0] - spots[i][0]) > radii[j] for j in order
                )
                s.bubble(cx, cy, rx, ry, near if free else (cx + 20, cy + ry + 14), 72 if free else 15)
            ink = SPOT if i == 0 else INK
            s.say(cx, cy, [words[i]["text"]], sizes[i] * zoom, SHOUT if i == 0 else TALK, ink)
    y += h + 26
    if rows:
        for points, word in zip(strip(y, 440, [1] * len(rows), 26), rows, strict=True):
            again = f"{word['text']}！" * (2 if width(word["text"], 1, TALK) < 3 else 1)
            s.scene(points, word["who"], again, f.names[word["who"]], f"说了 {word['times']} 次", size=38)
        y += 440 + 26
    return s.foot(y)


def faces(f: Facts) -> Canvas:
    """Stickers as if they had been drawn for this page."""
    s = Page(f, "表情包大赛")
    y = 198
    if f.stickers:
        top, *more = f.stickers[:9]
        h = 640
        with s.panel([(40, y), (1040, y), (1040, y + h - 40), (40, y + h)]):
            s.rays(370, y + 320, 330, 1200, 90, squash=1)
            s.picture(_square(f.sticker(top["key"])), 50, y + 10, 640, 640, pitch=7, soft=True)
            s.sfx(1006, y + 280, f"{top['count']} 次！", 138, turn=-5, anchor="end")
            if said := f.meaning(top):
                s.tag(1040, y + 400, said, 44, end=True)
            s.tag(1040, y + 480, "发得最多", 36, PAPER, INK, end=True)
        y += h + 26
        for i in range(0, len(more), 4):
            row = more[i : i + 4]
            for points, sticker in zip(strip(y, 300, [1] * len(row), (20, -20)[i // 4 % 2]), row, strict=True):
                left, right = min(points[0][0], points[3][0]), max(points[1][0], points[2][0])
                with s.panel(points):
                    s.picture(_square(f.sticker(sticker["key"])), left - 4, y, right - left + 8, 300, pitch=6)
                    s.sfx(points[2][0] - 20, y + 276, f"×{sticker['count']}", 58, PAPER, anchor="end")
            y += 300 + 24
    if used := f.faces[:7]:
        h = 236
        with s.panel([(40, y), (1040, y), (1040, y + h), (40, y + h)]):
            s.dots(40, y, 1000, h, 13, 4.4, 1.05)
            step = 1000 / len(used)
            size = min(50, (step - 26) / max(width(f"×{face['count']}", 1, SHOUT) for face in used))
            for i, face in enumerate(used):
                cx = 40 + (i + 0.5) * step
                picture = f.face(face["name"])
                if picture:
                    s.image(_printed(picture), cx - 60, y + 26, 120, 120)
                else:
                    s.circle(cx, y + 88, 62, PAPER, f'stroke="{INK}" stroke-width="5"')
                    s.face(face["name"], cx - 54, y + 34, 108, BOX, INK)
                s.sfx(cx, y + 208, f"×{face['count']}", size, SPOT if i == 0 else INK, anchor="middle")
        y += h + 26
    if hero := f.title("stickers"):
        points = [(40, y), (1040, y), (1040, y + 330), (40, y + 330)]
        with s.panel(points):
            s.picture(f.portrait(hero["uid"]), 600, y, 444, 330, soft=True)
            text = [f"{fit(f.names[hero['uid']], 46, TALK, 280)}一个人", f"就发了 {hero['value']} 张！"]
            s.bubble(330, y + 150, 260, 106, (690, y + 210), 74)
            s.say(330, y + 150, text, 46)
            s.tag(40, y + 268, f"全群一共 {comma(f.totals['stickers'])} 张", 36)
        y += 330 + 26
    if not f.stickers and not f.faces:
        with s.panel([(40, y), (1040, y), (1040, 760), (40, 760)]):
            s.picture(f.portrait(""), 320, 330, 440, 440, headroom=40, soft=True)
            s.bubble(540, 300, 330, 70, (540, 470), 60)
            s.say(540, 300, ["还没人发过表情"], 44)
        y = 786
    return s.foot(y)


def _square(image: Image.Image) -> Image.Image:
    """The middle of a picture as a square."""
    side = min(image.size)
    return ImageOps.fit(image, (side, side), Image.Resampling.LANCZOS)


def _printed(face: Image.Image) -> str:
    """A QQ face in a few greys, still cut out."""
    side = (192, 192)
    small = face.resize(side, Image.Resampling.LANCZOS)
    grey = ImageOps.posterize(ImageOps.autocontrast(small.convert("L"), cutoff=(2, 10)), 3)
    out = ImageOps.colorize(grey, INK, PAPER).convert("RGBA")
    out.putalpha(small.getchannel("A"))
    # A rim of ink, so that a white face does not get lost on paper.
    rim = Image.new("RGBA", side, (0, 0, 0, 0))
    around = small.getchannel("A").filter(ImageFilter.MaxFilter(9))
    rim.paste(Image.new("RGBA", side, INK), mask=around)
    rim.alpha_composite(out)
    return data_uri(rim, "PNG")


def hours(f: Facts) -> Canvas:
    """The town at night, one house for every hour."""
    s = Page(f, "几点最热闹")
    best = max(range(24), key=lambda hour: f.clock[hour])
    spoken = max(1, f.data["spoken"])
    y, h = 198, 760
    with s.panel([(40, y), (1040, y), (1040, y + h), (40, y + h)]):
        x, top = s.town(40, y, 1000, h, f.clock, [(hour, f"{hour} 点") for hour in (0, 6, 12, 18)])
        # The moon stands where nothing is in its way.
        quiet = min(range(2, 22), key=lambda hour: sum(f.clock[hour - 2 : hour + 3]))
        mx = 40 + (quiet + 0.5) * 1000 / 24
        s.circle(mx, y + 112, 70, PAPER, f'stroke="{INK}" stroke-width="6"')
        for dx, dy, r in ((-26, -18, 13), (20, 8, 18), (-12, 32, 8)):
            s.circle(mx + dx, y + 112 + dy, r, "#e2e0e8")
        rows = [f"{hour_words(best)}！", f"{'平均每天' if spoken > 1 else '一共'} {f.clock[best] / spoken:.0f} 句"]
        side = -1 if x > 560 else 1
        cx = min(780, max(300, x + side * 316))
        s.shout(cx, y + 352, 200, 104, tail=-28 if side < 0 else 208)
        s.say(cx, y + 328, rows[:1], 58, SHOUT, SPOT)
        s.say(cx, y + 388, rows[1:], 40)
    y += h + 26
    shown = [title for key in ("night", "early") if (title := f.title(key))]
    quiet = f.data["silence"]
    count = len(shown) + bool(quiet)
    if count:
        panels = strip(y, 420, [1] * count, 26)
        for points, title in zip(panels, shown, strict=False):
            uid, night = title["uid"], title["key"] == "night"
            s.scene(points, uid, _line(f, title), title["name"], title["why"], name=f.names[uid], size=38, night=night)
        if quiet:
            points = panels[-1]
            left, right = points[3][0], points[2][0]
            with s.panel(points):
                # Nothing at all happens in this panel.
                s.say((left + right) / 2 + 14, y + 150, ["静"], 190, SHOUT)
                s.say((left + right) / 2 + 8, y + 268, ["……"], 60, SHOUT, GREY)
                note = f"{quiet['from']}到{quiet['to']}"
                s.rect(left - 4, y + 318, right - left + 8, 106, INK)
                s.text(
                    (left + right) / 2, y + 364, note, shrink(note, 32, BOX, right - left - 30), BOX, PAPER, "middle"
                )
                s.text(
                    (left + right) / 2, y + 402, f"{quiet['hours']:.0f} 个小时没人说话", 27, NOTE, "#d6d3dd", "middle"
                )
        y += 420 + 26
    return s.foot(y)


def person(f: Facts) -> Canvas:
    """Enter the hero of this chapter."""
    p = f.person
    uid = p["uid"]
    s = Page(f)
    with s.panel([(40, 40), (1040, 40), (1040, 900), (40, 960)]):
        s.picture(f.portrait(uid), 180, 40, 860, 920, pitch=11, headroom=70)
        s.rect(40, 40, 196, 960, INK)
        name = p["name"]
        if name.isascii() or len(name) > 6:
            size = min(130, 560 / width(name, 1, SHOUT))
            s.open('transform="rotate(90 138 90)"')
            wide = s.text(138, 90 + size * 0.36, name, size, SHOUT, PAPER, limit=640)
            s.close()
            end = 90 + wide
        else:
            size = min(150, 620 / len(name) / 1.08)
            for i, ch in enumerate(name):
                s.text(138, 90 + size * 0.88 + i * size * 1.08, ch, size, SHOUT, PAPER, "middle")
            end = 90 + len(name) * size * 1.08
        s.text(138, end + 80, "登场", 58, SHOUT, SPOT, "middle")
        rows = f.dates.replace("– ", "–").split(" ")
        s.lines(138, 850, rows, 30, 38, BOX, PAPER, "middle")
        words = [word["text"] for word in p["words"][:3]]
        held = f.titles_of(uid)
        rows = [f"{words[0]}！", "！".join(words[1:]) + "！"] if len(words) == 3 else []
        rows = rows or [((_line(f, held[0]) if held else "") or "我来啦！")]
        size = min(40, 330 / max(width(row, 1, SHOUT) for row in rows))
        s.shout(812, 176, 172, 92, tail=118, seed=9)
        s.say(812, 176, rows, size if len(rows) > 1 else size * 1.15, SHOUT)
        s.sfx(1012, 850, f"{comma(p['messages'])} 句！", 156, turn=-4, anchor="end")
    y = 990
    with s.panel([(40, y), (520, y - 28), (520, 1400), (40, 1400)]):
        s.text(72, y + 70, "设定", 54, SHOUT, INK)
        rows = [f"全群第 {p['rank']} 能说" if uid else f"{f.bot}本人", *(title["name"] for title in held[:3])]
        facts = (
            ("photos", "发过 {} 张图"),
            ("recalls", "撤回过 {} 条"),
            ("wanted", "被找过 {} 次"),
            ("chars", "打了 {} 个字"),
        )
        rows += [text.format(comma(p[key])) for key, text in facts if p[key]]
        for i, row in enumerate(rows[:6]):
            s.rect(74, y + 112 + i * 48, 16, 16, SPOT)
            s.text(108, y + 133 + i * 48, row, 37, NOTE, INK, limit=390)
    friends = p["friends"][:4]
    with s.panel([(546, y - 30), (1040, y - 60), (1040, 1400), (546, 1400)]):
        s.text(578, y + 40, "常和谁聊", 54, SHOUT, INK)
        for i, friend in enumerate(friends):
            x, top = 578 + (i % 2) * 226, y + 64 + (i // 2) * 170
            s.picture(f.portrait(friend["uid"]), x, top, 206, 156, pitch=7, focus=0.55)
            s.rect(x, top, 206, 156, "none", 0, f'stroke="{INK}" stroke-width="5"')
            s.tag(x, top + 111, fit(f.names[friend["uid"]], 29, BOX, 170), 29)
        if not friends:
            s.say(793, y + 220, ["独来独往"], 56, SHOUT, GREY)
    y, h = 1426, 372
    best = max(range(24), key=lambda hour: p["hours"][hour])
    with s.panel([(40, y), (1040, y), (1040, y + h), (40, y + h)]):
        x, top = s.town(40, y, 1000, h, p["hours"], [(hour, f"{hour} 点") for hour in (0, 6, 12, 18)])
        side = -1 if x > 560 else 1
        s.bubble(x + side * 316, y + 78, 214, 54, (x, top + 30), 40)
        s.say(x + side * 316, y + 78, [f"{hour_words(best)}最活跃"], 39)
    return s.foot(y + h + 26)


def pair(f: Facts) -> Canvas:
    """Two members, and who seeks whom."""
    p = f.pair
    a, b = p["a"], p["b"]
    s = Page(f, f"{fit(f.names[a], 88, SHOUT, 300)}和{fit(f.names[b], 88, SHOUT, 300)}")
    points = [(40, 172), (1040, 172), (1040, 800), (40, 846)]
    with s.panel(points):
        s.split(points, a, b, 72, 10)
        s.sfx(540, 770, f"{p['level']}{'！' if p['rank'] else '……'}", 120, turn=-3, anchor="middle")
        if p["rank"]:
            s.tag(1040, 192, f"{p['of']} 对里排第 {p['rank']}", 38, SPOT, end=True)
    y = 872
    # Each of them calls the other.
    one, two = p["sought"]
    panels = [
        [(40, y), (560, y - 24), (508, y + 430), (40, y + 430)],
        [(586, y - 25), (1040, y - 46), (1040, y + 430), (534, y + 430)],
    ]
    for points, uid, other, count in zip(panels, (a, b), (b, a), (one, two), strict=True):
        name = fit(f.names[other], 40, TALK, 200)
        line = f"{name}！" if count > 3 else f"{name}？" if count else "……"
        s.scene(points, uid, line, f"主动找了 {count} 次" if count else "一次没找过", size=42)
    y += 456
    if p["rank"]:
        ways = [("引用", p["reply"]), ("@", p["at"]), ("接话", p["turn"]), ("戳", p["poke"])]
        ways = [(label, sum(both)) for label, both in ways if sum(both)][:4]
        h = 200
        with s.panel([(40, y), (1040, y), (1040, y + h), (40, y + h)]):
            step = 1000 / len(ways)
            for i, (label, count) in enumerate(ways):
                cx = 40 + (i + 0.5) * step
                s.sfx(cx, y + 116, str(count), 96, SPOT if i == 0 else INK, anchor="middle")
                s.text(cx, y + 172, f"{label}" if label == "@" else f"次{label}", 36, BOX, INK, "middle")
                if i:
                    s.rect(40 + i * step - 3, y, 6, h, INK)
        y += h + 26
    if words := [word["text"] for word in p["words"][:4]]:
        h = 330
        points = [(40, y), (1040, y), (1040, y + h), (40, y + h)]
        with s.panel(points):
            s.rays(540, y + 160, 380, 1200, 90, squash=0.5)
            s.picture(f.portrait(a), 36, y + 60, 280, 270, soft=True, pitch=8)
            s.picture(f.portrait(b), 764, y + 60, 280, 270, soft=True, pitch=8)
            rows = [f"{'！'.join(words[:2])}！", f"{'！'.join(words[2:])}！"][: -(-len(words) // 2)]
            size = min(58, 400 / max(width(row, 1, SHOUT) for row in rows))
            s.shout(540, y + 160, 250, 112, spikes=21)
            s.say(540, y + 160, rows, size, SHOUT)
            s.tag(540 + width("异口同声", 32, BOX) / 2 + 15, y + h - 50, "异口同声", 32, end=True)
        y += h + 26
    return s.foot(y)


def menu(f: Facts) -> Canvas:
    """The bot asks what one would like to see."""
    s = Page(f)
    with s.panel([(40, 40), (1040, 40), (1040, 560), (40, 610)]):
        s.rays(700, 330, 380, 1200, 110, squash=0.8)
        s.picture(f.portrait(""), 480, 40, 560, 570, pitch=9, headroom=20, soft=True)
        s.shout(300, 212, 196, 108, tail=22, spikes=19)
        s.say(300, 212, ["想知道什么？"], 54, SHOUT)
        s.sfx(70, 500, "问我！", 170, turn=-5)
        s.tag(1040, 60, f"@{f.bot}，或者喊一声「{f.bot}」", 32, end=True)
    y = 636
    rows = [f.menu[i : i + 3] for i in range(0, len(f.menu), 3)]
    for i, row in enumerate(rows):
        h = 268
        for points, item in zip(strip(y, h, [1] * len(row), (22, -22)[i % 2]), row, strict=True):
            left, right = max(points[0][0], points[3][0]), min(points[1][0], points[2][0])
            middle, room = (left + right) / 2, right - left - 24
            dark = (i + row.index(item)) % 2 == 1
            ink = PAPER if dark else INK
            with s.panel(points, INK if dark else PAPER):
                if not dark:
                    s.dots(points[3][0] - 30, y, right - left + 100, 110, 12, 4.6, 1.05)
                s.circle(
                    middle,
                    y + 64,
                    42,
                    SPOT if item["kind"] == "overview" else PAPER,
                    f'stroke="{INK}" stroke-width="6"',
                )
                s.icon(item["kind"], middle - 23, y + 41, 46, PAPER if item["kind"] == "overview" else INK, 2.5)
                s.text(
                    middle, y + 158, item["ask"], shrink(item["ask"], 42, SHOUT, room), SHOUT, ink, "middle", limit=room
                )
                size, lines = settle(item["tease"], 27, NOTE, room - 10)
                pale = "#d6d3dd" if dark else GREY
                s.lines(middle, y + (202 if len(lines) > 1 else 212), lines, size, 36, NOTE, pale, "middle")
        y += h + 24
    y += 2
    with s.panel([(40, y), (1040, y), (1040, y + 392), (40, y + 392)]):
        s.text(76, y + 72, "画风也能换，说「换成泡泡版」就行", 42, SHOUT, INK, limit=930)
        sample(s, 80, y + 112, 920, 186, BOX, INK)
    y += 392 + 60
    s.text(40, y + 14, "昨天、上周、12 月 20 号，哪天都行，一次要几张也行", 38, BOX, INK, limit=WIDE)
    s.h = round(y + 54)
    return s


PICTURES = {
    "overview": overview,
    "ranking": ranking,
    "bonds": bonds,
    "titles": titles,
    "topics": topics,
    "faces": faces,
    "hours": hours,
    "person": person,
    "pair": pair,
    "menu": menu,
}
