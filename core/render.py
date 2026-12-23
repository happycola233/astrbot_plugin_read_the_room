"""Write messages as the compact chat log the models read."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

from .faces import reaction_label
from .models import Message, Part
from .people import clean_name

WEEKDAYS = "一二三四五六日"
CST = timezone(timedelta(hours=8))
_zone: list[tzinfo] = [CST]
# A pause at least this long gets its own line, so old topics look old.
GAP_SECONDS = 30 * 60
HISTORY_CHARS = 500
# A merged forward in the log the reply is written from, and elsewhere.
FORWARD_CHARS = 2400
FORWARD_SHORT = 700
FORWARD_LINE = 300
QUOTE_CHARS = 40
# So many people are named who put the same reaction below a message.
REACTING = 3


def use_zone(name: str) -> None:
    """Show all times in a zone such as ``Asia/Tokyo``; China's if unknown."""
    try:
        _zone[0] = ZoneInfo(name)
    except (TypeError, ValueError, OSError, LookupError):
        _zone[0] = CST


def zone() -> tzinfo:
    """The time zone of the chats."""
    return _zone[0]


def local_time(ts: float) -> datetime:
    """A timestamp as local time of the chats."""
    return datetime.fromtimestamp(ts, zone())


def day_key(ts: float) -> str:
    """The calendar day of a timestamp."""
    return local_time(ts).strftime("%Y-%m-%d")


def day_label(ts: float) -> str:
    """The day as people write it, for example ``12月18日 周五``."""
    moment = local_time(ts)
    return f"{moment.month}月{moment.day}日 周{WEEKDAYS[moment.weekday()]}"


def span_label(seconds: float) -> str:
    """A rough length of time in words."""
    minutes = int(seconds // 60)
    if minutes < 1:
        return "不到 1 分钟"
    if minutes < 60:
        return f"{minutes} 分钟"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} 小时" + (f" {minutes} 分钟" if minutes >= 10 else "")
    return f"{hours // 24} 天"


def clip(text: str, limit: int) -> str:
    """Shorten a text, saying how long it was."""
    text = text.strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit].rstrip()}……（共 {len(text)} 字，后面省略）"


def mentions(part: Part, message: Message) -> bool:
    """Whether a part is an @ of whoever wrote a message."""
    if part.get("t") != "at":
        return False
    return bool(part.get("self")) if message.is_self else part.get("uid") == message.uid


