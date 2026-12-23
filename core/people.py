"""Who is who: one plain name per person, whatever their nickname says today.

Members decorate their nicknames and change them, and nobody calls them by
those. Models mix people up when one person has several names in a log, so
everyone gets a single name that is used for all their messages, for mentions
and in the memory. Their other names are listed once next to it.

A member's aliases are small dicts:
    {"text": "鹿鹿"}                             entered on the page
    {"text": "鹿鹿", "auto": True, "seen": 2}    heard in the chat, how often
    {"text": "鹿鹿", "off": True}                removed by the user, stays away
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

from .models import Message

Member = dict[str, Any]

OWNER = "群主"
ABSENT = "最近没说话"
MAX_NAME = 24
MAX_ALIASES = 10
ALIAS_LENGTH = range(2, 13)
# What QQ programs put in place of a number they do not know.
HIDDEN_UIDS = frozenset(("", "0", "1094950020"))
# A name that is not part of the nickname may be a misunderstanding, so it
# must have been heard this often before it is used.
SURE_AFTER = 2
# Forms of address that fit anybody and so tell nothing about who is meant.
COMMON_NAMES = frozenset(
    "群主 管理 管理员 大佬 大哥 大姐 大神 老板 老师 同学 朋友 兄弟 姐妹 主人 宝宝 宝贝 "
    "老婆 老公 爸爸 妈妈 爷爷 奶奶 哥哥 姐姐 弟弟 妹妹 儿子 女儿 叔叔 阿姨 楼上 楼主 "
    "机器人 人家 自己 大家".split()
)
# What points at a topic: Latin words and runs of three Chinese characters,
# unless they are links or hold one of the characters every sentence has.
LINK = re.compile(r"(?:https?://|www\.)\S+")
WORD = re.compile(r"[A-Za-z][A-Za-z0-9]{3,}|[\u4e00-\u9fff]{3,}")
FILLER = frozenset(
    "的了是一不在有我你他她它们这那就也都和跟与把被给让吗呢吧啊个很太想要会能可以"
    "上下来去到说过没什么怎为做用从对而但或还又再最好多少年月日号"
)
# Letters people actually read; the rest of a nickname is decoration.
DECORATION = re.compile(
    r"[^0-9A-Za-z\u00c0-\u024f\u0370-\u03ff\u0400-\u04ff\u3005-\u3007\u3040-\u30ff"
    r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af\U00020000-\U0003ffff"
    r" _\-.~·・&+'()]"
)


def clean_name(name: str) -> str:
    """A nickname without decoration that cannot break the log's format."""
    plain = DECORATION.sub("", unicodedata.normalize("NFKC", name))
    # "(你)" marks the bot's own messages in the log.
    plain = re.sub(r"\(\s*你?\s*\)", "", plain)
    plain = re.sub(r"\s+", " ", plain).strip()
    if not re.search(r"\w", plain):
        # Nothing but symbols: keep what can be seen.
        plain = "".join(
            ch
            for ch in name
            if unicodedata.category(ch)[0] not in "CZ" and ch not in "#:：()"
        )
    return plain[:MAX_NAME].strip() or "群友"


def label_members(
    messages: Iterable[Message], members: Mapping[str, Member]
) -> dict[str, str]:
    """The one name shown for everybody in some messages.

    Args:
        messages: The messages, oldest first.
        members: Known members by QQ number.

    Returns:
        Names by QQ number; two people never share one.
    """
    wanted: dict[str, str] = {}
    for message in messages:
        for part in message.parts:
            # Someone who is mentioned, poked, or speaks inside a merged forward.
            for one in (part, *(part.get("items") or [])):
                uid = str(one.get("uid") or "")
                if uid in members and not one.get("self"):
                    wanted.setdefault(uid, "")
        for one in message.reactions:
            for uid in one["uids"]:
                if uid in members:
                    wanted.setdefault(uid, "")
        if not message.is_self:
            wanted[message.uid] = message.name
    labels: dict[str, str] = {}
    for uid in sorted(wanted):
        member = members.get(uid) or {}
        label = member.get("call") or clean_name(
            member.get("name") or wanted[uid] or uid
        )
        labels[uid] = f"{label}({uid[-4:]})" if label in labels.values() else label
    return labels


def other_names(member: Member, label: str) -> list[str]:
    """What else people call a member, leaving out uncertain names."""
    nickname = clean_name(member["name"])
    return [
        alias["text"]
        for alias in member["aliases"]
        if not alias.get("off")
        and alias["text"] not in (label, nickname)
        and (
            not alias.get("auto")
            or alias["text"].lower() in nickname.lower()
            or alias.get("seen", 0) >= SURE_AFTER
        )
    ]


def name_notes(member: Member, label: str) -> list[str]:
    """What to add to a member's name so that their other names are known."""
    nickname, names = clean_name(member["name"]), []
    if member["owner"]:
        names.append(OWNER)
    if nickname != label:
        names.append(f"昵称「{nickname}」")
    if others := other_names(member, label):
        names.append(f"也叫{'、'.join(others)}")
    return names


def describe(
    member: Member, label: str, facts: Iterable[str] = (), *, absent: bool = False
) -> str:
    """One line about a member: name, other names and what is remembered.

    Args:
        member: The member.
        label: The name shown in the log.
        facts: The facts to mention.
        absent: Whether the log shows nothing from them. Without saying so,
            models take them for strangers.

    Returns:
        The line, or an empty string when there is nothing to add to the name.
    """
    names = [*name_notes(member, label), *([ABSENT] if absent else [])]
    known = "；".join(text.rstrip("。；") for text in facts)
    if not names and not known:
        return ""
    return (
        label
        + (f"（{'，'.join(names)}）" if names else "")
        + (f"：{known}" if known else "")
    )


