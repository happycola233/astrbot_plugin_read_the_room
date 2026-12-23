"""大字: every picture is one short text in very large type, faces included."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from . import CHAT
from .canvas import Canvas
from .color import mix
from .facts import Facts, comma, hour_words
from .samples import sample
from .text import NO_START, WORD, fit, shrink, width

HEAVY = ("Outfit800", "Sans900")
MIDDLE = ("Outfit600", "Sans700")
LEFT, RIGHT, WIDE = 72, 1008, 936
# Ground, what is said around it, and what matters.
INKS = {
    "overview": ("#1f3cff", "#93a4ff", "#ffffff"),
    "ranking": ("#ffd21f", "#a07d00", "#17130a"),
    "bonds": ("#0a7a4b", "#7fcfa6", "#ffffff"),
    "titles": ("#6420d6", "#bd9bff", "#ffffff"),
    "topics": ("#df2259", "#ffa9c1", "#ffffff"),
    "faces": ("#007d8a", "#84d4dc", "#ffffff"),
    "hours": ("#10163f", "#7c88d0", "#ffffff"),
    "person": ("#f2541b", "#ffc3a6", "#ffffff"),
    "pair": ("#ffdbe4", "#e0819d", "#8c0f3a"),
    "menu": ("#0e0e12", "#8b8b97", "#ffffff"),
}
LIT = "#ffe14a"
# A piece of a story: text with **what matters**, somebody, or a picture with
# what belongs to it.
Piece = str | tuple[str, str] | tuple[str, str, str]


def who(uid: str) -> Piece:
    """Somebody in a story, with their face."""
    return ("who", uid)


class Poster(Canvas):
    """One flat colour with text on it."""

    def __init__(self, facts: Facts, kind: str):
        bg, self.dim, self.bright = INKS[kind]
        super().__init__(facts, bg=bg)

    def _pieces(self, story: Sequence[Piece], size: float, limit: float) -> list[tuple[str, str, str, bool]]:
        """Pieces that must not be torn apart: words, numbers, a face with its name."""
        out = []
        for piece in story:
            if isinstance(piece, tuple):
                kind, value, *more = piece
                label = more[0] if more else ""
                if kind == "who":
                    label = fit(self.facts.names[value], size, HEAVY, limit * 0.62)
                out.append((kind, value, label, True))
                continue
            strong = False
            for part in piece.split("**"):
                # What matters stays in one piece if it is short.
                words = [part] if strong and width(part, size, HEAVY) < limit * 0.5 else WORD.findall(part)
                out += [("text", "", word, strong) for word in words]
                strong = not strong
        return out

    def tell(
        self,
        story: Sequence[Piece],
        y: float,
        size: float = 88,
        step: float = 0,
        *,
        x: float = LEFT,
        limit: float = 940,
    ) -> float:
        """Set a story like a paragraph.

        Args:
            story: The pieces.
            y: The first baseline.
            size: Font size.
            step: From line to line; one and a half times the size if left out.
            x: Left edge.
            limit: How wide a line may get.

        Returns:
            The last baseline.
        """
        step = step or size * 1.49
        face, gap, picture = size * 1.04, size * 0.13, step * 0.86
        here, before = 0.0, ""
        pieces = self._pieces(story, size, limit)
        for i, (kind, value, label, strong) in enumerate(pieces):
            text = width(label, size, HEAVY)
            if kind == "text":
                # The empty half of a Chinese comma is not needed at this size.
                wide = text * (0.62 if label in "，。、；：！？" else 1)
            else:
                wide = (face if kind == "who" else picture) + gap + text
            # A little room where Chinese meets a face or something else.
            closing = kind == "text" and label[:1] in NO_START
            lead = 0.0
            if here and before and not closing and (kind != "text" or not label.isspace()):
                if kind != "text" or before == "face":
                    lead = size * (0.36 if kind in ("face", "sticker") else 0.16)
                elif before[-1] not in NO_START and before[-1] != " " and label[:1].isascii() != before[-1].isascii():
                    lead = size * 0.16
            # A number takes its unit along to the next line.
            unit = "".join(piece[2] for piece in pieces[i + 1 : i + 3]) if label[-1:].isdigit() else ""
            tail = width(unit, size, HEAVY) if unit.startswith(" ") else 0
            if here + lead + wide + tail > limit and not closing:
                here, lead = 0.0, 0.0
                y += step
                if not label.strip() and kind == "text":
                    continue
            here += lead
            at, middle = x + here, y - size * 0.365
            if kind == "who":
                self.avatar(value, at + face / 2, middle, face / 2)
                at += face + gap
            elif kind == "face":
                self.face(value, at, middle - picture / 2, picture, HEAVY, self.bright)
                at += picture + gap
            elif kind == "sticker":
                uri = self.facts.sticker_uri(value, picture * 1.2)
                self.tile(uri, at, middle - picture / 2, picture, picture, picture * 0.18)
                at += picture + gap
            self.text(at, y, label, size, HEAVY, self.bright if strong else self.dim)
            here += wide
            before = label if kind == "text" else "face"
        return y

    def foot(self, y: float) -> Poster:
        """What to ask next, as one more sentence, and what this is about."""
        story: list[Piece] = ["接着问我，"]
        for i, hint in enumerate(self.facts.hints):
            story += [f"**{hint}**", "。" if i == len(self.facts.hints) - 1 else "，"]
        end = self.tell(story, y, 44, 66)
        y = end + 92
        self.avatar(CHAT, 98, y - 12, 26)
        self.text(142, y, self.facts.group, 32, MIDDLE, self.dim, limit=560)
        self.text(RIGHT, y, self.facts.dates, 32, MIDDLE, self.dim, "end")
        self.h = round(y + 62)
        return self

    def pulse(self, y: float, high: float) -> None:
        """The whole time as a row of thin bars; the busiest one is lit."""
        counts, marks = self.facts.data["pulse"]["counts"], self.facts.data["pulse"]["marks"]
        self.bars(counts, y, high, [(at, label) for at, label in marks], mix(self.bg, self.bright, 0.3), 0.56)

    def bars(
        self, counts: Sequence[float], y: float, high: float, marks: list[tuple[float, str]], ink: str, full: float
    ) -> None:
        """Bars standing on a line with labels under some of them."""
        most, step = max(counts) or 1, WIDE / len(counts)
        lit = LIT if self.bright == "#ffffff" else self.bright
        for i, count in enumerate(counts):
            tall = max(5, high * count / most)
            fill = lit if count == most else ink
            self.rect(LEFT + i * step, y - tall, step * full, tall, fill, min(step * full * 0.3, 8))
        for at, label in marks:
            self.text(LEFT + at * step, y + 44, label, 28, MIDDLE, self.dim)


def _list(items: Sequence[Piece]) -> list[Piece]:
    """Several things in a sentence: 甲、乙和丙."""
    story: list[Piece] = []
    for i, item in enumerate(items):
        story += [*([] if not i else ["和" if i == len(items) - 1 else "、"]), item]
    return story


def overview(f: Facts) -> Canvas:
    """What went on, told in one paragraph."""
    s = Poster(f, "overview")
    first, *others = f.humans
    story: list[Piece] = [f"{f.phrase}，群里说了 **{comma(f.totals['messages'])}** 句话。"]
    story += [who(first["uid"]), f"说得最多，**{comma(first['messages'])}** 句"]
    if others:
        ahead = first["messages"] - others[0]["messages"]
        close = "只" if ahead <= first["messages"] * 0.1 else ""
        more = f"多 **{ahead}** 句。" if ahead else "一样多。"
        story += [f"，{close}比" if ahead else "，跟", who(others[0]["uid"]), more]
    else:
        story.append("。")
    story.append(f"**{f.busiest['when']}** 最热闹，一小时 **{f.busiest['count']}** 条。")
    if pairs := [bond for bond in f.bonds if bond["reply"] or bond["at"]]:
        a, b = pairs[0]["between"]
        told = "引用" if pairs[0]["reply"] else " @"
        times = pairs[0]["reply"] or pairs[0]["at"]
        story += [who(a), "和", who(b), f"聊得最勤，互相{told} **{times}** 次。"]
    if night := f.title("night"):
        story += [who(night["uid"]), f"半夜不睡，说了 **{night['value']}** 句。"]
    if back := f.title("recalls"):
        story += [who(back["uid"]), f"撤回了 **{back['value']}** 条。"]
    if f.topics:
        story += ["大家都在聊", *_list([f"**{word['text']}**" for word in f.topics[:3]]), "。"]
    end = s.tell(story, 168)
    s.pulse(end + 250, 150)
    return s.foot(end + 400)


def ranking(f: Facts) -> Canvas:
    """Everybody's name as large as they are talkative."""
    s = Poster(f, "ranking")
    s.text(LEFT, 150, "谁话最多", 76, HEAVY, s.dim)
    shown = f.humans[:10]
    mine = next((person for person in f.humans[10:] if person["uid"] == f.me), None)
    if mine:
        shown = [*shown[:9], mine]
    most = shown[0]["messages"]
    y = 176.0
    before = 176.0
    for person in shown:
        name, count = person["name"], comma(person["messages"])
        rank = f"{person['rank']} " if person is mine else ""
        # Whoever says less never gets larger letters.
        size = min(before, max(46, 176 * (person["messages"] / most) ** 0.62))
        around = 1.5 + width(rank + count, 1, HEAVY)
        # A long name gets smaller, but not so small that all below it do too.
        size = min(size, max(46, size * 0.64, WIDE / (around + width(name, 1, HEAVY))))
        name = fit(name, size, HEAVY, WIDE - around * size + 2)
        before = size * 0.97
        y += size * 1.14
        at = LEFT + (s.text(LEFT, y, rank, size, HEAVY, s.dim) if rank else 0)
        s.avatar(person["uid"], at + size * 0.52, y - size * 0.365, size * 0.52)
        at += size * 1.2
        at += s.text(at, y, name, size, HEAVY, s.bright)
        if person["uid"] == f.me:
            s.text(at + size * 0.05, y - size * 0.6, "你", max(26, size * 0.27), HEAVY, s.dim)
        s.text(at + size * 0.32, y, count, size, HEAVY, s.dim)
        y += size * 0.12
    story = [f"{f.phrase}一共 **{len(f.humans)}** 个人说话"]
    if len(f.humans) > 5:
        share = sum(person["messages"] for person in f.humans[:3]) / f.totals["messages"]
        story.append(f"，前三名说了 **{share * 100:.0f}%**")
    end = s.tell([*story, "。"], y + 120, 60, 88)
    return s.foot(end + 128)