class Log:
    """Renders messages of one chat.

    Args:
        bot_name: What the bot is called in the log.
        captions: Image descriptions by image key.
        labels: The one name shown for each member, by QQ number.
    """

    def __init__(
        self,
        bot_name: str,
        captions: dict[str, str] | None = None,
        labels: dict[str, str] | None = None,
    ):
        self.bot_name = bot_name
        self.captions = captions or {}
        self.labels = labels or {}

    def speaker(self, message: Message) -> str:
        """Who a line is attributed to."""
        if message.is_self:
            return f"{self.bot_name}(你)"
        return self.labels.get(message.uid) or clean_name(message.name)

    def name(self, item: dict[str, Any]) -> str:
        """Who wrote a message inside a merged forward."""
        if item.get("self"):
            return f"{self.bot_name}(你)"
        return self.labels.get(item["uid"]) or clean_name(item["name"])

    def poke(self, part: Part, by_bot: bool) -> str:
        """A poke in words: ``戳了戳你的脸``.

        Args:
            part: The poke.
            by_bot: Whether the bot did it.
        """
        uid = str(part.get("uid") or "")
        whom = self.labels.get(uid) or clean_name(str(part.get("name") or ""))
        if part.get("self"):
            whom = "自己" if by_bot else "你"
        count = int(part.get("count") or 1)
        times = f"，连着 {count} 下" if count > 1 else ""
        return f"（{part.get('action')}{whom}{part.get('suffix')}{times}）"

    def reactions(self, message: Message) -> str:
        """Who put what below a message: ``星屿、你贴了 /赞；鹿鸣贴了 👍``."""
        said = []
        for one in message.reactions:
            uids = one["uids"]
            names = ["你" if not uid else self.labels.get(uid, "") for uid in uids]
            names = [name for name in names if name][:REACTING]
            who = "、".join(names) or "有人"
            if names and len(uids) > len(names):
                who += f"等 {len(uids)} 人"
            said.append(f"{who}贴了 {reaction_label(one['code'])}")
        return "；".join(said)

    def forward(self, part: Part, room: int) -> str:
        """The messages inside a merged forward, one per line.

        Args:
            part: The forward.
            room: Most characters to use; what does not fit is only counted.
        """
        items = part.get("items")
        if items is None:
            return clip(str(part.get("text") or ""), room)
        lines: list[str] = []
        used = 0
        for index, item in enumerate(items):
            said = "".join(
                f"\n[转发的聊天记录：\n{self.forward(inner, max(FORWARD_LINE, room // 3))}\n]"
                if inner.get("t") == "forward"
                else self.part(inner, limit=FORWARD_LINE)
                for inner in item["parts"]
            ).strip()
            line = f"{self.name(item)}：{said}"
            line = re.sub(r"\n+", "\n  ", line)
            if lines and used + len(line) > room:
                lines.append(f"（后面还有 {len(items) - index} 条）")
                break
            used += len(line) + 1
            lines.append(line)
        return "\n".join(lines)

    def part(
        self, part: Part, *, limit: int = HISTORY_CHARS, by_bot: bool = False
    ) -> str:
        """One part as text."""
        kind = part.get("t")
        if kind == "text":
            return clip(str(part.get("text") or ""), limit)
        if kind == "at":
            uid = str(part.get("uid") or "")
            if uid == "all":
                return "@全体成员 "
            if part.get("self"):
                return f"@{self.bot_name} "
            return (
                f"@{self.labels.get(uid) or clean_name(str(part.get('name') or uid))} "
            )
        if kind == "face":
            return f"/{part.get('name')}"
        if kind == "image":
            label = "表情包" if part.get("sticker") else "图片"
            caption = self.captions.get(str(part.get("key") or ""), "")
            hint = str(part.get("hint") or "")
            if not caption and hint not in ("", "图片", "动画表情"):
                caption = hint
            return f"[{label}：{caption}]" if caption else f"[{label}]"
        if kind == "voice":
            text = clip(str(part.get("text") or ""), limit)
            return f"[语音：{text}]" if text else "[语音]"
        if kind == "video":
            return "[视频]"
        if kind == "file":
            return f"[文件：{part.get('name')}]"
        if kind == "card":
            text = str(part.get("text") or "")
            return f"[分享：{text}]" if text else "[分享卡片]"
        if kind == "forward":
            if limit < FORWARD_LINE // 3:
                # Quoted in a few words.
                return "[转发的聊天记录]"
            most = FORWARD_SHORT if limit < HISTORY_CHARS else FORWARD_CHARS
            text = self.forward(part, max(limit, most))
            return f"[转发的聊天记录：\n{text}\n]" if text else "[转发的聊天记录]"
        if kind == "poke":
            return self.poke(part, by_bot)
        return str(part.get("text") or "")

    def body(
        self,
        message: Message,
        quoted: Message | None = None,
        *,
        limit: int = HISTORY_CHARS,
    ) -> str:
        """Everything in a message as text, indented when it has many lines.

        Args:
            message: The message.
            quoted: The message it quotes, when the line already names it.
            limit: Most characters of typed text to keep.
        """
        parts = message.parts
        if quoted is not None and len(parts) > 1 and mentions(parts[0], quoted):
            # QQ puts this in by itself. Left there, a line that calls the bot
            # looks as if all of it was meant for whoever is quoted.
            parts = parts[1:]
        text = "".join(
            self.part(part, limit=limit, by_bot=message.is_self) for part in parts
        ).strip()
        return re.sub(r"\n+", "\n    ", text) or "（空消息）"

    def line(
        self,
        message: Message,
        quoted: Message | None = None,
        *,
        shown: set[int] | None = None,
        limit: int = HISTORY_CHARS,
    ) -> str:
        """One log line.

        Args:
            message: The message.
            quoted: The message it quotes, when known.
            shown: Numbers of messages that appear in the same log; a quote of
                any other message repeats its beginning.
            limit: Most characters of typed text to keep.

        Returns:
            ``#12 18:30 名字 回复名字#9：内容``.
        """
        head = f"#{message.no} {local_time(message.ts):%H:%M} {self.speaker(message)}"
        if message.recalled:
            head += "[被撤回]" if message.recalled_by else "[已撤回]"
        if quoted is not None:
            # Naming the author here keeps the model from guessing who is meant.
            head += f" 回复{self.speaker(quoted)}"
            if shown is not None and quoted.no in shown:
                head += f"#{quoted.no}"
            elif quoted.recalled:
                head += "撤回了的一条"
            else:
                text = re.sub(r"\s+", " ", self.body(quoted, limit=QUOTE_CHARS))
                head += f"「{text[: QUOTE_CHARS * 2]}」"
        elif message.reply_to:
            head += " 回复了一条更早的消息"
        line = f"{head}：{self.body(message, quoted, limit=limit)}"
        for below in (message.note, self.reactions(message)):
            if below:
                line += f"\n    （{below}）"
        return line

    def lines(
        self,
        messages: list[Message],
        quoted: dict[str, Message],
        *,
        new_from: int = 0,
        new_label: str = "",
        limit: int = HISTORY_CHARS,
    ) -> str:
        """A whole log with day headers and pauses.

        Args:
            messages: Messages, oldest first.
            quoted: Quoted messages by platform ID.
            new_from: Put ``new_label`` before the message with this number.
            new_label: The separator text.
            limit: Most characters of typed text to keep per message.

        Returns:
            The log, one message per line.
        """
        shown = {message.no for message in messages}
        result: list[str] = []
        last: Message | None = None
        for message in messages:
            if last is None or day_key(last.ts) != day_key(message.ts):
                result.append(f"【{day_label(message.ts)}】")
            elif message.ts - last.ts >= GAP_SECONDS:
                result.append(f"（隔了 {span_label(message.ts - last.ts)}）")
            if new_label and message.no == new_from:
                result.append(new_label)
            result.append(
                self.line(
                    message,
                    quoted.get(message.reply_to) if message.reply_to else None,
                    shown=shown,
                    limit=limit,
                )
            )
            last = message
        return "\n".join(result)
