"""What the pictures about a chat show: which numbers, of whom, from when.

Members ask for them in their own words, and the reply model passes on what it
understood. Here that becomes pictures to draw, and the numbers for them. How
they look is decided in the ``drawing`` package, in a process of its own, so
everything it needs is handed over as plain data.
"""

from __future__ import annotations

import random
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import combinations, pairwise
from typing import Any

from ..drawing import STYLES
from .lookup import parse_day
from .render import WEEKDAYS, local_time
from .statistics import (
    BOND_WEIGHTS,
    BOT,
    MORNING,
    Period,
    Statistics,
    bonds,
    contenders,
    faces,
    moments,
)

# Every kind of picture: what it is called, and what else people may write.
KINDS = {
    "overview": ("总览", "概况 群报 周报 日报 月报 整体 总结 报告 群聊统计"),
    "ranking": ("发言榜", "排行 排名 话最多 龙王 发言 榜单 名次"),
    "bonds": ("关系图", "关系 关系网 谁和谁 群关系 玩得最好 cp"),
    "titles": ("称号", "成就 头衔 外号"),
    "topics": ("热词", "话题 聊什么 词云 关键词 高频词"),
    "faces": ("表情", "表情包 贴纸 贴图 梗图"),
    "hours": ("时段", "几点 时间 作息 热闹 活跃 走势"),
    "person": ("个人图", "个人 单人 个人总结 一个人 某个人"),
    "pair": ("两个人", "两人 双人 俩人 熟不熟 默契 亲密度"),
    "menu": ("菜单", "能看什么 能问什么 帮助 会什么 功能 怎么用 介绍"),
}
# What belongs to the full set, besides the picture of whoever asks for it.
FULL_SET = ("overview", "ranking", "bonds", "titles", "topics", "faces", "hours")
EVERYTHING = re.compile(r"全部|所有|.*(?:全套|整套|都要).*", re.S)
# Asking what there is, which may mention the kinds: 能看哪些群聊统计.
MENU = re.compile(r"能[看问查画做].{0,3}(?:什么|啥|哪些|哪几)|功能|菜单")
# What a title is called, what it is for, and what else people may write.
TITLES = {
    "most": ("话痨", "说了 {} 条", ""),
    "wanted": ("人气王", "被大家找了 {} 次", "人气"),
    "fan": ("头号粉丝", "找了{bot} {} 次", "粉丝"),
    "stickers": ("表情包大户", "发了 {} 张表情包", ""),
    "photos": ("图片供应商", "发了 {} 张图", "发图"),
    "night": ("夜猫子", "半夜说了 {} 条", "熬夜 半夜 通宵 修仙"),
    "early": ("早起的鸟", "{} 天第一个冒泡", "早起 早鸟"),
    "questions": ("问号制造机", "问了 {} 个问题", "问号 问题"),
    "long": ("小作文选手", "平均一条 {} 个字", "小作文 字数"),
    "row": ("连发冠军", "一口气连发 {} 条", "连发"),
    "repeats": ("复读机", "跟着复读 {} 次", "复读"),
    "pokes": ("戳人爱好者", "戳了别人 {} 次", "戳"),
    "recalls": ("撤回大师", "撤回了 {} 条", "撤回"),
}
OTHER_STYLES = {
    "泡泡": "气泡 泡泡版 默认",
    "大字": "大字报 海报 文字",
    "抽卡": "卡牌 卡片 十连",
    "结算": "游戏 战绩 电竞 赛后",
    "漫画": "黑白 日漫 分镜",
    "格子": "便当 方格 简洁 卡片墙",
}
ANOTHER = ("换", "别的", "其他", "随机", "随便", "任意")
MAX_PICTURES = 12
# With fewer messages than this there is nothing to see.
LEAST_MESSAGES = 5
MAX_PEOPLE = 40
MAX_TOPICS = 40
MAX_TITLES = 12
MAX_FRIENDS = 8
# So many steps fit next to each other under a picture.
STEPS = 7
NUMERALS = {ch: index for index, ch in enumerate("零一二三四五六七八九")} | {"两": 2}
NAME_BREAK = re.compile(r"[、,，;；/&+\n]+|\s(?:和|跟|与)\s")


class NotUnderstood(ValueError):
    """A wish that cannot be fulfilled; the text says why, for the model."""


@dataclass(slots=True)
class Span:
    """The days a picture is about, from the first to the last midnight."""

    first: datetime
    last: datetime
    # How somebody asked for it: 近 7 天, 上周, 12 月 20 日.
    name: str


@dataclass(slots=True)
class Wish:
    """One picture somebody wants."""

    kind: str
    style: str
    # Whom it is about; two for a pair.
    who: tuple[str, ...] = ()
    # The title it is about.
    title: str = ""


# ---- understanding what is asked for ----


def _plain(text: str) -> str:
    return re.sub(r"[\s「」『』“”\"'《》【】。！!？?]", "", text).lower()


