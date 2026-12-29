"""Web API behind the plugin's page."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from typing import TYPE_CHECKING, Any

from astrbot.api import logger
from astrbot.api.event import MessageChain
from astrbot.api.message_components import Image, Plain
from astrbot.api.star import Context
from astrbot.api.web import error_response, json_response, request, stream_response

from .core import memory, prompts
from .core.context import View, diary_text, gate_prompt, make_view, reply_prompt
from .core.faces import reaction_label
from .core.models import Decision, Message
from .core.people import (
    ALIAS_LENGTH,
    MAX_ALIASES,
    all_names,
    clean_name,
    identify,
    other_names,
)
from .core.render import HISTORY_CHARS, day_key, zone
from .core.reply import writing_format
from .core.report import KINDS, NotUnderstood
from .core.settings import MAX_TEXT, SCHEMA, Settings, clean_config, clean_value
from .core.statistics import SPANS
from .core.store import BY_USER
from .core.vision import can_see, vision_prompt
from .drawing import STYLES

if TYPE_CHECKING:
    from .main import ReadTheRoom

PAGE_MESSAGES = 80
# Most previews in one answer.
MAX_PREVIEWS = 12
# Most faces in one answer.
MAX_FACES = 40
# How wide the pictures about a chat are on the page, small and large, and how
# long they are shown before they are drawn from the latest numbers again.
SMALL, LARGE = 420, 1080
SAMPLE_SECONDS = 1800
MAX_SAMPLES = 120
TOO_QUIET = "这个聊天的消息太少，画不出来"
# A bigger original is not sent to the page; it gets the shrunk one.
MAX_SHOWN = 8 * 1024 * 1024
MIME = {
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
# Lines of a merged forward shown in the message list.
FORWARD_LINES = 4
OLD_FORWARD_LINE = re.compile(r"^\s*(\S.{0,39}?): (.*)$")
# How often the page's open connection looks for news, and the longest silence.
LIVE_SECONDS = 0.3
HEARTBEAT_SECONDS = 15
# A round of remembering reads at most this many messages.
MAX_RANGE = 300
MAX_VERSIONS = 10
USAGE_DAYS = 30
MAX_DIARY = 3000
# Most characters of one message when a merged forward is opened.
FORWARD_TEXT = 3000
# And of a message that is quoted. The page shows three lines of it at most
# and leads to the whole one.
QUOTE_TEXT = 300
COMPANIONS = (
    ("astrbot_plugin_chat_painter", "聊天生图", "根据聊天要求画图、看成图和接着改图"),
    ("astrbot_plugin_gpt_web", "GPT 联网", "让 GPT 能上网，又不丢别的工具"),
    ("astrbot_plugin_stealer", "表情包小偷", "攒表情包"),
    ("astrbot_plugin_expression_learner", "表达学习", "学群友怎么说话"),
    ("astrbot_plugin_bilibili_video_sender", "B 站视频发送", "把 B 站链接变成视频"),
)
# What they are for is part of this plugin now.
REPLACED = (
    ("astrbot_plugin_qq_message_plus", "QQ 消息增强"),
    ("astrbot_plugin_better_qq_chat", "更好的QQ聊天交互"),
    ("astrbot_plugin_claude_tool_record", "Claude 工具记录"),
)
# Plugins that do the same job.
TWICE = "它也会决定要不要回，一起开着会回两遍"
RIVALS = (
    ("astrbot_plugin_angel_heart", "天使之心", TWICE),
    ("astrbot_plugin_group_chat_plus", "chat_plus", TWICE),
    ("spectrecore", "SpectreCore", TWICE),
    ("astrbot_plugin_Heartflow", "心流主动回复", TWICE),
    ("astrbot_plugin_group_chat", "astrbot_plugin_group_chat", TWICE),
    ("astrbot_plugin_angel_memory", "天使之魂", "它也会记群友的事，两份记忆会混在一起"),
)


def guarded(handler: Any) -> Any:
    """Turn unexpected errors into a readable answer."""

    @wraps(handler)
    async def wrapper(self: Panel) -> Any:
        try:
            return await handler(self)
        except Exception as error:
            logger.error(f"Page request failed: {error}", exc_info=True)
            return error_response(f"出错了：{error}")

    return wrapper


def data_url(data: bytes, suffix: str) -> str:
    """A picture the page can show without another request."""
    return f"data:{MIME[suffix]};base64,{base64.b64encode(data).decode()}"


def effort_of(config: dict[str, Any]) -> str:
    """The thinking effort set in a model entry, wherever its provider keeps it."""
    extra = config.get("custom_extra_body") or {}
    for value in (
        (extra.get("output_config") or {}).get("effort"),
        (config.get("anth_thinking_config") or {}).get("effort"),
        (extra.get("reasoning") or {}).get("effort"),
        extra.get("reasoning_effort"),
    ):
        if value:
            return str(value)
    return ""


def _quoted(labels: list[str]) -> str:
    return "、".join(f"「{label}」" for label in labels)


class Panel:
    """Serves the page; all work happens in the plugin and its store.

    Args:
        plugin: The running plugin.
        context: AstrBot's plugin context.
        name: The plugin's name, the prefix of every route.
    """

    def __init__(self, plugin: ReadTheRoom, context: Context, name: str):
        self.plugin = plugin
        self.store = plugin.store
        self.statistics = plugin.statistics
        # By chat, kind, look and width: when a picture was drawn, and the file.
        self.samples: dict[tuple[str, str, str, int], tuple[float, bytes]] = {}
        for path, handler, method, description in (
            ("overview", self.overview, "GET", "有哪些聊天、模型和提醒"),
            ("statistics", self.numbers, "GET", "群聊统计"),
            ("words", self.words, "GET", "群里在聊什么"),
            ("report", self.report, "GET", "群报有哪些画风、在用哪种"),
            ("report_picture", self.report_picture, "GET", "群报的样子"),
            ("send_report", self.send_report, "POST", "把群报的菜单图发出去"),
            ("prepare_report", self.prepare_report, "POST", "下载画群报要用的东西"),
            ("usage", self.usage, "GET", "每天用了多少 token"),
            ("live", self.live, "GET", "它正在做什么"),
            ("decisions", self.decisions, "GET", "决策记录"),
            ("decision", self.decision, "GET", "一次决策的完整请求"),
            ("messages", self.messages, "GET", "全部消息"),
            ("members", self.members, "GET", "群友的称呼和记忆"),
            ("member", self.save_member, "POST", "改群友的称呼和记忆"),
            ("diary", self.save_diary, "POST", "改日记"),
            ("learn", self.learn, "POST", "立即整理记忆"),
            ("learning", self.learning, "GET", "上次整理或清理记忆的完整请求"),
            ("tidy", self.tidy, "POST", "立即清理记忆"),
            ("dropped", self.dropped, "GET", "最近删掉的记忆"),
            ("restore", self.restore, "POST", "找回删掉的记忆"),
            ("images", self.images, "GET", "图片描述"),
            ("pictures", self.pictures, "GET", "图片小图"),
            ("faces", self.faces, "GET", "小黄脸的图"),
            ("forward", self.forward, "GET", "一条合并转发的全部内容"),
            ("image", self.save_image, "POST", "改图片描述"),
            ("thumb", self.thumb, "GET", "图片大图"),
            ("settings", self.settings, "GET", "设置、提示词和人格"),
            ("save_settings", self.save_settings, "POST", "保存设置和提示词"),
            ("save_persona", self.save_persona, "POST", "改人格"),
            ("preview", self.preview, "POST", "完整提示词预览"),
            ("mute", self.mute, "POST", "让它安静或恢复"),
            ("forget", self.forget, "POST", "之前的聊天不再给模型看"),
        ):
            context.register_web_api(f"/{name}/{path}", handler, [method], description)

    # ---- helpers ----

    @staticmethod
    def _text(key: str) -> str:
        return str(request.query.get(key, "") or "").strip()

    @staticmethod
    def _number(key: str, default: int = 0) -> int:
        return request.query.get(key, default, type=int) or default

    def _chat_name(self, chat: str) -> str:
        return self.store.get_meta(f"name:{chat}")

    # ---- right now ----

    def _now(self) -> dict[str, Any]:
        """What the bot is doing in every chat at this moment."""
        chats = {}
        for chat, loop in self.plugin.loops.items():
            doing: dict[str, Any] = {"state": loop.state}
            if loop.state == "replying" and (run := loop.run) is not None:
                uids = list(dict.fromkeys(target.uid for target in run.targets))
                calls = {
                    member["uid"]: member["call"]
                    for member in self.store.members(chat, uids)
                }
                names = {target.uid: target.name for target in run.targets}
                doing |= {
                    "to": [calls.get(uid) or clean_name(names[uid]) for uid in uids],
                    "tool": run.data.get("tool", ""),
                    "sending": run.sending,
                    "redo": run.redo,
                }
            chats[chat] = doing
        return {"chats": chats, "changes": self.store.changes}

    @guarded
    async def live(self) -> Any:
        """Keep telling the page what the bot does and when to look again."""

        async def events() -> Any:
            shown, spoke = None, 0.0
            while not self.plugin.closing:
                now = self._now()
                if now != shown:
                    # Seconds and not a time of day: the two clocks may differ.
                    ages = {
                        chat: round(time.monotonic() - self.plugin.loops[chat].since, 1)
                        for chat in now["chats"]
                    }
                    yield f"data: {json.dumps({**now, 'ages': ages})}\n\n"
                    shown, spoke = now, time.monotonic()
                elif time.monotonic() - spoke > HEARTBEAT_SECONDS:
                    yield ": still here\n\n"
                    spoke = time.monotonic()
                await asyncio.sleep(LIVE_SECONDS)

        # Proxies in front of the WebUI must not collect the events.
        return stream_response(
            events(), headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        )

    # ---- overview ----

    @guarded
    async def overview(self) -> Any:
        """The chats, the models and anything that needs attention."""
        chats = []
        now = time.time()
        for row in self.store.chats():
            chat = row["chat"]
            if not self.plugin.in_scope(chat):
                continue
            loop = self.plugin.loops.get(chat)
            muted = self.plugin.muted_until(chat)
            chats.append(
                {
                    **row,
                    "name": self._chat_name(chat),
                    "bot": self.store.get_meta(f"me:{chat}"),
                    "group": ":GroupMessage:" in chat,
                    "joins": self.plugin.joins(chat),
                    "state": loop.state if loop is not None else "idle",
                    "muted": max(0, round(muted - now)),
                    "model": self._model("", chat),
                }
            )
        return json_response(
            {
                "chats": chats,
                "models": self._models(),
                "companions": [
                    {
                        "name": label,
                        "what": what,
                        "active": self.plugin._star(key) is not None,
                    }
                    for key, label, what in COMPANIONS
                ],
                "problems": self._problems(),
            }
        )

    def _span(self) -> str:
        span = self._text("span")
        return span if span in SPANS else "today"

    @guarded
    async def numbers(self) -> Any:
        """Who talks, when, with whom, and what the bot had to do with it."""
        return json_response(
            await asyncio.to_thread(
                self.statistics.read, self._text("chat"), self._span(), time.time()
            )
        )

    @guarded
    async def words(self) -> Any:
        """What a chat is about. Apart, because the dictionary takes seconds."""
        chat = self._text("chat")
        found = await asyncio.to_thread(
            self.statistics.talk,
            chat,
            self._span(),
            time.time(),
            self.plugin.settings_of(chat).names,
        )
        self.statistics.rest_later()
        return json_response({"words": found})

    # ---- pictures about the chat ----

    @guarded
    async def report(self) -> Any:
        """The looks the pictures can have, and which one is used."""
        settings = self.plugin.settings
        return json_response(
            {
                "on": settings.report,
                "style": settings.style,
                "rotate": settings.rotate,
                "styles": list(STYLES),
                "kinds": [[kind, name] for kind, (name, _) in KINDS.items()],
                "missing": self.plugin.missing,
                "preparing": self.plugin.being_prepared,
            }
        )

    @guarded
    async def prepare_report(self) -> Any:
        """Fetch once more what drawing needs."""
        self.plugin.prepare_drawing()
        return await self.report()

    @guarded
    async def report_picture(self) -> Any:
        """One kind of picture in one look, from the numbers of a chat."""
        chat, kind, style = (self._text(key) for key in ("chat", "kind", "style"))
        if kind not in KINDS or style not in STYLES:
            return error_response("没有这种图", status_code=404)
        if self.plugin.missing:
            return error_response(self.plugin.missing)
        key = (chat, kind, style, SMALL if self._text("small") else LARGE)
        kept = self.samples.pop(key, None)
        if kept is None or time.monotonic() - kept[0] > SAMPLE_SECONDS:
            try:
                sample = await asyncio.to_thread(
                    self.plugin.painter.sample,
                    chat,
                    kind,
                    style,
                    self.plugin.settings_of(chat).all_names,
                )
            except NotUnderstood:
                return error_response(TOO_QUIET)
            finally:
                self.statistics.rest_later()
            picture = await self.plugin.painter.draw(chat, sample.data, key[-1])
            kept = (time.monotonic(), picture)
        self.samples[key] = kept
        for old in list(self.samples)[:-MAX_SAMPLES]:
            del self.samples[old]
        return json_response({"picture": data_url(kept[1], ".webp")})

    @guarded
    async def send_report(self) -> Any:
        """Show the members of a chat what they can ask for."""
        payload = await request.json(default={})
        chat, text, style = (
            str(payload.get(key) or "") for key in ("chat", "text", "style")
        )
        if style not in STYLES:
            return error_response("没有这种画风", status_code=404)
        if self.plugin.missing:
            return error_response(self.plugin.missing)
        try:
            menu = await asyncio.to_thread(
                self.plugin.painter.sample,
                chat,
                "menu",
                style,
                self.plugin.settings_of(chat).all_names,
            )
        except NotUnderstood:
            return error_response(TOO_QUIET)
        finally:
            self.statistics.rest_later()
        picture = await self.plugin.draw(chat, menu)
        words = [Plain(text.strip())] if text.strip() else []
        sent = await self.plugin.context.send_message(
            chat, MessageChain([*words, Image.fromBytes(picture)])
        )
        if not sent:
            return error_response("没发出去：找不到这个聊天的 QQ 连接")
        return json_response({"sent": True})

    @guarded
    async def usage(self) -> Any:
        """What the models were asked in the last weeks, by day and purpose."""
        now = time.time()
        days = [day_key(now - offset * 86400) for offset in range(USAGE_DAYS)]
        return json_response({"days": days[::-1], "usage": self.store.usage(days)})

    def _model(self, configured: str, chat: str = "") -> dict[str, Any]:
        """The model entry in use and what its settings say about it."""
        try:
            name = self.plugin.provider_id(configured, chat)
        except RuntimeError:
            name = ""
        provider = self.plugin.context.get_provider_by_id(name) if name else None
        config = provider.provider_config if provider is not None else {}
        return {
            "id": name,
            "found": provider is not None,
            "shared": not configured,
            "sees": can_see(provider),
            "effort": effort_of(config),
            "tools": bool((config.get("custom_extra_body") or {}).get("tools")),
        }

    def _models(self) -> list[dict[str, Any]]:
        settings = self.plugin.settings
        return [
            {"for": label, **self._model(used)}
            for label, used in (
                ("判断", settings.gate_model),
                ("看图", settings.vision_model),
                ("记忆", settings.memory_model),
            )
        ]

    def _problems(self) -> list[str]:
        """What is missing, not needed or in the way, in plain words."""
        problems, plugin = [], self.plugin
        if not plugin.settings.groups:
            problems.append(
                "还没选群，现在哪个群都只在被叫到时回。想让它自己插话，"
                "在「设置」的「接管的群」里填上群号。"
            )
        problems += [
            f"「{label}」还开着。{why}，请把它停用。"
            for key, label, why in RIVALS
            if plugin._star(key) is not None
        ]
        spare = [label for key, label in REPLACED if plugin._star(key) is not None]
        if spare:
            problems.append(f"可以停用{_quoted(spare)}了，那些事读空气自己会做。")
        platform = plugin.context.get_config()["platform_settings"]
        changes = {
            "回复时的文本前缀": platform.get("reply_prefix"),
            "回复时 @ 发送人": platform.get("reply_with_mention"),
            "回复时引用发送人消息": platform.get("reply_with_quote"),
            "启用分段回复": (platform.get("segmented_reply") or {}).get("enable"),
        }
        if on := [label for label, value in changes.items() if value]:
            problems.append(
                f"AstrBot 设置里的{_quoted(on)}还开着，会改动它写好的回复。请关掉。"
            )
        if plugin.settings.report and plugin.missing and not plugin.being_prepared:
            problems.append("群报现在画不了图，只能用嘴说。原因在「群报」页。")
        for model in self._models():
            if not model["found"]:
                problems.append(
                    f"找不到「{model['for']}」用的模型：{model['id'] or '没有配置'}。"
                )
                continue
            if model["for"] == "看图" and not model["sees"]:
                problems.append(
                    f"「看图」用的模型看不了图：{model['id']}。"
                    "换一个能看的，不然它不知道大家发了什么图。"
                )
            heavy = ["带着联网工具"] if model["tools"] else []
            if model["effort"] in ("high", "xhigh", "max"):
                heavy.append(f"思考强度是 {model['effort']}")
            if heavy:
                problems.append(
                    f"「{model['for']}」用的模型条目{'，'.join(heavy)}，又慢又费。"
                    "建议在模型提供商里另建一个不带这些的条目给它用。"
                )
        return problems

    # ---- decisions ----

    @guarded
    async def decisions(self) -> Any:
        """A page of the decision log."""
        rows = self.store.decisions(
            self._text("chat"), kind=self._text("kind"), before=self._number("before")
        )
        for row in rows:
            row["messages"] = self._targets(row, limit=160)
        return json_response({"items": rows})

    def _targets(
        self, row: dict[str, Any], limit: int = HISTORY_CHARS
    ) -> list[dict[str, Any]]:
        """The messages a decision was about, as readable text."""
        found = [self.store.by_no(row["chat"], number) for number in row["targets"]]
        known = [message for message in found if message is not None]
        bot = self.plugin.settings_of(row["chat"]).bot
        view = make_view(self.store, row["chat"], bot, known)
        return [
            {
                "no": message.no,
                "name": view.log.speaker(message),
                "text": view.log.body(message, limit=limit),
            }
            for message in known
        ]

    @guarded
    async def decision(self) -> Any:
        """One decision with the exact requests."""
        row = self.store.decision(self._number("id"))
        if row is None:
            return error_response("这条记录已经清理掉了", status_code=404)
        row["messages"] = self._targets(row)
        return json_response(row)

    # ---- messages ----

    @guarded
    async def messages(self) -> Any:
        """Every stored message, also withdrawn ones and ignored people's."""
        chat, page = self._text("chat"), self._number("page", 1)
        words, uid, kind = (
            self._text("q").split()[:5],
            self._text("uid"),
            self._text("kind"),
        )
        since = until = 0.0
        if day := self._text("day"):
            start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=zone())
            since, until = start.timestamp(), (start + timedelta(days=1)).timestamp()
        total, more, newer = None, False, False
        if words or uid or kind or day:
            found, total = self.store.search(
                chat,
                words,
                uid=uid,
                kind=kind,
                since=since,
                until=until,
                limit=PAGE_MESSAGES,
                page=page,
                everything=True,
            )
            more = len(found) == PAGE_MESSAGES
        elif last := self._number("to"):
            first = self._number("from")
            found = self.store.numbered(chat, first, last, MAX_RANGE)
            newest = self.store.window(chat, limit=1, everything=True)
            more = first > 1
            newer = bool(found and newest and found[-1].no < newest[-1].no)
        else:
            found = self.store.window(
                chat,
                limit=PAGE_MESSAGES,
                before_id=self._number("before"),
                everything=True,
            )
            more = len(found) == PAGE_MESSAGES
        bot = self.plugin.settings_of(chat).bot
        view = make_view(self.store, chat, bot, found)
        answer = {
            "items": await asyncio.to_thread(self._lines, chat, view),
            "start": self.plugin.start_of(chat),
            "total": total,
            "more": more,
            "newer": newer,
        }
        if page == 1 and not self._number("before"):
            calls = {member["uid"]: member["call"] for member in view.members}
            answer["people"] = [
                {
                    "uid": row["uid"],
                    "name": calls.get(row["uid"]) or clean_name(row["name"]),
                    "messages": row["messages"],
                }
                for row in self.store.speakers(chat)
            ]
        return json_response(answer)

    def _lines(self, chat: str, view: View) -> list[dict[str, Any]]:
        """Messages as the page shows them."""
        if not view.messages:
            return []
        names = {
            member["uid"]: member["call"] or clean_name(member["name"])
            for member in view.members
        }
        links = self.store.decision_links(
            chat, view.messages[0].ts, view.messages[-1].ts
        )

        words = self._text("q").lower().split()

        def line(message: Message, limit: int = HISTORY_CHARS) -> dict[str, Any]:
            return {
                "no": message.no,
                "name": view.log.speaker(message),
                "text": view.log.body(message, limit=limit),
                "recalled": message.recalled,
            }

        def pictures(message: Message) -> list[dict[str, Any]]:
            return [self._shape(p) for p in message.parts if p.get("t") == "image"]

        def quote(message: Message) -> dict[str, Any] | None:
            """What a message answers, without a number when that was never seen."""
            if not message.reply_to:
                return None
            found = view.quoted.get(message.reply_to)
            if found is None:
                return {"no": 0}
            shown = line(found, QUOTE_TEXT)
            return {**shown, "ts": found.ts, "images": pictures(found)}

        def drawn(message: Message) -> dict[str, Any]:
            """What the page draws itself instead of showing it as text."""
            forwards = [p for p in message.parts if p.get("t") == "forward"]
            if not forwards:
                return {"poke": self._poke(view, message)}
            rest = [p for p in message.parts if p.get("t") != "forward"]
            return {
                "text": "".join(map(view.log.part, rest)).strip(),
                "forwards": [self._forward(view, part, words) for part in forwards],
            }

        return [
            {
                **line(message),
                **drawn(message),
                "id": message.id,
                "ts": message.ts,
                "uid": message.uid,
                "nick": message.name,
                "self": message.is_self,
                "hidden": message.hidden,
                "recalled_by": names.get(message.recalled_by, message.recalled_by),
                "note": message.note,
                "decision": links.get(message.no, 0),
                "quote": quote(message),
                "images": pictures(message),
                "reactions": [
                    {
                        "label": reaction_label(one["code"]),
                        "mine": "" in one["uids"],
                        "names": [
                            view.log.labels.get(uid, uid) if uid else view.log.bot_name
                            for uid in one["uids"]
                        ],
                    }
                    for one in message.reactions
                ],
            }
            for message in view.messages
        ]

    @staticmethod
    def _poke(view: View, message: Message) -> dict[str, Any] | None:
        part = message.parts[0] if message.parts else {}
        if part.get("text") == "（戳了戳你）":
            # From before pokes were stored with who and how.
            part = {"t": "poke", "action": "戳了戳", "self": True}
        if part.get("t") != "poke":
            return None
        uid = str(part.get("uid") or "")
        target = view.log.labels.get(uid) or clean_name(str(part.get("name") or ""))
        return {
            "action": part["action"],
            "target": view.log.bot_name if part.get("self") else target,
            "suffix": part.get("suffix") or "",
            # QQ names its pictures without encryption, but has them with it.
            "img": str(part.get("img") or "").replace("http://", "https://", 1),
            "count": part.get("count") or 1,
        }

    def _forward(
        self, view: View, part: dict[str, Any], words: list[str], full: bool = False
    ) -> dict[str, Any]:
        """A merged forward the way the page draws it.

        Args:
            view: The view its message is in, for names and descriptions.
            part: The forward.
            words: What was searched for; matching messages come first.
            full: All messages instead of the first few.
        """
        items = part.get("items")
        if items is None:
            items = self._old_items(str(part.get("text") or ""))
            identify(items, view.members)
            calls = {m["uid"]: m["call"] or m["name"] for m in view.members}
            for item in items:
                item["name"] = calls.get(item["uid"]) or item["name"]
        rows = []
        for item in items:
            inner = item["parts"]
            plain = [p for p in inner if p.get("t") != "forward"]
            rows.append(
                {
                    "name": view.log.name(item),
                    "uid": item["uid"],
                    "self": bool(item.get("self")),
                    "ts": item["ts"],
                    "text": "".join(
                        view.log.part(p, limit=FORWARD_TEXT if full else 120)
                        for p in plain
                    ).strip(),
                    "images": [self._shape(p) for p in plain if p.get("t") == "image"],
                    "forwards": [
                        self._forward(view, p, [], full)
                        for p in inner
                        if p.get("t") == "forward"
                    ],
                }
            )
        if not full:
            hits = [
                row
                for row in rows
                if any(word in row["text"].lower() for word in words)
            ]
            rows = (hits or rows)[:FORWARD_LINES]
        people = list(dict.fromkeys(view.log.name(item) for item in items))
        between = "和".join(name.removesuffix("(你)") for name in people[:2])
        return {
            "title": f"{between if part.get('private') else '群聊'}的聊天记录",
            "count": len(items),
            "items": rows,
        }

    @staticmethod
    def _old_items(text: str) -> list[dict[str, Any]]:
        """Messages of a forward that is only stored as lines of text."""
        items: list[dict[str, Any]] = []
        for line in text.splitlines():
            match = OLD_FORWARD_LINE.match(line)
            if match or not items:
                name, said = match.groups() if match else ("", line)
                part = {"t": "text", "text": said}
                items.append({"uid": "", "name": name, "ts": 0, "parts": [part]})
            else:
                items[-1]["parts"][0]["text"] += f"\n{line}"
        return items

    @guarded
    async def forward(self) -> Any:
        """Everything inside the merged forwards of one message."""
        chat = self._text("chat")
        message = self.store.by_no(chat, self._number("no"))
        if message is None:
            return error_response("没有这条消息", status_code=404)
        view = make_view(self.store, chat, self.plugin.settings_of(chat).bot, [message])
        return json_response(
            {
                "forwards": await asyncio.to_thread(
                    lambda: [
                        self._forward(view, part, [], full=True)
                        for part in message.parts
                        if part.get("t") == "forward"
                    ]
                )
            }
        )

    @guarded
    async def forget(self) -> Any:
        """Hide what was said so far from the models, or show it again."""
        payload = await request.json(default={})
        chat = str(payload.get("chat") or "")
        self.plugin.forget(chat, undo=bool(payload.get("undo")))
        return json_response({"start": self.plugin.start_of(chat)})

    # ---- memory ----

    @guarded
    async def members(self) -> Any:
        """Everyone in a chat with their names and facts, and the diary."""
        chat, query = self._text("chat"), self._text("q").lower()
        people = []
        for member in self.store.members(chat):
            label = member["call"] or clean_name(member["name"])
            texts = [
                member["uid"],
                *all_names(member),
                *(f["text"] for f in member["facts"]),
            ]
            if query and not any(query in text.lower() for text in texts):
                continue
            used = other_names(member, label)
            people.append(
                {
                    **member,
                    "label": label,
                    "nickname": clean_name(member["name"]),
                    "aliases": [
                        {
                            "text": alias["text"],
                            "auto": bool(alias.get("auto")),
                            "used": alias["text"] in used,
                        }
                        for alias in member["aliases"]
                        if not alias.get("off") and alias["text"] != label
                    ],
                }
            )
        people.sort(key=lambda member: (not member["facts"], -member["messages"]))
        last = int(self.store.get_meta(f"learned:{chat}", "0"))
        return json_response(
            {
                "members": people[:300],
                "diary": self.store.diary(chat),
                "waiting": self.store.count_after(chat, last),
                "learning": chat in self.plugin.learning,
                "last": {
                    key: self._last_learning(chat).get(key)
                    for key in ("ts", "first", "last", "error")
                },
            }
        )

    def _last_learning(self, chat: str, kind: str = "learning") -> dict[str, Any]:
        return json.loads(self.store.get_meta(f"{kind}:{chat}", "{}"))

    @guarded
    async def learning(self) -> Any:
        """What the last round of remembering read, and what came out of it."""
        kind = "tidying" if self._text("kind") == "tidying" else "learning"
        return json_response(self._last_learning(self._text("chat"), kind))

    @guarded
    async def dropped(self) -> Any:
        """Facts that were removed, by people or by themselves."""
        chat = self._text("chat")
        members = {member["uid"]: member for member in self.store.members(chat)}
        items = [
            {
                **{key: row[key] for key in ("id", "uid", "ts", "why", "note")},
                "text": row["fact"]["text"],
                "label": member["call"] or clean_name(member["name"]),
            }
            for row in self.store.dropped(chat)
            if (member := members.get(row["uid"]))
        ]
        last = self._last_learning(chat, "tidying")
        return json_response(
            {
                "items": items,
                "tidied": float(self.store.get_meta(f"tidied:{chat}", "0")),
                "last": {key: last.get(key) for key in ("ts", "error")},
            }
        )

    @guarded
    async def restore(self) -> Any:
        """Remember a removed fact again."""
        payload = await request.json(default={})
        chat, number = str(payload.get("chat") or ""), int(payload.get("id") or 0)
        row = next(
            (row for row in self.store.dropped(chat, 10000) if row["id"] == number),
            None,
        )
        if row is None:
            return error_response("这条已经不在了，刷新看看。")
        member = self.store.members(chat, [row["uid"]])[0]
        # A day that is over would take it away again at once.
        fact = {key: value for key, value in row["fact"].items() if key != "until"}
        if all(known["text"] != fact["text"] for known in member["facts"]):
            self.store.update_member(chat, row["uid"], facts=[*member["facts"], fact])
        memory.welcome_back(self.store, chat, row["uid"], fact["text"])
        return json_response({"saved": True})

    @guarded
    async def save_member(self) -> Any:
        """Replace one person's names and facts with the edited ones."""
        payload = await request.json(default={})
        chat, uid = str(payload.get("chat") or ""), str(payload.get("uid") or "")
        members = {member["uid"]: member for member in self.store.members(chat)}
        member = members.pop(uid, None)
        if member is None:
            return error_response("没有这个人", status_code=404)
        call = (
            clean_name(str(payload["call"]))
            if str(payload.get("call") or "").strip()
            else ""
        )
        wanted = [
            str(item).strip()[: ALIAS_LENGTH.stop - 1]
            for item in payload.get("aliases") or []
        ]
        wanted = [name for name in dict.fromkeys(wanted) if name and name != call]
        names, corrected = {name for name in [call, *wanted] if name}, {}
        for other in members.values():
            label = other["call"] or clean_name(other["name"])
            heard = {a["text"] for a in other["aliases"] if a.get("auto")}
            chosen = {label, *(set(other_names(other, "")) - heard)}
            if clash := names & chosen:
                return error_response(
                    f"「{clash.pop()}」已经是{label}的称呼了，换一个。"
                )
            if names & heard:
                # It was only heard; what the user enters is right.
                corrected[other["uid"]] = [
                    {"text": a["text"], "off": True} if a["text"] in names else a
                    for a in other["aliases"]
                ]
        known = {
            alias["text"]: alias for alias in member["aliases"] if not alias.get("off")
        }
        aliases = [known.get(name) or {"text": name} for name in wanted[:MAX_ALIASES]]
        # A name that was learned and then removed must not be learned again.
        aliases += [
            {"text": alias["text"], "off": True}
            for alias in member["aliases"]
            if alias["text"] not in (*wanted, call)
            and (alias.get("auto") or alias.get("off"))
        ]
        facts, dropped = memory.edit_facts(
            member["facts"], payload.get("facts") or [], payload.get("seen")
        )
        self.store.update_member(
            chat, uid, call=call, aliases=aliases, facts=facts, dropped=dropped
        )
        for fact in facts:
            memory.welcome_back(self.store, chat, uid, fact["text"])
        for other, left in corrected.items():
            self.store.update_member(chat, other, aliases=left)
        return json_response(
            {
                "saved": True,
                "corrected": [
                    members[other]["call"] or clean_name(members[other]["name"])
                    for other in corrected
                ],
            }
        )

    @guarded
    async def save_diary(self) -> Any:
        """Change or, with empty text, delete one diary entry."""
        payload = await request.json(default={})
        day = str(payload.get("day") or "")
        datetime.strptime(day, "%Y-%m-%d")
        self.store.set_diary(
            str(payload.get("chat") or ""),
            day,
            str(payload.get("text") or "")[:MAX_DIARY],
        )
        return json_response({"saved": True})

    @guarded
    async def learn(self) -> Any:
        """Update the memory now."""
        payload = await request.json(default={})
        result = await self.plugin.learn(str(payload.get("chat") or ""))
        if result.get("error"):
            return error_response(result["error"])
        return json_response(result)

    @guarded
    async def tidy(self) -> Any:
        """Go through the memory now."""
        payload = await request.json(default={})
        result = await self.plugin.tidy(str(payload.get("chat") or ""), again=True)
        if result.get("error"):
            return error_response(result["error"])
        return json_response(result)

    # ---- pictures ----

    def _shape(self, part: dict[str, Any]) -> dict[str, Any]:
        """Which picture it is and how big, so the page can leave room for it."""
        key = part.get("key") or ""
        row = self.store.image(key) if key else None
        return {
            "key": key,
            "sticker": bool(part.get("sticker")),
            "size": self._size(row) if row is not None else None,
        }

    def _size(self, row: Any) -> tuple[int, int] | None:
        try:
            return self.plugin.captioner.files.size(row["key"], row["path"])
        except OSError:
            # A file the page cannot show either.
            return None

    @guarded
    async def images(self) -> Any:
        """A page of pictures with their descriptions."""
        items, total = self.store.list_images(
            query=self._text("q"), kind=self._text("kind"), page=self._number("page", 1)
        )
        for item in items:
            item.pop("path")
        return json_response({"items": items, "total": total})

    @guarded
    async def pictures(self) -> Any:
        """Small versions of some pictures, as data URLs by key."""
        found = {}
        for key in self._text("keys").split(",")[:MAX_PREVIEWS]:
            row = self.store.image(key)
            if row is None:
                continue
            try:
                data = await asyncio.to_thread(
                    self.plugin.captioner.files.preview,
                    key,
                    row["path"],
                    bool(row["sticker"]),
                )
            except (OSError, ValueError, EOFError) as error:
                logger.warning(f"Could not make a preview of {key[:8]}: {error}")
                continue
            if data:
                found[key] = data_url(data, ".webp")
        return json_response(found)

    @guarded
    async def faces(self) -> Any:
        """QQ's current pictures of some small faces, as data URLs by name."""
        names = self._text("names").split(",")[:MAX_FACES]
        found = await self.plugin.qq_pictures.faces(names)
        return json_response(
            {name: data_url(path.read_bytes(), ".webp") for name, path in found.items()}
        )

    @guarded
    async def thumb(self) -> Any:
        """One picture as it was sent, with its description."""
        row = self.store.image(self._text("key"))
        if row is None:
            return error_response("没有这张图", status_code=404)
        original = self.plugin.captioner.files.original(row["key"])
        if original is not None and original.stat().st_size > MAX_SHOWN:
            original = None
        path = original or Path(row["path"])
        data = await asyncio.to_thread(path.read_bytes) if path.is_file() else b""
        return json_response(
            {
                "picture": data_url(data, path.suffix) if data else "",
                "original": original is not None,
                "size": self._size(row),
                "bytes": len(data),
                "caption": row["caption"],
                "sticker": bool(row["sticker"]),
                "edited": row["edited"],
                "error": row["error"],
            }
        )

    @guarded
    async def save_image(self) -> Any:
        """Edit a description, or have the picture described again."""
        payload = await request.json(default={})
        key = str(payload.get("key") or "")
        if self.store.image(key) is None:
            return error_response("没有这张图", status_code=404)
        if payload.get("again"):
            task = self.plugin.captioner.request(key, force=True)
            if task is None:
                return error_response("原图已经清理掉了，只能手动改")
            await asyncio.wait([task], timeout=90)
        else:
            caption = str(payload.get("caption") or "").strip()[:400]
            if not caption:
                return error_response("描述不能为空")
            self.store.set_caption(key, caption, edited=BY_USER)
            self.store.set_sticker(key, bool(payload.get("sticker")))
        row = self.store.image(key)
        if row["error"]:
            return error_response(f"没看成：{row['error']}")
        return json_response(
            {
                "caption": row["caption"],
                "sticker": row["sticker"],
                "edited": row["edited"],
            }
        )

    # ---- settings ----

    async def _persona(self, chat: str) -> dict[str, Any] | None:
        """The AstrBot persona that answers in a chat."""
        persona = await self.plugin.persona_of(chat) if chat else None
        if not persona:
            return None
        return {
            "id": persona["name"],
            "text": persona["prompt"],
            "dialogs": len(persona.get("begin_dialogs") or []),
        }

    def _versions(self, key: str) -> list[dict[str, Any]]:
        return json.loads(self.store.get_meta(f"old:{key}", "[]"))

    def _keep_version(self, key: str, text: str) -> None:
        """Remember a text that is about to be replaced."""
        older = [item for item in self._versions(key) if item["text"] != text]
        kept = [{"ts": time.time(), "text": text}, *older][:MAX_VERSIONS]
        self.store.set_meta(f"old:{key}", json.dumps(kept, ensure_ascii=False))

    @guarded
    async def settings(self) -> Any:
        """Everything that can be changed, and what is built in."""
        chat = self._text("chat")
        persona, settings = await self._persona(chat), self.plugin.settings_of(chat)
        keys = list(prompts.BUILTIN)
        versions = {key: self._versions(key) for key in keys}
        if persona is not None:
            versions["persona"] = self._versions(f"persona:{persona['id']}")
        return json_response(
            {
                "schema": SCHEMA,
                "values": clean_config(self.plugin.config),
                "bot": settings.bot,
                "persona": persona,
                "builtin": await self.plugin.texts_of(chat, Settings()),
                "versions": versions,
                "fixed": {
                    "writing": writing_format(self.plugin.features()),
                    "gate": prompts.GATE_FORMAT.replace("{bot}", settings.bot),
                    "memory": prompts.MEMORY_FORMAT.format(
                        day="某天", limit=memory.MAX_FACTS
                    ),
                },
                "providers": [
                    {
                        "id": provider.meta().id,
                        "model": provider.get_model(),
                    }
                    for provider in self.plugin.context.get_all_providers()
                ],
            }
        )

    @guarded
    async def save_settings(self) -> Any:
        """Save without reloading the plugin."""
        payload = await request.json(default={})
        values = payload.get("values")
        if not isinstance(values, dict):
            return error_response("没有收到设置")
        before = clean_config(self.plugin.config)["prompts"]
        for group, spec in SCHEMA.items():
            submitted = values.get(group)
            if not isinstance(submitted, dict):
                continue
            current = dict(self.plugin.config.get(group) or {})
            for key, item in spec["items"].items():
                if key in submitted:
                    current[key] = clean_value(item, submitted[key])
            self.plugin.config[group] = current
        texts = self.plugin.config["prompts"]
        for key, builtin in prompts.BUILTIN.items():
            if texts.get(key) == builtin:
                # Later versions of the plugin may improve what was not changed.
                texts[key] = ""
            if before[key] and before[key] != texts.get(key):
                self._keep_version(key, before[key])
        self.plugin.config.save_config()
        if self.plugin.settings.report:
            self.plugin.prepare_drawing()
        return json_response({"values": clean_config(self.plugin.config)})

    @guarded
    async def save_persona(self) -> Any:
        """Change the persona's text in AstrBot and keep the previous one."""
        payload = await request.json(default={})
        persona = await self._persona(str(payload.get("chat") or ""))
        text = str(payload.get("text") or "").strip()
        if persona is None or persona["id"] != payload.get("id"):
            return error_response("这个聊天用的人格已经换了，刷新后再改。")
        if not text:
            return error_response("人格不能是空的。")
        if text != persona["text"]:
            self._keep_version(f"persona:{persona['id']}", persona["text"])
            await self.plugin.context.persona_manager.update_persona(
                persona["id"], system_prompt=text
            )
        return json_response({"saved": True})

    @guarded
    async def preview(self) -> Any:
        """Every prompt in full, for unsaved changes and the current chat."""
        payload = await request.json(default={})
        settings = Settings.read(payload.get("values") or self.plugin.config)
        chat = str(payload.get("chat") or "")
        bot = settings.names[0] if settings.names else self.plugin.settings_of(chat).bot
        texts = await self.plugin.texts_of(chat, settings)
        recent, whole = self.plugin._view(chat, 12), self.plugin._view(chat)
        if not recent.messages:
            return error_response("这个聊天还没有记录。")
        persona = await self._persona(chat)
        last = next(
            (m for m in reversed(whole.messages) if not m.is_self), whole.messages[-1]
        )
        reply = reply_prompt(
            whole,
            Decision(True, to=[last.no], source="called"),
            [last],
            features=self.plugin.features(chat),
            now=time.time(),
            attached=await self.plugin.attach(
                whole, [last], called=True, limit=settings.photos
            ),
            texts=texts,
            facts=settings.memory,
            diary=diary_text(self.store, chat, time.time()) if settings.memory else "",
        )
        gate = gate_prompt(
            recent,
            bot,
            level=settings.level,
            new_from=recent.messages[-min(3, len(recent.messages))].no,
            joined=0,
            texts=texts,
            report=settings.report,
        )
        learn = memory.memory_prompt(
            self.store, chat, recent, bot, day=day_key(time.time()), texts=texts
        )
        tidy = memory.tidy_prompt(
            self.store.members(chat),
            bot,
            day=day_key(time.time()),
            since=float(self.store.get_meta(f"tidied:{chat}", "0")),
            texts=texts,
        )
        text = str(payload.get("persona") or (persona or {}).get("text") or "")
        return json_response(
            {
                "reply": [
                    ["人格", text[: MAX_TEXT * 4]],
                    ["规则", reply.rules],
                    ["聊天记录", reply.log],
                    ["这次要它做什么", reply.now],
                ],
                "gate": [["判断规则", gate[0]], ["聊天和新消息", gate[1]]],
                "vision": [
                    ["总要求", prompts.VISION_SYSTEM],
                    ["QQ 说是表情包的", vision_prompt(True, False, bot, texts)],
                    ["其他图片", vision_prompt(False, False, bot, texts)],
                ],
                "memory": [
                    ["整理规则", learn.system],
                    ["材料", learn.prompt],
                    ["每天清理的规则", tidy.system],
                    ["清理的材料", tidy.prompt],
                ],
            }
        )

    @guarded
    async def mute(self) -> Any:
        """Silence the bot for a while, or let it speak again."""
        payload = await request.json(default={})
        chat = str(payload.get("chat") or "")
        minutes = min(max(int(payload.get("minutes") or 0), 0), 7 * 24 * 60)
        until = (
            (datetime.now() + timedelta(minutes=minutes)).timestamp() if minutes else 0
        )
        self.store.set_meta(f"mute:{chat}", str(until))
        return json_response({"muted": minutes * 60})
