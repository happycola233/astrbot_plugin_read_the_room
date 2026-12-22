"""Learn who the group members are from the whole chat, not only from replies.

A fact is a small dict:
    {"text": "养猫", "ts": 1772424000.0, "from": [1, 99]}
with "first" when it was reworded, "until" when it only matters up to a day,
and "pinned" when only people may change or remove it.

Remembering adds facts every so many messages; once a day all of them are
looked through again, because what seemed worth keeping often is not.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from . import prompts
from .context import View
from .people import Member, clean_name, hear_names, mentioned, name_notes
from .render import day_key
from .store import EXPIRED, FULL, LEARN, PAGE, REWORDED, TIDY, Dropped, Store

MAX_FACTS = 12
# Until the next clean-up decides what matters least there may be this many.
CROWDED = 20
# Room for a link; the model is told to be shorter.
MAX_FACT_CHARS = 100
MAX_EDIT_CHARS = 120
# Deleting more than this about one person at once is more likely a mistake.
MAX_DROPS = 3
# So is a clean-up that wants to delete more than this share of everything. It
# once misread the limit and threw out what matters.
MOST_TIDIED = 0.6
SOME_FACTS = 8
# So many removed facts of one person are shown to the model as unwanted.
MAX_UNWANTED = 10
MAX_NOTE = 20


@dataclass(slots=True)
class MemoryRequest:
    """One round of remembering, as it is put to the model."""

    system: str
    prompt: str
    # The facts by QQ number in the order they were numbered.
    facts: dict[str, list[str]]


@dataclass(slots=True)
class Wording:
    """A fact as a model wrote it; an empty text deletes the one it is for."""

    text: str
    # The last day it matters, like 2026-03-02; empty when it has none, None
    # when nothing was said about it.
    until: str | None = None
    # Why it is deleted.
    why: str = ""


@dataclass(slots=True)
class Learned:
    """What a model wants to remember, everything by QQ number."""

    new: dict[str, list[Wording]] = field(default_factory=dict)
    # Changes by a fact's number.
    fixes: dict[str, dict[int, Wording]] = field(default_factory=dict)
    names: dict[str, list[str]] = field(default_factory=dict)
    diary: str = ""


def plain(text: str) -> str:
    """A fact without what does not change its meaning, to compare it."""
    return re.sub(r"[\W_]+", "", text).lower()


def match_facts(facts: Iterable[dict[str, Any]], wanted: str) -> list[dict[str, Any]]:
    """Facts somebody may mean, by their wording.

    Args:
        facts: The facts to choose from.
        wanted: How the fact was called.

    Returns:
        The facts with this very text, else those that hold it or are part of it.
    """
    key = plain(wanted)
    if len(key) < 2:
        return []
    known = [(plain(fact["text"]), fact) for fact in facts]
    return [fact for text, fact in known if text == key] or [
        fact for text, fact in known if text and (key in text or text in key)
    ]


def welcome_back(store: Store, chat: str, uid: str, text: str) -> None:
    """Somebody wants a fact that was once removed, so it may be remembered."""
    key = plain(text)
    store.undrop(
        row["id"]
        for row in store.dropped(chat, 10000)
        if row["uid"] == uid and plain(row["fact"]["text"]) in key
    )


def edit_facts(
    stored: list[dict[str, Any]],
    edited: list[dict[str, Any]],
    seen: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[Dropped]]:
    """Apply what was edited on the page to the facts about one person.

    Args:
        stored: The facts as they are now.
        edited: The facts as the page sent them, each with its ``text``,
            whether it is ``pinned`` and what it ``was`` before.
        seen: The facts the page showed; all of them when left out.

    Returns:
        The facts to store, and those that were deleted.
    """
    known = {fact["text"]: fact for fact in stored}
    shown = set(known) if seen is None else set(seen)
    facts, used = {}, set()
    for item in edited:
        text = str(item.get("text") or "").strip()[:MAX_EDIT_CHARS]
        was = str(item.get("was") or text)
        if not text or (was == text and text in shown and text not in known):
            # Emptied, or gone while the page was open and not touched there.
            continue
        fact = dict(known.get(was) or {})
        used.add(was)
        if fact.get("text") != text:
            fact |= {"text": text, "ts": time.time()}
        fact["pinned"] = bool(item.get("pinned"))
        if fact["pinned"]:
            # Pinned is for good.
            fact.pop("until", None)
        facts[text] = fact
    left = [fact for text, fact in known.items() if text not in used]
    # What was learned while the page was open is not for it to delete.
    kept = {f["text"]: f for f in left if f["text"] not in shown}
    gone = [Dropped(fact, PAGE) for fact in left if fact["text"] in shown]
    return list({**facts, **kept}.values()), gone


def split_expired(
    facts: list[dict[str, Any]], today: str
) -> tuple[list[dict[str, Any]], list[Dropped]]:
    """Separate the facts whose last day is over; pinned ones have none."""
    over = [
        fact
        for fact in facts
        if fact.get("until") and fact["until"] < today and not fact.get("pinned")
    ]
    left = [fact for fact in facts if fact not in over]
    return left, [Dropped(fact, EXPIRED) for fact in over]


def _person(member: Member, label: str, lines: list[str]) -> str:
    """Everything known about one person, as the model reads it."""
    who = (
        f"{label}（{'，'.join([f'QQ {member["uid"]}', *name_notes(member, label)])}）："
    )
    return "\n".join([who, *lines]) if lines else f"{who}（还没有）"


def memory_prompt(
    store: Store,
    chat: str,
    view: View,
    bot: str,
    *,
    day: str,
    texts: prompts.Texts = prompts.BUILTIN,
) -> MemoryRequest:
    """Put one round of remembering together.

    Args:
        store: The database.
        chat: Chat ID.
        view: The messages to learn from.
        bot: The bot's name.
        day: The calendar day the messages belong to.
        texts: The editable texts.

    Returns:
        The request.
    """
    # Also those who are only talked about, or the model takes their name for
    # somebody else's that looks similar.
    uids = {message.uid for message in view.messages if not message.is_self}
    uids |= mentioned(view.members, "\n".join(m.text() for m in view.messages))
    numbered, known, unwanted = {}, [], store.unwanted(chat)
    for member in sorted(view.members, key=lambda m: m["uid"]):
        uid, facts = member["uid"], member["facts"]
        if uid not in uids:
            continue
        free = [fact for fact in facts if not fact.get("pinned")]
        numbered[uid] = [fact["text"] for fact in free]
        lines = [f"  - {fact['text']}（固定）" for fact in facts if fact.get("pinned")]
        for number, fact in enumerate(free, 1):
            until = f"（到 {fact['until']} 自动删）" if fact.get("until") else ""
            lines.append(f"  {number}. {fact['text']}{until}")
        lines += [f"  × {text}" for text in unwanted.get(uid, [])[:MAX_UNWANTED]]
        label = view.log.labels.get(uid) or member["call"] or clean_name(member["name"])
        known.append(_person(member, label, lines))
    entry = next((e["text"] for e in store.diary(chat, 7) if e["day"] == day), "")
    return MemoryRequest(
        system=prompts.MEMORY_SYSTEM.format(
            bot=bot, memory=prompts.own(texts, "memory", bot)
        ),
        prompt=prompts.MEMORY_USER.format(
            known="\n".join(known) or "（还没有）",
            day=day,
            diary=entry or "（还没写）",
            log=view.log.lines(view.messages, view.quoted, limit=300),
        )
        + prompts.MEMORY_FORMAT.format(day=day, limit=MAX_FACTS),
        facts=numbered,
    )


def has_news(members: Iterable[Member], since: float) -> bool:
    """Whether there is anything the last clean-up has not looked at."""
    return any(
        fact.get("ts", 0) > since and not fact.get("pinned")
        for member in members
        for fact in member["facts"]
    )


def tidy_prompt(
    members: Iterable[Member],
    bot: str,
    *,
    day: str,
    since: float,
    texts: prompts.Texts = prompts.BUILTIN,
) -> MemoryRequest:
    """Put the daily clean-up together.

    Args:
        members: Everyone in the chat.
        bot: The bot's name.
        day: Today.
        since: When the last clean-up was. What it left alone is marked, or
            asking every day would wear the memory down bit by bit.
        texts: The editable texts.

    Returns:
        The request.
    """
    numbered, known, crowded = {}, [], []
    for member in sorted(members, key=lambda m: m["uid"]):
        facts, label = member["facts"], member["call"] or clean_name(member["name"])
        free = [fact for fact in facts if not fact.get("pinned")]
        if not free:
            continue
        numbered[member["uid"]] = [fact["text"] for fact in free]
        lines = [f"  - {fact['text']}（固定）" for fact in facts if fact.get("pinned")]
        for number, fact in enumerate(free, 1):
            notes = [f"{day_key(fact['ts'])} 记"] if fact.get("ts") else []
            if fact.get("until"):
                notes.append(f"到 {fact['until']} 自动删")
            if fact.get("ts", 0) <= since:
                notes.append("留过")
            lines.append(f"  {number}. {fact['text']}（{'，'.join(notes)}）")
        known.append(_person(member, label, lines))
        if len(free) > MAX_FACTS:
            crowded.append(f"{label}记了 {len(free)} 条，最多留 {MAX_FACTS} 条。")
    return MemoryRequest(
        system=prompts.TIDY_SYSTEM.format(
            bot=bot, memory=prompts.own(texts, "memory", bot)
        ),
        prompt=prompts.TIDY_USER.format(day=day, known="\n".join(known) or "（没有）")
        # Said to everybody, the limit makes models delete for no other reason.
        + prompts.TIDY_FORMAT.format(crowded="".join(crowded)),
        facts=numbered,
    )


def _clean(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def parse_memory(text: str) -> Learned:
    """Read the model's JSON answer.

    Args:
        text: The answer.

    Returns:
        What to remember.

    Raises:
        ValueError: The answer holds no usable JSON object.
    """
    start, end = (text or "").find("{"), (text or "").rfind("}")
    if start < 0 or end < start:
        raise ValueError("模型没有按格式回答")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as error:
        raise ValueError(f"模型写的 JSON 不完整：{error}") from error
    if not isinstance(data, dict):
        raise ValueError("模型没有按格式回答")

    def by_person(key: str, kind: type) -> dict[str, Any]:
        raw = data.get(key)
        result = {}
        for who, value in raw.items() if isinstance(raw, dict) else []:
            match = re.search(r"\d{5,12}", str(who))
            if match and isinstance(value, kind):
                result[match.group()] = value
        return result

    def last_day(value: Any) -> str | None:
        """A day, an empty text for none, or None when it makes no sense."""
        day = _clean(value)
        try:
            return date.fromisoformat(day).isoformat() if day else ""
        except ValueError:
            return None

    def wording(value: Any) -> Wording:
        """Models write a fact as a text, or as an object with its last day."""
        until = None
        if isinstance(value, dict):
            until = last_day(value["until"]) if "until" in value else None
            value = value.get("text")
        return Wording(_clean(value)[:MAX_FACT_CHARS], until)

    def wordings(items: list[Any]) -> list[Wording]:
        found = {one.text: one for one in map(wording, items)}
        return [one for text, one in found.items() if text]

    def names(items: list[Any]) -> list[str]:
        return [name for name in dict.fromkeys(map(_clean, items)) if name]

    fixes: dict[str, dict[int, Wording]] = {}
    for uid, changes in by_person("fix", dict).items():
        for number, value in changes.items():
            change = wording(value)
            # Only an empty text deletes, not an object that makes no sense.
            sound = change.text or change.until is not None or isinstance(value, str)
            if str(number).isdigit() and sound:
                fixes.setdefault(uid, {})[int(number)] = change
    for uid, days in by_person("until", dict).items():
        for number, day in days.items():
            until = last_day(day)
            if str(number).isdigit() and until is not None:
                known = fixes.setdefault(uid, {})
                known.setdefault(int(number), Wording("")).until = until
    for uid, reasons in by_person("drop", dict).items():
        for number, reason in reasons.items():
            if str(number).isdigit():
                why = _clean(reason)[:MAX_NOTE]
                fixes.setdefault(uid, {})[int(number)] = Wording("", why=why)
    return Learned(
        new={uid: wordings(items) for uid, items in by_person("new", list).items()},
        fixes=fixes,
        names={uid: names(items) for uid, items in by_person("names", list).items()},
        diary=_clean(data.get("diary")) if isinstance(data.get("diary"), str) else "",
    )


def revise_facts(
    facts: list[dict[str, Any]],
    changes: dict[str, Wording],
    new: list[Wording] = (),
    source: tuple[int, int] | None = None,
    *,
    now: float,
    why: str = LEARN,
    drops: int = MAX_DROPS,
    room: int = CROWDED,
) -> tuple[list[dict[str, Any]], list[Dropped]]:
    """Apply corrections and additions to what is stored about one person.

    Args:
        facts: Stored facts. Pinned ones always stay, word for word.
        changes: New wording by the present one; an empty one deletes the fact.
        new: Facts to add.
        source: First and last number of the messages they come from.
        now: Current time.
        why: Why facts are deleted, see ``core.store``.
        drops: Most facts to delete because the model said so.
        room: Most facts to keep besides the pinned ones.

    Returns:
        The facts to store, and those that are gone. What a reworded one said
        before is among them: the new wording may have lost something.
    """
    result, gone, before = [], [], []
    for fact in facts:
        change = changes.get(fact["text"])
        if fact.get("pinned") or change is None:
            result.append(fact)
        elif change.text:
            if change.text != fact["text"]:
                before.append(Dropped(fact, REWORDED))
                # Where it was first heard is still worth a look.
                first = fact.get("first") or fact.get("from")
                fact = {**fact, "ts": now, "from": source, "first": first}
            fact = {
                **fact,
                "text": change.text,
                "until": fact.get("until") if change.until is None else change.until,
            }
            result.append({key: value for key, value in fact.items() if value})
        elif len(gone) < drops:
            gone.append(Dropped(fact, why, change.why))
        else:
            result.append(fact)
    for one in new:
        fact = {"text": one.text, "ts": now, "from": source}
        result.append({**fact, "until": one.until} if one.until else fact)
    result = list({fact["text"]: fact for fact in reversed(result)}.values())[::-1]
    # The oldest go first when there is no more room.
    free = [fact for fact in result if not fact.get("pinned")]
    crowded = free[: max(0, len(free) - room)]
    gone += [*before, *(Dropped(fact, FULL) for fact in crowded)]
    return [f for f in result if not any(f is other for other in crowded)], gone


def _numbered(asked: MemoryRequest, learned: Learned, uid: str) -> dict[str, Wording]:
    """A person's changes by the text of the fact.

    Facts may have been edited since the model was asked, so numbers alone
    could hit the wrong one.
    """
    shown, changes = asked.facts[uid], {}
    for number, change in learned.fixes.get(uid, {}).items():
        if 1 <= number <= len(shown):
            text = shown[number - 1]
            if change.until is not None and not change.text:
                # Only its last day changes.
                change = Wording(text, change.until)
            changes[text] = change
    return changes


def apply_memory(
    store: Store,
    chat: str,
    view: View,
    asked: MemoryRequest,
    learned: Learned,
    bot_names: list[str],
    source: tuple[int, int],
) -> int:
    """Store what was learned about people who took part in the chat.

    Args:
        store: The database.
        chat: Chat ID.
        view: The messages the model read.
        asked: The request, for the numbers the model uses.
        learned: The model's answer.
        bot_names: Names of the bot.
        source: First and last number of the new messages.

    Returns:
        How many people changed.
    """
    changed = set()
    members, unwanted = store.members(chat), store.unwanted(chat)
    for member in members:
        uid = member["uid"]
        if uid not in asked.facts:
            continue
        never = [plain(text) for text in unwanted.get(uid, [])]

        def welcome(one: Wording, never: list[str] = never) -> bool:
            # The model is told as well, but must not get around it: "不爱喝茶"
            # still speaks of the "爱喝茶" that should be forgotten.
            return not any(text and text in plain(one.text) for text in never)

        revised, gone = revise_facts(
            member["facts"],
            {
                text: change
                for text, change in _numbered(asked, learned, uid).items()
                if welcome(change)
            },
            [one for one in learned.new.get(uid, []) if welcome(one)],
            source,
            now=time.time(),
        )
        if revised != member["facts"]:
            store.update_member(chat, uid, facts=revised, dropped=gone)
            changed.add(uid)
    heard = hear_names(members, learned.names, view.messages, bot_names)
    for uid, aliases in heard.items():
        store.update_member(chat, uid, aliases=aliases)
        changed.add(uid)
    return len(changed)


def apply_tidy(
    store: Store, chat: str, asked: MemoryRequest, learned: Learned, now: float
) -> tuple[int, int]:
    """Store what is left after the daily clean-up.

    It deletes, and sets a last day where there is none. It never rewords and
    never moves a last day: nothing new was said that could be a reason to.

    Args:
        store: The database.
        chat: Chat ID.
        asked: The request, for the numbers the model uses.
        learned: The model's answer.
        now: When the clean-up began.

    Returns:
        How many facts were deleted, and how many people changed.

    Raises:
        ValueError: The model wants to delete so much that it must be wrong.
    """
    changes = {
        uid: {
            text: Wording(text, change.until) if change.text else change
            for text, change in _numbered(asked, learned, uid).items()
        }
        for uid in asked.facts
    }
    total = sum(map(len, asked.facts.values()))
    drops = sum(not one.text for fixes in changes.values() for one in fixes.values())
    if total >= SOME_FACTS and drops > total * MOST_TIDIED:
        raise ValueError(f"模型想从 {total} 条里删掉 {drops} 条，太多了，没有照做")
    dropped = changed = 0
    for member in store.members(chat, asked.facts):
        free = sum(not fact.get("pinned") for fact in member["facts"])
        dated = {fact["text"] for fact in member["facts"] if fact.get("until")}
        fixes = changes[member["uid"]].items()
        revised, gone = revise_facts(
            member["facts"],
            {text: one for text, one in fixes if not (one.text and text in dated)},
            now=now,
            why=TIDY,
            # Most of what is known about somebody is hardly worthless.
            drops=max(MAX_DROPS, free // 2),
            room=MAX_FACTS,
        )
        if revised != member["facts"]:
            store.update_member(chat, member["uid"], facts=revised, dropped=gone)
            dropped, changed = dropped + len(gone), changed + 1
    return dropped, changed