def all_names(member: Member) -> list[str]:
    """Every name a member can be recognised by, the surest first."""
    label = member["call"] or clean_name(member["name"])
    names = [label, clean_name(member["name"]), *other_names(member, label)]
    for name in member["names"]:
        names += [name, clean_name(name)]
    if member["owner"]:
        names.append(OWNER)
    return list(dict.fromkeys(name for name in names if name))


def name_index(members: Iterable[Member], labels: Mapping[str, str]) -> dict[str, str]:
    """QQ numbers by name, for turning ``[@名字]`` into a mention.

    Args:
        members: Everyone in the chat.
        labels: Names shown in the log, by QQ number; these win.

    Returns:
        The lookup table without names that fit several people.
    """
    index: dict[str, str] = {}
    for member in members:
        for name in all_names(member):
            index[name] = (
                "" if index.get(name, member["uid"]) != member["uid"] else member["uid"]
            )
    index = {name: uid for name, uid in index.items() if uid}
    index.update({name: uid for uid, name in labels.items()})
    return index


def find_members(members: list[Member], name: str) -> list[Member]:
    """Members a name may refer to: exact matches first, else partial ones."""
    name = name.strip().lstrip("@")
    exact = [m for m in members if name == m["uid"] or name in all_names(m)]
    if exact or not name:
        return exact
    return [m for m in members if any(name.lower() in n.lower() for n in all_names(m))]


def identify(items: list[dict[str, Any]], members: list[Member]) -> None:
    """Find out who wrote what in a merged forward when QQ does not say.

    Only a nickname that exactly one member has or had is trusted: strangers
    from other groups like the same names.

    Args:
        items: The messages inside the forward; missing numbers are filled in.
        members: The members of the chat it was sent to.
    """
    for item in items:
        if item["uid"] in HIDDEN_UIDS:
            same = [
                m["uid"] for m in members if item["name"] in (m["name"], *m["names"])
            ]
            item["uid"] = same[0] if len(same) == 1 else ""
        for part in item["parts"]:
            identify(part.get("items") or [], members)


def mentioned(members: Iterable[Member], text: str) -> set[str]:
    """QQ numbers of members whose name appears in a text."""
    return {
        member["uid"]
        for member in members
        if any(len(name) > 1 and name in text for name in all_names(member))
    }


def telling_words(text: str) -> set[str]:
    """The words of a text that tell what it is about."""
    words = set()
    for run in WORD.findall(LINK.sub(" ", text)):
        if run.isascii():
            words.add(run.lower())
        else:
            threes = (run[start : start + 3] for start in range(len(run) - 2))
            words.update(three for three in threes if FILLER.isdisjoint(three))
    return words


def on_topic(facts: Iterable[str], said: str) -> set[str]:
    """Facts that share a telling word with what was just said.

    People bring up somebody's project, pet or game by its own name, without
    saying whose it is.
    """
    words = telling_words(said)
    return {text for text in facts if words & telling_words(text)}


def own_names(member: Member) -> set[str]:
    """Names that are surely a member's: chosen by the user or a nickname."""
    nickname = clean_name(member["name"])
    chosen = [
        alias["text"]
        for alias in member["aliases"]
        if not alias.get("off")
        and (not alias.get("auto") or alias["text"].lower() in nickname.lower())
    ]
    return {member["call"], nickname, *member["names"], *chosen}


def hear_names(
    members: list[Member],
    heard: Mapping[str, list[str]],
    messages: list[Message],
    bot_names: Iterable[str],
) -> dict[str, list[dict[str, Any]]]:
    """Check names a model says it heard, and count them.

    Models like to give a name to whoever it resembles. So somebody else must
    really have typed it, it may not be sure to belong to another member, and
    the person does not use it: whoever writes "别欺负鹿鹿" is not 鹿鹿. A name
    that was first heard for one member and now for another is not theirs.

    Args:
        members: Everyone in the chat.
        heard: Names by QQ number, as the model understood them.
        messages: What the model read.
        bot_names: Names of the bot.

    Returns:
        The new alias lists of the members that changed.
    """
    aliases = {m["uid"]: [dict(alias) for alias in m["aliases"]] for m in members}
    given = [name for names in heard.values() for name in set(names)]
    for member in members:
        uid = member["uid"]
        taken = {member["call"], clean_name(member["name"]), *bot_names}
        taken.update(*(own_names(other) for other in members if other["uid"] != uid))
        said = "\n".join(m.text() for m in messages if m.uid != uid)
        typed = "\n".join(m.text() for m in messages if m.uid == uid)
        for raw in dict.fromkeys(heard.get(uid) or []):
            name = raw.strip().strip("@「」\"'")
            if len(name) not in ALIAS_LENGTH or name in COMMON_NAMES or name in taken:
                continue
            if name not in said or name in typed or given.count(raw) > 1:
                continue
            for other in aliases:
                if other != uid:
                    aliases[other] = [
                        alias
                        for alias in aliases[other]
                        if alias["text"] != name or alias.get("off")
                    ]
            known = next((a for a in aliases[uid] if a["text"] == name), None)
            if known is None:
                if len(aliases[uid]) >= MAX_ALIASES:
                    continue
                known = {"text": name, "auto": True, "seen": 0}
                aliases[uid].append(known)
            if known.get("auto"):
                known["seen"] += 1
    return {
        member["uid"]: aliases[member["uid"]]
        for member in members
        if aliases[member["uid"]] != member["aliases"]
    }