def bonds(f: Facts) -> Canvas:
    """The two who are closest, and who comes next."""
    s = Poster(f, "bonds")
    if not f.bonds:
        end = s.tell(["大家还没怎么互相搭话。"], 168)
        return s.foot(end + 200)
    top, *more = f.bonds
    a, b = top["between"]
    s.disc(f.avatar(a, 640), 302, 302, 230)
    s.disc(f.avatar(b, 640), 778, 302, 230)
    ways = [f"{label} **{top[key]}** 次" for key, label in (("reply", "引用"), ("at", "@")) if top[key]]
    ways = ways or [f"接了 **{top['turn']}** 次话"]
    story: list[Piece] = [f"**{f.names[a]}** 和 **{f.names[b]}** 聊得最勤，{'，'.join(ways)}。"]
    end = s.tell(story, 670)
    y = end + 112
    if more:
        s.text(LEFT, y, "往下数", 44, HEAVY, s.dim)
    y += 48
    for bond in more[:5]:
        one, two = bond["between"]
        s.avatar(one, 118, y + 48, 44)
        s.circle(194, y + 48, 50, s.bg)
        s.avatar(two, 194, y + 48, 44)
        note = f"引用 {bond['reply']}  @ {bond['at']}"
        room = RIGHT - 262 - width(note, 36, MIDDLE) - 30
        names = f"{f.names[one]} 和 {f.names[two]}"
        s.text(262, y + 65, names, shrink(names, 48, HEAVY, room, 0.7), HEAVY, s.bright, limit=room)
        s.text(RIGHT, y + 64, note, 36, MIDDLE, s.dim, "end")
        y += 118
    return s.foot(y + 90)


