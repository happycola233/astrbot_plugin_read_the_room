"""格子: one thing per tile, in flat colours, everything at one glance."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, NamedTuple

from . import CHAT
from .canvas import Canvas
from .color import lch, mix
from .facts import Facts, comma, hour_words
from .samples import sample
from .shapes import ring
from .text import fit, in_a_row, settle, shrink, width

H = ("Outfit800", "Sans900")
B = ("Outfit700", "Sans700")
M = ("Outfit500", "Sans500")
BG, INK, SOFT, PALE, BLUE = "#ffffff", "#17181c", "#6d7078", "#f1f4fb", "#2b5bff"
# A square, the gap between two of them, and the margin.
U, G, LEFT = 236, 20, 38
WIDE = 4 * U + 3 * G
HUES = {"blue": 256, "mint": 165, "peach": 52, "pink": 5, "lilac": 305, "sky": 225}
COLORS = ("lilac", "mint", "peach", "sky", "pink", "butter", "blue")


def paint(name: str, kind: str = "bg") -> str:
    """The shades of one colour: ``bg``, ``mid``, ``full``, ``soft`` and ``ink`` on it."""
    if name == "butter":
        return {"bg": "#fff0bd", "mid": "#ffd977", "full": "#e89a00", "ink": "#573c00", "soft": "#8f6a14"}[kind]
    light, much = {
        "bg": (0.935, 0.05),
        "mid": (0.84, 0.1),
        "full": (0.68, 0.17),
        "ink": (0.36, 0.11),
        "soft": (0.52, 0.1),
    }[kind]
    return lch(light, much, HUES[name])


class Box(NamedTuple):
    """Where a tile is."""

    x: float
    y: float
    w: float
    h: float


class Board(Canvas):
    """Tiles on white, in four columns."""

    def __init__(self, facts: Facts, title: str):
        super().__init__(facts, bg=BG)
        self.avatar(CHAT, 82, 100, 44)
        right = max(width(facts.dates, 34, B), 120)
        room = 1042 - right - 30 - 146
        self.text(146, 92, title, shrink(title, 48, H, room), H, INK, limit=room)
        self.text(146, 136, facts.group, 30, M, SOFT, limit=room)
        self.text(1042, 92, facts.dates, 34, B, INK, "end")
        self.text(1042, 136, f"{facts.days} 天" if facts.days > 1 else facts.phrase, 30, M, SOFT, "end")
        self.top = 184.0

    def tile(self, col: float, span: float, y: float, h: float, color: str) -> Box:
        """A tile that starts in a column and spans several."""
        box = Box(LEFT + col * (U + G), y, span * U + (span - 1) * G, h)
        self.rect(*box, color, 44)
        return box

    def photo(self, uid: str, col: float, span: float, y: float, h: float) -> Box:
        """Somebody's avatar as a tile."""
        box = Box(LEFT + col * (U + G), y, span * U + (span - 1) * G, h)
        self.tile_of(self.facts.avatar(uid, max(box.w, box.h) * 1.2), box)
        return box

    def tile_of(self, uri: str, box: Box) -> None:
        """A picture as a tile, a trace darker so that a white one has an edge."""
        super().tile(uri, *box, 44)
        self.rect(*box, INK, 44, 'fill-opacity="0.045"')

    def label(self, box: Box, text: str, size: float = 40) -> None:
        """A name on a white label in the lower left corner of a picture."""
        name = fit(text, size, H, box.w - 100)
        self.rect(
            box.x + 24, box.y + box.h - 24 - size * 1.7, width(name, size, H) + size * 1.2, size * 1.7, BG, size * 0.85
        )
        self.text(box.x + 24 + size * 0.6, box.y + box.h - 24 - size * 0.48, name, size, H, INK)

    def bar(self, x: float, y: float, w: float, share: float, color: str, full: str = "", h: float = 18) -> None:
        """A thin bar that is filled to a share."""
        self.rect(x, y, w, h, paint(color, "mid"), h / 2)
        self.rect(x, y, max(h, w * min(1, share)), h, full or paint(color, "full"), h / 2)

    def flow(self, box: Box, y: float, words: Sequence[str], sizes: Sequence[float], color: str) -> None:
        """Words one after the other, line by line, for as long as there is room."""
        x, first = box.x + 36, True
        for i, word in enumerate(words):
            size = sizes[min(i, len(sizes) - 1)]
            wide = width(word, size, H)
            if x + wide > box.x + box.w - 24 and not first:
                x, first, y = box.x + 36, True, y + size * 1.5
            if y > box.y + box.h - 24:
                break
            ink = mix(paint(color, "ink"), paint(color, "full"), min(1, i / 13))
            self.text(x, y, word, size, H, ink, limit=box.w - 60)
            x, first = x + wide + 24, False

    def honour(self, col: float, span: float, y: float, title: dict[str, Any], color: str) -> None:
        """A title with whose it is."""
        f, box = self.facts, self.tile(col, span, y, U, paint(color))
        ink, name = paint(color, "ink"), f.names[title["uid"]]
        self.avatar(title["uid"], box.x + 72, y + 74, 46)
        self.icon(title["key"], box.x + box.w - 70, y + 30, 40, paint(color, "full"), 2.4)
        room = box.w - 48
        self.text(box.x + 28, y + 164, title["name"], shrink(title["name"], 34, H, room), H, ink)
        amount = f"  {title['why'] if span > 1 else f.amount(title)}"
        size = shrink(name + amount, 27, M, room, 0.8)
        name = fit(name, size, M, room - width(amount, size, M))
        self.text(box.x + 28, y + 204, name + amount, size, M, paint(color, "soft"))

    def foot(self, y: float) -> Board:
        """What to ask next."""
        size, labels = in_a_row(self.facts.hints, 34, B, WIDE - 262, pad=0.62, gap=0.36)
        self.rect(LEFT, y, WIDE, 116, PALE, 44)
        self.text(LEFT + 36, y + 71, "接着问我", 38, H, BLUE)
        x = LEFT + 36 + width("接着问我", 38, H) + 28
        for text, wide in labels:
            self.rect(x, y + 24, wide, 68, BG, 34)
            self.text(x + wide / 2, y + 58 + size * 0.36, text, size, B, INK, "middle")
            x += wide + size * 0.36
        self.h = round(y + 116 + 38)
        return self