def read_kinds(text: str) -> list[tuple[str, str]]:
    """Which pictures are meant.

    Args:
        text: Kinds or titles as the model wrote them, separated by commas.

    Returns:
        For each picture its kind, and the title if it is about one.

    Raises:
        NotUnderstood: If something in the text is no picture.
    """
    if EVERYTHING.fullmatch(_plain(text)):
        return [(kind, "") for kind in (*FULL_SET, "person")]
    found: list[tuple[str, str]] = []
    for part in re.split(r"[、,，;；/+&\n]+", text):
        word = _plain(part)
        if not word:
            continue
        if MENU.search(word):
            found.append(("menu", ""))
            continue
        title = _match(
            word,
            {key: [name, *more.split()] for key, (name, _, more) in TITLES.items()},
        )
        if title:
            found.append(("titles", title))
            continue
        kind = _match(
            word, {kind: [name, *more.split()] for kind, (name, more) in KINDS.items()}
        )
        if not kind:
            names = "、".join(name for name, _ in KINDS.values())
            raise NotUnderstood(
                f"没有「{part.strip()}」这种图。能画的有：{names}，或者写「全套」。"
            )
        found.append((kind, ""))
    return list(dict.fromkeys(found)) or [("overview", "")]


def _match(word: str, names: dict[str, list[str]]) -> str:
    """The key one of whose names is, or is part of, a word; the longest wins."""
    fitting = [
        (word == name, len(name), key)
        for key, options in names.items()
        for name in map(str.lower, options)
        if name in word
    ]
    return max(fitting)[2] if fitting else ""


def read_styles(text: str, usual: str, last: str) -> list[str]:
    """Which looks are wanted.

    Args:
        text: What the model wrote; empty when nobody asked for a look.
        usual: The look chosen in the settings.
        last: The look of the latest picture in the chat.

    Returns:
        One or several of ``STYLES``.

    Raises:
        NotUnderstood: If there is no such look.
    """
    found = []
    for part in re.split(r"[、,，;；/+&\n]+", text):
        word = _plain(part)
        if not word:
            continue
        if EVERYTHING.fullmatch(word) or re.search(r"[六6每]|都来", word):
            return list(STYLES)
        style = _match(
            word, {k: [k, *more.split()] for k, more in OTHER_STYLES.items()}
        )
        if not style and any(hint in word for hint in ANOTHER):
            others = [name for name in STYLES if name != (last or usual)]
            style = random.choice(others)
        if not style:
            raise NotUnderstood(
                f"没有「{part.strip()}」这种样式。有：{'、'.join(STYLES)}。"
            )
        found.append(style)
    return list(dict.fromkeys(found)) or [usual]


def read_span(text: str, now: float, oldest: float) -> Span:
    """Which days are meant.

    Args:
        text: ``昨天``, ``上周``, ``近 30 天``, ``12-20``, ``12-20 到 12-22`` or
            the like; empty for the last seven days.
        now: Current time.
        oldest: When the record of the chat begins.

    Returns:
        The days, never before the record begins and never in the future.

    Raises:
        NotUnderstood: If the text is no time, or lies before the record.
    """
    today = local_time(now).replace(hour=0, minute=0, second=0, microsecond=0)
    start = local_time(oldest or now).replace(hour=0, minute=0, second=0, microsecond=0)
    word = re.sub(r"\s", "", text)
    span = _some_days(word, today, start, now)
    if span is None and len(ends := re.split(r"到|至|~|～|—+|–", word)) == 2:
        first, last = (_one_day(end, today, now) for end in ends)
        if first and last:
            first, last = min(first, last), max(first, last)
            span = Span(first, last, f"{_date(first)}到 {_date(last)}")
    if span is None:
        raise NotUnderstood(
            f"看不懂时间「{text}」，写成「昨天」「上周」「近 30 天」「12-20」"
            "「12-20 到 12-22」或者「全部」这样。"
        )
    if span.last < start or span.first > today:
        raise NotUnderstood(f"{span.name}没有记录，聊天记录从 {_date(start)}开始。")
    return Span(max(span.first, start), min(span.last, today), span.name)


def _some_days(word: str, today: datetime, start: datetime, now: float) -> Span | None:
    """Days that are named as one: a single one, a week, a month, everything."""

    def ago(days: int) -> datetime:
        return today - timedelta(days=days)

    monday = ago(today.weekday())
    if word in ("", "最近", "近期", "这几天", "近一周", "最近一周", "一周"):
        return Span(ago(6), today, "近 7 天")
    if re.search(r"^(?:全部|所有|一直|有记录|至今|到现在|历史|总)", word):
        return Span(start, today, "有记录以来")
    if match := re.fullmatch(
        r"(?:最近|近|这|过去)?(\d+|[一二两三四五六七八九十]+)[天日]", word
    ):
        days = max(1, min(3660, _number(match[1])))
        return Span(ago(days - 1), today, f"近 {days} 天" if days > 1 else "今天")
    if match := re.fullmatch(
        r"(?:最近|近|过去)(\d+|[一二两三四五六]*)个?(月|周|星期)", word
    ):
        days = max(1, _number(match[1] or "1")) * (30 if match[2] == "月" else 7)
        return Span(ago(days - 1), today, f"近 {days} 天")
    if re.fullmatch(r"[本这]个?(?:周|星期|礼拜)", word):
        return Span(monday, today, "这周")
    if re.fullmatch(r"上一?个?(?:周|星期|礼拜)", word):
        return Span(monday - timedelta(days=7), monday - timedelta(days=1), "上周")
    if word in ("周末", "这周末", "本周末", "上周末"):
        saturday = monday + timedelta(days=5 if word != "上周末" else -2)
        if saturday > today:
            saturday -= timedelta(days=7)
        return Span(saturday, saturday + timedelta(days=1), "周末")
    this_month = today.replace(day=1)
    if re.fullmatch(r"[本这]个?月", word):
        return Span(this_month, today, f"{today.month} 月")
    match = re.fullmatch(r"(\d{1,2})月份?", word)
    if match or re.fullmatch(r"上个?月", word):
        first = (this_month - timedelta(days=1)).replace(day=1)
        if match and 1 <= int(match[1]) <= 12:
            first = this_month.replace(month=int(match[1]))
            if first > today:
                first = first.replace(year=today.year - 1)
        following = (first + timedelta(days=32)).replace(day=1)
        return Span(first, following - timedelta(days=1), f"{first.month} 月")
    if day := _one_day(word, today, now):
        name = {0: "今天", 1: "昨天", 2: "前天"}.get((today - day).days, _date(day))
        return Span(day, day, name)
    return None


