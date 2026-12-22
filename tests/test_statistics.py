"""Numbers about a chat: whose they are, which day they belong to, and staying current."""

from datetime import datetime

import pytest
from astrbot_plugin_read_the_room.core.render import CST
from astrbot_plugin_read_the_room.core.statistics import Statistics, sum_up
from astrbot_plugin_read_the_room.core.words import WordCounter

from .helpers import CHAT, HUA, LI, WANG, chat_with, message

BOT = ""


def at(day: int, hour: int, minute: int = 0, second: int = 0) -> float:
    return datetime(2026, 3, day, hour, minute, second, tzinfo=CST).timestamp()


def poke(uid: str, whom: str, ts: float, **fields):
    part = {"t": "poke", "uid": whom, "name": "", "action": "戳了戳", "suffix": ""}
    return message(uid, ts=ts, parts=[{**part, "count": 1, **fields}])


def test_contacts_belong_to_the_right_people():
    """Quotes, mentions, pokes and answers must not be swapped or counted twice."""
    first = message(WANG, "周末去哪", ts=at(2, 12))
    store = chat_with(
        first,
        message(LI, "湖边", ts=at(2, 12, 0, 20), reply_to=first.mid),
        message("", "带我一个", ts=at(2, 12, 0, 50)),
        message(
            HUA,
            ts=at(2, 13),
            parts=[
                {"t": "at", "uid": "1", "name": "云朵", "self": True},
                {"t": "at", "uid": "all", "name": ""},
                {"t": "text", "text": "你会骑吗"},
            ],
        ),
        poke(LI, HUA, at(2, 13, 1), count=3),
        poke(HUA, "1", at(2, 13, 2), self=True),
    )
    day = sum_up(store.day_rows(CHAT, at(2, 0), at(3, 0)), {})
    assert dict(day.contacts) == {
        (LI, WANG, "reply"): 1,
        # Shortly after somebody else, and not an hour later.
        (LI, WANG, "turn"): 1,
        (BOT, LI, "turn"): 1,
        (HUA, BOT, "at"): 1,
        (LI, HUA, "poke"): 3,
        (HUA, BOT, "poke"): 1,
    }
    # Pokes are no messages.
    assert dict(day.messages) == {WANG: 1, LI: 1, BOT: 1, HUA: 1}
    assert day.questions[HUA] == 1 and not day.questions[LI]


def test_days_end_at_midnight_of_the_chat_and_spans_add_up():
    store = chat_with(
        message(WANG, "昨天最后一句", ts=at(1, 23, 59, 59)),
        message(WANG, "今天第一句", ts=at(2, 0, 0, 0)),
        message(LI, "早", ts=at(2, 6)),
        message("66666", "签到", ts=at(2, 7), hidden=True),
    )
    numbers, now = Statistics(store), at(2, 12)
    today = numbers.read(CHAT, "today", now)
    assert today["totals"]["messages"] == 2 and today["totals"]["people"] == 2
    # Hours still to come are not zero, they are not there yet.
    assert [bar["messages"] for bar in today["trend"]["bars"]] == [
        1,
        0,
        0,
        0,
        0,
        0,
        1,
    ] + [0] * 6
    assert numbers.read(CHAT, "yesterday", now)["totals"]["messages"] == 1
    whole = numbers.read(CHAT, "all", now)
    assert whole["span"]["days"] == 2 and whole["totals"]["messages"] == 3
    assert [bar["messages"] for bar in whole["trend"]["bars"]] == [1, 2]
    # Up at night, but the first one of the morning is someone else.
    assert {"key": "early", "uid": LI, "value": 1} in today["titles"]


def test_kept_days_notice_what_happens_later():
    """Days are counted once; a withdrawal or another poke must still show."""
    said = message(WANG, "说漏嘴了", ts=at(2, 11))
    store = chat_with(
        said, *(message(WANG, "嗯", ts=at(2, 11, n)) for n in range(1, 9))
    )
    numbers, now = Statistics(store), at(2, 12)
    assert numbers.read(CHAT, "today", now)["totals"]["recalls"] == 0
    store.recall(CHAT, said.mid, ts=at(2, 11, 30))
    assert numbers.read(CHAT, "today", now)["totals"]["recalls"] == 1
    store.add(message(LI, "？", ts=at(2, 11, 40)))
    assert numbers.read(CHAT, "today", now)["totals"]["messages"] == 10
    # Weeks later nothing about that day is read again, only what is new.
    later = at(20, 12)
    numbers.read(CHAT, "all", later)
    kept = dict(numbers._days)
    store.add(message(LI, "好久不见", ts=at(20, 11)))
    assert numbers.read(CHAT, "all", later)["totals"]["messages"] == 11
    assert numbers._days[CHAT, "2026-03-02"] is kept[CHAT, "2026-03-02"]


def test_pictures_count_as_what_they_turned_out_to_be():
    """QQ calls many stickers photos; the vision model or the user knows better."""
    part = {"t": "image", "key": "k", "sticker": False, "hint": ""}
    store = chat_with(
        message(WANG, ts=at(2, 9), parts=[part, {**part, "key": "photo"}]),
        message(LI, ts=at(2, 10), parts=[part]),
        message("", ts=at(2, 11), parts=[part]),
    )
    for key in ("k", "photo"):
        store.see_image(key, sticker=False, path="", ts=at(2, 9))
    store.set_sticker("k", True)
    found = Statistics(store).read(CHAT, "today", at(2, 12))
    assert (found["totals"]["stickers"], found["totals"]["photos"]) == (2, 1)
    assert [(s["key"], s["count"], s["people"]) for s in found["stickers"]] == [
        ("k", 2, 2)
    ]


def test_topics_are_told_from_small_talk():
    pytest.importorskip("jieba")
    counter = WordCounter()
    counts = counter.count(
        [
            "这个显示器怎么样啊",
            "显示器还是买 OLED 吧 https://a.com/oled/oled",
            "哈哈哈哈 oled 会烧屏",
            "云朵你觉得呢",
            "云朵什么都知道",
        ]
    )
    words = {row["text"]: row["count"] for row in counter.telling(counts, 9, ["云朵"])}
    assert words == {"显示器": 2, "OLED": 2}
