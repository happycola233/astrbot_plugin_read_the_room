"""泡泡: whoever says more is a bigger bubble, and everything floats on water."""

from __future__ import annotations

import math
from typing import Any

from . import CHAT
from .canvas import Canvas
from .color import lch, mix
from .facts import Facts, comma, hour_words
from .samples import sample
from .shapes import nestle, polar, ring
from .text import fit, in_a_row, settle, shrink, width

SKY, PALE, WATER, INK, SOFT = "#d5edff", "#e2f3ff", "#a9d6fb", "#17315c", "#5b769f"
PINK, BLUE, WHITE = "#ff6f9f", "#2f86ff", "#ffffff"
HEAVY, BOLD = "Round900", "Round700"
NUMBER = ("Nunito900", "Round900")
LEFT, RIGHT = 72, 1008


class Pool(Canvas):
    """A pale sky with the group's name at the top."""

    def __init__(self, facts: Facts, title: str = "", spots: tuple[tuple[float, float, float], ...] = ()):
        super().__init__(facts, bg=SKY)
        self.rim = self.define(
            '<linearGradient id="{id}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffb3d9"/>'
            '<stop offset="0.32" stop-color="#ffe9a8"/><stop offset="0.62" stop-color="#9ff0e4"/>'
            '<stop offset="1" stop-color="#b3a9ff"/></linearGradient>'
        )
        for x, y, r in spots or ((985, 330, 150), (40, 760, 110), (1030, 1240, 96)):
            self.circle(x, y, r, PALE)
        self.circle(104, 100, 37, WHITE)
        self.avatar(CHAT, 104, 100, 32)
        self.text(158, 112, facts.group, 34, BOLD, SOFT, limit=520)
        self.text(RIGHT, 112, facts.dates, 34, NUMBER, SOFT, "end")
        if title:
            self.text(LEFT, 254, title, shrink(title, 92, HEAVY, 936), HEAVY, INK)

    def glint(self, x: float, y: float, r: float) -> None:
        """The light on a soap bubble, drawn flat on its rim."""
        (x1, y1), (x2, y2) = polar(x, y, r, -58), polar(x, y, r, -26)
        look = f'stroke="#fff" stroke-width="{max(3, r * 0.05):.1f}" stroke-linecap="round"'
        self.path(f"M{x1:.1f} {y1:.1f}A{r:.1f} {r:.1f} 0 0 1 {x2:.1f} {y2:.1f}", extra=look)
        self.circle(*polar(x, y, r, -14), max(1.6, r * 0.027), WHITE)

    def bubble(self, x: float, y: float, r: float, fill: str = WHITE) -> None:
        """An empty bubble."""
        self.circle(x, y, r, fill)
        thick = max(3.6, r * 0.06)
        self.circle(x, y, r - thick / 2, "none", f'stroke="{self.rim}" stroke-width="{thick:.1f}"')
        if r > 30:
            self.glint(x, y, r * 0.8)

    def person(self, x: float, y: float, r: float, uid: str, label: str = "", count: str = "") -> None:
        """Somebody in a bubble, with coloured water that carries the name."""
        thick = max(4.5, r * 0.05)
        inner = r - thick
        self.circle(x, y, r, WHITE)
        self.avatar(uid, x, y, inner)
        if label:
            clip = self.clip(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{inner:.1f}"/>')
            top, wave, steps = y + inner * 0.5, inner * 0.045, 28
            points = [
                f"{x - inner + 2 * inner * i / steps:.1f} {top + wave * math.sin(i / steps * math.tau * 1.5 + x):.1f}"
                for i in range(steps + 1)
            ]
            tail = f"L{x + inner:.1f} {y + inner:.1f}L{x - inner:.1f} {y + inner:.1f}Z"
            color = lch(0.55, 0.15, self.facts.hues.get(uid, 255))
            self.path(f"M{'L'.join(points)}{tail}", color, f'clip-path="{clip}"')
            text, size = f"{label} {count}".strip(), max(19, r * 0.215)
            room = inner * 1.42
            size = shrink(text, size, ("Nunito900", BOLD), room, 0.76)
            if count and width(text, size, ("Nunito900", BOLD)) > room:
                text = f"{fit(label, size, BOLD, room - width(f' {count}', size, NUMBER))} {count}"
            self.text(x, top + inner * 0.27, text, size, ("Nunito900", BOLD), WHITE, "middle", limit=room)
        self.circle(x, y, r - thick / 2, "none", f'stroke="{self.rim}" stroke-width="{thick:.1f}"')
        if r > 34:
            self.glint(x, y, r - thick * 2.5)

    def badge(self, x: float, y: float, text: Any, size: float, fill: str = WHITE, ink: str = INK) -> float:
        """A pill with text around a point; returns its width."""
        text = str(text)
        wide = max(size * 1.62, width(text, size, NUMBER) + size * 1.1)
        self.rect(x - wide / 2, y - size * 0.81, wide, size * 1.62, fill, size * 0.81)
        self.text(x, y + size * 0.36, text, size, NUMBER, ink, "middle")
        return wide

    def water(self, y: float) -> None:
        """The surface; everything below it, down to the edge, is water."""
        points = [f"{x} {y + 13 * math.sin(x / 1080 * math.tau * 2.5):.1f}" for x in range(0, 1081, 20)]
        self.path(f"M{'L'.join(points)}L1080 6000L0 6000Z", WATER)

    def floats(self, y: float, columns: list[dict[str, Any]], most: float = 90) -> None:
        """Bubbles on the water, one for each step of time."""
        best = max(column["count"] for column in columns) or 1
        room = (RIGHT - LEFT) / len(columns)
        size = _under([column["label"] for column in columns], room)
        for i, column in enumerate(columns):
            count = column["count"]
            x, r = LEFT + room * (i + 0.5), min(most, room * 0.48) * math.sqrt(count / best)
            r = max(r, 7)
            top = y + 30 - r * 0.86
            self.bubble(x, top, r)
            ink = PINK if count == best else INK
            if r > 27:
                self.text(x, top + max(9, r * 0.2), comma(count), max(25, min(50, r * 0.6)), NUMBER, ink, "middle")
            else:
                self.text(x, top - r - 12, comma(count), 26, NUMBER, SOFT, "middle")
            self.text(x, y + 114, column["label"], size, (*NUMBER, BOLD), INK, "middle")

    def foot(self, y: float) -> Pool:
        """The last line, floating on the water: what to ask next."""
        facts, high = self.facts, 104
        self.rect(LEFT, y, 936, high, WHITE, high / 2)
        self.circle(LEFT + 52, y + 52, 41, SKY)
        self.avatar("", LEFT + 52, y + 52, 41)
        self.text(LEFT + 112, y + 63, "接着问我", 32, HEAVY, PINK)
        at = LEFT + 112 + width("接着问我", 32, HEAVY) + 22
        size, labels = in_a_row(facts.hints, 31, BOLD, RIGHT - 28 - at, pad=0.72, gap=0.42)
        for text, wide in labels:
            self.rect(at, y + 52 - size * 1.02, wide, size * 2.04, SKY, size * 1.02)
            self.text(at + wide / 2, y + 52 + size * 0.36, text, size, (BOLD,), INK, "middle")
            at += wide + size * 0.42
        self.h = round(y + high + 60)
        return self


def _under(labels: list[str], room: float) -> float:
    """The font size at which every label fits under its bubble."""
    return min(34, room * 0.24, (room - 14) / max(width(label, 1, (*NUMBER, BOLD)) for label in labels))


def overview(f: Facts) -> Canvas:
    """How much was said, by whom, and when."""
    s = Pool(f, spots=((985, 330, 150), (60, 700, 120), (1010, 1240, 96), (120, 1400, 66)))
    s.text(LEFT, 232, f"{f.phrase}，大家一共冒了", 50, BOLD, INK)
    total = comma(f.totals["messages"])
    size = shrink(total, 208, NUMBER, 640)
    wide = s.text(62, 424, total, size, NUMBER, INK, spacing=-5)
    s.text(62 + wide + 20, 420, "个泡", 96, HEAVY, INK)
    people = sorted(f.people, key=lambda person: -person["messages"])
    radii = [max(24, 190 * math.sqrt(person["messages"] / people[0]["messages"])) for person in people]
    spots = nestle(radii, 10, 1.06)
    left, right = (g(x + d * r for (x, _), r in zip(spots, radii, strict=True)) for g, d in ((min, -1), (max, 1)))
    top, low = (g(y + d * r for (_, y), r in zip(spots, radii, strict=True)) for g, d in ((min, -1), (max, 1)))
    scale = min(1000 / (right - left), 940 / (low - top), 1.16)
    high = (low - top) * scale
    cx, cy = 540 - (left + right) / 2 * scale, 494 - top * scale
    for person, (x, y), r in zip(people, spots, radii, strict=True):
        r *= scale
        count = comma(person["messages"]) if r > 100 else ""
        s.person(cx + x * scale, cy + y * scale, r, person["uid"], person["name"] if r > 58 else "", count)
    y = 494 + high + 238
    s.water(y)
    s.floats(y, f.columns)
    y += 164
    s.rect(LEFT, y, 936, 104, WHITE, 52)
    s.text(118, y + 66, "最热闹", 38, HEAVY, PINK)
    busy = f"{f.busiest['when']}，一小时冒了 {f.busiest['count']} 个泡"
    s.text(262, y + 65, busy, shrink(busy, 36, BOLD, 700, 0.8), (BOLD,), INK, limit=716)
    return s.foot(y + 124)


def ranking(f: Facts) -> Canvas:
    """Who says how much: three on the podium, the others in glass tubes."""
    s = Pool(f, "谁冒的泡最多", ((950, 420, 190), (60, 900, 110), (1040, 1300, 90)))
    top = f.humans[:3]
    most = top[0]["messages"]
    places = ((540, 502, 180), (206, 588, 138), (874, 606, 138))
    for i, person in enumerate(top):
        x, y, most_r = places[i]
        r = max(96, min(most_r, 180 * math.sqrt(person["messages"] / most)))
        s.person(x, y, r, person["uid"])
        s.badge(*polar(x, y, r - 4, -38), i + 1, 46, PINK if i == 0 else WHITE, WHITE if i == 0 else INK)
        size = shrink(person["name"], 46 if i == 0 else 40, HEAVY, 260)
        name = fit(person["name"], size, HEAVY, 270)
        a = width(name, size, HEAVY)
        own = person["uid"] == f.me
        s.text(x - (25 if own else 0), y + r + 60, name, size, HEAVY, INK, "middle")
        if own:
            s.badge(x + a / 2 + 4, y + r + 46, "你", 25, PINK, WHITE)
        count = comma(person["messages"])
        size = 66 if i == 0 else 52
        a, b = width(count, size, NUMBER), width("个泡", size * 0.5, BOLD)
        s.text(x - (a + b + 8) / 2, y + r + 60 + size * 1.04, count, size, NUMBER, PINK if i == 0 else INK)
        s.text(x + (a + b + 8) / 2, y + r + 58 + size * 1.04, "个泡", size * 0.5, BOLD, SOFT, "end")
    y = 926
    rows = f.humans[3:10]
    mine = next((person for person in f.humans[10:] if person["uid"] == f.me), None)
    if mine:
        rows = [*rows[:6], mine]
    for person in rows:
        if person is mine:
            for i in range(3):
                s.circle(104, y - 8 + i * 12, 3.4, SOFT)
            y += 34
        own = person["uid"] == f.me
        s.text(104, y + 48, person["rank"], 42, NUMBER, PINK if own else SOFT, "middle")
        s.person(182, y + 34, 40, person["uid"])
        x, w, h = 240, 768, 68
        s.rect(x, y, w, h, WHITE, h / 2)
        clip = s.clip(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h / 2}"/>')
        edge = x + max(54, w * person["messages"] / most)
        bend = [f"{edge + 7 * math.sin(i / 8 * math.tau):.1f} {y + h * i / 8:.1f}" for i in range(9)]
        s.path(f"M{x} {y}L{'L'.join(bend)}L{x} {y + h}Z", "#ffc2d6" if own else WATER, f'clip-path="{clip}"')
        name = s.text(x + 30, y + 46, person["name"], 34, BOLD, INK, limit=420)
        if own:
            s.badge(x + 30 + name + 44, y + 34, "你", 25, PINK, WHITE)
        s.text(x + w - 30, y + 48, comma(person["messages"]), 40, NUMBER, INK, "end")
        y += 86
    y += 96
    s.water(y - 30)
    share = sum(person["messages"] for person in top) / f.totals["messages"]
    text = f"{f.phrase} {len(f.humans)} 个人冒过泡"
    if len(f.humans) > 5:
        text += f"，前三名占了 {share * 100:.0f}%"
    s.text(540, y + 52, text, 36, (BOLD,), INK, "middle", limit=936)
    return s.foot(y + 92)


def bonds(f: Facts) -> Canvas:
    """Who has to do with whom: members in a ring, ribbons between them."""
    s = Pool(f, "谁和谁黏在一起", ((1000, 300, 130), (40, 1240, 90)))
    if not f.bonds:
        return _nothing(s, "大家还没怎么互相搭话")
    cx, cy = 540, 806
    count = len({uid for bond in f.bonds for uid in bond["between"]})
    seats, ribbons, inner = ring(
        f.bonds, 13, cx, cy, radius=396, picture=124, thick=12, broadest=128, gap=20, full=0.86 if count > 4 else 0.7
    )
    glow = (
        '<radialGradient id="{id}" gradientUnits="userSpaceOnUse" cx="%d" cy="%d" r="%.0f"><stop offset="0.06" '
        'stop-color="%s" stop-opacity="0.45"/><stop offset="1" stop-color="%s"/></radialGradient>'
    )
    blue, pink = (s.define(glow % (cx, cy, inner, color, color)) for color in (BLUE, PINK))
    s.circle(cx, cy, inner + 5, "#ecf7ff")
    for ribbon in reversed(ribbons):
        fill = pink if "" in ribbon["between"] else blue
        s.path(ribbon["path"], fill, f'opacity="{0.3 + 0.62 * ribbon["strength"]:.2f}"')
    for seat in seats:
        s.path(seat["track"], extra='stroke="#bddcf7" stroke-width="12" stroke-linecap="round"')
        color = BLUE if seat["uid"] else PINK
        s.path(seat["arc"], extra=f'stroke="{color}" stroke-width="12" stroke-linecap="round"')
    for seat in seats:
        x, y = seat["x"], seat["y"]
        s.person(x, y, 62, seat["uid"])
        name = fit(f.names[seat["uid"]], 26, BOLD, 132)
        w = width(name, 26, BOLD) + 28
        s.rect(x - w / 2, y + 40, w, 40, WHITE, 20)
        s.text(x, y + 69, name, 26, BOLD, INK, "middle")
    s.water(1520)
    shown = f.bonds[:3]
    for i, bond in enumerate(shown):
        w = 296
        x = 540 + (i - (len(shown) - 1) / 2) * 320 - w / 2
        s.rect(x, 1340, w, 292, WHITE, 48)
        r, y, mid = 64, 1438, x + w / 2
        a, b = bond["between"]
        for uid, at in ((a, mid - 52), (b, mid + 52)):
            s.circle(at, y, r + 5, WHITE)
            s.person(at, y, r, uid)
        names = f"{fit(f.names[a], 33, HEAVY, 118)} × {fit(f.names[b], 33, HEAVY, 118)}"
        s.text(mid, 1550, names, 33, HEAVY, INK, "middle")
        s.text(mid, 1598, f"引用 {bond['reply']}  @ {bond['at']}", 28, (BOLD,), SOFT, "middle")
    return s.foot(1664)


def titles(f: Facts) -> Canvas:
    """Who stands out for what: one title large, the others below."""
    hero = f.first_title
    s = Pool(f, "群友称号", ((930, 560, 210), (40, 1010, 100), (1040, 1500, 100)))
    if hero is None:
        return _nothing(s, "再多聊一会儿，称号就有了")
    s.person(290, 548, 218, hero["uid"])
    s.circle(*polar(290, 548, 214, 128), 58, WHITE)
    x, y = polar(290, 548, 214, 128)
    s.circle(x, y, 50, PINK)
    s.icon(hero["key"], x - 29, y - 29, 58, WHITE)
    x = 556
    size = shrink(hero["name"], 60, HEAVY, 380)
    w = width(hero["name"], size, HEAVY) + 72
    s.rect(x, 366, w, 96, PINK, 48)
    s.text(x + w / 2, 366 + 48 + size * 0.36, hero["name"], size, HEAVY, WHITE, "middle")
    name = f.names[hero["uid"]]
    s.text(x + 4, 566, name, shrink(name, 84, HEAVY, 440), HEAVY, INK, limit=446)
    s.text(x + 4, 622, hero["why"], 36, (BOLD,), SOFT, limit=446)
    at = x + 4
    for uid, value in hero["next"]:
        s.person(at + 32, 700, 32, uid)
        s.text(at + 76, 694, fit(f.names[uid], 28, BOLD, 130), 28, BOLD, INK)
        s.text(at + 76, 728, value, 28, NUMBER, SOFT)
        at += 222
    y = 838
    others = [title for title in f.titles if title is not hero]
    for i, title in enumerate(others):
        x, w = LEFT + (i % 2) * 478, 458
        if len(others) % 2 and i == len(others) - 1:
            w = 936
        s.rect(x, y, w, 144, WHITE, 48)
        s.person(x + 76, y + 72, 54, title["uid"])
        s.circle(x + 118, y + 112, 25, WHITE)
        s.circle(x + 118, y + 112, 21, BLUE)
        s.icon(title["key"], x + 106, y + 100, 24, WHITE, 2.4)
        s.text(x + 160, y + 64, title["name"], 38, HEAVY, INK, limit=w - 180)
        text = f"{fit(f.names[title['uid']], 27, BOLD, 120)}  {title['why']}"
        s.text(x + 160, y + 108, text, shrink(text, 27, BOLD, w - 186, 0.8), (BOLD,), SOFT, limit=w - 176)
        if i % 2 or i == len(others) - 1:
            y += 164
    s.water(y + 30)
    return s.foot(y + 84)


def topics(f: Facts) -> Canvas:
    """What is talked about: a word in every bubble."""
    s = Pool(f, f"{f.lately}都在聊什么", ((985, 360, 120), (30, 1000, 130)))
    words = f.topics[:18]
    if not words:
        return _nothing(s, "说得还太少，看不出在聊什么")
    best = max(word["count"] for word in words)
    words.sort(key=lambda word: -word["count"])
    radii = [max(52, 178 * (word["count"] / best) ** 0.62) for word in words]
    spots = nestle(radii, 12, 1.02)
    left, right = (g(x + d * r for (x, _), r in zip(spots, radii, strict=True)) for g, d in ((min, -1), (max, 1)))
    top, low = (g(y + d * r for (_, y), r in zip(spots, radii, strict=True)) for g, d in ((min, -1), (max, 1)))
    scale = min(980 / (right - left), 1080 / (low - top), 1.3)
    cx, cy = 540 - (left + right) / 2 * scale, 340 - top * scale
    for i, (word, (x, y), r) in enumerate(zip(words, spots, radii, strict=True)):
        x, y, r = cx + x * scale, cy + y * scale, r * scale
        fill = PINK if i == 0 else mix(WHITE, "#cfe8ff", min(1, i / 12))
        s.bubble(x, y, r, fill)
        text, tall = word["text"], r > 84
        size = min(r * 0.66, 1.5 * r / max(0.1, width(text, 1, (*NUMBER, HEAVY))))
        s.text(
            x, y + size * (0.22 if tall else 0.36), text, size, ("Nunito900", HEAVY), WHITE if i == 0 else INK, "middle"
        )
        if tall:
            note = "#ffe3ec" if i == 0 else SOFT
            s.text(
                x, y + size * 0.22 + r * 0.32, f"{word['count']} 次", max(24, r * 0.2), (*NUMBER, BOLD), note, "middle"
            )
        if i < 5 and word["who"]:
            s.person(*polar(x, y, r - 6, 38), max(30, r * 0.26), word["who"])
    y = 340 + (low - top) * scale + 116
    s.water(y - 40)
    word = words[0]
    if word["who"]:
        s.rect(LEFT, y, 936, 104, WHITE, 52)
        s.person(LEFT + 52, y + 52, 41, word["who"])
        name = fit(f.names[word["who"]], 36, BOLD, 260)
        text = f"「{word['text']}」{name}说得最多，{word['count']} 次里占了 {word['times']} 次"
        if word["times"] == word["count"]:
            text = f"「{word['text']}」这 {word['count']} 次全是{name}说的"
        s.text(LEFT + 112, y + 65, text, shrink(text, 36, BOLD, 790, 0.8), (BOLD,), INK, limit=800)
        y += 124
    return s.foot(y)


def faces(f: Facts) -> Canvas:
    """Which stickers and faces are used most."""
    s = Pool(f, "大家爱用什么表情", ((60, 420, 120), (1040, 1000, 120)))
    stickers = f.stickers[:7]
    if not stickers and not f.faces:
        return _nothing(s, "还没人发过表情")
    y = 330
    if stickers:
        most = stickers[0]["count"]
        radii = [max(104, 196 * math.sqrt(sticker["count"] / most)) for sticker in stickers]
        spots = nestle(radii, 16, 1.0)
        left, right = (g(x + d * r for (x, _), r in zip(spots, radii, strict=True)) for g, d in ((min, -1), (max, 1)))
        top, low = (g(z + d * r for (_, z), r in zip(spots, radii, strict=True)) for g, d in ((min, -1), (max, 1)))
        scale = min(960 / (right - left), 1040 / (low - top), 1.3)
        cx, cy = 540 - (left + right) / 2 * scale, y - top * scale
        for i, (sticker, (x, z), r) in enumerate(zip(stickers, spots, radii, strict=True)):
            x, z, r = cx + x * scale, cy + z * scale, r * scale
            s.circle(x, z, r, WHITE)
            s.disc(f.sticker_uri(sticker["key"], min(640, r * 2.2)), x, z, r * 0.94)
            thick = max(5, r * 0.055)
            s.circle(x, z, r - thick / 2, "none", f'stroke="{s.rim}" stroke-width="{thick:.1f}"')
            s.badge(
                x,
                z + r - 14,
                f"{sticker['count']} 次",
                max(28, r * 0.17),
                PINK if i == 0 else WHITE,
                WHITE if i == 0 else INK,
            )
        y += (low - top) * scale
    used = f.faces[:6]
    y += 196
    s.water(y - 30)
    if used:
        room = 936 / max(4, len(used))
        for i, face in enumerate(used):
            x = 540 + (i - (len(used) - 1) / 2) * room
            s.face(face["name"], x - 56, y - 104 + 8 * (i % 2), 112, BOLD, INK)
            s.text(x, y + 62, face["count"], 42, NUMBER, INK, "middle")
        y += 100
    hero = f.title("stickers")
    total = f"一共发了 {f.totals['stickers']} 张表情包"
    s.rect(LEFT, y, 936, 104, WHITE, 52)
    if hero:
        s.person(LEFT + 52, y + 52, 41, hero["uid"])
        total += f"，{fit(f.names[hero['uid']], 36, BOLD, 220)}一个人发了 {hero['value']} 张"
    s.text(LEFT + (112 if hero else 46), y + 65, total, shrink(total, 36, BOLD, 790, 0.8), (BOLD,), INK, limit=800)
    return s.foot(y + 124)


def _dial(s: Pool, cx: float, cy: float, far: float, hours: list[int], most: float) -> None:
    """Twenty-four hours as bubbles around a clock."""
    best = max(hours) or 1
    s.circle(cx, cy, far, "none", 'stroke="#ffffff" stroke-width="5" stroke-dasharray="0.1 15" stroke-linecap="round"')
    lit = hours.index(best)
    for hour, count in enumerate(hours):
        x, y = polar(cx, cy, far, hour * 15)
        r = most * math.sqrt(count / best)
        if r > 6:
            s.bubble(x, y, r, PINK if hour == lit else WHITE)
            if r > 24:
                size = min(r * 0.76, 1.5 * r / width(str(count), 1, NUMBER))
                s.text(x, y + size * 0.36, count, size, NUMBER, WHITE if hour == lit else INK, "middle")
    for hour in (0, 6, 12, 18):
        x, y = polar(cx, cy, far + (78 if hour in (6, 18) else 68), hour * 15)
        s.text(x, y + 12, f"{hour} 点", 32, (BOLD,), SOFT, "middle")


def hours(f: Facts) -> Canvas:
    """When the group is awake."""
    s = Pool(f, spots=((960, 1120, 130), (90, 330, 90)))
    cx, cy = 540, 640
    _dial(s, cx, cy, 372, f.clock, 50)
    s.circle(cx, cy, 262, WHITE)
    s.circle(cx, cy, 255, "none", f'stroke="{s.rim}" stroke-width="13"')
    s.glint(cx, cy, 224)
    best = max(range(24), key=lambda hour: f.clock[hour])
    s.text(cx, cy - 84, "最热闹的是", 38, (BOLD,), SOFT, "middle")
    text = hour_words(best)
    s.text(cx, cy + 18, text, shrink(text, 92, HEAVY, 430), HEAVY, INK, "middle")
    spoken = max(1, f.data["spoken"])
    note = f"平均每天 {f.clock[best] / spoken:.0f} 个泡" if spoken > 1 else f"冒了 {f.clock[best]} 个泡"
    s.text(cx, cy + 82, note, 38, (BOLD,), PINK, "middle")
    y = 1160
    cards: list[tuple[str, str, str, str]] = []
    for key, note in (("night", "半夜还在冒泡"), ("early", "早上最先冒泡")):
        if title := f.title(key):
            cards.append((title["uid"], title["name"], f.names[title["uid"]], note))
    for i, (uid, name, who, note) in enumerate(cards):
        w = 458 if len(cards) == 2 else 936
        x = LEFT + i * 478
        s.rect(x, y, w, 144, WHITE, 48)
        s.person(x + 76, y + 72, 54, uid)
        s.text(x + 156, y + 64, name, 38, HEAVY, INK)
        text = f"{fit(who, 27, BOLD, 124)}  {note}"
        s.text(x + 156, y + 108, text, shrink(text, 27, BOLD, w - 180, 0.8), (BOLD,), SOFT, limit=w - 172)
    y += 176 if cards else 0
    if quiet := f.data["silence"]:
        s.rect(LEFT, y, 936, 104, WHITE, 52)
        s.text(118, y + 66, "最安静", 38, HEAVY, BLUE)
        text = f"{quiet['from']}到{quiet['to']}，{quiet['hours']:.0f} 个小时没人说话"
        s.text(262, y + 65, text, shrink(text, 36, BOLD, 700, 0.8), (BOLD,), INK, limit=716)
        y += 104
    if len(f.steps) > 1:
        y += 226
        s.water(y)
        s.floats(y, f.steps, 76)
        y += 150
    else:
        y += 90
        s.water(y - 40)
    return s.foot(y)


def person(f: Facts) -> Canvas:
    """One member: their day as a clock, their numbers, titles, friends, words."""
    p = f.person
    uid = p["uid"]
    s = Pool(f, spots=((960, 1120, 130), (90, 330, 90), (30, 1420, 90)))
    cx, cy = 540, 632
    _dial(s, cx, cy, 372, p["hours"], 48)
    s.person(cx, cy, 264, uid)
    # No wider than the numbers around the clock leave room for.
    size = shrink(p["name"], 66, HEAVY, 340)
    name = fit(p["name"], size, HEAVY, 340)
    w = max(280, width(name, size, HEAVY) + 90)
    s.rect(cx - w / 2, cy + 192, w, 104, WHITE, 52)
    s.text(cx, cy + 244 + size * 0.36, name, size, HEAVY, INK, "middle")

    def place(key: str, usual: str) -> str:
        rank = p["places"][key]
        return usual if not uid or not p[key] else "全群最多" if rank == 1 else f"全群第 {rank}" if rank < 6 else usual

    y = 1132
    share = f"占全群 {p['share'] * 100:.0f}%" if p["share"] >= 0.01 else "偶尔冒个泡"
    figures = (
        (p["messages"], "个泡", f"全群第 {p['rank']}" if uid else share),
        (p["chars"], "字", f"平均一条 {round(p['chars'] / p['messages'])} 个"),
        (p["photos"], "张图", place("photos", f"还有 {p['stickers']} 张表情包")),
    )
    for i, (value, unit, note) in enumerate(figures):
        x = LEFT + i * 320
        s.rect(x, y, 296, 204, WHITE, 48)
        size = shrink(comma(value), 80, NUMBER, 252 - width(unit, 34, BOLD))
        a, b = width(comma(value), size, NUMBER), width(unit, 34, BOLD)
        s.text(x + 148 - (a + b + 8) / 2, y + 106, comma(value), size, NUMBER, INK)
        s.text(x + 148 + (a + b + 8) / 2, y + 104, unit, 34, BOLD, INK, "end")
        s.text(x + 148, y + 164, note, 31, (BOLD,), SOFT, "middle", limit=270)
    y += 232
    if held := f.titles_of(uid)[:3]:
        room = (936 - 20 * (len(held) - 1)) / len(held)
        for i, title in enumerate(held):
            x = LEFT + i * (room + 20)
            s.rect(x, y, room, 88, PINK, 44)
            size = shrink(title["name"], 38, HEAVY, room - 110)
            a = width(title["name"], size, HEAVY) + 50
            s.icon(title["key"], x + room / 2 - a / 2, y + 26, 36, WHITE, 2.5)
            s.text(x + room / 2 + a / 2, y + 44 + size * 0.36, title["name"], size, HEAVY, WHITE, "end")
        y += 116
    if words := [word["text"] for word in p["words"][:6]]:
        s.text(LEFT, y + 56, "总在说", 40, HEAVY, INK)
        at = LEFT + 150
        for text in words:
            w = width(text, 34, ("Nunito900", BOLD)) + 48
            if at + w > RIGHT:
                break
            s.rect(at, y + 8, w, 70, WHITE, 35)
            s.text(at + w / 2, y + 55, text, 34, ("Nunito900", BOLD), INK, "middle")
            at += w + 14
        y += 112
    if friends := p["friends"][:5]:
        s.text(LEFT, y + 56, "最黏的人", 44, HEAVY, INK)
        y += 262
        s.water(y - 40)
        for i, friend in enumerate(friends):
            r = max(26, 92 * math.sqrt(friend["weight"] / friends[0]["weight"]))
            x = 164 + i * 188
            s.person(x, y - r, r, friend["uid"])
            s.text(x, y + 58, f.names[friend["uid"]], 34, BOLD, INK, "middle", limit=176)
        y += 100
    else:
        s.water(y + 30)
        y += 80
    return s.foot(y)


def pair(f: Facts) -> Canvas:
    """Two members: the closer they are, the more their bubbles share."""
    p = f.pair
    a, b = p["a"], p["b"]
    s = Pool(f, spots=((950, 330, 160), (50, 760, 120), (1040, 1180, 90)))
    r, cy = 236, 480
    # Soap bubbles that touch have a flat wall between them.
    closeness = min(1.0, p["weight"] / 100) ** 0.5 if p["rank"] else 0
    apart = r * (1.86 - 0.3 * closeness) if p["rank"] else r * 2.1
    left, right, wall = 540 - apart / 2, 540 + apart / 2, math.sqrt(max(0.0, r * r - (apart / 2) ** 2))
    for uid, x, side in ((a, left, 0), (b, right, 540)):
        clip = s.clip(f'<rect x="{side}" y="0" width="540" height="1200"/>')
        s.open(f'clip-path="{clip}"')
        s.person(x, cy, r, uid)
        s.close()
    if p["rank"]:
        s.line(540, cy - wall + 6, 540, cy + wall - 6, WHITE, 12, 'stroke-linecap="round"')
    for uid, x in ((a, left - 26), (b, right + 26)):
        size = shrink(f.names[uid], 50, HEAVY, 290)
        name = fit(f.names[uid], size, HEAVY, 290)
        w = width(name, size, HEAVY) + 76
        s.rect(x - w / 2, cy + 176, w, 88, WHITE, 44)
        s.text(x, cy + 220 + size * 0.36, name, size, HEAVY, INK, "middle")
    y = cy + 300
    w = width(p["level"], 72, HEAVY) + 120
    s.rect(540 - w / 2, y, w, 128, PINK, 64)
    s.text(540, y + 90, p["level"], 72, HEAVY, WHITE, "middle")
    y += 128
    if p["rank"]:
        s.text(540, y + 62, f"全群 {p['of']} 对里排第 {p['rank']}", 38, (BOLD,), SOFT, "middle")
        y += 62
    y += 50
    # Who turns to whom: a tube with the water of both.
    rows = [("主动找对方", *p["sought"])]
    rows += [
        (label, *p[key])
        for key, label in (("reply", "引用"), ("at", "@"), ("turn", "接话"), ("poke", "戳"))
        if sum(p[key])
    ]
    for i, (label, one, other) in enumerate(rows if p["rank"] else []):
        h = 92 if i == 0 else 72
        s.rect(LEFT, y, 936, h, WHITE, h / 2)
        clip = s.clip(f'<rect x="{LEFT}" y="{y}" width="936" height="{h}" rx="{h / 2}"/>')
        share = one / (one + other) if one + other else 0.5
        edge = LEFT + 936 * min(0.88, max(0.12, share))
        bend = [f"{edge + 7 * math.sin(k / 8 * math.tau):.1f} {y + h * k / 8:.1f}" for k in range(9)]
        s.path(f"M{LEFT} {y}L{'L'.join(bend)}L{LEFT} {y + h}Z", "#ffc2d6", f'clip-path="{clip}"')
        s.path(f"M{RIGHT} {y}L{'L'.join(bend)}L{RIGHT} {y + h}Z", WATER, f'clip-path="{clip}"')
        size = 50 if i == 0 else 40
        s.text(LEFT + 34, y + h / 2 + size * 0.36, one, size, NUMBER, INK)
        s.text(RIGHT - 34, y + h / 2 + size * 0.36, other, size, NUMBER, INK, "end")
        w = width(label, size * 0.72, BOLD) + 44
        s.rect(540 - w / 2, y + h / 2 - size * 0.62, w, size * 1.24, WHITE, size * 0.62)
        s.text(540, y + h / 2 + size * 0.27, label, size * 0.72, (BOLD,), INK, "middle")
        y += h + 16
    if words := p["words"][:5]:
        y += 22
        s.text(LEFT, y + 56, "都爱聊", 40, HEAVY, INK)
        at = LEFT + 150
        for word in words:
            w = width(word["text"], 34, ("Nunito900", BOLD)) + 48
            if at + w > RIGHT:
                break
            s.rect(at, y + 8, w, 70, WHITE, 35)
            s.text(at + w / 2, y + 55, word["text"], 34, ("Nunito900", BOLD), INK, "middle")
            at += w + 14
        y += 100
    if p["rank"] and len(f.steps) > 1:
        y += 170
        s.water(y)
        best = max(p["steps"]) or 1
        room = 936 / len(f.steps)
        size = _under([step["label"] for step in f.steps], room)
        for i, (step, weight) in enumerate(zip(f.steps, p["steps"], strict=True)):
            x, r = LEFT + room * (i + 0.5), max(8, min(76, room * 0.46) * math.sqrt(weight / best))
            s.bubble(x, y + 30 - r * 0.86, r, PINK if weight == best else WHITE)
            s.text(x, y + 110, step["label"], size, (*NUMBER, BOLD), INK, "middle")
        day = f.steps[p["steps"].index(max(p["steps"]))]["label"]
        s.text(540, y + 176, f"{day}聊得最多", 36, HEAVY, INK, "middle")
        y += 214
    else:
        s.water(y + 50)
        y += 100
    return s.foot(y)


def menu(f: Facts) -> Canvas:
    """What members can ask, with a teaser for each question."""
    s = Pool(f, spots=((980, 300, 140), (40, 900, 110), (1040, 1300, 100)))
    s.person(210, 336, 138, "")
    s.path("M392 336L352 358L398 390Z", WHITE)
    s.rect(384, 190, 624, 292, WHITE, 64)
    s.text(432, 284, "想知道什么", 66, HEAVY, INK)
    s.text(432, 362, "直接问我就行", 66, HEAVY, PINK)
    call = f"@我，或者喊一声「{f.bot}」"
    s.text(432, 432, call, shrink(call, 34, BOLD, 540), (BOLD,), SOFT, limit=540)
    y = 540
    first, *rest = f.menu
    s.rect(LEFT, y, 936, 168, PINK, 56)
    s.circle(LEFT + 88, y + 84, 46, WHITE)
    s.icon(first["kind"], LEFT + 62, y + 58, 52, PINK, 2.4)
    s.text(LEFT + 164, y + 78, first["ask"], 52, HEAVY, WHITE)
    s.text(LEFT + 164, y + 128, first["tease"], 32, (BOLD,), "#ffe3ec", limit=740)
    y += 188
    for i, row in enumerate(rest):
        x, w = LEFT + (i % 2) * 478, 458
        if len(rest) % 2 and i == len(rest) - 1:
            w = 936
        # What is about whoever asks is pink.
        own = "我" in row["ask"]
        s.rect(x, y, w, 172, WHITE, 48)
        s.circle(x + 66, y + 86, 38, "#ffe0ea" if own else SKY)
        s.icon(row["kind"], x + 45, y + 65, 42, PINK if own else BLUE, 2.4)
        size, lines = settle(row["tease"], 27, (BOLD,), w - 146)
        top = y + (72 if len(lines) > 1 else 80)
        s.text(x + 122, top, row["ask"], shrink(row["ask"], 38, HEAVY, w - 146), HEAVY, INK, limit=w - 140)
        s.lines(x + 122, top + 42, lines, size, 34, (BOLD,), SOFT)
        if i % 2 or i == len(rest) - 1:
            y += 192
    y += 30
    s.water(y + 120)
    s.rect(LEFT, y, 936, 372, WHITE, 56)
    s.text(LEFT + 44, y + 68, "样子也能换，比如说「换成漫画版」", 36, HEAVY, INK)
    sample(s, LEFT + 44, y + 98, 848, 180, BOLD, INK)
    y += 392
    s.rect(LEFT, y, 936, 104, WHITE, 52)
    s.text(118, y + 66, "哪天都行", 38, HEAVY, PINK)
    s.text(300, y + 65, "昨天、上周、12 月 20 号，一次要几张也行", 34, (BOLD,), INK, limit=690)
    s.h = y + 164
    return s


def _nothing(s: Pool, text: str) -> Pool:
    """What is shown when there is nothing to show."""
    s.person(540, 620, 200, "")
    s.text(540, 940, text, shrink(text, 52, HEAVY, 900), HEAVY, INK, "middle")
    s.water(1080)
    return s.foot(1130)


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