def _one_day(word: str, today: datetime, now: float) -> datetime | None:
    """Midnight of a day that is named by its date or as 上周三."""
    if day := parse_day(word, now):
        return day
    match = re.fullmatch(
        r"(上个?)?(?:这个?|本)?(?:周|星期|礼拜)([一二三四五六日天])", word
    )
    if not match:
        return None
    monday = today - timedelta(days=today.weekday())
    day = monday + timedelta(days=WEEKDAYS.index(match[2].replace("天", "日")))
    if match[1] or day > today:
        day -= timedelta(days=7)
    return day


def _number(text: str) -> int:
    """A number below 100 in digits or as Chinese people write it."""
    if text.isdecimal():
        return int(text)
    tens, ten, ones = text.rpartition("十")
    return (NUMERALS.get(tens, 1) * 10 if ten else 0) + NUMERALS.get(ones, 0)


def _date(day: datetime) -> str:
    return f"{day.month} 月 {day.day} 日"


def split_names(text: str) -> list[str]:
    """The names in a list such as ``青柠、星屿`` or ``青柠 和 星屿``."""
    return [name.strip() for name in NAME_BREAK.split(text) if name and name.strip()]


def plan(
    what: str,
    style: str,
    who: list[str],
    asker: str | None,
    *,
    usual: str,
    last: str,
    active: Callable[[str], bool],
    empty: Collection[str] = (),
) -> list[Wish]:
    """Which pictures to draw for one question.

    Args:
        what: The kinds, as the model wrote them.
        style: The looks, as the model wrote them.
        who: QQ numbers of whoever is asked about, the bot as "".
        asker: Who asks, if that is known.
        usual: The look chosen in the settings.
        last: The look of the latest picture in the chat.
        active: Whether somebody said anything in that time.
        empty: The kinds that have nothing to show; the full set goes without.

    Returns:
        The pictures in the order they were asked for.

    Raises:
        NotUnderstood: If there is no such picture or look, or if these are
            too many.
    """
    wishes = []
    whole_set = bool(EVERYTHING.fullmatch(_plain(what)))
    kinds = read_kinds(what)
    if who and not _plain(what):
        kinds = [("person" if len(who) == 1 else "pair", "")]
    for kind, title in kinds:
        if whole_set and kind in empty:
            continue
        if kind == "bonds" and who and not whole_set:
            # The relations of these people, not of everybody.
            kind = "person" if len(who) == 1 else "pair"
        groups: list[tuple[str, ...]] = [()]
        if kind == "person":
            people = who or ([asker] if asker is not None else [])
            if whole_set:
                # The set is complete without somebody who said nothing.
                people = [uid for uid in people if active(uid)]
            elif not people:
                raise NotUnderstood("看个人图要写清楚是谁的。")
            groups = [(uid,) for uid in people]
        elif kind == "pair":
            both = who if len(who) > 1 or asker is None else [asker, *who]
            if len(both) < 2 or both[0] == both[1]:
                raise NotUnderstood("看两个人的图要写清楚是哪两个人。")
            groups = list(combinations(both[:4], 2))
        wishes += [(kind, group, title) for group in groups]
    looks = read_styles(style, usual, last)
    if whole_set:
        # Everything in every look would be dozens; so the looks take turns.
        return [
            Wish(kind, looks[i % len(looks)], group, title)
            for i, (kind, group, title) in enumerate(wishes[:MAX_PICTURES])
        ]
    found = [
        Wish(kind, look, group, title)
        for kind, group, title in wishes
        for look in looks
    ]
    if len(found) > MAX_PICTURES:
        raise NotUnderstood(
            f"这样有 {len(found)} 张，一次最多 {MAX_PICTURES} 张。少要几种图，或者少要几种画风。"
        )
    return found


# ---- the numbers ----


def _day_name(day: datetime, now: float) -> str:
    """A day in a chart of one week: ``周五``, or ``今天``."""
    today = local_time(now).date() == day.date()
    return "今天" if today else f"周{WEEKDAYS[day.weekday()]}"


