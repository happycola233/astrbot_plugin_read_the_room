"""Map drawing roles to people in the requester's own QQ message."""

from __future__ import annotations

import re

from .models import Message
from .people import all_names, clean_name


def mentions(row: Message, bot: str) -> list[tuple[str, str]]:
    """Count actual mentions in order. A leading call of the bot isn't a person to draw."""
    if ":GroupMessage:" not in row.chat:
        return []
    return [
        (uid, str(p.get("name") or ""))
        for p in row.parts
        if p.get("t") == "at"
        and (uid := str(p.get("uid") or "")).isdecimal()
        and uid != bot
    ]


def resolve(
    store, row: Message, people: list[str], bot_name: str, ignored
) -> list[tuple[str, str]]:
    """Reject partial names, unmentioned people, duplicate identities and cross-chat lookups."""
    me = store.get_meta(f"me:{row.chat}")
    group = ":GroupMessage:" in row.chat
    ats = mentions(row, me)
    text = row.text()
    members = None
    chosen = {}
    for token in people:
        key = token.strip()
        if key in {"本人", "我", "发起人", "sender"}:
            uid, name = row.uid, row.name
        elif key in {"机器人", "你", "bot", bot_name} and key:
            uid, name = me, bot_name or "机器人"
        elif match := re.fullmatch(r"@([1-9]\d?)", key):
            i = int(match[1]) - 1
            if i >= len(ats):
                raise ValueError("这条消息没有对应的 @，请让对方直接 @ 要画的人。")
            uid, name = ats[i]
        elif group and key and not key.lstrip("@").isdecimal():
            name = key.removeprefix("@")
            tagged = {uid for uid, label in ats if label and label == name}
            if not tagged and name and (name in text or ats):
                if members is None:
                    members = store.members(row.chat)
                mentioned = {uid for uid, _ in ats}
                tagged = {
                    m["uid"]
                    for m in members
                    if (name in text or m["uid"] in mentioned)
                    and (name in all_names(m) or name == m["name"])
                }
            if len(tagged) > 1:
                raise ValueError("群里有重名，先请对方直接 @ 要画的人。")
            if not tagged:
                raise ValueError(
                    "这条消息里没有能确认的群友，请让对方直接 @ 要画的人。"
                )
            uid = tagged.pop()
        else:
            raise ValueError("只能选本人、机器人或本条群消息中明确点名的群友。")
        if not uid or not uid.isdecimal() or uid in ignored:
            raise ValueError("这个人的头像不可用，请换一张参考图。")
        if uid in chosen:
            raise ValueError("重复选择了同一个人，每位只需选一次。")
        chosen[uid] = clean_name(name) or key
    return list(chosen.items())