def titles(f: Facts) -> Canvas:
    """One title in full, then who else is what."""
    s = Poster(f, "titles")
    hero = f.first_title
    if hero is None:
        end = s.tell(["再多聊一会儿，称号就有了。"], 168)
        return s.foot(end + 200)
    s.tile(f.avatar(hero["uid"], 640), LEFT, 72, WIDE, 560, 72)
    name = f.names[hero["uid"]]
    story: list[Piece] = [f"**{name}** 是 **{hero['name']}**，{_strong(hero['why'])}"]
    if hero["next"] and hero["key"] != "early":
        uid, value = hero["next"][0]
        story += ["，后面是", who(uid), f"，**{value}**"]
    end = s.tell([*story, "。"], 772)
    # The others by whose they are.
    held: dict[str, list[str]] = {}
    for title in f.titles:
        if title is not hero:
            held.setdefault(title["uid"], []).append(title["name"])
    story = []
    for uid, names in sorted(held.items(), key=lambda item: -len(item[1])):
        story += [who(uid), "也是" if uid == hero["uid"] else "是", *_list([f"**{name}**" for name in names]), "。"]
    if story:
        end = s.tell(story, end + 142, 60, 92)
    return s.foot(end + 132)


def _strong(why: str) -> str:
    """A reason such as 半夜说了 74 条 with its number marked."""
    return "".join(f"**{word}**" if word.isdecimal() else word for word in WORD.findall(why))