def _pulse(s: Board, box: Box) -> None:
    """The whole time as bars at the foot of a dark tile."""
    counts, marks = s.facts.data["pulse"]["counts"], s.facts.data["pulse"]["marks"]
    step, most = (box.w - 88) / len(counts), max(counts) or 1
    for i, count in enumerate(counts):
        tall = max(6, 150 * count / most)
        color = "#ffe14a" if count == most else "#8ea8ff"
        s.rect(box.x + 44 + i * step, box.y + box.h - 76 - tall, step * 0.62, tall, color, min(8, step * 0.31))
    for at, text in marks:
        s.text(box.x + 44 + at * step, box.y + box.h - 34, text, 28, B, "#b6c6ff")


def _people(
    s: Board, box: Box, y: float, rows: Sequence[tuple[str, float, str]], color: str, full: str, step: float
) -> None:
    """Members with a bar each: who, how much, and the number."""
    most = max(row[1] for row in rows) or 1
    for i, (uid, value, text) in enumerate(rows):
        yy = y + i * step
        s.avatar(uid, box.x + 72, yy, 38)
        wide = s.text(box.x + box.w - 36, yy - 8, text, 36, B, INK, "end") if text else 0
        s.text(box.x + 128, yy - 8, s.facts.names[uid], 34, B, INK, limit=box.w - 184 - wide)
        s.bar(box.x + 128, yy + 10, box.w - 164, value / most, color, full)


def overview(f: Facts) -> Canvas:
    """Everything in brief."""
    s = Board(f, f"群里{f.phrase}" if f.days > 1 else f"群里的{f.phrase}")
    y = s.top
    box = s.tile(0, 4, y, 2 * U + G, BLUE)
    x = box.x
    s.text(x + 44, y + 74, "大家一共说了", 40, B, "#cfdaff")
    wide = s.text(x + 34, y + 232, comma(f.totals["messages"]), 176, ("Outfit800",), "#ffffff", spacing=-4)
    s.text(x + 48 + wide, y + 230, "句", 64, H, "#ffffff")
    s.text(x + box.w - 44, y + 74, f"{f.totals['people']} 个人", 40, B, "#cfdaff", "end")
    _pulse(s, box)
    y += 2 * (U + G)
    box = s.tile(0, 2, y, 3 * U + 2 * G, paint("butter"))
    s.text(box.x + 36, y + 70, "谁最能说", 42, H, paint("butter", "ink"))
    rows = [(p["uid"], p["messages"], comma(p["messages"])) for p in f.humans[:6]]
    _people(s, box, y + 152, rows, "butter", "#f0a500", 100)
    small: list[Any] = []
    if f.bonds:
        one, two = f.bonds[0]["between"]
        box = s.tile(2, 2, y, U, paint("pink"))
        middle = y + U / 2
        s.avatar(one, box.x + 108, middle, 74)
        s.circle(box.x + 206, middle, 82, paint("pink"))
        s.avatar(two, box.x + 206, middle, 74)
        s.text(box.x + 306, y + 96, "最聊得来", 36, H, paint("pink", "ink"))
        s.text(box.x + 306, y + 146, f.names[one], 32, B, INK, limit=170)
        s.text(box.x + 306, y + 188, f.names[two], 32, B, INK, limit=170)
    else:
        small += [("最热闹", f.busiest["when"]), ("那一小时", f"{f.busiest['count']} 句")]
    first = ("night", "photos", "repeats", "long")
    small += sorted((t for t in f.titles if t["key"] != "most"), key=lambda t: t["key"] not in first)[:4]
    # Where nobody has a title yet, plain numbers fill the gap, those with something to say first.
    t = f.totals
    numbers = [
        ("图片", t["photos"], "张"),
        ("表情包", t["stickers"], "张"),
        ("打字", t["chars"], "个"),
        (f.bot, t["bot"], "句"),
    ]
    numbers.append(("平均一句", round(t["chars"] / t["messages"]), "个字"))
    small += [(label, f"{comma(n)} {unit}") for label, n, unit in sorted(numbers, key=lambda row: not row[1])]
    spots = [(col, row) for row in range(0 if not f.bonds else 1, 3) for col in (2, 3)]
    for i, ((col, row), item) in enumerate(zip(spots, small, strict=False)):
        color, top = COLORS[i % 4], y + row * (U + G)
        if isinstance(item, dict):
            s.honour(col, 1, top, item, color)
            continue
        box = s.tile(col, 1, top, U, paint(color))
        s.text(box.x + 28, top + 120, item[1], shrink(item[1], 56, H, U - 50, 0.4), H, paint(color, "ink"))
        s.text(box.x + 28, top + 190, item[0], 30, B, paint(color, "soft"), limit=U - 50)
    y += 3 * (U + G)
    if not (f.topics or f.stickers or f.faces):
        return s.foot(y)
    high = 2 * U + G
    box = s.tile(0, 2, y, high, paint("mint"))
    s.text(box.x + 36, y + 70, "在聊什么", 42, H, paint("mint", "ink"))
    words = [word["text"] for word in f.topics[:16]]
    s.flow(box, y + 156, words, (66, 60, 54, 48, 46, 44, 42, 40, 38, 36), "mint")
    if not words:
        s.text(box.x + 36, y + 150, "说得还太少", 34, B, paint("mint", "soft"))
    box = s.tile(2, 2, y, high, paint("peach"))
    s.text(box.x + 36, y + 70, "爱用的表情", 42, H, paint("peach", "ink"))
    for i, sticker in enumerate(f.stickers[:3]):
        Canvas.tile(s, f.sticker_uri(sticker["key"], 260), box.x + 36 + i * 142, y + 104, 130, 130, 24)
    for i, face in enumerate(f.faces[:4]):
        at = box.x + 36 + i * 106
        s.face(face["name"], at, y + 268, 84, B, INK)
        s.text(at + 42, y + 400, face["count"], 34, B, paint("peach", "ink"), "middle")
    s.text(box.x + 36, y + 458, f"一共发了 {comma(f.totals['stickers'])} 张表情包", 29, M, paint("peach", "soft"))
    return s.foot(y + high + G)


