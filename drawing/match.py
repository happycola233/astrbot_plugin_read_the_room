"""结算: the screen after a match. Every edge leans as much as the lettering."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .canvas import Canvas
from .color import mix
from .facts import Facts, comma, hour_words
from .samples import sample
from .shapes import Point, polar, shape, slant
from .text import fit, in_a_row, shrink, width

NAVY, STRIPE, PANEL, BAR, LINE = "#131a3a", "#171f44", "#1f2952", "#33427f", "#2c3869"
YELLOW, RED, CYAN, ORANGE = "#ffd60a", "#ff4d5e", "#4fd8ff", "#ff8a2b"
WHITE, SOFT, MUTE, OLIVE = "#ffffff", "#c3ccf2", "#97a3d6", "#6b5a00"
ACCENTS = (YELLOW, CYAN, RED)
# From hardly anything to the most there was.
HEAT = (PANEL, "#2f3f84", "#4a62c4", "#7d9cff", YELLOW)
F = ("Lean", "Sans700")
# How far the letters lean to the right per unit of height.
LEAN = 0.176
LEFT, WIDE = 40, 985


def lean(x: float, y: float, w: float, h: float) -> list[Point]:
    """A box that leans like the letters; ``x`` is its lower left corner."""
    return slant(x, y, w, h, h * LEAN)


class Board(Canvas):
    """The dark screen with its broad stripes."""

    def __init__(self, facts: Facts, title: str = ""):
        super().__init__(facts, bg=NAVY)
        for x in range(-1320, 1300, 220):
            self.poly(lean(x, 0, 96, 3600), STRIPE)
        if title:
            wide = self.text(60, 142, title, 112, F, WHITE)
            self.text(1020, 96, facts.group, 36, F, MUTE, "end", limit=900 - wide)
            self.text(1020, 142, facts.dates, 36, F, MUTE, "end")

    def box(self, x: float, y: float, w: float, h: float, fill: str) -> None:
        """A leaning box."""
        self.poly(lean(x, y, w, h), fill)

    def tilted(self, uri: str, x: float, y: float, w: float, h: float) -> None:
        """A square picture in a leaning box."""
        clip = self.clip(f'<path d="{shape(lean(x, y, w, h))}"/>')
        wide = w + h * LEAN
        side = max(wide, h)
        self.image(uri, x + (wide - side) / 2, y + (h - side) / 2, side, side, clip)

    def someone(self, uid: str, x: float, y: float, w: float, h: float) -> None:
        """Somebody's avatar in a leaning box."""
        self.tilted(self.facts.avatar(uid, max(w + h * LEAN, h) * 1.15), x, y, w, h)

    def word(self, box: tuple[float, float, float], pad: float, down: float, text: Any, *args: Any, **kw: Any) -> float:
        """Text in a leaning box, as far from its slanted left edge at any height.

        Args:
            box: Left, top and height of the box.
            pad: How far from the edge.
            down: The baseline, from the top of the box.
            text: What to write.
            *args: As for ``text``.
            **kw: As for ``text``.

        Returns:
            How wide it is.
        """
        x, y, h = box
        return self.text(x + pad + (h - down) * LEAN, y + down, text, *args, **kw)

    def chip(self, x: float, y: float, text: str, size: float, fill: str, ink: str) -> float:
        """A small label in a leaning box; returns its width."""
        wide, high = width(text, size, F) + size * 0.9, size * 1.5
        self.box(x, y, wide, high, fill)
        self.text(x + wide / 2 + high * LEAN / 2, y + high * 0.72, text, size, F, ink, "middle")
        return wide

    def foot(self, y: float) -> Board:
        """What to ask for in the next round."""
        self.text(60, y, "下一局", 52, F, WHITE)
        self.text(60 + width("下一局", 52, F) + 26, y - 2, f"问{self.facts.bot}就开", 36, F, MUTE)
        size, labels = in_a_row(self.facts.hints, 40, F, WIDE - 30, pad=0.7, gap=0.45)
        spare = (WIDE - sum(wide for _, wide in labels) - size * 0.45 * (len(labels) - 1)) / len(labels)
        x = float(LEFT)
        for i, (text, wide) in enumerate(labels):
            wide += spare
            self.box(x, y + 32, wide, 96, PANEL)
            self.box(x, y + 32, 14, 96, ACCENTS[i % 3])
            self.text(x + wide / 2 + 14, y + 96, text, size, F, WHITE, "middle")
            x += wide + size * 0.45
        self.h = round(y + 128 + 60)
        return self


