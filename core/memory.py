"""Learn who the group members are from the whole chat, not only from replies."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

from . import prompts
from .context import View
from .people import clean_name, hear_names, mentioned, name_notes
from .store import Store

MAX_FACTS = 12
MAX_FACT_CHARS = 60
# Deleting more than this about one person at once is more likely a mistake.
MAX_DROPS = 3


@dataclass(slots=True)
class MemoryRequest:
    """One round of remembering, as it is put to the model."""

    system: str
    prompt: str
    # The facts by QQ number in the order they were numbered.
    facts: dict[str, list[str]]


@dataclass(slots=True)
class Learned:
    """What a model wants to remember, everything by QQ number."""

    new: dict[str, list[str]] = field(default_factory=dict)
    # New wording by a fact's number; an empty one deletes the fact.
    fixes: dict[str, dict[int, str]] = field(default_factory=dict)
    names: dict[str, list[str]] = field(default_factory=dict)
    diary: str = ""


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
    numbered, known = {}, []
    for member in sorted(view.members, key=lambda m: m["uid"]):
        uid, facts = member["uid"], member["facts"]
        if uid not in uids:
            continue
        free = [fact["text"] for fact in facts if not fact.get("pinned")]
        numbered[uid] = free
        lines = [f"  - {fact['text']}（固定）" for fact in facts if fact.get("pinned")]
        lines += [f"  {number}. {text}" for number, text in enumerate(free, 1)]
        label = view.log.labels.get(uid) or member["call"] or clean_name(member["name"])
        who = f"{label}（{'，'.join([f'QQ {uid}', *name_notes(member, label)])}）："
        known.append("\n".join([who, *lines]) if lines else f"{who}（还没有）")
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

    def texts(items: list[Any]) -> list[str]:
        cleaned = dict.fromkeys(_clean(item)[:MAX_FACT_CHARS] for item in items)
        return [item for item in cleaned if item]

    fixes = {
        uid: {
            int(number): _clean(wording)[:MAX_FACT_CHARS]
            for number, wording in changes.items()
            if str(number).isdigit()
        }
        for uid, changes in by_person("fix", dict).items()
    }
    return Learned(
        new={uid: texts(items) for uid, items in by_person("new", list).items()},
        fixes=fixes,
        names={uid: texts(items) for uid, items in by_person("names", list).items()},
        diary=_clean(data.get("diary")) if isinstance(data.get("diary"), str) else "",
    )


def revise_facts(
    facts: list[dict[str, Any]],
    changes: dict[str, str],
    new: list[str],
    source: tuple[int, int],
) -> list[dict[str, Any]]:
    """Apply corrections and additions to what is stored about one person.

    Args:
        facts: Stored facts. Pinned ones always stay, word for word.
        changes: New wording by the present one; an empty one deletes the fact.
        new: Facts to add.
        source: First and last number of the messages they come from.

    Returns:
        The facts to store, at most ``MAX_FACTS`` besides the pinned ones.
    """
    now, drops, result = time.time(), 0, []
    for fact in facts:
        wording = changes.get(fact["text"])
        if fact.get("pinned") or wording is None:
            result.append(fact)
        elif wording:
            # Where it was first heard is still worth a look.
            first = fact.get("first") or fact.get("from")
            result.append({"text": wording, "ts": now, "from": source, "first": first})
        elif drops < MAX_DROPS:
            drops += 1
        else:
            result.append(fact)
    result += [{"text": text, "ts": now, "from": source} for text in new]
    result = list({fact["text"]: fact for fact in reversed(result)}.values())[::-1]
    # The oldest go first when there is no more room.
    free = [fact for fact in result if not fact.get("pinned")]
    gone = free[: max(0, len(free) - MAX_FACTS)]
    return [fact for fact in result if not any(fact is other for other in gone)]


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
    members = store.members(chat)
    for member in members:
        uid = member["uid"]
        if uid not in asked.facts:
            continue
        # Facts may have been edited meanwhile, so go by their text.
        shown = asked.facts[uid]
        changes = {
            shown[number - 1]: wording
            for number, wording in learned.fixes.get(uid, {}).items()
            if 1 <= number <= len(shown)
        }
        revised = revise_facts(
            member["facts"], changes, learned.new.get(uid, []), source
        )
        if [f["text"] for f in revised] != [f["text"] for f in member["facts"]]:
            store.update_member(chat, uid, facts=revised)
            changed.add(uid)
    heard = hear_names(members, learned.names, view.messages, bot_names)
    for uid, aliases in heard.items():
        store.update_member(chat, uid, aliases=aliases)
        changed.add(uid)
    return len(changed)