def ranking(f: Facts) -> Canvas:
    """The first three as pictures, the others with bars."""
    s = Board(f, "谁最能说")
    first, *others = f.humans[:10]
    y, high = s.top, 2 * U + G
    box = s.photo(first["uid"], 0, 2, y, high)
    s.label(box, f"1  {first['name']}", 42)
    if others:
        colors = ("sky", "pink")
        for i, person in enumerate(others[:2]):
            top = y + i * (U + G)
            box = s.tile(2, 2, top, U, paint(colors[i]))
            Canvas.tile(s, f.avatar(person["uid"], 300), box.x, top, U, U, 44)
            x, ink = box.x + U + 28, paint(colors[i], "ink")
            s.text(x, top + 72, f"{i + 2}  {person['name']}", 36, H, ink, limit=U - 30)
            count = comma(person["messages"])
            s.text(x, top + 158, count, shrink(count, 84, "Outfit800", U - 42), "Outfit800", ink, spacing=-1)
            s.text(x, top + 200, "句", 30, B, paint(colors[i], "soft"))
    y += high + G
    box = s.tile(0, 2, y, U, "#ff7a2f")
    count = comma(first["messages"])
    wide = s.text(box.x + 34, y + 140, count, shrink(count, 124, "Outfit800", 350), "Outfit800", "#ffffff", spacing=-2)
    s.text(box.x + 44 + wide, y + 138, "句", 48, H, "#ffffff")
    share = first["messages"] / f.totals["messages"]
    s.text(box.x + 38, y + 196, f"第一名，占全群 {share * 100:.0f}%", 32, B, "#ffe3d2")
    box = s.tile(2, 1, y, U, paint("lilac"))
    s.text(box.x + 28, y + 128, len(f.humans), 92, ("Outfit800",), paint("lilac", "ink"))
    s.text(box.x + 30, y + 192, "个人说过话", 30, B, paint("lilac", "soft"))
    box = s.tile(3, 1, y, U, paint("mint"))
    share = sum(person["messages"] for person in f.humans[:3]) / f.totals["messages"]
    text = f"{share * 100:.0f}%"
    s.text(box.x + 28, y + 128, text, shrink(text, 80, "Outfit800", U - 60), "Outfit800", paint("mint", "ink"))
    s.text(box.x + 30, y + 192, "是前三名说的", 30, B, paint("mint", "soft"))
    y += U + G
    rest = others[2:]
    if mine := next((person for person in f.humans[10:] if person["uid"] == f.me), None):
        rest = [*rest[:-1], mine]
    if rest:
        box = s.tile(0, 4, y, 56 + 92 * len(rest), paint("butter"))
        for i, person in enumerate(rest):
            yy = y + 74 + i * 92
            s.text(box.x + 54, yy + 14, person["rank"], 38, H, paint("butter", "soft"), "middle")
            s.avatar(person["uid"], box.x + 126, yy, 36)
            name = fit(person["name"], 36, B, 260)
            wide = s.text(box.x + 182, yy + 13, name, 36, B, INK)
            if person["uid"] == f.me:
                s.rect(box.x + 194 + wide, yy - 20, 44, 40, BLUE, 14)
                s.text(box.x + 216 + wide, yy + 9, "你", 26, H, "#ffffff", "middle")
            s.bar(box.x + 500, yy - 10, 310, person["messages"] / first["messages"], "butter", "#f0a500", 22)
            s.text(box.x + box.w - 36, yy + 14, comma(person["messages"]), 40, H, INK, "end")
        y += box.h + G
    return s.foot(y)