def _score(f: Facts, person: dict[str, Any]) -> float:
    """From 3 to 16 as in the games: above all how much, then how wanted one is."""
    parts = (("messages", 0.5), ("chars", 0.2), ("photos", 0.1), ("wanted", 0.2))
    return 3 + 13 * sum(weight * person[key] / f.best(key) for key, weight in parts) ** 0.8


def _figures(person: dict[str, Any], count: int) -> list[tuple[int, str]]:
    """What somebody has to show, as numbers with their unit."""
    units = (("messages", "句"), ("wanted", "次被找"), ("stickers", "张表情包"), ("photos", "张图"), ("chars", "个字"))
    return [(person[key], unit) for key, unit in units if person[key]][:count]


def _honours(s: Board, y: float, titles: Sequence[dict[str, Any]]) -> float:
    """Titles in rows of three; returns the end."""
    f = s.facts
    for i, title in enumerate(titles):
        x, top, w, h = 34 + (i % 3) * 340, y + (i // 3) * 118, 318, 104
        s.box(x, top, w, h, PANEL)
        s.someone(title["uid"], x, top, 96, h)
        s.word((x, top, h), 124, 46, title["name"], 38, F, ACCENTS[i % 3], limit=w - 132)
        amount = f"  {f.amount(title)}"
        name = fit(f.names[title["uid"]], 32, F, w - 136 - width(amount, 32, F))
        s.word((x, top, h), 124, 86, name + amount, 32, F, SOFT)
    return y + -(-len(titles) // 3) * 118 - 14


def overview(f: Facts) -> Canvas:
    """The most valuable player, the table, the honours."""
    s = Board(f, "本期结算")
    table = sorted(f.humans, key=lambda p: -_score(f, p))[:8]
    best = table[0]
    y, h = 196, 560
    band = lean(-140, y, 1360, h)
    s.poly(band, YELLOW)
    clip = s.clip(f'<path d="{shape(band)}"/>')
    s.open(f'clip-path="{clip}"')
    for row in range(4):
        s.text(-60 + row * 24, y + 138 + row * 178, "MVP  MVP  MVP", 218, F, "#ffdf3d")
    s.close()
    s.someone(best["uid"], 560, y - 26, 420, h + 52)
    s.text(76, y + 206, "MVP", 230, F, NAVY)
    s.text(70, y + 330, best["name"], shrink(best["name"], 104, F, 480), F, NAVY, limit=490)
    x, figures = 56.0, _figures(best, 3)
    size = 92 * min(1, 400 / sum(width(comma(value), 92, F) for value, _ in figures))
    for value, unit in figures:
        w = s.text(x, y + 462, comma(value), size, F, NAVY)
        s.text(x + 2, y + 512, unit, 36, F, OLIVE)
        x += max(w, width(unit, 36, F)) + 44
    y = 822
    columns = (("messages", "句", 556), ("chars", "字", 692), ("photos", "图", 790), ("wanted", "被找", 890))
    s.text(112, y, "选手", 32, F, MUTE)
    for _, label, x in columns:
        s.text(x, y, label, 32, F, MUTE, "end")
    s.text(1032, y, "评分", 32, F, MUTE, "end")
    y += 24
    for i, p in enumerate(table):
        h, score = 86, _score(f, p)
        s.box(LEFT, y, WIDE, h, PANEL)
        s.box(LEFT, y, WIDE * (score / 16 if i else 1), h, BAR if i else YELLOW)
        ink = NAVY if i == 0 else WHITE
        s.text(72, y + 58, i + 1, 48, F, ink, "middle")
        s.someone(p["uid"], 104, y, 92, h)
        s.text(232, y + 58, p["name"], shrink(p["name"], 46, F, 218), F, ink, limit=224)
        for key, _, x in columns:
            strong = key == "messages"
            s.text(x, y + 57, comma(p[key]), 42 if strong else 38, F, ink if strong or i == 0 else SOFT, "end")
        s.text(1022, y + 58, f"{score:.1f}", 46, F, YELLOW if i else NAVY, "end")
        y += 100
    honours = [title for title in f.titles if title["key"] != "most"][:6]
    if honours:
        s.text(60, y + 76, "成就", 52, F, WHITE)
        y = _honours(s, y + 104, honours)
    return s.foot(y + 104)


def ranking(f: Facts) -> Canvas:
    """The podium, and everybody else with a bar."""
    s = Board(f, "话痨榜")
    first, *others = f.humans[:10]
    most = first["messages"]

    def own(x: float, y: float, person: dict[str, Any], size: float, fill: str, ink: str) -> None:
        if person["uid"] == f.me:
            s.chip(x, y - size * 1.1, "你", size, fill, ink)

    y, h = 196, 392
    band = lean(-140, y, 1360, h)
    s.poly(band, YELLOW)
    s.someone(first["uid"], 610, y - 24, 370, h + 48)
    s.text(48, y + 322, 1, 380, F, NAVY)
    size = shrink(first["name"], 92, F, 380)
    w = s.text(262, y + 130, first["name"], size, F, NAVY, limit=390)
    own(262 + w + 18, y + 126, first, 32, NAVY, YELLOW)
    w = s.text(240, y + 290, comma(most), shrink(comma(most), 168, F, 318), F, NAVY)
    s.text(240 + w + 14, y + 288, "句", 56, F, OLIVE)
    share = most / f.totals["messages"]
    s.text(232, y + 350, f"占全群 {share * 100:.0f}%", 38, F, OLIVE)
    y += h + 26
    for i, person in enumerate(others[:2]):
        x, w, h = 20 + i * 510, 484, 220
        fill, ink = ((CYAN, NAVY), (RED, WHITE))[i]
        s.box(x, y, w, h, fill)
        s.someone(person["uid"], x, y, 196, h)
        s.word((x, y, h), 20, 200, i + 2, 96, F, WHITE, extra=f'stroke="{NAVY}" stroke-width="14" paint-order="stroke"')
        box = (x, y, h)
        w = s.word(box, 222, 84, person["name"], shrink(person["name"], 52, F, 210), F, ink, limit=220)
        own(x + 222 + (h - 84) * LEAN + w + 8, y + 80, person, 26, ink, fill)
        count = comma(person["messages"])
        w = s.word(box, 222, 178, count, shrink(count, 96, F, 190), F, ink)
        s.word(box, 222 + w + 10, 176, "句", 40, F, ink)
    y += 246 if others else 0
    rest = others[2:]
    if mine := next((person for person in f.humans[10:] if person["uid"] == f.me), None):
        rest = [*rest[:-1], mine]
    for person in rest:
        h = 92
        s.box(LEFT, y, WIDE, h, PANEL)
        s.box(LEFT, y, max(170, WIDE * person["messages"] / most), h, BAR)
        s.text(78, y + 62, person["rank"], 48, F, WHITE, "middle")
        s.someone(person["uid"], 116, y, 98, h)
        w = s.text(250, y + 62, person["name"], shrink(person["name"], 48, F, 420), F, WHITE, limit=430)
        own(250 + w + 16, y + 58, person, 28, YELLOW, NAVY)
        s.text(1022, y + 62, comma(person["messages"]), 52, F, YELLOW, "end")
        y += 106
    text = f"{f.phrase} {len(f.humans)} 个人上场，一共 {comma(f.totals['messages'])} 句"
    s.text(60, y + 62, text, 44, F, SOFT)
    return s.foot(y + 176)


def _duel(s: Board, y: float, h: float, a: str, b: str, middle: str) -> None:
    """Two members on two bands that meet in the middle."""
    f = s.facts
    s.box(-140, y, 700, h, YELLOW)
    s.box(560, y, 700, h, RED)
    s.someone(a, 20, y + 34, 470, h - 200)
    s.someone(b, 572, y + 34, 470, h - 200)
    s.text(60, y + h - 62, f.names[a], shrink(f.names[a], 100, F, 440), F, NAVY, limit=450)
    s.text(1010, y + h - 62, f.names[b], shrink(f.names[b], 100, F, 420), F, WHITE, "end", limit=430)
    wide = max(206, width(middle, 96, F) + 70)
    top = y + 34 + (h - 200) / 2 - 80
    s.box(540 - wide / 2 - 14, top, wide, 160, NAVY)
    size = 150 if middle == "×" else 96
    s.text(541, top + 80 + size * 0.36, middle, size, F, WHITE, "middle")


def _values(s: Board, y: float, figures: Sequence[tuple[Any, str]]) -> None:
    """Numbers next to each other with their units below; the first one is lit."""
    step = 1000 / max(1, len(figures))
    for i, (value, unit) in enumerate(figures):
        x = 62 + i * step
        size = 100 if i == 0 else 76
        s.text(x + 8, y, value, shrink(str(value), size, F, step - 48), F, YELLOW if i == 0 else WHITE)
        s.text(x, y + 50, unit, 36, F, MUTE)


def bonds(f: Facts) -> Canvas:
    """The best pair, and the ones that come next."""
    s = Board(f, "最佳搭档")
    if not f.bonds:
        s.text(540, 480, "还没人组队，多聊几句吧", 64, F, YELLOW, "middle")
        return s.foot(680)
    best, *others = f.bonds
    a, b = best["between"]
    _duel(s, 196, 640, a, b, "×")
    parts = (("weight", "默契值"), ("reply", "次引用"), ("at", "次 @"), ("turn", "次接话"))
    _values(s, 940, [(comma(best[key]), unit) for key, unit in parts])
    y = 1092
    if others:
        s.text(60, y, "其他组合", 52, F, WHITE)
        y += 28
    for i, bond in enumerate(others[:5]):
        h, (one, two) = 108, bond["between"]
        s.box(LEFT, y, WIDE, h, PANEL)
        s.box(LEFT, y, max(300, WIDE * bond["weight"] / best["weight"]), h, BAR)
        s.text(74, y + 70, i + 2, 50, F, WHITE, "middle")
        s.someone(one, 108, y, 104, h)
        s.someone(two, 218, y, 104, h)
        names = f"{f.names[one]} × {f.names[two]}"
        s.text(362, y + 70, names, shrink(names, 46, F, 500), F, WHITE, limit=510)
        s.text(1022, y + 70, comma(bond["weight"]), 54, F, YELLOW, "end")
        y += 124
    return s.foot(y + 88)


def titles(f: Facts) -> Canvas:
    """One achievement unlocked, and all the others."""
    s = Board(f, "成就解锁")
    hero = f.first_title
    if hero is None:
        s.text(540, 480, "还没人解锁成就，多聊一会儿", 64, F, YELLOW, "middle")
        return s.foot(680)
    y, h = 196, 520
    s.box(-140, y, 1360, h, YELLOW)
    s.someone(hero["uid"], 580, y - 26, 400, h + 52)
    s.icon(hero["key"], 84, y + 38, 88, NAVY, 2.4)
    s.text(70, y + 266, hero["name"], shrink(hero["name"], 128, F, 500), F, NAVY)
    name = f.names[hero["uid"]]
    s.text(62, y + 348, name, shrink(name, 68, F, 480), F, NAVY, limit=490)
    s.text(56, y + 406, hero["why"], shrink(hero["why"], 42, F, 480), F, OLIVE, limit=490)
    x = 34.0
    for uid, value in hero["next"]:
        s.someone(uid, x, y + 432, 62, 62)
        text = f"{fit(f.names[uid], 32, F, 130)} {value}"
        x += 90 + s.text(x + 86, y + 474, text, 32, F, OLIVE) + 24
    y += h + 48
    for i, title in enumerate(title for title in f.titles if title is not hero):
        x, top, w, h = 34 + (i % 2) * 508, y + (i // 2) * 152, 484, 134
        color, box = ACCENTS[i % 3], (x, top, h)
        s.box(x, top, w, h, PANEL)
        s.someone(title["uid"], x, top, 124, h)
        s.word(box, 152, 60, title["name"], 50, F, color)
        name = fit(f.names[title["uid"]], 34, F, 130)
        text = f"{name}  {title['why']}"
        s.word(box, 152, 108, text, shrink(text, 34, F, 316), F, SOFT, limit=322)
        s.icon(title["key"], x + w - 44, top + 20, 44, mix(PANEL, color, 0.75), 2.2)
    y += -(-(len(f.titles) - 1) // 2) * 152
    return s.foot(y + 84)


def topics(f: Facts) -> Canvas:
    """The charts of words, each with whoever says it most."""
    s = Board(f, "热词榜")
    words = sorted(f.topics[:12], key=lambda word: -word["count"])
    if not words:
        s.text(540, 480, "说得还太少，榜单是空的", 64, F, YELLOW, "middle")
        return s.foot(680)
    s.text(1022, 236, "说得最多的人", 32, F, MUTE, "end")
    y, most = 262.0, words[0]["count"]
    for i, word in enumerate(words):
        h, size = ((190, 120), (142, 84), (142, 84))[i] if i < 3 else (98, 56)
        fill = (YELLOW, CYAN, RED)[i] if i < 3 else BAR
        ink = NAVY if i < 2 else WHITE
        box = (LEFT, y, h)
        s.box(LEFT, y, WIDE, h, PANEL)
        # Leaves room for the picture at the end.
        s.box(LEFT, y, (WIDE - h) * word["count"] / most, h, fill)
        middle = h / 2 + size * 0.36
        s.word(box, 26, middle, i + 1, size * 0.8, F, ink)
        x, bar = 82 + size * 0.72, (WIDE - h) * word["count"] / most
        note, small = f"{word['count']} 次", max(34, size * 0.5)
        far = width(note, small, F) + 46
        # The count stands on the bar or behind it, never across its end.
        room = (bar if bar + far > WIDE - h else WIDE - h) - x - far
        w = s.word(box, x, middle, word["text"], shrink(word["text"], size, F, room), F, ink, limit=room)
        inside = x + w + far <= bar
        ink = SOFT if not inside else OLIVE if i == 0 else ink
        s.word(box, x + w + 26 if inside else max(x + w, bar) + 26, middle, note, small, F, ink)
        if word["who"]:
            s.someone(word["who"], LEFT + WIDE - h * 0.9, y, h * 0.9, h)
        y += h + 14
    top = words[0]
    if top["who"]:
        name = fit(f.names[top["who"]], 44, F, 260)
        text = f"「{top['text']}」{name}一个人说了 {top['times']} 次"
        s.text(60, y + 62, text, shrink(text, 44, F, 950), F, SOFT)
        y += 78
    return s.foot(y + 100)


def faces(f: Facts) -> Canvas:
    """Stickers as equipment, small faces as items."""
    s = Board(f, "表情装备")
    y = 196.0
    if f.stickers:
        top, *more = f.stickers[:7]
        h = 520
        s.box(-140, y, 1360, h, YELLOW)
        s.tilted(f.sticker_uri(top["key"], 640), 424, y - 26, 560, h + 52)
        s.text(72, y + 150, "主武器", 72, F, OLIVE)
        s.text(56, y + 350, top["count"], shrink(str(top["count"]), 220, F, 350), F, NAVY)
        s.text(52, y + 424, "次", 60, F, NAVY)
        if said := f.meaning(top):
            s.text(44, y + 484, said, shrink(said, 44, F, 360), F, OLIVE, limit=370)
        y += h + 48
        for i, sticker in enumerate(more):
            x, top_, w, h = 34 + (i % 3) * 340, y + (i // 3) * 326, 306, 306
            s.box(x - 6, top_ - 5, w + 12, h + 10, LINE)
            s.tilted(f.sticker_uri(sticker["key"], 380), x, top_, w, h)
            s.chip(x - 6, top_ + h - 58, f"×{sticker['count']}", 42, YELLOW if i < 1 else CYAN, NAVY)
        y += -(-len(more) // 3) * 326 + 20
    if used := f.faces[:6]:
        s.text(60, y + 56, "小道具", 52, F, WHITE)
        s.text(1020, y + 54, f"一共用了 {comma(f.totals['faces'])} 个", 36, F, MUTE, "end")
        y += 88
        for i, face in enumerate(used):
            x, w, h = 34 + i * 167, 153, 178
            s.box(x, y, w, h, PANEL)
            s.face(face["name"], x + 40, y + 20, 96, F, WHITE)
            s.text(x + w / 2 + 10, y + 158, f"×{face['count']}", 40, F, YELLOW if i == 0 else SOFT, "middle")
        y += 178 + 14
    if hero := f.title("stickers"):
        name = f.names[hero["uid"]]
        s.box(LEFT, y + 14, WIDE, 108, PANEL)
        s.someone(hero["uid"], LEFT, y + 14, 104, 108)
        text = f"一共 {comma(f.totals['stickers'])} 张表情包，{fit(name, 44, F, 240)}发了 {hero['value']} 张"
        s.word((LEFT, y + 14, 108), 136, 70, text, shrink(text, 44, F, 800), F, WHITE)
        y += 128
    if not f.stickers and not f.faces:
        s.text(540, 480, "还没人发过表情，装备栏是空的", 64, F, YELLOW, "middle")
        y = 560
    return s.foot(y + 98)


def hours(f: Facts) -> Canvas:
    """The best hour on a band, every day and hour as a field below."""
    s = Board(f, "黄金时段")
    best = max(range(24), key=lambda hour: f.clock[hour])
    y, h = 196, 430
    s.box(-140, y, 1360, h, YELLOW)
    text = hour_words(best)
    size = min(290, 900 / width(text, 1, F))
    s.text(540, y + 176 + size * 0.36, text, size, F, NAVY, "middle")
    spoken = max(1, f.data["spoken"])
    each = "平均每天" if spoken > 1 else "一共"
    s.text(526, y + 382, f"{each} {f.clock[best] / spoken:.0f} 句", 56, F, OLIVE, "middle")
    y += h + 64
    left, step = 148, 36.2
    if len(f.data["grid"]) > 1:
        most = max(max(row["hours"]) for row in f.data["grid"]) or 1
        for row in f.data["grid"]:
            s.text(124, y + 46, row["label"], 34, F, SOFT, "end")
            for hour, count in enumerate(row["hours"]):
                color = HEAT[-int(-4 * (count / most) ** 0.7 // 1)] if count else "#1a2248"
                s.box(left + hour * step, y, step - 5, 66, color)
            y += 74
    else:
        most = max(f.clock) or 1
        for hour, count in enumerate(f.clock):
            tall = max(6, 380 * count / most)
            s.box(60 + hour * 40, y + 380 - tall, 31, tall, YELLOW if hour == best else "#4a5aa0")
        y += 388
        left, step = 60, 40
    for hour in (0, 6, 12, 18):
        s.text(left + hour * step + 4, y + 36, f"{hour} 点", 32, F, MUTE)
    y += 84
    for i, key in enumerate(("night", "early")):
        if title := f.title(key):
            x, w, h = 34 + i * 508, 484, 150
            box = (x, y, h)
            s.box(x, y, w, h, PANEL)
            s.someone(title["uid"], x, y, 138, h)
            s.word(box, 166, 66, title["name"], 54, F, (CYAN, YELLOW)[i])
            text = f"{fit(f.names[title['uid']], 34, F, 130)}  {title['why']}"
            s.word(box, 166, 118, text, shrink(text, 34, F, 300), F, SOFT, limit=306)
    if f.title("night") or f.title("early"):
        y += 170
    if quiet := f.data["silence"]:
        s.box(LEFT, y, WIDE, 104, PANEL)
        w = s.word((LEFT, y, 104), 36, 67, "挂机时间", 44, F, RED)
        text = f"{quiet['from']}到{quiet['to']}，{quiet['hours']:.0f} 个小时没人说话"
        s.word((LEFT, y, 104), 36 + w + 28, 67, text, shrink(text, 42, F, 880 - w), F, WHITE)
        y += 104
    return s.foot(y + 100)


def person(f: Facts) -> Canvas:
    """One player: score, strengths, numbers, honours, partners, hours."""
    p = f.person
    uid = p["uid"]
    s = Board(f)
    s.box(470, 0, 760, 760, ORANGE)
    s.someone(uid, 470, 0, 560, 760)
    s.text(60, 132, f.group, 36, F, MUTE, limit=480)
    s.text(60, 180, f.dates, 36, F, MUTE)
    s.text(56, 392, p["name"], shrink(p["name"], 190, F, 450, 0.3), F, WHITE, limit=470)
    s.chip(42, 446, f"全群第 {p['rank']}" if uid else f"{f.bot}本人", 58, YELLOW, NAVY)
    score = f"{_score(f, p) if uid else 16:.1f}"
    w = s.text(60, 672, score, 120, F, YELLOW)
    s.text(60 + w + 24, 672, "评分", 44, F, MUTE)
    # What somebody is good at, against the best of the group.
    axes = [("话量", "messages"), ("打字", "chars"), ("人气", "wanted"), ("发图", "photos"), ("熬夜", "night")]
    axes.append((f"找{f.bot}", "fan") if uid else ("表情包", "stickers"))
    cx, cy, r = 314, 1080, 208
    for size in (1, 0.66, 0.33):
        corners = [polar(cx, cy, r * size, i * 60) for i in range(6)]
        s.poly(corners, PANEL if size == 1 else "none", f'stroke="{LINE}" stroke-width="3"')
    for i in range(6):
        s.line(cx, cy, *polar(cx, cy, r, i * 60), LINE, 3)
    much = [min(1, p[key] / f.best(key)) for _, key in axes]
    s.poly([polar(cx, cy, r * max(0.08, part), i * 60) for i, part in enumerate(much)], YELLOW, 'fill-opacity="0.92"')
    for i, (label, _) in enumerate(axes):
        x, y = polar(cx, cy, r + 42, i * 60)
        side = 0 if i % 3 == 0 else -24 if i < 3 else 24
        size, anchor = shrink(label, 36, F, 104, 0.7), "middle" if not side else "start" if side < 0 else "end"
        s.text(x + side, y + 13, label, size, F, WHITE, anchor, limit=112)
    rows = (("发言", "messages"), ("打字", "chars"), ("发图", "photos"), ("被找", "wanted"), ("连发", "row"))
    for i, (label, key) in enumerate(rows):
        y = 850 + i * 96
        s.box(600, y, 420, 82, PANEL)
        s.text(636, y + 55, label, 40, F, MUTE)
        s.text(1010, y + 58, comma(p[key]), 58, F, WHITE, "end")
    y = 1424.0
    if held := f.titles_of(uid)[:3]:
        s.text(60, y, "成就", 52, F, WHITE)
        for i, title in enumerate(held):
            box = (LEFT + i * 340, y + 28, 104)
            s.box(box[0], box[1], 318, 104, ACCENTS[i])
            s.word(box, 24, 48, title["name"], shrink(title["name"], 44, F, 280), F, NAVY)
            s.word(box, 24, 86, title["why"], shrink(title["why"], 28, F, 270), F, "#3a3f5c")
        y += 216
    if friends := p["friends"][:3]:
        s.text(60, y, "常用搭档", 52, F, WHITE)
        for i, friend in enumerate(friends):
            box = (LEFT + i * 340, y + 28, 104)
            s.box(box[0], box[1], 318, 104, PANEL)
            s.someone(friend["uid"], box[0], box[1], 100, 104)
            s.word(box, 126, 46, f.names[friend["uid"]], 38, F, WHITE, limit=176)
            s.word(box, 126, 86, f"默契值 {comma(friend['weight'])}", 30, F, MUTE)
        y += 216
    if words := [word["text"] for word in p["words"][:6]]:
        s.text(60, y, "口头禅", 52, F, WHITE)
        size, labels = in_a_row(words, 42, F, WIDE - 210, pad=0.45, gap=0.35)
        x = 236.0
        for text, wide in labels:
            s.chip(x, y - 46, text, size, BAR, WHITE)
            x += wide + size * 0.35
        y += 96
    s.text(60, y, "在线时段", 52, F, WHITE)
    most = max(p["hours"])
    for hour, count in enumerate(p["hours"]):
        tall = max(6, 130 * count / most)
        s.box(44 + hour * 40.6, y + 170 - tall, 30, tall, YELLOW if count == most else "#4a5aa0")
        if hour % 6 == 0:
            s.text(44 + hour * 40.6, y + 210, f"{hour} 点", 30, F, MUTE)
    return s.foot(y + 314)


def pair(f: Facts) -> Canvas:
    """Two members against each other, in numbers."""
    p = f.pair
    a, b = p["a"], p["b"]
    s = Board(f, "双人成行")
    _duel(s, 196, 640, a, b, "×")
    y = 940.0
    if p["rank"]:
        y += 24
        w = s.text(62, y, p["level"], 116, F, YELLOW)
        s.text(62 + w + 34, y - 48, f"默契值 {comma(p['weight'])}", 42, F, WHITE)
        s.text(62 + w + 26, y, f"全群 {p['of']} 对里排第 {p['rank']}", 42, F, MUTE)
    else:
        s.text(540, y, "还没搭过话，先打个招呼吧", 64, F, YELLOW, "middle")
    y += 58
    one, two = f.one(a), f.one(b)
    rows = [("主动找对方", *p["sought"]), ("引用对方", *p["reply"]), ("@ 对方", *p["at"]), ("接对方的话", *p["turn"])]
    rows = [row for row in rows if row[1] or row[2]]
    rows += [(label, one[key], two[key]) for label, key in (("发言", "messages"), ("半夜发言", "night")) if one and two]
    for label, left, right in rows:
        h, half = 84, 330
        s.box(LEFT, y, WIDE, h, PANEL)
        most = max(left, right, 1)
        # The bars start in the middle and grow outwards.
        for value, color, x in ((left, YELLOW, LEFT + half), (right, RED, LEFT + WIDE - half)):
            long = max(118, half * value / most)
            if value:
                s.box(x - long if color == YELLOW else x, y, long, h, color)
        s.text(540, y + 55, label, 40, F, WHITE, "middle")
        s.text(LEFT + half - 18, y + 59, comma(left), 50, F, NAVY if left else MUTE, "end")
        s.word((LEFT + WIDE - half, y, h), 22, 59, comma(right), 50, F, WHITE if right else MUTE)
        y += 96
    y += 62
    if p["rank"] and len(f.steps) > 1:
        s.text(60, y, "哪天最黏", 52, F, WHITE)
        most, wide = max(p["steps"]) or 1, WIDE / len(f.steps)
        for i, (step, count) in enumerate(zip(f.steps, p["steps"], strict=True)):
            tall = max(6, 130 * count / most)
            x = 44 + i * wide
            s.box(x, y + 170 - tall, wide - 18, tall, YELLOW if count == most else "#4a5aa0")
            s.text(x + wide / 2 - 9, y + 212, step["label"], 32, F, MUTE, "middle")
        y += 300
    if words := [word["text"] for word in p["words"][:6]]:
        s.text(60, y, "都爱聊", 52, F, WHITE)
        size, labels = in_a_row(words, 42, F, WIDE - 210, pad=0.45, gap=0.35)
        x = 236.0
        for text, wide in labels:
            s.chip(x, y - 46, text, size, BAR, WHITE)
            x += wide + size * 0.35
        y += 96
    return s.foot(y + 20)


def menu(f: Facts) -> Canvas:
    """The questions as missions to pick from."""
    s = Board(f)
    h = 400
    s.box(-140, 0, 1360, h, YELLOW)
    s.someone("", 650, 0, 330, h)
    s.text(72, 150, "选个任务", 116, F, NAVY)
    s.text(64, 236, "说出来就开打", 64, F, NAVY)
    text = f"@{f.bot}，或者喊一声「{f.bot}」"
    s.text(58, 316, text, shrink(text, 40, F, 540), F, OLIVE, limit=550)
    y = h + 40.0
    for i, row in enumerate(f.menu):
        color, high = ACCENTS[i % 3], 112
        box = (LEFT, y, high)
        s.box(LEFT, y, WIDE, high, PANEL)
        s.box(LEFT, y, 108, high, color)
        s.icon(row["kind"], LEFT + 39, y + 31, 50, WHITE if color == RED else NAVY, 2.4)
        w = s.word(box, 140, 73, row["ask"], shrink(row["ask"], 52, F, 460), F, WHITE)
        room = WIDE - 140 - w - 70
        s.text(1010, y + 72, row["tease"], shrink(row["tease"], 34, F, room), F, MUTE, "end", limit=room)
        y += 126
    s.text(60, y + 78, "换个皮肤", 52, F, WHITE)
    s.text(60 + width("换个皮肤", 52, F) + 26, y + 76, "比如说「换成漫画版」", 38, F, MUTE)
    sample(s, 60, y + 112, 960, 200, F, SOFT)
    y += 112 + 200 + 130
    s.text(60, y, "昨天、上周、12 月 20 号，哪天都行，一次要几张也行", 40, F, SOFT, limit=970)
    s.h = round(y + 62)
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
