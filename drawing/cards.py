"""抽卡: every member, word and sticker is a card, the rarer the more there is of it."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from .canvas import Canvas
from .color import mix
from .facts import Facts, comma, hour_words
from .samples import sample
from .shapes import polar, ring, shape
from .text import fit, in_a_row, settle, shrink, width

BG, PATTERN, DEEP, WEB = "#3b2c96", "#4a3aa8", "#2a1e74", "#5a48bd"
GOLD, STAR, CREAM, PALE, PINK = "#ffd36a", "#ffb21a", "#fff7e2", "#c3b8f5", "#ff8fc7"
S9, S7 = "Serif900", "Serif700"
# Frame, plate, text on the plate, softer text, stars.
RARE = {
    "SSR": ("#ffcf5c", "#fff1c9", "#7a4a00", "#a77a2d", 5),
    "SR": ("#d79bff", "#f3e2ff", "#5b1f94", "#8a55bd", 4),
    "R": ("#86c5ff", "#dcefff", "#154a8a", "#4a79b3", 3),
}
KINDS = ("SSR", "SR", "R")
LEFT, RIGHT, WIDE = 48, 1032, 984
# Two hours each, from 23 o'clock.
WATCHES = "子丑寅卯辰巳午未申酉戌亥"


def notch(x: float, y: float, w: float, h: float, r: float) -> str:
    """The path of a card with its corners bitten off round."""
    return (
        f"M{x + r:.1f} {y:.1f}H{x + w - r:.1f}A{r:.1f} {r:.1f} 0 0 0 {x + w:.1f} {y + r:.1f}V{y + h - r:.1f}"
        f"A{r:.1f} {r:.1f} 0 0 0 {x + w - r:.1f} {y + h:.1f}H{x + r:.1f}A{r:.1f} {r:.1f} 0 0 0 {x:.1f} {y + h - r:.1f}"
        f"V{y + r:.1f}A{r:.1f} {r:.1f} 0 0 0 {x + r:.1f} {y:.1f}Z"
    )


def spark(x: float, y: float, r: float) -> str:
    """The path of a four-pointed glint with hollow sides."""
    k = r * 0.16
    return (
        f"M{x:.1f} {y - r:.1f}Q{x + k:.1f} {y - k:.1f} {x + r:.1f} {y:.1f}Q{x + k:.1f} {y + k:.1f} {x:.1f} {y + r:.1f}"
        f"Q{x - k:.1f} {y + k:.1f} {x - r:.1f} {y:.1f}Q{x - k:.1f} {y - k:.1f} {x:.1f} {y - r:.1f}Z"
    )


class Table(Canvas):
    """The violet cloth the cards are laid on."""

    def __init__(self, facts: Facts, title: str = "", note: str = ""):
        super().__init__(facts, bg=BG)
        marks = []
        for row in range(42):
            for col in range(14):
                x, y = col * 84 + (42 if row % 2 else 0), row * 84 + 30
                marks.append(spark(x, y, 13 if (row + col) % 3 == 0 else 6))
        self.path("".join(marks), PATTERN)
        if title:
            size = shrink(title, 132, S9, 940)
            self.text(540, 176, title, size, S9, CREAM, "middle", spacing=size * 0.076)
            self.text(540, 246, note or self.about(34, WIDE), 34, S7, PALE, "middle", limit=WIDE + 1)

    def about(self, size: float, limit: float) -> str:
        """Which group and when; of a long name something is cut, the dates stay."""
        dates = f"  {self.facts.dates}"
        return fit(self.facts.group, size, S7, limit - width(dates, size, S7)) + dates

    def divider(self, y: float, wide: float = 420) -> None:
        """A gold line with a glint in the middle."""
        self.line(540 - wide, y, 540 - 34, y, GOLD, 3)
        self.line(540 + 34, y, 540 + wide, y, GOLD, 3)
        self.path(spark(540, y, 20) + spark(540 - wide, y, 9) + spark(540 + wide, y, 9), GOLD)

    def stars(self, x: float, y: float, count: int, r: float, color: str, rim: str) -> None:
        """A row of stars around a point."""
        look = f'stroke="{rim}" stroke-width="{r * 0.36:.1f}" stroke-linejoin="round" paint-order="stroke"'
        for i in range(count):
            middle = x + (i - (count - 1) / 2) * r * 1.9
            points = [polar(middle, y, r if k % 2 == 0 else r * 0.46, k * 36) for k in range(10)]
            self.path(shape(points), color, look)

    def outlined(self, x: float, y: float, text: Any, size: float, rim: str, anchor: str = "start") -> None:
        """White lettering with a rim, such as SSR on a picture."""
        look = f'stroke="{rim}" stroke-width="{size * 0.18:.1f}" stroke-linejoin="round" paint-order="stroke"'
        self.text(x, y, text, size, S9, "#ffffff", anchor, extra=look)

    def framed(self, uid: str, x: float, y: float, side: float, color: str, rim: float = 6) -> None:
        """A small portrait with bitten corners in a frame."""
        cut = side * 0.1
        self.path(notch(x - rim, y - rim, side + 2 * rim, side + 2 * rim, cut + 2), color)
        clip = self.clip(f'<path d="{notch(x, y, side, side, cut)}"/>')
        self.image(self.facts.avatar(uid, side * 1.3), x, y, side, side, clip)

    def plate(self, x: float, y: float, w: float, h: float, kind: str) -> tuple[str, str]:
        """An empty card; returns the colours of the text on it."""
        frame, pale, ink, soft, _ = RARE[kind]
        cut = min(20, w * 0.055)
        self.path(notch(x, y, w, h, cut), frame)
        self.path(notch(x + 6, y + 6, w - 12, h - 12, cut), pale)
        inner = f'stroke="{frame}" stroke-width="1.8"'
        self.path(notch(x + 12, y + 12, w - 24, h - 24, cut), extra=inner)
        return ink, soft

    def card(
        self, x: float, y: float, w: float, plate: float, kind: str, uri: str, name: str, note: str, label: str = ""
    ) -> None:
        """A card with a picture, stars on the seam, and two lines of text below."""
        frame, pale, ink, _, count = RARE[kind]
        edge, cut, h = max(6, round(w * 0.024)), max(12, round(w * 0.055)), w + plate
        side = w - 2 * edge
        self.path(notch(x, y, w, h, cut), frame)
        clip = self.clip(f'<path d="{notch(x + edge, y + edge, w - 2 * edge, h - 2 * edge, cut)}"/>')
        self.open(f'clip-path="{clip}"')
        self.image(uri, x + edge, y + edge, side, side)
        self.rect(x, y + edge + side, w, plate, pale)
        self.rect(x, y + edge + side - edge / 2, w, edge, frame)
        self.close()
        inner = f'stroke="{frame}" stroke-width="{max(1.6, edge / 4):.1f}"'
        self.path(notch(x + edge * 2, y + edge * 2, w - 4 * edge, h - 4 * edge, cut), extra=inner)
        self.stars(x + w / 2, y + edge + side, count, max(9, w * 0.044), STAR if kind == "SSR" else frame, ink)
        size = w * 0.115 if w > 200 else 29
        room = w - 4 * edge - 8
        size = shrink(name, size, S9, room, 0.72)
        if name:
            self.text(x + w / 2, y + edge + side + plate * 0.52, name, size, S9, ink, "middle", limit=room)
        size = w * 0.09 if w > 200 else 25
        down = 0.82 if name else 0.68
        self.text(x + w / 2, y + edge + side + plate * down, note, size, S7, ink, "middle", limit=room)
        if label:
            self.outlined(x + w * 0.084, y + w * 0.186, label, w * 0.138, ink)

    def foot(self, y: float) -> Table:
        """What to ask for next."""
        self.divider(y)
        self.text(540, y + 72, f"跟{self.facts.bot}说一声，接着抽", 36, S9, GOLD, "middle", limit=WIDE)
        size, labels = in_a_row(self.facts.hints, 34, S7, WIDE, pad=0.9, gap=0.6)
        at = 540 - (sum(wide for _, wide in labels) + size * 0.6 * (len(labels) - 1)) / 2
        for text, wide in labels:
            self.path(notch(at, y + 104, wide, 76, 12), GOLD)
            self.path(notch(at + 3, y + 107, wide - 6, 70, 12), DEEP)
            self.text(at + wide / 2, y + 142 + size * 0.36, text, size, S7, CREAM, "middle")
            at += wide + size * 0.6
        self.h = round(y + 104 + 76 + 60)
        return self


def _deal(items: Sequence[Any], y: float, w: float, gap: float, draw: Callable[[int, Any, float, float], None]) -> None:
    """Lay cards of one size next to each other, in the middle of the table."""
    start = 540 - (len(items) * w + (len(items) - 1) * gap) / 2
    for i, item in enumerate(items):
        draw(i, item, start + i * (w + gap), y)


def _pull(s: Table, y: float, items: Sequence[Any], look: Callable[[Any, float], tuple[str, str, str]]) -> float:
    """Up to ten cards in three rows, the best ones large; returns the end."""
    rows = ((2, 478, 158, 28, "SSR"), (3, 312, 122, 24, "SR"), (5, 182.4, 106, 18, "R"))
    at = 0
    for count, w, plate, gap, kind in rows:
        part = items[at : at + count]
        if not part:
            break

        def draw(_: int, item: Any, x: float, y: float, w: float = w, plate: float = plate, kind: str = kind) -> None:
            uri, name, note = look(item, w * 1.25)
            s.card(x, y, w, plate, kind, uri, name, note, kind if w > 200 else "")

        _deal(part, y, w, gap, draw)
        y += w + plate + 27
        at += count
    return y - 27


def _rarity(rank: int) -> str:
    return "SSR" if rank <= 2 else "SR" if rank <= 5 else "R"


def overview(f: Facts) -> Canvas:
    """Ten pulls: the most talkative members as cards."""
    ten = f.humans[:10]
    s = Table(f, "本期十连" if len(ten) == 10 else "本期出场")
    y = _pull(s, 306, ten, lambda p, side: (f.avatar(p["uid"], side), p["name"], f"{comma(p['messages'])} 句"))
    y += 60
    s.divider(y)
    s.text(540, y + 78, f"大家一共说了 {comma(f.totals['messages'])} 句", 46, S9, GOLD, "middle")
    s.text(540, y + 138, f"{f.busiest['when']}最热闹，一小时 {f.busiest['count']} 句", 36, S7, CREAM, "middle")
    y += 138
    if words := [word["text"] for word in f.topics[:5]]:
        s.text(540, y + 54, f"都在聊 {'、'.join(words)}", 36, S7, CREAM, "middle", limit=940)
        y += 54
    return s.foot(y + 72)


def ranking(f: Facts) -> Canvas:
    """The winner on a broad card, two more below, the others as plates."""
    s = Table(f, "话痨排行")
    top, *others = f.humans[:10]
    most = top["messages"]

    def bar(x: float, y: float, w: float, h: float, share: float, kind: str) -> None:
        frame, _, ink, _, _ = RARE[kind]
        s.path(notch(x, y, w, h, h * 0.36), mix(frame, "#ffffff", 0.5))
        s.path(notch(x, y, max(h * 1.2, w * share), h, h * 0.36), STAR if kind == "SSR" else frame)
        s.path(notch(x, y, w, h, h * 0.36), extra=f'stroke="{ink}" stroke-width="2.4"')

    def own(x: float, y: float, size: float, person: dict[str, Any], ink: str, pale: str) -> None:
        if person["uid"] == f.me:
            s.path(notch(x, y - size * 1.12, size * 1.56, size * 1.5, size * 0.28), ink)
            s.text(x + size * 0.78, y, "你", size, S9, pale, "middle")

    # The first
    y, h = 306, 440
    ink, soft = s.plate(LEFT, y, WIDE, h, "SSR")
    s.framed(top["uid"], LEFT + 38, y + 38, h - 76, RARE["SSR"][0])
    s.outlined(LEFT + 58, y + 130, "1", 104, ink)
    x = LEFT + h + 18
    size = shrink(top["name"], 84, S9, 400)
    w = s.text(x, y + 122, top["name"], size, S9, ink, limit=420)
    own(x + w + 20, y + 116, 32, top, ink, RARE["SSR"][1])
    s.stars(x + 96, y + 172, 5, 20, STAR, ink)
    count = comma(top["messages"])
    w = s.text(x, y + 316, count, shrink(count, 132, S9, 430), S9, ink)
    s.text(x + w + 16, y + 314, "句", 52, S9, soft)
    share = top["messages"] / f.totals["messages"]
    s.text(
        x, y + 384, f"占全群 {share * 100:.0f}%，平均一句 {round(top['chars'] / most)} 个字", 32, S7, soft, limit=480
    )
    y += h + 24

    # The second and third
    def second(i: int, person: dict[str, Any], x: float, y: float) -> None:
        kind = "SSR" if i == 0 else "SR"
        ink, soft = s.plate(x, y, 480, 236, kind)
        s.framed(person["uid"], x + 28, y + 28, 180, RARE[kind][0])
        s.outlined(x + 40, y + 88, i + 2, 62, ink)
        size = shrink(person["name"], 46, S9, 180)
        w = s.text(x + 234, y + 84, person["name"], size, S9, ink, limit=196)
        own(x + 246 + w, y + 80, 24, person, ink, RARE[kind][1])
        count = comma(person["messages"])
        w = s.text(x + 234, y + 172, count, shrink(count, 74, S9, 176), S9, ink)
        s.text(x + 244 + w, y + 170, "句", 32, S9, soft)

    _deal(others[:2], y, 480, 24, second)
    y += (236 + 24) if others else 0
    rest = others[2:]
    mine = next((person for person in f.humans[10:] if person["uid"] == f.me), None)
    if mine:
        rest = [*rest[:-1], mine]
    for person in rest:
        kind = "SR" if person["rank"] <= 5 else "R"
        ink, soft = s.plate(LEFT, y, WIDE, 104, kind)
        s.text(LEFT + 60, y + 68, person["rank"], 44, S9, ink, "middle")
        s.framed(person["uid"], LEFT + 104, y + 20, 64, RARE[kind][0], 3)
        w = s.text(LEFT + 194, y + 66, person["name"], shrink(person["name"], 38, S9, 210), S9, ink, limit=216)
        own(LEFT + 208 + w, y + 63, 24, person, ink, RARE[kind][1])
        bar(LEFT + 476, y + 38, 296, 28, person["messages"] / most, kind)
        s.text(RIGHT - 34, y + 67, comma(person["messages"]), 42, S9, ink, "end")
        y += 118
    return s.foot(y + 46)


def bonds(f: Facts) -> Canvas:
    """The magic circle that shows who belongs together."""
    s = Table(f, "群友羁绊")
    if not f.bonds:
        s.text(540, 560, "羁绊还在路上，多聊几句吧", 52, S9, GOLD, "middle")
        return s.foot(700)
    cx, cy = 540, 806
    seats, ribbons, inner = ring(f.bonds, 12, cx, cy, radius=398, picture=128, thick=8, broadest=128, gap=20)
    s.circle(cx, cy, inner + 22, DEEP)
    for far, wide in ((inner + 22, 3), (inner + 12, 1.6)):
        s.circle(cx, cy, far, "none", f'stroke="{GOLD}" stroke-width="{wide}"')
    n = max(6, len(seats))
    for turn in (0, 1):
        points = [polar(cx, cy, inner - 8, (i * 2 + turn) * 360 / n) for i in range(n // 2)]
        s.path(shape(points), extra=f'stroke="{WEB}" stroke-width="2.4"')
    s.circle(cx, cy, inner * 0.5, "none", f'stroke="{WEB}" stroke-width="2.4"')
    s.path("".join(spark(*polar(cx, cy, inner + 17, (i + 0.5) * 120 / n), 5) for i in range(n * 3)), GOLD)
    # Weak bonds sink into the violet, strong ones are gold.
    for ribbon in reversed(ribbons):
        weak, strong = ("#6a3fae", "#ff9ccf") if "" in ribbon["between"] else ("#5a47bd", "#ffd76e")
        power = min(1, max(0, (ribbon["strength"] - 0.12) / 0.6)) ** 1.1
        rim = f'stroke="{DEEP}" stroke-width="{1.6 if ribbon["strength"] > 0.3 else 0}"'
        s.path(ribbon["path"], mix(weak, strong, power), rim)
    for seat in seats:
        uid, x, y, side = seat["uid"], seat["x"], seat["y"], 124
        s.framed(uid, x - side / 2, y - side / 2, side, GOLD if uid else PINK, 7)
        name = fit(f.names[uid], 27, S9, 140)
        w = width(name, 27, S9) + 32
        s.path(notch(x - w / 2, y + side / 2 - 18, w, 42, 7), CREAM)
        s.text(x, y + side / 2 + 13, name, 27, S9, DEEP, "middle")
    s.divider(1360)

    def draw(i: int, bond: dict[str, Any], x: float, y: float) -> None:
        kind = KINDS[i]
        ink, soft = s.plate(x, y, 312, 296, kind)
        a, b = bond["between"]
        s.framed(a, x + 38, y + 36, 108, RARE[kind][0], 4)
        s.framed(b, x + 166, y + 36, 108, RARE[kind][0], 4)
        names = f"{fit(f.names[a], 34, S9, 118)} × {fit(f.names[b], 34, S9, 118)}"
        s.text(x + 156, y + 200, names, 34, S9, ink, "middle")
        s.text(x + 156, y + 250, f"亲密度 {comma(bond['weight'])}", 31, S7, soft, "middle")

    _deal(f.bonds[:3], 1410, 312, 24, draw)
    return s.foot(1410 + 296 + 60)


def titles(f: Facts) -> Canvas:
    """A book of titles: the one asked for on a broad card, the others as medals."""
    s = Table(f, "称号图鉴")
    hero = f.first_title
    if hero is None:
        s.text(540, 560, "图鉴还是空的，多聊一会儿就有了", 52, S9, GOLD, "middle")
        return s.foot(700)
    y, h = 306, 440
    ink, soft = s.plate(LEFT, y, WIDE, h, "SSR")
    s.framed(hero["uid"], LEFT + 38, y + 38, h - 76, RARE["SSR"][0])
    x = LEFT + h + 18
    s.text(x, y + 118, hero["name"], shrink(hero["name"], 80, S9, 480), S9, ink)
    s.stars(x + 96, y + 166, 5, 20, STAR, ink)
    name = f.names[hero["uid"]]
    s.text(x, y + 256, name, shrink(name, 58, S9, 480), S9, ink, limit=490)
    s.text(x, y + 306, hero["why"], 34, S7, soft, limit=490)
    at = x + 4
    for uid, value in hero["next"]:
        s.framed(uid, at, y + 338, 56, RARE["SSR"][0], 3)
        s.text(at + 72, y + 362, fit(f.names[uid], 26, S9, 140), 26, S9, ink)
        s.text(at + 72, y + 393, value, 26, S7, soft)
        at += 236
    y += h + 28

    def medal(_: int, title: dict[str, Any], x: float, y: float) -> None:
        kind = "SR" if title["key"] in ("most", "wanted", "fan", "early", "night") else "R"
        ink, soft = s.plate(x, y, 312, 330, kind)
        cx = x + 156
        s.circle(cx, y + 104, 68, RARE[kind][0])
        s.disc(f.avatar(title["uid"], 150), cx, y + 104, 61)
        bx, by = polar(cx, y + 104, 66, 132)
        s.path(shape([polar(bx, by, 29 if k % 2 == 0 else 24, k * 22.5) for k in range(16)]), ink)
        s.icon(title["key"], bx - 13, by - 13, 26, "#ffffff", 2.4)
        s.text(cx, y + 220, title["name"], shrink(title["name"], 36, S9, 270), S9, ink, "middle")
        s.text(cx, y + 260, f.names[title["uid"]], 28, S7, ink, "middle", limit=270)
        s.text(cx, y + 298, title["why"], shrink(title["why"], 25, S7, 272, 0.8), S7, soft, "middle", limit=274)

    others = [title for title in f.titles if title is not hero]
    for at in range(0, len(others), 3):
        _deal(others[at : at + 3], y, 312, 24, medal)
        y += 354
    return s.foot(y + 36)


def topics(f: Facts) -> Canvas:
    """Words as tall cards, written from top to bottom."""
    s = Table(f, "本期热词")
    words = sorted(f.topics[:15], key=lambda word: -word["count"])
    if not words:
        s.text(540, 560, "说得还太少，卡池是空的", 52, S9, GOLD, "middle")
        return s.foot(700)

    def tall(x: float, y: float, w: float, h: float, kind: str, word: dict[str, Any]) -> None:
        ink, soft = s.plate(x, y, w, h, kind)
        s.stars(x + w / 2, y + 48, RARE[kind][4], w * 0.052, STAR if kind == "SSR" else RARE[kind][0], ink)
        text, room = word["text"], h - 196
        cy = y + 76 + room / 2
        if text.isascii():
            # Latin words lie on their side, as in every vertical text.
            size = min(w * 0.5, room / width(text, 1, S9))
            s.open(f'transform="rotate(90 {x + w / 2:.1f} {cy:.1f})"')
            s.text(x + w / 2, cy + size * 0.33, text, size, S9, ink, "middle")
            s.close()
        else:
            size = min(w * 0.52, room / (1.08 * len(text)))
            for i, ch in enumerate(text):
                top = cy + (i - (len(text) - 1) / 2) * size * 1.08
                s.text(x + w / 2, top + size * 0.37, ch, size, S9, ink, "middle")
        s.line(x + w * 0.2, y + h - 104, x + w * 0.8, y + h - 104, RARE[kind][0], 3)
        s.text(x + w / 2, y + h - 48, f"{word['count']} 次", min(40, w * 0.2), S7, soft, "middle")

    y, at = 306.0, 0
    for count, w, h, gap, kinds in (
        (4, 228, 470, 24, ("SSR", "SSR", "SR", "SR")),
        (5, 182, 390, 18, ("SR", "R", "R", "R", "R")),
        (6, 149, 330, 18, ("R",) * 6),
    ):
        part = words[at : at + count]
        if not part:
            break
        _deal(part, y, w, gap, lambda i, word, x, y, w=w, h=h, kinds=kinds: tall(x, y, w, h, kinds[i], word))
        y += h + 26
        at += count
    top = words[0]
    if top["who"]:
        name = f.names[top["who"]]
        s.framed(top["who"], LEFT + 100, y + 34, 84, GOLD, 5)
        text = f"「{top['text']}」最常挂在{fit(name, 40, S9, 240)}嘴边，说了 {top['times']} 次"
        s.text(LEFT + 214, y + 90, text, shrink(text, 38, S7, 700), S7, CREAM, limit=720)
        y += 140
    return s.foot(y + 46)


def faces(f: Facts) -> Canvas:
    """Stickers as cards, small faces as things in a bag."""
    s = Table(f, "表情图鉴")
    y = 306.0
    if f.stickers:
        y = _pull(
            s,
            y,
            f.stickers[:10],
            lambda x, side: (f.sticker_uri(x["key"], min(640, side)), f.meaning(x), f"发了 {x['count']} 次"),
        )
        y += 40
    if used := f.faces[:6]:
        s.path(notch(LEFT, y, WIDE, 268, 20), GOLD)
        s.path(notch(LEFT + 4, y + 4, WIDE - 8, 260, 20), DEEP)
        s.text(LEFT + 40, y + 62, "背包", 40, S9, GOLD)
        s.text(RIGHT - 40, y + 60, f"小表情一共 {comma(f.totals['faces'])} 个", 30, S7, PALE, "end")
        for i, face in enumerate(used):
            x = LEFT + 40 + i * 153
            s.path(notch(x, y + 90, 138, 146, 12), WEB)
            s.path(notch(x + 3, y + 93, 132, 140, 12), "#3a2b8f")
            s.face(face["name"], x + 21, y + 100, 96, S7, CREAM)
            s.outlined(x + 128, y + 224, f"×{face['count']}", 32, DEEP, "end")
        y += 268 + 24
    if hero := f.title("stickers"):
        s.framed(hero["uid"], LEFT + 100, y + 30, 84, GOLD, 5)
        text = f"一共 {comma(f.totals['stickers'])} 张表情包，{fit(f.names[hero['uid']], 40, S9, 240)}一个人发了 {hero['value']} 张"
        s.text(LEFT + 214, y + 86, text, shrink(text, 38, S7, 700), S7, CREAM, limit=720)
        y += 136
    if not f.stickers and not f.faces:
        s.text(540, 560, "还没人发过表情，图鉴是空的", 52, S9, GOLD, "middle")
        y = 640
    return s.foot(y + 46)


def hours(f: Facts) -> Canvas:
    """A dial with the twelve watches of the old day."""
    s = Table(f, "十二时辰")
    cx, cy, inner, far = 540, 800, 214, 400
    best = max(range(24), key=lambda hour: f.clock[hour])
    most = f.clock[best] or 1
    s.circle(cx, cy, far + 84, DEEP)
    for r, wide in ((far + 84, 3), (far + 74, 1.6), (far + 14, 1.6), (inner - 10, 3), (inner - 20, 1.6)):
        s.circle(cx, cy, r, "none", f'stroke="{GOLD}" stroke-width="{wide}"')
    for i, watch in enumerate(WATCHES):
        # The watch of 子 has midnight in its middle.
        lit = (best + 1) // 2 % 12 == i
        if lit:
            s.circle(*polar(cx, cy, far + 44, i * 30), 29, GOLD)
        x, y = polar(cx, cy, far + 44, i * 30)
        s.text(x, y + 14, watch, 40, S9, DEEP if lit else CREAM, "middle")
        s.path(spark(*polar(cx, cy, far + 44, i * 30 + 15), 7), GOLD)
    for hour, count in enumerate(f.clock):
        a, half = hour * 15, 5.4
        end = inner + max(5, (far - inner) * count / most)
        # A little broader outside, like the petals of a flower.
        points = [
            polar(cx, cy, inner, a - half),
            polar(cx, cy, end, a - half),
            polar(cx, cy, end + 6, a),
            polar(cx, cy, end, a + half),
            polar(cx, cy, inner, a + half),
        ]
        day = 6 <= hour < 18
        s.path(shape(points), GOLD if hour == best else "#8f7be8" if day else "#6552cf")
    s.circle(cx, cy, inner - 26, BG)
    s.text(cx, cy - 72, f"{WATCHES[(best + 1) // 2 % 12]}时", 100, S9, GOLD, "middle")
    text = hour_words(best)
    s.text(cx, cy + 14, text, 62, S9, CREAM, "middle")
    spoken = max(1, f.data["spoken"])
    each = "平均每天" if spoken > 1 else "一共"
    s.text(cx, cy + 74, "最热闹", 36, S7, PALE, "middle")
    s.text(cx, cy + 122, f"{each} {most / spoken:.0f} 句", 36, S7, PALE, "middle")
    # The moon at midnight, the sun at noon.
    x, y = polar(cx, cy, inner + 40, 0)
    for hour, name in ((0, "night"), (12, "early")):
        if f.clock[hour] < most * 0.2:
            x, y = polar(cx, cy, inner + 58, hour * 15)
            s.icon(name, x - 20, y - 20, 40, PALE, 2)
    y = cy + far + 84 + 56
    cards: list[tuple[str, str, str, str]] = []
    for key, kind in (("night", "SSR"), ("early", "SR")):
        if title := f.title(key):
            cards.append((kind, title["uid"], title["name"], title["why"]))

    def draw(_: int, item: tuple[str, str, str, str], x: float, y: float) -> None:
        kind, uid, name, why = item
        ink, soft = s.plate(x, y, 480, 176, kind)
        s.framed(uid, x + 28, y + 28, 120, RARE[kind][0], 4)
        s.text(x + 176, y + 74, name, 42, S9, ink)
        s.text(x + 176, y + 112, f.names[uid], 28, S7, ink, limit=280)
        s.text(x + 176, y + 146, why, 26, S7, soft, limit=280)

    _deal(cards, y, 480, 24, draw)
    y += 200 if cards else 0
    if quiet := f.data["silence"]:
        text = f"{quiet['from']}到{quiet['to']}最安静，{quiet['hours']:.0f} 个小时没人说话"
        s.text(540, y + 44, text, shrink(text, 38, S7, 940), S7, CREAM, "middle")
        y += 60
    return s.foot(y + 50)


def person(f: Facts) -> Canvas:
    """One member as a card that fills the page."""
    p = f.person
    uid = p["uid"]
    kind = _rarity(p["rank"]) if uid else "SSR"
    frame, pale, ink, soft, count = RARE[kind]
    s = Table(f)
    x, y, w = LEFT, 48, WIDE
    # The card is as high as its text, so the text is written first.
    items, s.items = s.items, []
    seam = y + 16 + 820
    s.stars(540, seam, count, 36, STAR if kind == "SSR" else frame, ink)
    s.text(540, seam + 172, p["name"], shrink(p["name"], 132, S9, 820, 0.45), S9, ink, "middle", spacing=8, limit=880)
    s.text(540, seam + 232, s.about(32, 860), 32, S7, soft, "middle")
    yy = seam + 346
    figures = [("说话", comma(p["messages"])), ("打字", comma(p["chars"])), ("发图", comma(p["photos"]))]
    figures.append(("全群", f"第 {p['rank']}") if uid else ("表情包", comma(p["stickers"])))
    for i, (label, value) in enumerate(figures):
        px = 186 + i * 236
        s.text(px, yy, value, shrink(value, 66, S9, 200), S9, ink, "middle")
        s.text(px, yy + 46, label, 32, S7, soft, "middle")
        if i:
            s.path(spark(px - 118, yy - 12, 12), frame)
    yy += 94
    s.line(120, yy, 960, yy, frame, 3)
    skills = [(title["name"], title["why"]) for title in f.titles_of(uid)[:4]]
    best = max(range(24), key=lambda hour: p["hours"][hour])
    if len(skills) < 3:
        skills.append(("出没时间", hour_words(best)))
    for title, why in skills:
        yy += 70
        s.path(spark(140, yy - 14, 20), STAR if kind == "SSR" else frame)
        s.text(180, yy, title, 44, S9, ink)
        s.text(960, yy, why, 34, S7, soft, "end", limit=480)
    yy += 38
    s.line(120, yy, 960, yy, frame, 3)
    if friends := p["friends"][:4]:
        s.text(120, yy + 78, "羁绊", 44, S9, ink)
        for i, friend in enumerate(friends):
            px = 236 + i * 186
            s.framed(friend["uid"], px, yy + 28, 72, frame, 3)
            s.text(px + 88, yy + 58, fit(f.names[friend["uid"]], 28, S9, 92), 28, S9, ink)
            s.text(px + 88, yy + 94, comma(friend["weight"]), 28, S7, soft)
        yy += 104
    if words := [word["text"] for word in p["words"][:5]]:
        s.text(120, yy + 64, "台词", 44, S9, ink)
        while len(words) > 1 and width(f"「{'、'.join(words)}……」", 38, S7) > 730:
            words.pop()
        s.text(222, yy + 62, f"「{'、'.join(words)}……」", 38, S7, soft, limit=738)
        yy += 80
    written, s.items = s.items, items
    h = yy + 56 - y
    s.path(notch(x, y, w, h, 46), frame)
    clip = s.clip(f'<path d="{notch(x + 16, y + 16, w - 32, h - 32, 46)}"/>')
    s.open(f'clip-path="{clip}"')
    s.rect(x, y, w, h, pale)
    s.image(f.avatar(uid, 640), x + 16, y + 16, w - 32, w - 32)
    s.rect(x, seam, w, h, pale)
    s.rect(x, seam - 7, w, 14, frame)
    s.close()
    s.path(notch(x + 30, y + 30, w - 60, h - 60, 46), extra=f'stroke="{frame}" stroke-width="4"')
    s.outlined(x + 72, y + 168, kind, 128, ink)
    s.items += written
    return s.foot(y + h + 56)


def pair(f: Facts) -> Canvas:
    """Two members on one card, tied together."""
    p = f.pair
    a, b = p["a"], p["b"]
    rank = p["rank"]
    kind = "SSR" if 0 < rank <= 3 else "SR" if 0 < rank <= 12 else "R"
    frame, pale, ink, soft, count = RARE[kind]
    s = Table(f, "双人羁绊")
    x, y, w = LEFT, 306, WIDE
    items, s.items = s.items, []
    side = 412
    for uid, px in ((a, x + 48), (b, x + w - 48 - side)):
        s.framed(uid, px, y + 48, side, frame, 9)
        name = fit(f.names[uid], 50, S9, side - 60)
        wide = width(name, 50, S9) + 60
        s.path(notch(px + side / 2 - wide / 2, y + 48 + side - 44, wide, 80, 12), frame)
        s.path(notch(px + side / 2 - wide / 2 + 5, y + 48 + side - 39, wide - 10, 70, 12), pale)
        s.text(px + side / 2, y + 48 + side + 14, name, 50, S9, ink, "middle")
    # The knot between them
    cy = y + 48 + side / 2
    s.path(shape([polar(540, cy, 76 if k % 2 == 0 else 62, k * 22.5) for k in range(16)]), frame)
    s.circle(540, cy, 54, ink)
    s.icon("pair", 540 - 30, cy - 28, 60, "#ffffff", 2.2)
    yy = y + 48 + side + 78
    s.text(540, yy + 90, p["level"], shrink(p["level"], 104, S9, 860), S9, ink, "middle", spacing=8)
    s.stars(540, yy + 142, count, 26, STAR if kind == "SSR" else frame, ink)
    yy += 142
    if rank:
        s.text(540, yy + 82, f"亲密度 {comma(p['weight'])}，全群 {p['of']} 对里排第 {rank}", 38, S7, soft, "middle")
        yy += 122
        s.line(120, yy, 960, yy, frame, 3)
        yy += 86
        figures = [
            (label, sum(p[key])) for key, label in (("reply", "引用"), ("at", "@"), ("turn", "接话"), ("poke", "戳"))
        ]
        for i, (label, value) in enumerate(figures):
            px = 186 + i * 236
            s.text(px, yy, comma(value), 66, S9, ink, "middle")
            s.text(px, yy + 46, label, 32, S7, soft, "middle")
            if i:
                s.path(spark(px - 118, yy - 12, 12), frame)
        yy += 90
        s.line(120, yy, 960, yy, frame, 3)
        # Who turns to whom
        one, two = p["sought"]
        yy += 34
        s.text(120, yy + 40, "主动找对方", 40, S9, ink)
        share = one / (one + two) if one + two else 0.5
        bx, bw, bh = 350, 610, 52
        s.path(notch(bx, yy, bw, bh, 12), mix(frame, "#ffffff", 0.35))
        s.path(notch(bx, yy, max(70, min(bw - 70, bw * share)), bh, 12), frame)
        s.path(notch(bx, yy, bw, bh, 12), extra=f'stroke="{ink}" stroke-width="2.6"')
        s.text(bx + 22, yy + 39, one, 36, S9, ink)
        s.text(bx + bw - 22, yy + 39, two, 36, S9, ink, "end")
        yy += bh
        note = f"{fit(f.names[a], 30, S7, 200)}找了 {one} 次，{fit(f.names[b], 30, S7, 200)}找了 {two} 次"
        s.text(bx, yy + 46, note, shrink(note, 30, S7, bw), S7, soft)
        yy += 62
    else:
        s.text(540, yy + 82, "缘分还没到，先打个招呼吧", 38, S7, soft, "middle")
        yy += 96
    if words := [word["text"] for word in p["words"][:5]]:
        s.text(120, yy + 60, "合体技", 40, S9, ink)
        while len(words) > 1 and width(f"「{'、'.join(words)}」", 38, S7) > 600:
            words.pop()
        s.text(342, yy + 60, f"「{'、'.join(words)}」", 38, S7, soft, limit=618)
        yy += 74
    if rank and len(f.steps) > 1:
        day = f.steps[p["steps"].index(max(p["steps"]))]["label"]
        s.text(120, yy + 60, "最黏的一天" if f.days <= 7 else "最黏的时候", 40, S9, ink)
        s.text(356, yy + 60, day, 38, S7, soft)
        yy += 74
    written, s.items = s.items, items
    h = yy + 44 - y
    s.path(notch(x, y, w, h, 40), frame)
    s.path(notch(x + 12, y + 12, w - 24, h - 24, 40), pale)
    s.path(notch(x + 24, y + 24, w - 48, h - 48, 40), extra=f'stroke="{frame}" stroke-width="3"')
    s.items += written
    return s.foot(y + h + 60)


def menu(f: Facts) -> Canvas:
    """A table of cards that are still face down."""
    s = Table(f, "想抽哪一张", f"@{f.bot}，或者喊一声「{f.bot}」，说出来就行")

    def back(i: int, row: dict[str, Any], x: float, y: float) -> None:
        kind = "SSR" if row["kind"] in ("overview", "person", "pair") else "SR" if i % 2 else "R"
        frame = RARE[kind][0]
        w, h = 312, 356
        s.path(notch(x, y, w, h, 18), frame)
        s.path(notch(x + 7, y + 7, w - 14, h - 14, 18), DEEP)
        s.path(notch(x + 14, y + 14, w - 28, h - 28, 18), extra=f'stroke="{frame}" stroke-width="1.8"')
        cx, cy = x + w / 2, y + 104
        s.path(shape([polar(cx, cy, 74, k * 45) for k in range(8)]), extra=f'stroke="{WEB}" stroke-width="2.4"')
        s.path(shape([polar(cx, cy, 74, k * 90) for k in range(4)]), extra=f'stroke="{WEB}" stroke-width="2.4"')
        s.circle(cx, cy, 48, frame)
        s.circle(cx, cy, 42, DEEP)
        s.icon(row["kind"], cx - 24, cy - 24, 48, frame, 2.1)
        s.path("".join(spark(cx + d * 104, cy, 9) for d in (-1, 1)), frame)
        s.text(cx, y + 234, row["ask"], shrink(row["ask"], 38, S9, w - 72), S9, CREAM, "middle", limit=w - 60)
        size, lines = settle(row["tease"], 25, S7, w - 52)
        s.lines(cx, y + (282 if len(lines) > 1 else 290), lines, size, 35, S7, PALE, "middle")

    y = 306.0
    for at in range(0, len(f.menu), 3):
        _deal(f.menu[at : at + 3], y, 312, 24, lambda i, row, x, y, at=at: back(at + i, row, x, y))
        y += 380
    y += 40
    s.divider(y)
    s.text(540, y + 80, "样子也能换，比如说「换成漫画版」", 42, S9, GOLD, "middle")
    y += 122
    sample(s, LEFT + 30, y, WIDE - 60, 196, S7, CREAM)
    y += 196 + 124
    s.text(540, y, "昨天、上周、12 月 20 号，哪天都行，一次要几张也行", 36, S7, CREAM, "middle", limit=WIDE)
    s.h = round(y + 66)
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