def topics(f: Facts) -> Canvas:
    """The words themselves, every line as wide as the page."""
    s = Poster(f, "topics")
    words = sorted(f.topics[:20], key=lambda word: -word["count"])
    if not words:
        end = s.tell(["说得还太少，看不出在聊什么。"], 168)
        return s.foot(end + 200)
    s.text(LEFT, 150, f"{f.lately}都在聊", 76, HEAVY, s.dim)
    y, at, line, last = 178.0, 0, 0, 330.0
    while at < len(words):
        # One word in the first line, then more and more.
        row, need = [], (2.6, 4.2, 5.4, 6.6, 7.8, 9, 10)[min(line, 6)]
        while at < len(words) and (not row or sum(width(w["text"], 1, HEAVY) + 0.7 for w in row) < need):
            row.append(words[at])
            at += 1
        if len(row) > 1 and sum(width(w["text"], 1, HEAVY) + 0.7 for w in row) > need * 1.5:
            at -= 1
            row.pop()
        notes = [str(word["count"]) for word in row]
        long = sum(width(w["text"], 1, HEAVY) + 0.08 + width(n, 0.3, MIDDLE) for w, n in zip(row, notes, strict=True))
        size = min(330, WIDE / (long + 0.24 * (len(row) - 1)))
        if at >= len(words) and line:
            size = min(size, last * 0.92)
        y += size * 0.98
        x = float(LEFT)
        for word, note in zip(row, notes, strict=True):
            x += s.text(x, y, word["text"], size, HEAVY, s.bright) + size * 0.08
            x += s.text(x, y - size * 0.52, note, max(24, size * 0.3), MIDDLE, s.dim) + size * 0.24
        y += size * 0.16
        last, line = size, line + 1
    top = words[0]
    story: list[Piece] = []
    if top["who"]:
        story = [f"**{top['text']}** 说得最多的是", who(top["who"]), f"，**{top['times']}** 次。"]
    end = s.tell(story, y + 124, 60, 92) if story else y
    return s.foot(end + 128)


