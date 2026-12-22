"""What people have the bot remember or forget, and who may say so.

The model only passes on what was asked. Who asked is looked up from the
message it points at, so "青柠说可以删" gives nobody the rights of 青柠.
"""

from __future__ import annotations

import re
import time
from collections.abc import Collection
from typing import Any

from .memory import MAX_FACT_CHARS, match_facts, welcome_back
from .people import clean_name, find_members
from .store import ASKED, Dropped, Store

# How people speak of themselves when they tell the bot to forget something.
MYSELF = frozenset(("我", "我自己", "自己", "本人", "他自己", "她自己"))
PRIVATE = ":FriendMessage:"


class Refused(Exception):
    """Nothing is done; the text tells the model why."""


def may_change(
    store: Store, chat: str, asker: str, uid: str, admins: Collection[str]
) -> bool:
    """Whether somebody decides what is remembered about a member.

    Everybody does about themselves and in their own private chat, the group's
    owner and AstrBot's admins about all.

    Args:
        store: The database.
        chat: Where it is remembered.
        asker: Who wants to change it.
        uid: Whom it is about.
        admins: QQ numbers of AstrBot's admins.
    """
    return bool(asker) and (
        asker == uid
        or asker in admins
        or chat.endswith(f"{PRIVATE}{asker}")
        or asker == store.get_meta(f"owner:{chat}")
    )


def find_person(
    store: Store, chat: str, asker: str, person: str, admins: Collection[str]
) -> tuple[str, str, list[dict[str, Any]]]:
    """Find a person and what is remembered about them.

    In a group that is what this group knows. In a private chat it also is what
    the groups know that the person asking is in: people rather ask in private,
    and cannot know where something was remembered.

    Args:
        store: The database.
        chat: The chat it was asked in.
        asker: Who asked, or an empty string when that is not certain.
        person: The name of the person it is about.
        admins: QQ numbers of AstrBot's admins.

    Returns:
        The person's QQ number, their name and the facts.

    Raises:
        Refused: It is not clear who is meant, or not for the asker to decide.
    """
    if not asker:
        raise Refused("分不清是谁要求的，number 填他那条消息的编号再试。")
    platform = f"{chat.split(':', 1)[0]}:"
    places = [chat]
    if PRIVATE in chat:
        groups = store.groups_of(asker)
        places += [group for group in groups if group.startswith(platform)]
    person = person.strip().lstrip("@")
    found: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for place in places:
        members = store.members(place)
        if person in MYSELF:
            same = [member for member in members if member["uid"] == asker]
        else:
            same = find_members(members, person)
        for member in same:
            found.setdefault(member["uid"], []).append((place, member))
    if len(found) != 1:
        raise Refused(f"没法确定「{person}」是谁，写清楚名字或 QQ 号再试。")
    uid, known = found.popitem()
    name = known[0][1]["call"] or clean_name(known[0][1]["name"])
    allowed = [
        member
        for place, member in known
        if may_change(store, place, asker, uid, admins)
    ]
    if not allowed:
        raise Refused(f"关于{name}的事，只有本人、群主和管理员说了算。照实说就行。")
    facts = {fact["text"]: fact for member in allowed for fact in member["facts"]}
    return uid, name, list(facts.values())


def pick_facts(
    name: str, known: list[dict[str, Any]], wanted: list[str]
) -> tuple[list[dict[str, Any]], str]:
    """Find the facts the model means.

    Args:
        name: Whom they are about.
        known: What is remembered about them.
        wanted: The facts as the model wrote them.

    Returns:
        The facts, and what to tell the model when some were not found.
    """
    picked, missed = [], []
    for text in wanted:
        found = match_facts(known, text)
        if len(found) == 1:
            picked += [fact for fact in found if fact not in picked]
        else:
            missed.append(text)
    if wanted and not missed:
        return picked, ""
    left = [f"- {fact['text']}" for fact in known if fact not in picked]
    if not left:
        return picked, f"关于{name}的，没有{'别的' if picked else ''}记着什么。"
    which = f"没对上「{'」「'.join(missed)}」。" if missed else ""
    head = f"{which}关于{name}，现在记着这些，是哪条就照抄原文再来一次："
    return picked, "\n".join([head, *left])


def drop_everywhere(
    store: Store, asker: str, uid: str, texts: Collection[str], admins: Collection[str]
) -> None:
    """Remove facts about a person, word for word, wherever they are kept.

    The same fact may have been entered for several chats. What stays behind
    in one of them would come up again there.
    """
    for chat in store.chats_of(uid):
        if not may_change(store, chat, asker, uid, admins):
            continue
        facts = store.members(chat, [uid])[0]["facts"]
        gone = [fact for fact in facts if fact["text"] in texts]
        if gone:
            store.update_member(
                chat,
                uid,
                facts=[fact for fact in facts if fact not in gone],
                dropped=[Dropped(fact, ASKED) for fact in gone],
            )


def forget(
    store: Store,
    chat: str,
    asker: str,
    person: str,
    wanted: list[str],
    admins: Collection[str],
) -> str:
    """Forget something about a person, at once and for good.

    Args:
        store: The database.
        chat: The chat it was asked in.
        asker: Who asked.
        person: The name of the person it is about.
        wanted: The facts to forget; without any, all are listed.
        admins: QQ numbers of AstrBot's admins.

    Returns:
        What to tell the model.
    """
    try:
        uid, name, known = find_person(store, chat, asker, person, admins)
    except Refused as refused:
        return f"没删。{refused}"
    picked, missing = pick_facts(name, known, wanted)
    if not picked:
        return missing
    drop_everywhere(store, asker, uid, [fact["text"] for fact in picked], admins)
    return f"忘掉了 {len(picked)} 条，以后也不会再记。{missing}"


def remember(
    store: Store,
    chat: str,
    asker: str,
    person: str,
    text: str,
    instead_of: str,
    admins: Collection[str],
) -> str:
    """Remember something about a person because somebody asked for it.

    Args:
        store: The database.
        chat: The chat it was asked in, and the only one that will know.
        asker: Who asked.
        person: The name of the person it is about.
        text: The fact.
        instead_of: The fact it corrects, which is then forgotten.
        admins: QQ numbers of AstrBot's admins.

    Returns:
        What to tell the model.
    """
    text = re.sub(r"\s+", " ", text).strip()[:MAX_FACT_CHARS]
    if not text:
        return "没记。要记的事是空的。"
    try:
        uid, name, known = find_person(store, chat, asker, person, admins)
    except Refused as refused:
        return f"没记。{refused}"
    pinned = True
    if instead_of.strip():
        old, missing = pick_facts(name, known, [instead_of])
        if not old:
            return f"还没改。{missing}"
        # What nobody asked to keep for good is not kept for good now.
        pinned = bool(old[0].get("pinned"))
        drop_everywhere(store, asker, uid, [old[0]["text"]], admins)
    welcome_back(store, chat, uid, text)
    # Whoever is only known from a group is new to the private chat.
    here = [fact for member in store.members(chat, [uid]) for fact in member["facts"]]
    facts = [fact for fact in here if fact["text"] != text]
    fact = {"text": text, "ts": time.time()}
    facts.append({**fact, "pinned": True} if pinned else fact)
    store.update_member(chat, uid, facts=facts)
    return "改好了，原来那条没有了。" if instead_of.strip() else "记住了。"