def _steps(dates: list[datetime], now: float) -> list[tuple[str, list[int]]]:
    """The days in at most seven groups with a label each, for small charts."""
    count = len(dates)
    if count <= STEPS:
        return [(_day_name(day, now), [i]) for i, day in enumerate(dates)]
    if count <= 63:
        size = -(-count // STEPS)
        first = count % size
        cuts = [*([0] if first else []), *range(first, count, size), count]
        groups = [list(range(a, b)) for a, b in pairwise(cuts)]

        def label(group: list[int]) -> str:
            a, b = dates[group[0]], dates[group[-1]]
            end = f"{b.day}" if a.month == b.month else f"{b.month}.{b.day}"
            return f"{a.month}.{a.day}" + (f"–{end}" if len(group) > 1 else "")

        return [(label(group), group) for group in groups]
    months: dict[tuple[int, int], list[int]] = {}
    for index, day in enumerate(dates):
        months.setdefault((day.year, day.month), []).append(index)
    keys = list(months)
    size = -(-len(keys) // STEPS)
    result = []
    for at in range(0, len(keys), size):
        part = keys[at : at + size]
        a, b = part[0][1], part[-1][1]
        label_text = f"{a} 月" if size == 1 or a == b else f"{a}–{b} 月"
        result.append((label_text, [i for key in part for i in months[key]]))
    return result


def _pulse(dates: list[datetime], hours: list[list[int]], now: float) -> dict[str, Any]:
    """The whole time as one row of counts, as fine as there is room for."""
    count = len(dates)
    if count == 1:
        marks = [[hour, f"{hour} 点"] for hour in (0, 6, 12, 18)]
        return {"counts": hours[0], "marks": marks}
    if count <= 8:
        values = [value for row in hours for value in row]
        marks = [[24 * i, _day_name(day, now)] for i, day in enumerate(dates)]
        if count == 8:
            marks = [[24 * i, f"{d.month}.{d.day}"] for i, d in enumerate(dates)]
        return {"counts": values, "marks": marks}
    if count <= 45:
        size, values = 0.25, [sum(r[a : a + 6]) for r in hours for a in range(0, 24, 6)]
    else:
        size = -(-count // 200)
        days = [sum(row) for row in hours]
        values = [sum(days[i : i + size]) for i in range(0, count, size)]
    every = -(-count // 6)
    marks = [
        [i / size, f"{dates[i].month}.{dates[i].day}"] for i in range(0, count, every)
    ]
    return {"counts": values, "marks": marks}


def hour_words(hour: int) -> str:
    """An hour of the day as people say it: ``下午 3 点``."""
    parts = ((5, "凌晨"), (9, "早上"), (12, "上午"), (13, "中午"), (18, "下午"))
    part = next((name for end, name in parts if hour < end), "晚上")
    return f"{part} {hour - 12 if hour > 12 else hour} 点"


def _moment(ts: float, days: int) -> str:
    moment = local_time(ts)
    day = f"{moment.month} 月 {moment.day} 日"
    if days <= 7:
        day = "" if days == 1 else f"周{WEEKDAYS[moment.weekday()]}"
    return day + hour_words(moment.hour)


def _when(span: Span, now: float) -> dict[str, Any]:
    """The time a picture is about, in the ways a picture mentions it."""
    first, last = span.first, span.last
    days = (last - first).days + 1
    phrase = span.name
    if phrase.startswith("近") or "到" in phrase or phrase == "有记录以来":
        phrase = f"这 {days} 天" if days > 1 else "今天"
    dates = f"{first.month}.{first.day}"
    if days == 1:
        dates += f" 周{WEEKDAYS[first.weekday()]}"
    else:
        dates += f" – {last.month}.{last.day}"
    return {
        "name": span.name,
        "phrase": phrase,
        "dates": dates,
        "days": days,
        # A day that is not over yet has fewer hours to show.
        "until": now if local_time(now).date() == last.date() else 0,
    }


def gather(
    statistics: Statistics,
    chat: str,
    span: Span,
    now: float,
    *,
    group: str,
    bot: str,
    without: Iterable[str] = (),
) -> tuple[Period, dict[str, Any]]:
    """Everything about a chat in some days that any picture may show.

    Args:
        statistics: Counts the messages.
        chat: Chat ID.
        span: The days.
        now: Current time.
        group: What the group is called.
        bot: What the bot is called.
        without: Words that are no topics, such as other names of the bot.

    Returns:
        The counted days, and the numbers as plain data.

    Raises:
        NotUnderstood: If hardly anything was said.
    """
    period = statistics.period(chat, span.first, span.last, now)
    dates, days, whole = period.dates, period.days, period.whole
    names = {**period.names, BOT: bot}
    said = whole.messages.total() - whole.messages[BOT]
    if said < LEAST_MESSAGES:
        raise NotUnderstood(
            f"{span.name}一共只有 {said} 条消息，画不出什么。换长一点的时间。"
        )
    hours = [
        [
            sum(count for (who, at), count in day.hours.items() if at == hour and who)
            for hour in range(24)
        ]
        for day in days
    ]
    steps = _steps(dates, now)
    every_bond = bonds(whole, None)
    order = [uid for uid, _ in whole.messages.most_common() if uid != BOT]
    called = {*names.values(), *without, bot}
    words: Counter[str] = Counter()
    for found in period.words.values():
        words.update(found)
    topics = statistics.telling(words, MAX_TOPICS, called)
    found = moments(dates, days)
    busiest, silence = found["busiest"], found["silence"]
    wanted: Counter[str] = Counter()
    fans: Counter[str] = Counter()
    for (who, whom, kind), count in whole.contacts.items():
        if kind != "turn" and who != BOT:
            wanted[whom] += count
            if whom == BOT:
                fans[who] += count
    early = Counter(day.early for day in days if day.early)
    data = {
        "bot": bot,
        "group": group,
        "when": _when(span, now),
        "totals": {
            "messages": said,
            "people": len(order),
            "chars": whole.chars.total() - whole.chars[BOT],
            "photos": whole.photos.total() - whole.photos[BOT],
            "stickers": whole.stickers.total() - whole.stickers[BOT],
            "faces": sum(n for (who, _), n in whole.faces.items() if who != BOT),
            "bot": whole.messages[BOT],
        },
        "people": [
            {
                "uid": uid,
                "name": names.get(uid) or uid,
                "rank": order.index(uid) + 1 if uid != BOT else 0,
                "messages": whole.messages[uid],
                "chars": whole.chars[uid],
                "photos": whole.photos[uid],
                "stickers": whole.stickers[uid],
                "recalls": whole.recalls[uid],
                "questions": whole.questions[uid],
                "row": whole.rows[uid],
                "wanted": wanted[uid],
                "fan": fans[uid],
                "early": early[uid],
                "night": sum(whole.hours[uid, hour] for hour in range(MORNING)),
                "days": sum(1 for day in days if day.messages[uid]),
                "hours": [whole.hours[uid, hour] for hour in range(24)],
            }
            for uid in [*order[:MAX_PEOPLE], BOT]
            if whole.messages[uid]
        ],
        "steps": [
            {"label": label, "count": sum(sum(hours[i]) for i in group)}
            for label, group in steps
        ],
        "pulse": _pulse(dates, hours, now),
        "clock": [sum(row[hour] for row in hours) for hour in range(24)],
        "grid": _grid(dates, hours, now),
        "spoken": sum(1 for day in days if day.messages),
        "busiest": {
            "when": _moment(busiest["ts"], len(dates)),
            "count": busiest["messages"],
        },
        "silence": {
            "from": hour_words(local_time(silence[0]).hour),
            "to": hour_words(local_time(silence[1]).hour),
            "hours": round((silence[1] - silence[0]) / 3600, 1),
        }
        if silence
        else None,
        "bonds": every_bond[:MAX_PEOPLE],
        "titles": [
            {
                "key": key,
                "name": TITLES[key][0],
                "why": _why(key, order_[0][0], bot, len(dates)),
                "uid": order_[0][1],
                "value": order_[0][0],
                "next": [[uid, value] for value, uid in order_[1:3]],
            }
            for key, order_ in list(contenders(days, whole).items())[:MAX_TITLES]
        ],
        "topics": [{**word, **_loudest(word["text"], period)} for word in topics],
        "stickers": period.stickers,
        "faces": faces(whole),
        "words": words.total(),
    }
    data["names"] = {
        uid: names.get(uid) or uid
        for uid in {
            BOT,
            *order,
            *(uid for bond in data["bonds"] for uid in bond["between"]),
        }
    }
    return period, data


def _grid(
    dates: list[datetime], hours: list[list[int]], now: float
) -> list[dict[str, Any]]:
    """Messages by day and hour; for more than a week, the average weekday."""
    if len(dates) <= STEPS:
        return [
            {"label": _day_name(day, now), "hours": row}
            for day, row in zip(dates, hours, strict=True)
        ]
    rows = []
    for weekday in range(7):
        mine = [h for d, h in zip(dates, hours, strict=True) if d.weekday() == weekday]
        means = [round(sum(r[hour] for r in mine) / len(mine), 1) for hour in range(24)]
        rows.append({"label": f"周{WEEKDAYS[weekday]}", "hours": means})
    return rows


def _why(key: str, value: int, bot: str, days: int) -> str:
    if key == "early" and days == 1:
        return "早上第一个冒泡"
    return TITLES[key][1].replace("{bot}", bot).format(f"{value:,}")


def _loudest(word: str, period: Period) -> dict[str, Any]:
    """Who says a word most, and in how many messages."""
    key, best = word.lower(), (0, "")
    for uid, counts in period.words.items():
        count = sum(n for form, n in counts.items() if form.lower() == key)
        best = max(best, (count, uid))
    return {"who": best[1], "times": best[0]}


def about_person(
    statistics: Statistics, period: Period, data: dict[str, Any], now: float, uid: str
) -> dict[str, Any]:
    """The numbers of one member.

    Args:
        statistics: Counts the messages.
        period: The counted days.
        data: What ``gather`` made of them.
        now: Current time.
        uid: The member, the bot as "".

    Returns:
        The numbers as plain data.

    Raises:
        NotUnderstood: If they said nothing in that time.
    """
    name = data["names"].get(uid) or period.names.get(uid) or uid
    row = next((person for person in data["people"] if person["uid"] == uid), None)
    if row is None:
        raise NotUnderstood(
            f"{data['when']['name']}里{name}没说过话。换长一点的时间，或者看别人。"
        )
    whole = period.whole
    known = {sticker["key"] for sticker in period.stickers}
    liked = Counter(
        {
            key: count
            for (who, key, _), count in whole.pictures.items()
            if who == uid and key in known
        }
    )
    used = Counter({n: c for (who, n), c in whole.faces.items() if who == uid and n})
    friends = [
        {**bond, "uid": next(one for one in bond["between"] if one != uid)}
        for bond in bonds(whole, None)
        if uid in bond["between"]
    ]
    places = {
        key: 1 + sum(1 for p in data["people"] if p["uid"] and p[key] > row[key])
        for key in ("chars", "photos", "stickers", "wanted", "night")
    }
    return {
        **row,
        "share": row["messages"] / data["totals"]["messages"],
        "places": places,
        "steps": [
            sum(period.days[i].messages[uid] for i in group)
            for _, group in _steps(period.dates, now)
        ],
        "words": statistics.telling(
            period.words.get(uid, Counter()), 16, data["names"].values()
        ),
        "faces": [{"name": n, "count": c} for n, c in used.most_common(4)],
        "liked": [{"key": k, "count": c} for k, c in liked.most_common(4)],
        "friends": friends[:MAX_FRIENDS],
        "titles": [t["key"] for t in data["titles"] if t["uid"] == uid],
    }


def about_pair(
    statistics: Statistics,
    period: Period,
    data: dict[str, Any],
    now: float,
    a: str,
    b: str,
) -> dict[str, Any]:
    """What two members have to do with each other.

    Args:
        statistics: Counts the messages.
        period: The counted days.
        data: What ``gather`` made of them.
        now: Current time.
        a: One of them, the bot as "".
        b: The other.

    Returns:
        The numbers as plain data; each kind of contact once from ``a`` to
        ``b`` and once back.

    Raises:
        NotUnderstood: If one of them said nothing in that time.
    """
    for uid in (a, b):
        if not period.whole.messages[uid]:
            name = data["names"].get(uid) or period.names.get(uid) or uid
            raise NotUnderstood(
                f"{data['when']['name']}里{name}没说过话。换长一点的时间。"
            )
    contacts = period.whole.contacts
    every = bonds(period.whole, None)
    place = next((i for i, x in enumerate(every) if set(x["between"]) == {a, b}), None)
    ways = {k: [contacts[a, b, k], contacts[b, a, k]] for k in BOND_WEIGHTS}
    daily = [
        sum(
            weight * (day.contacts[a, b, kind] + day.contacts[b, a, kind])
            for kind, weight in BOND_WEIGHTS.items()
        )
        for day in period.days
    ]

    def spoken(uid: str) -> Counter[str]:
        counts: Counter[str] = Counter()
        for form, count in period.words.get(uid, Counter()).items():
            counts[form.lower()] += count
        return counts

    one, other = spoken(a), spoken(b)
    both: Counter[str] = Counter()
    for form, count in (
        *period.words.get(a, Counter()).items(),
        *period.words.get(b, Counter()).items(),
    ):
        # Twice in all may be chance.
        if min(shares := (one[form.lower()], other[form.lower()])) and sum(shares) > 2:
            both[form] += count
    shared = sorted(
        statistics.telling(both, 24, data["names"].values()),
        key=lambda w: (
            -min(one[w["text"].lower()], other[w["text"].lower()])
            * w["weight"]
            / w["count"]
        ),
    )
    weight = every[place]["weight"] if place is not None else 0
    return {
        "a": a,
        "b": b,
        "rank": place + 1 if place is not None else 0,
        "of": len(every),
        "weight": weight,
        "sought": [
            sum(way[side] for kind, way in ways.items() if kind != "turn")
            for side in (0, 1)
        ],
        **ways,
        "steps": [
            sum(daily[i] for i in group) for _, group in _steps(period.dates, now)
        ],
        "words": [
            {
                "text": word["text"],
                "counts": [one[word["text"].lower()], other[word["text"].lower()]],
            }
            for word in shared[:8]
        ],
        "level": _closeness(weight, place, len(every)),
    }


def _closeness(weight: float, place: int | None, pairs: int) -> str:
    """How close two people are, in words."""
    if place is None:
        return "还没搭过话"
    if place < 3 and weight >= 20:
        return "形影不离"
    if weight >= 20 and place < max(6, pairs * 0.15):
        return "很熟"
    return "常搭话" if weight >= 8 else "点头之交"


# ---- telling members what they can ask ----


def questions(data: dict[str, Any], asker: str = "") -> list[dict[str, Any]]:
    """What can be asked about the chat, each with a teaser from its numbers.

    The teasers hold the answer back: who it was is what the picture tells.

    Args:
        data: What ``gather`` returned.
        asker: Who gets to see them; not suggested as someone to ask about.

    Returns:
        For each question its kind, the question and the teaser.
    """
    people = [person for person in data["people"] if person["uid"]]
    phrase, totals = data["when"]["phrase"], data["totals"]
    rows = [("overview", "来个群报", f"{phrase}一共说了 {totals['messages']:,} 条")]
    first = people[0]["messages"]
    close = first - people[1]["messages"] if len(people) > 1 else first
    tease = f"第一名说了 {first:,} 条"
    if len(people) > 1 and close <= first * 0.25:
        tease += f"，只赢第二名 {close:,} 条" if close else "，第二名一条不差"
    rows.append(("ranking", "谁话最多", tease))
    rows.append(("person", "看看我的", "几点最活跃，和谁最聊得来，口头禅是什么"))
    if data["bonds"]:
        top = data["bonds"][0]
        told = (("reply", "互相引用了"), ("at", "互相 @ 了"), ("turn", "互相接话"))
        kind, verb = next((x for x in told if top[x[0]]), told[2])
        rows.append(("bonds", "谁和谁玩得最好", f"最黏的两个人{verb} {top[kind]:,} 次"))
    # A name such as 我不知道 would read strangely behind 我和.
    others = [p["name"] for p in people[:8] if p["uid"] != asker]
    others.sort(key=lambda name: not re.match(r"[^\W我你他她]", name))
    if others:
        rows.append(("pair", f"我和{others[0]}熟不熟", "谁找谁更多，都爱聊什么"))
    teasers = {
        "night": ("谁是夜猫子", "有人半夜说了 {} 条"),
        "recalls": ("谁最爱撤回", "有人撤回了 {} 条"),
        "row": ("谁是连发冠军", "有人一口气连发 {} 条"),
        "stickers": ("谁是表情包大户", "有人发了 {} 张表情包"),
        "questions": ("谁问题最多", "有人问了 {} 个问题"),
        "most": ("大家都有什么称号", "话痨有人当了"),
    }
    held = {title["key"]: title["value"] for title in data["titles"]}
    key = next((key for key in teasers if key in held), "")
    if key:
        ask, tease = teasers[key]
        rows.append(("titles", ask, tease.format(f"{held[key]:,}")))
    if data["topics"]:
        most = max(word["count"] for word in data["topics"])
        rows.append(("topics", "最近都在聊什么", f"有个词出现了 {most:,} 次"))
    if data["stickers"] or data["faces"]:
        most = max(item["count"] for item in (data["stickers"] or data["faces"]))
        what = "最火的表情包被发了" if data["stickers"] else "最火的表情用了"
        rows.append(("faces", "大家爱用什么表情", f"{what} {most:,} 次"))
    rows.append(
        ("hours", "群里几点最热闹", f"最吵的一小时有 {data['busiest']['count']:,} 条")
    )
    return [{"kind": kind, "ask": ask, "tease": tease} for kind, ask, tease in rows]


# What people like to know next after each kind of picture.
NEXT = {
    "overview": ("person", "titles", "pair", "topics", "ranking"),
    "ranking": ("person", "titles", "pair", "hours"),
    "bonds": ("pair", "person", "ranking"),
    "titles": ("person", "ranking", "pair", "faces"),
    "topics": ("faces", "person", "hours"),
    "faces": ("topics", "titles", "person"),
    "hours": ("titles", "ranking", "topics"),
    "person": ("pair", "titles", "bonds", "ranking"),
    "pair": ("bonds", "person", "titles"),
}


def hints(
    kind: str, data: dict[str, Any], asker: str, style: str, count: int = 3
) -> list[str]:
    """A few things to ask next, for the foot of a picture.

    Args:
        kind: What the picture shows.
        data: What ``gather`` returned.
        asker: Who asked for it.
        style: How it looks; another look is always one of the hints.
        count: How many hints.

    Returns:
        Sentences members can say as they stand.
    """
    by_kind = {row["kind"]: row["ask"] for row in questions(data, asker)}
    fitting = [by_kind[one] for one in NEXT.get(kind, ()) if one in by_kind]
    if data["when"]["name"] != "昨天" and data["when"]["days"] > 1:
        fitting.append("那昨天呢")
    chosen = random.sample(fitting, min(count - 1, len(fitting)))
    other = random.choice([name for name in STYLES if name != style])
    return [*chosen, f"换成{other}版"]


# ---- the numbers in words, for the model and for the chat record ----


def describe(kind: str, data: dict[str, Any], title: str = "") -> str:
    """What a picture says, in a few lines.

    Args:
        kind: What the picture shows.
        data: The data it is drawn from.
        title: The title it is about, if any.

    Returns:
        The numbers in words.
    """
    names, totals = data["names"], data["totals"]
    people = [person for person in data["people"] if person["uid"]]
    ranks = "，".join(
        f"{p['rank']} {p['name']} {p['messages']} 条" for p in people[:10]
    )
    pairs = "，".join(
        f"{names[b['between'][0]]}和{names[b['between'][1]]}"
        f"（引用 {b['reply']}、@ {b['at']}、接话 {b['turn']}）"
        for b in data["bonds"][:5]
    )
    held = [f"{t['name']}是{names[t['uid']]}（{t['why']}）" for t in data["titles"]]
    words = "、".join(f"{w['text']} {w['count']} 次" for w in data["topics"][:10])
    busy = data["busiest"]
    if kind == "overview":
        return (
            f"{totals['people']} 个人一共说了 {totals['messages']} 条。说得最多：{ranks}。"
            f"最热闹是{busy['when']}，一小时 {busy['count']} 条。"
            + (f"走得最近：{pairs}。" if pairs else "")
            + (f"都在聊：{words}。" if words else "")
        )
    if kind == "ranking":
        return f"{ranks}。" + (
            f"一共 {len(people)} 个人说过话。" if len(people) > 10 else ""
        )
    if kind == "bonds":
        return f"走得最近的：{pairs}。" if pairs else "大家还没怎么互相搭话。"
    if kind == "titles":
        if one := next((t for t in data["titles"] if t["key"] == title), None):
            after = "，".join(f"{names[uid]} {value}" for uid, value in one["next"])
            held.insert(0, held.pop(data["titles"].index(one)))
            if after:
                held[0] += f"，后面是{after}"
        return f"{'；'.join(held)}。" if held else "还没有人有称号。"
    if kind == "topics":
        most = data["topics"][:3]
        who = "，".join(f"「{w['text']}」{names[w['who']]}说得最多" for w in most)
        return f"{words}。{who}。" if words else "说得太少，还看不出在聊什么。"
    if kind == "faces":
        stickers = "；".join(
            f"「{s['caption'] or '没有说明'}」{s['count']} 次"
            for s in data["stickers"][:5]
        )
        used = "、".join(f"{f['name']} {f['count']} 次" for f in data["faces"][:6])
        return (
            f"一共发了 {totals['stickers']} 张表情包、{totals['faces']} 个小表情。"
            + (f"表情包：{stickers}。" if stickers else "")
            + (f"小表情：{used}。" if used else "")
        )
    if kind == "hours":
        clock = data["clock"]
        top = sorted(range(24), key=lambda hour: -clock[hour])[:3]
        text = f"最热闹是{busy['when']}，一小时 {busy['count']} 条。加起来最多的是"
        text += "、".join(f"{hour_words(hour)}（{clock[hour]} 条）" for hour in top)
        if quiet := data["silence"]:
            text += (
                f"。最长安静了 {quiet['hours']} 小时，从{quiet['from']}到{quiet['to']}"
            )
        return f"{text}。"
    if kind == "person":
        p = data["person"]
        top = max(range(24), key=lambda hour: p["hours"][hour])
        text = (
            f"{p['name']}说了 {p['messages']} 条，"
            + (f"全群第 {p['rank']}，" if p["rank"] else "")
            + f"打了 {p['chars']} 个字，发了 {p['photos']} 张图、{p['stickers']} 张表情包，"
            f"最常在{hour_words(top)}说话，半夜说了 {p['night']} 条。"
        )
        if own := [t["name"] for t in data["titles"] if t["uid"] == p["uid"]]:
            text += f"称号：{'、'.join(own)}。"
        if p["friends"]:
            text += (
                f"走得最近：{'、'.join(names[f['uid']] for f in p['friends'][:4])}。"
            )
        if p["words"]:
            text += f"口头禅：{'、'.join(w['text'] for w in p['words'][:6])}。"
        return text
    if kind == "pair":
        p = data["pair"]
        a, b = names[p["a"]], names[p["b"]]
        text = f"{a}和{b}：{p['level']}"
        if p["rank"]:
            text += (
                f"，在 {p['of']} 对里排第 {p['rank']}。引用 {sum(p['reply'])} 次、"
                f"@ {sum(p['at'])} 次、接话 {sum(p['turn'])} 次。"
                f"{a}找{b} {p['sought'][0]} 次，{b}找{a} {p['sought'][1]} 次"
            )
        if p["words"]:
            text += f"。两个人都聊：{'、'.join(w['text'] for w in p['words'][:5])}"
        return f"{text}。"
    asks = "；".join(f"{row['ask']}（{row['tease']}）" for row in questions(data))
    return f"能这样问：{asks}。哪天都能看，样式有{'、'.join(STYLES)}。"


def headline(kind: str, data: dict[str, Any], title: str = "") -> str:
    """The one thing a picture says, as a line to put above it.

    Args:
        kind: What the picture shows.
        data: The data it is drawn from.
        title: The title it is about, if any.

    Returns:
        A short sentence, without the time it is about.
    """
    names, totals = data["names"], data["totals"]
    first, *others = (person for person in data["people"] if person["uid"])
    text = ""
    if kind == "person":
        person = data["person"]
        place = f"，全群第 {person['rank']}" if person["rank"] else ""
        return f"{person['name']}：说了 {person['messages']:,} 条{place}"
    if kind == "pair":
        pair = data["pair"]
        return f"{names[pair['a']]}和{names[pair['b']]}：{pair['level']}"
    if kind == "overview":
        text = f"{totals['people']} 个人说了 {totals['messages']:,} 条"
    elif kind == "ranking":
        text = f"{first['name']} {first['messages']:,} 条"
        if others:
            text += f"，{others[0]['name']} {others[0]['messages']:,} 条"
    elif kind == "bonds" and data["bonds"]:
        a, b = (names[uid] for uid in data["bonds"][0]["between"])
        text = f"{a}和{b}走得最近"
    elif kind == "titles" and data["titles"]:
        held = {t["key"]: t for t in data["titles"]}
        best = held.get(title) or next(iter(held.values()))
        text = f"{best['name']}是{names[best['uid']]}，{best['why']}"
    elif kind == "topics" and data["topics"]:
        text = "、".join(word["text"] for word in data["topics"][:4])
    elif kind == "faces" and (totals["stickers"] or totals["faces"]):
        text = f"{totals['stickers']:,} 张表情包，{totals['faces']:,} 个小表情"
    elif kind == "hours":
        busy = data["busiest"]
        text = f"{busy['when']}最热闹，一小时 {busy['count']:,} 条"
    elif kind == "menu":
        text = "想看什么，照着问就行"
    return f"{KINDS[kind][0]}：{text or '还看不出什么'}"