def faces(f: Facts) -> Canvas:
    """Stickers and faces as words of the text."""
    s = Poster(f, "faces")
    y = 168.0
    if f.stickers:
        top, *more = f.stickers[:6]
        total = f.totals["stickers"]
        y = s.tell([f"大家发了 **{comma(total)}** 张表情包，最爱这一张。"], y) + 64
        s.tile(f.sticker_uri(top["key"], 620), LEFT, y, 540, 540, 72)
        room = RIGHT - LEFT - 540 - 40
        size = min(330, room / width(str(top["count"]), 1, HEAVY))
        s.text(LEFT + 580, y + 330, top["count"], size, HEAVY, s.bright)
        s.text(LEFT + 588, y + 440, "次", 88, HEAVY, s.dim)
        y += 540 + 156
        if more:
            pictures: list[Piece] = [("sticker", sticker["key"], str(sticker["count"])) for sticker in more]
            y = s.tell(["后面是 ", *pictures], y, 76, 172)
        y += 170
    if f.faces:
        used: list[Piece] = [("face", face["name"], str(face["count"])) for face in f.faces[:6]]
        y = s.tell([f"小表情用了 **{comma(f.totals['faces'])}** 个 ", *used], y, 76, 140) + 150
    if hero := f.title("stickers"):
        y = s.tell([who(hero["uid"]), f"一个人就发了 **{hero['value']}** 张表情包。"], y, 76) + 150
    if not f.stickers and not f.faces:
        y = s.tell(["还没人发过表情。"], y) + 190
    return s.foot(y - 10)


def hours(f: Facts) -> Canvas:
    """The busiest hour across the whole page, and all the others as bars."""
    s = Poster(f, "hours")
    s.text(LEFT, 150, "群里最热闹的是", 76, HEAVY, s.dim)
    best = max(range(24), key=lambda hour: f.clock[hour])
    size = WIDE / width(hour_words(best), 1, HEAVY)
    s.text(LEFT, 178 + size * 0.86, hour_words(best), size, HEAVY, s.bright)
    y = 178 + size * 0.86 + 430
    s.bars(f.clock, y, 330, [(hour, f"{hour} 点") for hour in (0, 6, 12, 18)], mix(s.bg, s.dim, 0.62), 0.72)
    spoken = max(1, f.data["spoken"])
    story: list[Piece] = [f"这一小时{'平均每天' if spoken > 1 else ''}有 **{f.clock[best] / spoken:.0f}** 句。"]
    night, early = f.title("night"), f.title("early")
    if night:
        story += [who(night["uid"]), "半夜最能聊"]
        if early and early["uid"] == night["uid"]:
            story.append("，早上又第一个开口。")
        else:
            story.append("。")
    if early and not (night and early["uid"] == night["uid"]):
        story += [who(early["uid"]), "早上最先开口。"]
    if quiet := f.data["silence"]:
        story.append(f"最安静的是 **{quiet['from']}** 到 **{quiet['to']}**，没人说话。")
    end = s.tell(story, y + 176, 76, 114)
    return s.foot(end + 140)


def person(f: Facts) -> Canvas:
    """One member in a few sentences below their face."""
    s = Poster(f, "person")
    p = f.person
    uid = p["uid"]
    s.tile(f.avatar(uid, 640), LEFT, 72, WIDE, 620, 72)
    best = max(range(24), key=lambda hour: p["hours"][hour])
    rank = f"，全群第 **{p['rank']}**" if uid else ""
    story: list[Piece] = [f"**{p['name']}** 说了 **{comma(p['messages'])}** 句{rank}。"]
    story.append(f"最爱在 **{hour_words(best)}** 冒泡")
    story.append(f"，半夜还说了 **{p['night']}** 句。" if p["night"] > 4 else "。")
    if p["friends"]:
        story += ["跟", who(p["friends"][0]["uid"]), "最聊得来。"]
    if p["photos"] > 2:
        first = "，全群最多" if uid and p["places"]["photos"] == 1 else ""
        story.append(f"发了 **{p['photos']}** 张图{first}。")
    if held := f.titles_of(uid):
        story += ["大家叫 Ta ", *_list([f"**{title['name']}**" for title in held[:3]]), "。"]
    if words := [word["text"] for word in p["words"][:3]]:
        story += ["三句不离", *_list([f"**{text}**" for text in words]), "。"]
    end = s.tell(story, 832)
    return s.foot(end + 140)