def bonds(f: Facts) -> Canvas:
    """The ring of all bonds and the four closest pairs."""
    s = Board(f, "谁和谁走得近")
    y = s.top
    if not f.bonds:
        s.tile(0, 4, y, 2 * U + G, PALE)
        s.text(540, y + 270, "大家还没怎么互相搭话", 48, H, SOFT, "middle")
        return s.foot(y + 2 * (U + G))
    high = 4 * U + 3 * G
    box = s.tile(0, 4, y, high, PALE)
    cx, cy = 540, y + box.h / 2 + 2
    seats, ribbons, inner = ring(f.bonds, 14, cx, cy, radius=390, picture=104, thick=10, broadest=124, gap=13)
    fills = []
    for color in ("#ff8a1f", BLUE):
        stops = f'<stop offset="0.1" stop-color="{color}" stop-opacity="0.4"/><stop offset="1" stop-color="{color}"/>'
        middle = f'gradientUnits="userSpaceOnUse" cx="{cx}" cy="{cy}" r="{inner}"'
        fills.append(s.define(f'<radialGradient id="{{id}}" {middle}>{stops}</radialGradient>'))
    for ribbon in reversed(ribbons):
        fill = fills[0] if "" in ribbon["between"] else fills[1]
        s.path(ribbon["path"], fill, f'opacity="{0.26 + 0.62 * ribbon["strength"]:.2f}"')
    for seat in seats:
        ends = 'stroke-width="10" stroke-linecap="round"'
        s.path(seat["track"], extra=f'stroke="#dbe2f3" {ends}')
        s.path(seat["arc"], extra=f'stroke="{BLUE if seat["uid"] else "#ff8a1f"}" {ends}')
        s.avatar(seat["uid"], seat["x"], seat["y"], 52)
        above = math.sin(seat["angle"]) < -0.05
        s.text(seat["x"], seat["y"] + (-66 if above else 88), f.names[seat["uid"]], 28, B, INK, "middle", limit=170)
    y += high + G
    for i, bond in enumerate(f.bonds[:4]):
        color, (one, two) = ("pink", "butter", "mint", "lilac")[i], bond["between"]
        box = s.tile(i % 2 * 2, 2, y + i // 2 * (182 + G), 182, paint(color))
        s.avatar(one, box.x + 86, box.y + 91, 56)
        s.circle(box.x + 164, box.y + 91, 63, paint(color))
        s.avatar(two, box.x + 164, box.y + 91, 56)
        names = f"{fit(f.names[one], 34, H, 100)} 和 {fit(f.names[two], 34, H, 100)}"
        s.text(box.x + 246, box.y + 82, names, shrink(names, 34, H, 230), H, paint(color, "ink"))
        ways = f"引用 {bond['reply']}  @ {bond['at']}"
        s.text(box.x + 246, box.y + 128, ways, shrink(ways, 28, M, box.w - 270), M, paint(color, "soft"))
    return s.foot(y + -(-min(4, len(f.bonds)) // 2) * (182 + G))


def titles(f: Facts) -> Canvas:
    """A tile for every title, a large one for the one asked for."""
    s = Board(f, "群友称号")
    y, hero = s.top, f.first_title
    if hero is None:
        s.tile(0, 4, y, 2 * U + G, PALE)
        s.text(540, y + 270, "再多聊一会儿，称号就有了", 48, H, SOFT, "middle")
        return s.foot(y + 2 * (U + G))
    high = 2 * U + G
    box = s.photo(hero["uid"], 0, 2, y, high)
    s.label(box, f.names[hero["uid"]], 44)
    box = s.tile(2, 2, y, U, BLUE)
    s.icon(hero["key"], box.x + box.w - 100, y + 34, 64, "#a9bcff", 2.2)
    s.text(box.x + 34, y + 136, hero["name"], shrink(hero["name"], 76, H, 330), H, "#ffffff")
    s.text(box.x + 38, y + 192, hero["why"], shrink(hero["why"], 34, B, box.w - 70), B, "#cfdaff")
    after = hero["next"][:2]
    for i, (uid, value) in enumerate(after):
        color = ("butter", "peach")[i]
        span = 2 // len(after)
        box = s.tile(2 + i * span, span, y + U + G, U, paint(color))
        s.avatar(uid, box.x + 72, box.y + 76, 46)
        size = shrink(str(value), 48, "Outfit800", box.w - 160)
        s.text(box.x + box.w - 28, box.y + 74 + size * 0.36, value, size, "Outfit800", paint(color, "ink"), "end")
        s.text(box.x + 28, box.y + 164, f.names[uid], 32, H, paint(color, "ink"), limit=box.w - 48)
        s.text(box.x + 28, box.y + 204, f"第 {i + 2} 名", 27, M, paint(color, "soft"))
    if not after:
        box = s.tile(2, 2, y + U + G, U, paint("butter"))
        s.text(box.x + 36, box.y + 130, "没人争得过 Ta", 46, H, paint("butter", "ink"))
    y += high + G
    others = [title for title in f.titles if title is not hero]
    at = 0
    while at < len(others):
        left = len(others) - at
        # The last row is filled up with broader tiles.
        spans = {1: (4,), 2: (2, 2), 3: (2, 1, 1)}.get(left, (1, 1, 1, 1))
        col = 0
        for span in spans:
            s.honour(col, span, y, others[at], COLORS[(at + at // 4) % 6])
            col += span
            at += 1
        y += U + G
    return s.foot(y)


def _shares(values: Sequence[float], x: float, y: float, w: float, h: float) -> list[Box]:
    """Boxes whose areas are in proportion to the values, none too thin."""
    # Words are broad, so the boxes are planned in a narrower space.
    wide = 1.75
    x, w = x / wide, w / wide
    areas = [value * w * h / sum(values) for value in values]
    out = []
    while areas:
        side = min(w, h)

        def worst(row: Sequence[float], side: float = side) -> float:
            return max(max(side * side * a / sum(row) ** 2, sum(row) ** 2 / (side * side * a)) for a in row)

        n = 1
        while n < len(areas) and worst(areas[: n + 1]) <= worst(areas[:n]):
            n += 1
        thick, at = sum(areas[:n]) / side, 0.0
        for area in areas[:n]:
            long = area / thick
            out.append(
                Box((x + at) * wide, y, long * wide, thick) if h > w else Box(x * wide, y + at, thick * wide, long)
            )
            at += long
        if h > w:
            y, h = y + thick, h - thick
        else:
            x, w = x + thick, w - thick
        areas = areas[n:]
    return out


def topics(f: Facts) -> Canvas:
    """Words on tiles as large as they were often said."""
    s = Board(f, f"{f.lately}在聊什么")
    y = s.top
    words = sorted(f.topics[:18], key=lambda word: -word["count"])
    if not words:
        s.tile(0, 4, y, 2 * U + G, PALE)
        s.text(540, y + 270, "说得还太少，看不出在聊什么", 48, H, SOFT, "middle")
        return s.foot(y + 2 * (U + G))
    high = min(1120, 260 + 52 * len(words))
    boxes = _shares([word["count"] ** 1.25 for word in words], LEFT - 8, y - 8, WIDE + 16, high + 16)
    for i, (word, box) in enumerate(zip(words, boxes, strict=True)):
        color = COLORS[i * 3 % 7]
        fill, ink, soft = (
            (BLUE, "#ffffff", "#cfdaff") if i == 0 else (paint(color), paint(color, "ink"), paint(color, "soft"))
        )
        box = Box(box.x + 8, box.y + 8, box.w - 16, box.h - 16)
        s.rect(*box, fill, min(44, box.h * 0.3))
        size = min((box.w - 40) / width(word["text"], 1, H), box.h * 0.46, 150)
        middle = box.x + box.w / 2
        s.text(middle, box.y + box.h / 2 + size * 0.24, word["text"], size, H, ink, "middle")
        s.text(
            middle,
            box.y + box.h / 2 + size * 0.24 + max(30, size * 0.52),
            f"{word['count']} 次",
            max(22, min(34, size * 0.38)),
            B,
            soft,
            "middle",
        )
    y += high + G
    said = [word for word in words if word["who"]][:2]
    for i, word in enumerate(said):
        color, span = ("peach", "mint")[i], 4 // len(said)
        box = s.tile(i * span, span, y, 200, paint(color))
        s.avatar(word["who"], box.x + 98, y + 100, 62)
        text = f"「{word['text']}」"
        s.text(box.x + 172, y + 88, text, shrink(text, 40, H, box.w - 200), H, paint(color, "ink"), limit=box.w - 190)
        name = fit(f.names[word["who"]], 30, B, box.w - 190 - width(f"说了 {word['times']} 次", 30, B))
        s.text(box.x + 186, y + 138, f"{name}说了 {word['times']} 次", 30, B, paint(color, "soft"))
    return s.foot(y + (200 + G if said else 0))


def faces(f: Facts) -> Canvas:
    """Stickers as tiles, small faces in a row."""
    s = Board(f, "大家爱用什么表情")
    y = s.top
    if f.stickers:
        top, *more = f.stickers[:9]
        high = 2 * U + G
        box = Box(LEFT, y, high, high)
        s.tile_of(f.sticker_uri(top["key"], 600), box)
        s.label(box, f"{top['count']} 次", 46)
        spots = [(col, row) for row in (0, 1) for col in (2, 3)] + [(col, 2) for col in range(4)]
        if len(more) not in (4, 8):
            more = more[: 4 * (len(more) // 4)] or more
        for sticker, (col, row) in zip(more, spots, strict=False):
            box = Box(LEFT + col * (U + G), y + row * (U + G), U, U)
            s.tile_of(f.sticker_uri(sticker["key"], 300), box)
            s.label(box, str(sticker["count"]), 30)
        y += (3 if len(more) > 4 else 2) * (U + G)
    if used := f.faces[:6]:
        box = s.tile(0, 4, y, 262, paint("butter"))
        for i, face in enumerate(used):
            cx = box.x + (i + 0.5) * (box.w - 40) / len(used) + 20
            s.face(face["name"], cx - 56, y + 34, 112, B, INK)
            s.text(cx, y + 212, face["count"], 46, H, paint("butter", "ink"), "middle")
        y += 262 + G
    if f.stickers or f.faces:
        box = s.tile(0, 1, y, U, paint("sky"))
        count = comma(f.totals["stickers"])
        s.text(box.x + 28, y + 128, count, shrink(count, 88, H, U - 50), H, paint("sky", "ink"))
        s.text(box.x + 30, y + 192, "张表情包", 30, B, paint("sky", "soft"))
        box = s.tile(1, 1, y, U, paint("mint"))
        count = comma(f.totals["faces"])
        s.text(box.x + 28, y + 128, count, shrink(count, 88, H, U - 50), H, paint("mint", "ink"))
        s.text(box.x + 30, y + 192, "个小表情", 30, B, paint("mint", "soft"))
        if hero := f.title("stickers"):
            s.honour(2, 2, y, hero, "pink")
        else:
            box = s.tile(2, 2, y, U, paint("pink"))
            s.text(box.x + 36, y + 130, "大户还没出现", 46, H, paint("pink", "ink"))
        y += U + G
    else:
        s.tile(0, 4, y, 2 * U + G, PALE)
        s.text(540, y + 270, "还没人发过表情", 48, H, SOFT, "middle")
        y += 2 * (U + G)
    return s.foot(y)


def hours(f: Facts) -> Canvas:
    """The best hour, every hour of every day, and who is up when."""
    s = Board(f, "群里几点最热闹")
    y, best = s.top, max(range(24), key=lambda hour: f.clock[hour])
    spoken, most = max(1, f.data["spoken"]), max(f.clock) or 1
    box = s.tile(0, 4, y, 2 * U + G, BLUE)
    text = hour_words(best)
    s.text(box.x + 34, y + 186, text, shrink(text, 168, H, 740), H, "#ffffff")
    each = "平均每天" if spoken > 1 else "一共"
    s.text(box.x + box.w - 44, y + 120, f"{f.clock[best] / spoken:.0f} 句", 56, H, "#ffe14a", "end")
    s.text(box.x + box.w - 44, y + 172, each, 32, B, "#cfdaff", "end")
    step = (box.w - 88) / 24
    for hour, count in enumerate(f.clock):
        tall = max(8, 190 * count / most)
        color = "#ffe14a" if hour == best else "#8ea8ff"
        s.rect(box.x + 44 + hour * step, y + box.h - 74 - tall, step * 0.7, tall, color, 8)
        if hour % 6 == 0:
            s.text(box.x + 44 + hour * step, y + box.h - 30, f"{hour} 点", 28, B, "#b6c6ff")
    y += box.h + G
    rows = f.data["grid"]
    if len(rows) > 1:
        size, left = 34.6, LEFT + 134
        box = s.tile(0, 4, y, 64 + len(rows) * size + 34, PALE)
        top = max(max(row["hours"]) for row in rows) or 1
        for i, row in enumerate(rows):
            yy = y + 34 + i * size
            s.text(left - 22, yy + 26, row["label"], 27, B, SOFT, "end")
            for hour, count in enumerate(row["hours"]):
                color = mix("#d9e3ff", BLUE, (count / top) ** 0.6) if count else "#e6ebf7"
                s.rect(left + hour * size, yy, size - 5, size - 5, color, 9)
        for hour in range(0, 24, 6):
            s.text(left + hour * size, y + box.h - 24, f"{hour} 点", 25, B, SOFT)
        y += box.h + G
    shown = [title for key in ("night", "early") if (title := f.title(key))]
    for i, title in enumerate(shown):
        s.honour(i * 4 // len(shown), 4 // len(shown), y, title, ("lilac", "butter")[i])
    y += (U + G) if shown else 0
    if quiet := f.data["silence"]:
        box = s.tile(0, 4, y, 124, paint("mint"))
        wide = s.text(box.x + 36, y + 77, "最安静", 42, H, paint("mint", "ink"))
        text = f"{quiet['from']}到{quiet['to']}，{quiet['hours']:.0f} 个小时没人说话"
        s.text(box.x + 64 + wide, y + 75, text, shrink(text, 36, B, 760), B, paint("mint", "soft"))
        y += 124 + G
    return s.foot(y)


def person(f: Facts) -> Canvas:
    """One member, tile by tile."""
    p = f.person
    uid = p["uid"]
    s = Board(f, f"{p['name']}的{'这几天' if f.lately == '最近' and f.days < 10 else f.phrase}")
    y = s.top
    s.photo(uid, 0, 2, y, 2 * U + G)
    box = s.tile(2, 2, y, U, "#ff7a2f")
    count = comma(p["messages"])
    wide = s.text(box.x + 34, y + 140, count, shrink(count, 124, "Outfit800", 350), "Outfit800", "#ffffff", spacing=-2)
    s.text(box.x + 44 + wide, y + 138, "句", 48, H, "#ffffff")
    note = (
        f"全群第 {p['rank']}，占 {max(1, p['share'] * 100):.0f}%"
        if uid
        else f"大家说了 {comma(f.totals['messages'])} 句"
    )
    s.text(box.x + 38, y + 196, note, 32, B, "#ffe3d2")
    first = uid and p["places"]["photos"] == 1 and p["photos"]
    figures = [(p["chars"], "打字", "butter")]
    if p["photos"] >= p["stickers"]:
        figures.append((p["photos"], "图，全群最多" if first else "张图", "sky"))
    else:
        figures.append((p["stickers"], "张表情包", "sky"))
    for i, (value, label, color) in enumerate(figures):
        box = s.tile(2 + i, 1, y + U + G, U, paint(color))
        size = shrink(comma(value), 88, ("Outfit800",), U - 50)
        s.text(box.x + 28, box.y + 118, comma(value), size, ("Outfit800",), paint(color, "ink"))
        s.text(box.x + 30, box.y + 190, label, 28, B, paint(color, "soft"))
    y += 2 * (U + G)
    box = s.tile(0, 4, y, 294, paint("blue"))
    s.text(box.x + 36, y + 68, "几点冒泡", 42, H, paint("blue", "ink"))
    best, most = max(range(24), key=lambda hour: p["hours"][hour]), max(p["hours"]) or 1
    s.text(box.x + box.w - 36, y + 66, f"最爱{hour_words(best)}", 32, B, paint("blue", "soft"), "end")
    step = (box.w - 72) / 24
    for hour, count in enumerate(p["hours"]):
        tall = max(8, 124 * count / most)
        s.rect(
            box.x + 36 + hour * step,
            y + 230 - tall,
            step * 0.7,
            tall,
            BLUE if hour == best else paint("blue", "mid"),
            7,
        )
        if hour % 6 == 0:
            s.text(box.x + 36 + hour * step, y + 270, f"{hour} 点", 27, B, paint("blue", "soft"))
    y += 294 + G
    high = 2 * U + G
    box = s.tile(0, 2, y, high, paint("pink"))
    s.text(box.x + 36, y + 70, "和谁走得近", 42, H, paint("pink", "ink"))
    friends = p["friends"][:4]
    if friends:
        _people(s, box, y + 144, [(x["uid"], x["weight"], "") for x in friends], "pink", "#ff4f7d", 90)
    else:
        s.text(box.x + 36, y + 150, "还没和谁搭过话", 34, B, paint("pink", "soft"))
    box = s.tile(2, 2, y, U, paint("lilac"))
    s.text(box.x + 36, y + 70, "称号", 42, H, paint("lilac", "ink"))
    held = [title["name"] for title in f.titles_of(uid)]
    x, yy = box.x + 32, y + 100
    for name in held:
        wide = width(name, 30, B) + 40
        if x + wide > box.x + box.w - 20:
            x, yy = box.x + 32, yy + 66
        if yy > box.y + box.h - 60:
            break
        s.rect(x, yy, wide, 54, BG, 27)
        s.text(x + wide / 2, yy + 38, name, 30, B, paint("lilac", "ink"), "middle")
        x += wide + 12
    if not held:
        note = f"半夜说了 {p['night']} 句" if p["night"] else f"有 {p['days']} 天在说话"
        s.text(box.x + 36, y + 140, "这次还没有" if uid else f"{f.bot}不参加评选", 34, B, paint("lilac", "soft"))
        s.text(box.x + 36, y + 190, note, 34, B, paint("lilac", "soft"))
    box = s.tile(2, 2, y + U + G, U, paint("mint"))
    s.text(box.x + 36, box.y + 70, "口头禅", 42, H, paint("mint", "ink"))
    words = [word["text"] for word in p["words"][:7]]
    s.flow(box, box.y + 134, words, (46, 42, 40, 36, 34), "mint")
    if not words:
        if used := p["faces"][:4]:
            for i, face in enumerate(used):
                s.face(face["name"], box.x + 36 + i * 108, box.y + 104, 92, B, INK)
        else:
            s.text(box.x + 36, box.y + 140, "说得还太少", 34, B, paint("mint", "soft"))
    return s.foot(y + high + G)


def pair(f: Facts) -> Canvas:
    """Two members next to each other, and everything between them."""
    p = f.pair
    a, b = p["a"], p["b"]
    s = Board(f, f"{fit(f.names[a], 48, H, 250)}和{fit(f.names[b], 48, H, 250)}")
    y, high = s.top, 2 * U + G
    for col, uid in ((0, a), (2, b)):
        s.label(s.photo(uid, col, 2, y, high), f.names[uid], 42)
    s.circle(540, y + high / 2, 74, BG)
    s.circle(540, y + high / 2, 60, "#ff4f7d" if p["rank"] else "#c5c9d3")
    s.icon("pair", 540 - 31, y + high / 2 - 29, 62, "#ffffff", 2.4)
    y += high + G
    if not p["rank"]:
        box = s.tile(0, 4, y, U, PALE)
        s.text(540, y + 112, "还没搭过话", 64, H, INK, "middle")
        s.text(540, y + 172, "先打个招呼吧", 36, B, SOFT, "middle")
        return s.foot(y + U + G)
    box = s.tile(0, 2, y, U, "#ff4f7d")
    s.text(box.x + 34, y + 132, p["level"], shrink(p["level"], 92, H, box.w - 60), H, "#ffffff")
    s.text(box.x + 38, y + 192, f"全群 {p['of']} 对里排第 {p['rank']}", 32, B, "#ffd9e3")
    ways = [
        (sum(p["reply"]), "次引用", "butter"),
        (sum(p["at"]), "次 @", "sky"),
        (sum(p["turn"]), "次接话", "mint"),
        (sum(p["poke"]), "次戳", "lilac"),
    ]
    ways = sorted(ways, key=lambda way: way[0] == 0)[:2]
    for i, (value, label, color) in enumerate(ways):
        box = s.tile(2 + i, 1, y, U, paint(color))
        size = shrink(comma(value), 92, ("Outfit800",), U - 50)
        s.text(box.x + 28, y + 126, comma(value), size, ("Outfit800",), paint(color, "ink"))
        s.text(box.x + 30, y + 192, label, 30, B, paint(color, "soft"))
    y += U + G
    one, two = p["sought"]
    box = s.tile(0, 4, y, 236, paint("peach"))
    s.text(box.x + 36, y + 70, "谁更主动", 42, H, paint("peach", "ink"))
    verdict = (
        "一样多"
        if one == two
        else f"{fit(f.names[a if one > two else b], 32, B, 300)}多找了 {comma(abs(one - two))} 次"
    )
    s.text(box.x + box.w - 36, y + 68, verdict, 32, B, paint("peach", "soft"), "end")
    x, w = box.x + 130, box.w - 260
    share = one / (one + two) if one + two else 0.5
    s.avatar(a, box.x + 78, y + 154, 42)
    s.avatar(b, box.x + box.w - 78, y + 154, 42)
    long = max(90, min(w - 90, w * share)) - 4
    s.rect(x, y + 122, long, 64, "#ff7a2f", 20)
    s.rect(x + long + 8, y + 122, w - long - 8, 64, "#ffb98f", 20)
    s.text(x + 24, y + 169, one, 42, H, "#ffffff")
    s.text(x + w - 24, y + 169, two, 42, H, paint("peach", "ink"), "end")
    y += 236 + G
    words = [word["text"] for word in p["words"][:7]]
    if len(f.steps) > 1:
        box = s.tile(0, 2 if words else 4, y, 290, paint("blue"))
        s.text(box.x + 36, y + 70, "哪天聊得多", 42, H, paint("blue", "ink"))
        most, step = max(p["steps"]) or 1, (box.w - 72) / len(f.steps)
        size = min(26, (step - 8) / max(width(day["label"], 1, B) for day in f.steps))
        for i, (day, count) in enumerate(zip(f.steps, p["steps"], strict=True)):
            tall = max(8, 118 * count / most)
            s.rect(
                box.x + 36 + i * step,
                y + 226 - tall,
                step - 12,
                tall,
                BLUE if count == most else paint("blue", "mid"),
                10,
            )
            s.text(
                box.x + 36 + i * step + step / 2 - 6, y + 262, day["label"], size, B, paint("blue", "soft"), "middle"
            )
    if words:
        col = 2 if len(f.steps) > 1 else 0
        box = s.tile(col, 4 - col, y, 290, paint("lilac"))
        s.text(box.x + 36, y + 70, "都爱聊", 42, H, paint("lilac", "ink"))
        s.flow(box, y + 142, words, (52, 46, 42, 38, 36), "lilac")
    if words or len(f.steps) > 1:
        y += 290 + G
    return s.foot(y)


def menu(f: Facts) -> Canvas:
    """Every question on a tile of its own."""
    s = Board(f, "想看什么，直接问我")
    y = s.top
    s.photo("", 0, 1, y, U)
    box = s.tile(1, 3, y, U, BLUE)
    first, *rest = f.menu
    s.text(box.x + 36, y + 100, first["ask"], 64, H, "#ffffff")
    s.text(box.x + 38, y + 152, first["tease"], 32, B, "#cfdaff", limit=box.w - 180)
    s.text(box.x + 38, y + 200, f"@{f.bot}，或者喊一声「{f.bot}」", 28, M, "#a9bcff", limit=box.w - 60)
    s.icon(first["kind"], box.x + box.w - 112, y + 36, 72, "#a9bcff", 2)
    y += U + G
    for i, row in enumerate(rest):
        col, span, color = i % 2 * 2, 2, COLORS[(i + i // 2) % 7]
        if len(rest) % 2 and i == len(rest) - 1:
            span = 4
        box = s.tile(col, span, y, 176, paint(color))
        s.rect(box.x + 28, y + 40, 96, 96, BG, 30)
        s.icon(row["kind"], box.x + 28 + 24, y + 40 + 24, 48, paint(color, "full"), 2.5)
        room = box.w - 176
        size, lines = settle(row["tease"], 27, M, room)
        top = y + (70 if len(lines) > 1 else 82)
        s.text(box.x + 150, top, row["ask"], shrink(row["ask"], 38, H, room), H, paint(color, "ink"), limit=room)
        s.lines(box.x + 150, top + 42, lines, size, 34, M, paint(color, "soft"))
        if i % 2 or i == len(rest) - 1:
            y += 176 + G
    box = s.tile(0, 4, y, 366, PALE)
    s.text(box.x + 36, y + 68, "样子也能换，说「换成漫画版」就行", 38, H, INK, limit=box.w - 70)
    sample(s, box.x + 40, y + 100, box.w - 80, 188, B, INK)
    y += 366 + G
    box = s.tile(0, 4, y, 112, paint("butter"))
    text = "昨天、上周、12 月 20 号，哪天都行，一次要几张也行"
    s.text(540, y + 69, text, shrink(text, 36, B, box.w - 70), B, paint("butter", "ink"), "middle")
    s.h = round(y + 112 + 38)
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
