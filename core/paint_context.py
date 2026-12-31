"""Per-turn IDs for selecting material from the group log. Never serialised."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import TypeGuard

from .models import Message
from .render import Log, clip
from .store import Store

# The request may quote a refusal which in turn quotes an edit of a photo.
MAX_QUOTES = 8
PICTURE = re.compile(r"#([1-9][0-9]{0,17})(?:[:：]([1-9][0-9]{0,3}))?")
AUTHOR = re.compile(r"#([1-9][0-9]{0,17})(?:@([1-9][0-9]?))?")


def usable(row: Message | None, chat: str, start: int, ignored) -> TypeGuard[Message]:
    return bool(
        row
        and row.chat == chat
        and row.mid
        and row.no > 0
        and row.id > start
        and not row.hidden
        and not row.recalled
        and row.uid not in ignored
    )


def pictures(row: Message, store: Store) -> list[int]:
    """Keep QQ positions, including gaps left by stickers. No nested pictures."""
    if row.has("forward"):
        return []
    parts = row.images()
    # A moderator or the image classifier may have marked it after ingestion.
    known = store.pictures({part["key"] for part in parts if part.get("key")})
    return [
        i
        for i, part in enumerate(parts, 1)
        if (part.get("key") or row.is_self)
        and not part.get("sticker")
        and not (part.get("key") in known and known[part["key"]]["sticker"])
    ]


class GroupContext:
    """A message number is meaningful only if this turn saw it in this group."""

    def __init__(self, store: Store, chat: str, start: int, ignored):
        if ":GroupMessage:" not in chat:
            raise ValueError("只能在本群选择历史素材。")
        self.store, self.chat = store, chat
        self.start, self.ignored = start, ignored
        self.visible: dict[int, str] = {}

    def include(self, rows: Iterable[Message]) -> None:
        for row in rows:
            if usable(row, self.chat, self.start, self.ignored):
                self.visible[row.no] = row.mid

    def message(self, number: int) -> Message:
        mid = self.visible.get(number)
        row = self.store.by_mid(self.chat, mid) if mid else None
        if not usable(row, self.chat, self.start, self.ignored) or row.no != number:
            raise ValueError("这条消息不在本群可用上下文中，先核对聊天记录。")
        return row

    def thread(self, row: Message) -> list[Message]:
        """Follow real QQ quotes only. Stop at a missing or withdrawn link."""
        chain = [row]
        known = {row.mid}
        for _ in range(MAX_QUOTES):
            mid = chain[-1].reply_to
            if not mid or mid in known:
                break
            previous = self.store.by_mid(self.chat, mid)
            if not usable(previous, self.chat, self.start, self.ignored):
                break
            known.add(mid)
            chain.append(previous)
            if previous.images():
                break
        self.include(chain)
        return chain

    def describe(self, row: Message, log: Log) -> dict:
        """Give short aliases only to the attached or explicitly quoted pictures."""
        chain = self.thread(row)
        if row.reply_to and len(chain) == 1:
            return {"warning": "引用的消息不可用，请确认需求或重新发图。"}
        notes = []
        if len(chain) > 1:
            notes.append("引用链 " + " → ".join(f"#{m.no}" for m in chain))
            for item in chain[1:]:
                if not item.is_self and (item.text() or item.has("at")):
                    text = clip(" ".join(log.body(item).split()), 180)
                    notes.append(f"#{item.no} {log.speaker(item)}原话「{text}」")
        # When an old image accompanies a new one, show the old one first.
        refs = [(m.no, i) for m in reversed(chain) for i in pictures(m, self.store)]
        single = len({n for n, _ in refs}) == 1
        aliases = {
            str(i if single else index): f"#{number}:{i}"
            for index, (number, i) in enumerate(refs, 1)
        }
        if aliases:
            notes.append("参考图 " + "、".join(f"{k}={v}" for k, v in aliases.items()))
        return {
            "_context": self,
            "_aliases": aliases,
            "_hint": "，".join(notes),
            "_chain": [(m.no, m.mid) for m in chain[1:]],
        }

    def quota_note(self, number, refs, people, count) -> str:
        """Leave only public positions and roles, never model prompts, IDs or files."""
        notes = [f"#{number} 的绘图请求因额度不足未提交，原计划{count}张"]
        for ref in refs:
            if ref.get("place"):
                kind = "蒙版" if ref.get("mask") else "参考图"
                notes.append(f"{kind} #{ref['number']}:{ref['place']}")
        for token in people:
            if token in {"本人", "我", "发起人", "sender"}:
                notes.append(f"头像 #{number} 的作者")
            elif token in {"机器人", "你", "bot"}:
                notes.append("机器人头像")
            elif re.fullmatch(r"@[1-9][0-9]?", token):
                notes.append(f"头像 #{number}{token}")
            elif (match := AUTHOR.fullmatch(token)) and int(match[1]) in self.visible:
                notes.append(f"头像 {token}")
            else:
                notes.append("群友头像")
        return "，".join(notes)

    def picture(self, selector: str) -> tuple[Message, int]:
        match = PICTURE.fullmatch(selector)
        if not match:
            raise ValueError("请按 #消息编号:图序 选图，例如 #28:2。")
        row = self.message(int(match[1]))
        options = pictures(row, self.store)
        if not options:
            raise ValueError("这条消息没有可用的普通图片或作品，请核对来源。")
        if not match[2] and len(row.images()) > 1:
            raise ValueError("这条消息有多张图，请按 QQ 中的位置指定第几张。")
        place = int(match[2] or 1)
        if place not in options:
            raise ValueError("这张图不存在或不可用，请核对图序。")
        return row, place

    def request(self, number: int, current: int) -> Message:
        row = self.message(number)
        if number >= current or row.is_self or not row.uid or row.has("forward"):
            raise ValueError("请填写本群之前提出绘图需求的那条群友消息编号。")
        return row