def pair(f: Facts) -> Canvas:
    """Two members, cheek to cheek, and how often they turn to each other."""
    s = Poster(f, "pair")
    p = f.pair
    a, b = p["a"], p["b"]
    gap = 6 if p["rank"] else 60
    half = (WIDE - gap) / 2
    for uid, x, left in ((a, LEFT, True), (b, LEFT + half + gap, False)):
        r, far = 230, x + half
        if left:
            d = f"M{far} 72H{x + r}A{r} {r} 0 0 0 {x + r} 532H{far}Z"
        else:
            d = f"M{x} 72H{far - r}A{r} {r} 0 0 1 {far - r} 532H{x}Z"
        s.image(f.avatar(uid, 640), x, 72, half, 460, s.clip(f'<path d="{d}"/>'))
    names = f"**{f.names[a]}** 和 **{f.names[b]}** "
    if not p["rank"]:
        end = s.tell([names, "**还没搭过话**，缘分还没到。"], 672)
        return s.foot(end + 170)
    story: list[Piece] = [names, f"**{p['level']}**，全群 {p['of']} 对里排第 **{p['rank']}**。"]
    one, two = p["sought"]
    if one or two:
        first, other, n, m = (a, b, one, two) if one >= two else (b, a, two, one)
        story.append(f"**{f.names[first]}** 主动找了 **{n}** 次，**{f.names[other]}** 找了 **{m}** 次。")
    ways = [
        f"{label} **{sum(p[key])}** 次"
        for key, label in (("reply", "引用"), ("at", "@"), ("turn", "接话"))
        if sum(p[key])
    ]
    story.append(f"互相{'，'.join(ways)}。")
    if words := [word["text"] for word in p["words"][:3]]:
        story += ["都爱聊", *_list([f"**{text}**" for text in words]), "。"]
    if len(f.steps) > 1:
        day = f.steps[p["steps"].index(max(p["steps"]))]["label"]
        story.append(f"**{day}** 聊得最多。")
    end = s.tell(story, 672)
    return s.foot(end + 140)


def menu(f: Facts) -> Canvas:
    """The questions one can ask, each in the colour of its picture."""
    s = Poster(f, "menu")
    end = s.tell([("who", ""), "在这儿，想知道什么，**直接问我**。"], 168)
    s.text(LEFT, end + 66, f"@我，或者喊一声「{f.bot}」", 38, MIDDLE, s.dim)
    y = end + 196
    for row in f.menu:
        ground = INKS[row["kind"]][0]
        ink = {"overview": "#6f84ff", "hours": "#8fd0ff", "titles": "#a878ff", "bonds": "#22c384"}.get(
            row["kind"], ground
        )
        ink = {"topics": "#ff5a8a", "faces": "#26c3d3", "pair": "#ffb3c6"}.get(row["kind"], ink)
        s.text(LEFT, y, row["ask"], shrink(row["ask"], 80, HEAVY, WIDE), HEAVY, ink)
        s.text(LEFT, y + 54, row["tease"], 34, MIDDLE, s.dim, limit=WIDE)
        y += 152
    y += 20
    y = s.tell(["样子也能换，比如说 **换成漫画版**。"], y, 56, 84) + 56
    sample(s, LEFT, y, WIDE, 200, MIDDLE, s.dim)
    y += 200 + 150
    s.tell(["昨天、上周、12 月 20 号，**哪天都行**，一次要几张也行。"], y, 56, 84)
    s.h = round(y + 84 + 90)
    return s


PICTURES: dict[str, Any] = {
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
