"""Let the reply model look things up in everything that is stored.

The request only holds the latest messages. Nothing older is summarised away:
it stays in the database, word for word, and this is the way to it. The diary
and what is remembered about people are searched along.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta

from .context import make_view
from .models import Message
from .people import Member, all_names, clean_name, find_members
from .render import day_key, day_label, local_time, zone
from .store import Store

HITS_PER_PAGE = 20
DAY_PER_PAGE = 100
AROUND = 20
LINE_CHARS = 160
NOTES = 5
RELATIVE_DAYS = {"今天": 0, "昨天": 1, "昨晚": 1, "前天": 2, "大前天": 3}


def parse_day(text: str, now: float) -> datetime | None:
    """Midnight of a day written as ``昨天``, ``12-17`` or ``2026-12-17``.

    Args:
        text: The day.
        now: Current time, to tell which year or day is meant.

    Returns:
        The start of the day, or None when it cannot be read.
    """
    today = local_time(now).replace(hour=0, minute=0, second=0, microsecond=0)
    text = text.strip()
    if text in RELATIVE_DAYS:
        return today - timedelta(days=RELATIVE_DAYS[text])
    match = re.fullmatch(r"(?:(\d{4})\D)?(\d{1,2})\D(\d{1,2})\D?", text)
    if not match:
        return None
    year, month, day = (int(group or 0) for group in match.groups())
    try:
        found = datetime(year or today.year, month, day, tzinfo=zone())
    except ValueError:
        return None
    # "12-30" asked in January is last year's.
    return found if year or found <= today else found.replace(year=today.year - 1)


def look_up_notes(
    store: Store, chat: str, words: list[str], person: Member | None, day: str
) -> str:
    """Search the diary and the facts about people.

    Args:
        store: The database.
        chat: Chat ID.
        words: Words that must all appear.
        person: Only what is about this member.
        day: Only the diary of this day.

    Returns:
        What was found under its headings, or an empty string.
    """

    def fits(text: str) -> bool:
        return all(word.lower() in text.lower() for word in words)

    sections = []
    if not day:
        known = []
        for member in [person] if person else store.members(chat):
            facts = [fact["text"] for fact in member["facts"] if fits(fact["text"])]
            if facts and (words or person):
                label = member["call"] or clean_name(member["name"])
                known.append(f"- {label}：{'；'.join(facts)}")
        if known:
            sections.append("\n".join(["记得的事：", *known]))
    names = all_names(person) if person else []
    entries = [
        f"- {entry['day']}：{entry['text']}"
        for entry in (store.diary(chat, 1000) if words or day else [])
        if (not day or entry["day"] == day)
        and fits(entry["text"])
        and (not names or any(name in entry["text"] for name in names))
    ]
    if entries:
        sections.append("\n".join(["日记：", *entries[:NOTES]]))
    return "\n".join(sections)


def look_up(
    store: Store,
    chat: str,
    bot: str,
    *,
    keywords: str = "",
    person: str = "",
    day: str = "",
    around: int = 0,
    page: int = 1,
    now: float,
    on_messages: Callable[[list[Message]], None] | None = None,
) -> str:
    """Answer one question about the chat record.

    Args:
        store: The database.
        chat: Chat ID.
        bot: The bot's name in the log.
        keywords: Words that must all appear, separated by spaces.
        person: Only what this member said.
        day: Only this day. Without keywords or a person, the whole day is
            returned from its start.
        around: Number of a message to show with its surroundings.
        page: Page number, from 1.
        now: Current time.
        on_messages: Record the exact rows shown to this turn, if needed.

    Returns:
        Log lines, or a sentence saying what went wrong.
    """
    if around:
        message = store.by_no(chat, around)
        if message is None:
            return f"没有 #{around} 这条消息。"
        view = make_view(store, chat, bot, store.around(chat, message, AROUND))
        if on_messages:
            on_messages(view.messages)
        return view.log.lines(view.messages, view.quoted, limit=LINE_CHARS)
    since = until = 0.0
    if day.strip():
        start = parse_day(day, now)
        if start is None:
            return f"看不懂日期「{day}」，写成「昨天」或者 2026-12-17 这样。"
        since, until = start.timestamp(), (start + timedelta(days=1)).timestamp()
    uid = kind = ""
    found: list[Member] = []
    if person.strip() in (bot, "你", "我"):
        kind = "self"
    elif person.strip():
        found = find_members(store.members(chat), person)
        if not found:
            return f"没有找到叫「{person}」的人。"
        if len(found) > 1:
            names = "、".join(m["call"] or clean_name(m["name"]) for m in found[:8])
            return f"叫「{person}」的不止一个：{names}。写清楚是谁再查。"
        uid = found[0]["uid"]
    words = keywords.split()[:5]
    whole_day = bool(since) and not words and not uid and not kind
    size = DAY_PER_PAGE if whole_day else HITS_PER_PAGE
    page = max(1, page)
    messages, total = store.search(
        chat,
        words,
        uid=uid,
        kind=kind,
        since=since,
        until=until,
        limit=size,
        page=page,
        oldest_first=whole_day,
    )
    notes = ""
    if page == 1 and not kind:
        who = found[0] if found else None
        notes = look_up_notes(store, chat, words, who, day_key(since) if since else "")
    if not messages:
        if notes:
            return f"{notes}\n聊天记录里没有找到。"
        if until and until <= (first := store.oldest(chat)):
            return f"没有。这里的记录从{day_label(first)}开始，更早的都没有。"
        return "没有找到。换个说法，或者放宽条件再试。"
    view = make_view(store, chat, bot, messages)
    if on_messages:
        on_messages(view.messages)
    pages = -(-total // size)
    head = f"{day_label(since)}一共 {total} 条" if whole_day else f"一共找到 {total} 条"
    if pages > 1:
        order = "从早到晚" if whole_day else "新的在前"
        head += f"，{order}分 {pages} 页，这是第 {page} 页"
    if notes:
        head = f"{notes}\n{head}"
    log = view.log.lines(view.messages, view.quoted, limit=LINE_CHARS)
    tail = (
        ""
        if whole_day
        else "\n（想看某一条前后在聊什么，把它的编号填进 around 再查。）"
    )
    return f"{head}\n{log}{tail}"
