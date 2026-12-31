"""Map drawing roles to verified identities without accepting QQ IDs or URLs."""

from __future__ import annotations

import re

from .models import Message
from .paint_context import AUTHOR, GroupContext
from .people import HIDDEN_UIDS, all_names, clean_name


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
    store,
    row: Message,
    people: list[str],
    bot_name: str,
    ignored,
    *,
    context: GroupContext | None = None,
) -> list[tuple[str, str]]:
    """In group context an exact name or the author of a visible line is enough."""
    me = store.get_meta(f"me:{row.chat}")
    group = ":GroupMessage:" in row.chat
    if context and (not group or context.chat != row.chat):
        raise ValueError("群友头像只在本群可用。")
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
        elif context and (author := AUTHOR.fullmatch(key)):
            source = context.message(int(author[1]))
            if author[2]:
                marked = mentions(source, me)
                i = int(author[2]) - 1
                if i >= len(marked):
                    raise ValueError("原消息里没有对应的 @，请核对要画的人。")
                uid, name = marked[i]
            elif source.is_self:
                uid, name = me, bot_name or "机器人"
            else:
                uid, name = source.uid, source.name
        elif match := re.fullmatch(r"@([1-9]\d?)", key):
            i = int(match[1]) - 1
            if i >= len(ats):
                raise ValueError("这条消息没有对应的 @，请让对方直接 @ 要画的人。")
            uid, name = ats[i]
        elif (
            group
            and key
            and not key.lstrip("@").isdecimal()
            and not key.startswith("#")
            and "://" not in key
        ):
            name = key.removeprefix("@")
            tagged = {uid for uid, label in ats if label and label == name}
            if not tagged and name and (context or name in text or ats):
                if members is None:
                    members = store.members(row.chat)
                mentioned = {uid for uid, _ in ats}
                tagged = {
                    m["uid"]
                    for m in members
                    if (context or name in text or m["uid"] in mentioned)
                    and (name in all_names(m) or name == m["name"])
                }
            if len(tagged) > 1:
                raise ValueError("群里有重名，先请对方直接 @ 要画的人。")
            if not tagged:
                if context:
                    raise ValueError(
                        "找不到这个群友，请核对本群称呼或用 #消息编号 指定发言人。"
                    )
                raise ValueError(
                    "这条消息里没有能确认的群友，请让对方直接 @ 要画的人。"
                )
            uid = tagged.pop()
        else:
            raise ValueError("请按本轮可用的身份选头像，不能使用 QQ 号或链接。")
        if uid in HIDDEN_UIDS or not uid.isdecimal() or uid in ignored:
            raise ValueError("这个人的头像不可用，请换一张参考图。")
        if uid in chosen:
            raise ValueError("重复选择了同一个人，每位只需选一次。")
        chosen[uid] = clean_name(name) or key
    return list(chosen.items())
