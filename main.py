"""读空气: decide when a QQ bot speaks, and what it sees when it does.

Every message of a chat is stored, pictures as a one-line description. When
the chat pauses, a small model looks at the last few dozen messages and
decides whether to join in, at which message and with what in mind. Being
called always gets an answer. The reply itself is written by AstrBot's main
agent with the session's own model, persona and tools; this plugin only
replaces the conversation history with a plain chat log and says who is being
answered.

The parts that need no running bot live in ``core``; this file connects them
to AstrBot's hooks.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import itertools
import json
import random
import sys
import time
from collections.abc import AsyncIterator
from contextvars import ContextVar
from dataclasses import replace
from pathlib import Path
from typing import Any

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.message_components import At, Face, Image, Plain, Reply
from astrbot.api.provider import LLMResponse, ProviderRequest
from astrbot.api.star import Context, Star, StarTools, register
from astrbot.core import pip_installer
from astrbot.core.agent.message import TextPart
from astrbot.core.platform.agent_wakeup_event import AgentWakeupEvent
from astrbot.core.star.filter.command import CommandFilter
from astrbot.core.star.filter.command_group import CommandGroupFilter
from astrbot.core.utils.astrbot_path import get_astrbot_temp_path
from astrbot.core.utils.io import download_image_by_url
from astrbot.core.utils.plugin_scope import current_plugin_id
from mcp.types import CallToolResult, ImageContent, TextContent

from . import qq
from .claude import ClaudeSearches
from .core import forget, memory, prompts
from .core.context import (
    WINDOW_STEP,
    View,
    diary_text,
    gate_prompt,
    load_view,
    make_view,
    reply_prompt,
    target_images,
)
from .core.faces import FACE_IDS, reaction_label
from .core.fonts import Fonts
from .core.gate import is_trivial, just_spoke, parse_gate
from .core.looking import Answer, find_face, look_at
from .core.lookup import look_up
from .core.loop import ChatLoop, Held, Run, Timing
from .core.models import Attached, Decision, Fix, Message
from .core.models import Reply as ParsedReply
from .core.painter import DRAWN, ROOT, Painter, Picture
from .core.people import clean_name, identify, name_index
from .core.pictures import image_key, look_closely
from .core.qq_pictures import QQPictures
from .core.records import (
    lookups,
    note_text,
    only_record,
    tool_notes,
    without_record,
)
from .core.render import day_key, span_label, use_zone
from .core.reply import (
    SPLIT,
    Features,
    drop_parts,
    interrupted,
    limit_faces,
    parse_reply,
    split_quotes,
    take_apart,
    with_pictures,
    without_pictures,
)
from .core.report import MAX_PICTURES, NotUnderstood
from .core.segments import (
    forward_bodies,
    forward_items,
    parse_segments,
    voice_transcript,
)
from .core.settings import Settings
from .core.statistics import Statistics
from .core.store import BY_BOT, BY_USER, Store
from .core.vision import Captioner, can_see, clean_caption, vision_prompt
from .drawing import STYLES
from .painting import Paintings
from .panel import Panel

PLUGIN_NAME = "astrbot_plugin_read_the_room"
MESSAGE_KEY = "read_the_room_message"
SEEN_KEY = "read_the_room_seen"
NOTE_KEY = "read_the_room_note"
RUN_KEY = "read_the_room_run"
LOOKS_KEY = "read_the_room_looks"
CURRENT_RUN: ContextVar[Run | None] = ContextVar("read_the_room_run", default=None)
# Set while something is sent that only comes before the reply.
REMARK: ContextVar[bool] = ContextVar("read_the_room_remark", default=False)

# Messages shown to the model that decides whether to speak.
GATE_MESSAGES = 40
GATE_TIMEOUT = 45
VISION_TIMEOUT = 60
MEMORY_TIMEOUT = 180
# How long a decision or a reply waits for picture descriptions.
IMAGE_WAIT = 8
# The same when a merged forward full of pictures is being answered.
FORWARD_WAIT = 25
# Most pictures of one message that are described; more are only kept.
MAX_DESCRIBED = 20
# So often the model may look at a picture itself for one reply.
MAX_LOOKS = 4
# So many pictures about the chat go into one message with the words of a
# reply; more would fill the screen, so they are folded into a merged forward.
TOGETHER = 3
# Forwards inside forwards are opened this deep.
FORWARD_DEPTH = 3
# After a start, forwards of the last days that could not be opened are retried.
REOPEN_SECONDS = 3 * 86400
REOPEN_COUNT = 20
# Pokes at the same person within this time are counted, not listed.
POKE_SECONDS = 60
# The bot pokes the same person at most this often.
POKE_REST = 30
DOWNLOAD_TIMEOUT = 20
# The pause before another message, in seconds: as long as somebody would type.
TYPING_START, TYPING_CHAR, TYPING_MAX = 0.6, 0.08, 3.0
HISTORY_COUNT = 100
KEEP_DETAILS_SECONDS = 14 * 86400
KEEP_DECISIONS = 5000
# As much of a tool's arguments and answer is kept for the page.
MAX_ARGUMENT = 500
MAX_RESULT = 6000
MAX_IMAGE_BYTES = 500 * 1024 * 1024
MEMORY_OVERLAP = 20
LEARN_RETRY_SECONDS = 600
LEARN_ATTEMPTS = 3
# Tidied facts can be brought back on the page for this long.
KEEP_DROPPED_SECONDS = 30 * 86400
# Recalls of messages that are still being prepared, remembered this long.
EARLY_RECALL_SECONDS = 300
# Parts AstrBot adds to a request; the chat log already says all of it.
REDUNDANT_PARTS = (
    "<system_reminder>",
    "<Quoted Message>",
    "<image_caption>",
    "[Image Attachment",
    "[Image unavailable]",
)
# Error reports AstrBot would otherwise send into the group.
ERROR_TEXTS = (
    "Error occurred while processing agent request",
    "Error occurred during AI execution",
)
# Where AstrBot keeps its translated error, and the persona's own words for one.
ERROR_EXTRA = "_llm_error_message"
PERSONA_ERROR_EXTRA = "persona_custom_error_message"
# Set by AstrBot's /reset and /new.
RESET_EXTRA = "_clean_group_context_session"
# The type of a message in which another plugin hands over what the model said
# before a search of its own.
COMMENTARY = "commentary"
# Tools that are done at once, so nobody has to be told to wait.
SEND_TOOL = "send_message_to_user"
INSTANT_TOOLS = ("remember", "forget", "recall_message", SEND_TOOL)
# What a reply may send with that tool. Words are written: then they are split
# and paced like all others, and come before a search instead of replacing it.
SEND_PARAMETERS = {
    "type": "object",
    "properties": {
        "messages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": ["image", "record", "video", "file"],
                    },
                    "path": {"type": "string"},
                    "url": {"type": "string"},
                },
                "required": ["type"],
            },
        }
    },
    "required": ["messages"],
}
STICKER_TOOLS = ("search_meme", "send_meme")
REACTION_TOOLS = ("qq_react",)
POKE_TOOLS = ("qq_poke",)
# Ours knows people by the names in the log, and shows the picture itself.
AVATAR_TOOLS = ("qq_avatar",)
LOOK_TOOL = "look_at_picture"
REPORT_TOOL = "draw_report"
AVATAR_URL = "https://q1.qlogo.cn/g?b=qq&nk={uid}&s=640"
GROUP_AVATAR_URL = "https://p.qlogo.cn/gh/{group}/{group}/640/"
# AstrBot's own ways to answer in groups: a bare "@bot", and joining in by chance.
BUILTIN_STAR = "builtin_stars.astrbot.main"
BUILTIN_ANSWERS = ("handle_empty_mention", "on_message")


@register(
    PLUGIN_NAME,
    "happycola233",
    "让机器人像群友一样聊天：看懂上下文和图片，自己判断什么时候开口，记得自己说过什么",
    "1.11.0",
)
class ReadTheRoom(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        use_zone(context.get_config().get("timezone") or "")
        data = Path(StarTools.get_data_dir(PLUGIN_NAME))
        self.store = Store(data / "chat.db")
        self.captioner = Captioner(
            self.store, data / "images", self._describe, on_error=logger.warning
        )
        self.statistics = Statistics(self.store)
        self.qq_pictures = QQPictures(
            self.captioner.files.faces,
            data / "avatars",
            AVATAR_URL,
            GROUP_AVATAR_URL,
            on_error=logger.warning,
        )
        self.painter = Painter(
            self.store,
            self.statistics,
            self.captioner.files,
            self.qq_pictures,
            Fonts(data),
        )
        # What the pictures say that were drawn lately, by picture key.
        self.drawn: dict[str, str] = {}
        # Fetches what drawing needs, and what went wrong with that.
        self.preparing: asyncio.Task | None = None
        self.unprepared = ""
        self.recorder = qq.SendRecorder(self._record_sent)
        self.paintings = Paintings(self, CURRENT_RUN)
        self.sender = qq.SessionSender(self._unasked)
        self.claude = ClaudeSearches(
            wanted=lambda: CURRENT_RUN.get() is not None,
            on_searched=lambda found: self._note_searches(CURRENT_RUN.get(), found),
        )
        self.claude.attach()
        self.loops: dict[str, ChatLoop] = {}
        # Picture downloads by message ID.
        self.fetching: dict[int, asyncio.Task] = {}
        self.prepared: dict[str, asyncio.Task] = {}
        self.learning: set[str] = set()
        # Failed rounds of remembering in a row, and the time of the last one.
        self.learn_failures: dict[str, tuple[int, float]] = {}
        # Messages withdrawn before they were stored, by chat and message ID.
        self.early_recalls: dict[tuple[str, str], tuple[float, str]] = {}
        self.tasks: set[asyncio.Task] = set()
        # Open pages end their connection when the plugin goes.
        self.closing = False
        # When somebody was last poked, by chat and QQ number.
        self.poked: dict[tuple[str, str], float] = {}
        self.panel = Panel(self, context, PLUGIN_NAME)
        for platform in context.platform_manager.platform_insts:
            self._watch(platform)

    async def initialize(self):
        """Get ready to draw."""
        if self.settings.report:
            self.prepare_drawing()

    def prepare_drawing(self) -> None:
        """Fetch what drawing needs, as far as it is not there."""
        if self.missing and not self.being_prepared:
            self.preparing = self._spawn(self._prepare_drawing())

    async def _prepare_drawing(self) -> None:
        """AstrBot installs the renderer together with the plugin.

        But it is gone after an update of AstrBot's container.
        """
        self.unprepared, painter = "", self.painter
        try:
            if not painter.installed:
                requirements = str(ROOT / "requirements.txt")
                await pip_installer.install(requirements_path=requirements)
                if not painter.installed:
                    raise RuntimeError("装了，但是找不到")
            if not painter.fonts.ready:
                await painter.fonts.fetch()
        except Exception as error:
            logger.warning(f"Could not fetch what drawing needs: {error}")
            what = "字体没下载成" if painter.installed else "画图的组件没装上"
            self.unprepared = f"{what}。{error}"

    @property
    def being_prepared(self) -> bool:
        """Whether what drawing needs is just being fetched."""
        return self.preparing is not None and not self.preparing.done()

    @property
    def missing(self) -> str:
        """Why pictures cannot be drawn; empty if they can."""
        painter = self.painter
        if painter.installed and painter.fonts.ready:
            return ""
        if not self.being_prepared:
            return self.unprepared or "画图要用的东西还没下载。"
        if not painter.installed:
            return "还在装画图的组件。"
        return f"还在下载字体，已经 {painter.fonts.percent}%。"

    async def terminate(self):
        """Stop background work and put the QQ connection back as it was."""
        self.closing = True
        for chat, loop in self.loops.items():
            self._note_missed(chat, await loop.close())
        self.recorder.detach()
        self.sender.detach()
        self.claude.detach()
        work = [*self.tasks, *self.fetching.values()]
        for task in work:
            task.cancel()
        await asyncio.gather(*work, return_exceptions=True)
        await self.captioner.close()
        self.store.close()

    @filter.on_platform_loaded()
    async def watch_platforms(self):
        """Record sends from the start, not only after the first message."""
        for platform in self.context.platform_manager.platform_insts:
            self._watch(platform)

    def _watch(self, platform: Any) -> None:
        meta = platform.meta()
        if meta.name == "aiocqhttp" and hasattr(platform, "bot"):
            self.recorder.attach(platform.bot, meta.id)
            self.sender.attach(platform)

    @property
    def settings(self) -> Settings:
        """The current settings; changes on the page apply at once."""
        return Settings.read(self.config)

    def settings_of(self, chat: str) -> Settings:
        """The settings with the bot's name in a chat.

        Unless the user chose names, it goes by what QQ shows there.
        """
        settings = self.settings
        if not settings.names:
            settings.names = json.loads(self.store.get_meta(f"self:{chat}", "[]"))
        return settings

    async def persona_of(self, chat: str) -> dict[str, Any] | None:
        """The AstrBot persona that answers in a chat."""
        _, persona, _ = await self.context.persona_manager.resolve_selected_persona(
            umo=chat, platform_name="aiocqhttp"
        )
        return persona

    async def texts_of(self, chat: str, settings: Settings) -> dict[str, str]:
        """The editable texts for a chat.

        Unless the user wrote something else, the deciding model learns what
        the bot is like from its persona.
        """
        texts = dict(settings.texts)
        if texts["brief"] == prompts.BUILTIN["brief"]:
            persona = await self.persona_of(chat)
            if persona and persona["prompt"].strip():
                texts["brief"] = prompts.brief_from(persona["prompt"])
        return texts

    def _spawn(self, coro: Any) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    # ---- incoming messages ----

    @filter.event_message_type(filter.EventMessageType.ALL, priority=sys.maxsize)
    async def take_over(self, event: AstrMessageEvent):
        """Make sure nobody else answers for the bot or hides a message from it.

        AstrBot's built-in handlers would reply without the chat log, and the
        one for a bare "@bot" swallows the next message. They run right after
        this one, so they can still be taken off the list.

        A plugin that runs before ``remember`` may keep a message to itself,
        such as one that answers video links. That message is stored anyway,
        marked as taken care of, and never reaches ``decide``.

        Args:
            event: Any event.
        """
        if qq.raw_event(event) is None or not self.in_scope(self.chat_of(event)):
            return
        handlers = event.get_extra("activated_handlers") or []
        handlers[:] = [
            handler
            for handler in handlers
            if handler.handler_name not in BUILTIN_ANSWERS
            or not handler.handler_module_path.endswith(BUILTIN_STAR)
        ]
        stop = event.stop_event

        def stop_and_remember() -> None:
            stop()
            if event.get_extra(SEEN_KEY):
                return
            running = current_plugin_id.get()
            name = next(
                (
                    f"「{star.display_name or star.name}」"
                    for star in self.context.get_all_stars()
                    if star.plugin_id == running
                ),
                "别的插件",
            )
            event.set_extra(NOTE_KEY, f"已由{name}处理，不用回")
            self._spawn(self.remember(event))

        event.stop_event = stop_and_remember

    @filter.event_message_type(filter.EventMessageType.ALL, priority=50)
    async def remember(self, event: AstrMessageEvent):
        """Store every message before anything is decided about it.

        AstrBot has turned voice messages into text by now. Its own answer to
        the message is switched off here; ``decide`` switches it back on for
        the one event that carries a reply.

        Args:
            event: Any event of the QQ platform.
        """
        raw = qq.raw_event(event)
        if raw is None or event.get_extra(SEEN_KEY):
            return
        event.set_extra(SEEN_KEY, True)
        chat = self.chat_of(event)
        if not self.in_scope(chat):
            return
        self.recorder.attach(event.bot, event.get_platform_id())
        if raw["post_type"] != "message":
            poke = await self._note_notice(chat, raw, event.bot)
            if poke is not None and not poke.hidden and self.settings.pokes:
                event.set_extra(MESSAGE_KEY, poke)
            return
        uid, self_id = str(event.get_sender_id()), str(event.get_self_id())
        if uid == self_id:
            return
        is_command = any(
            isinstance(item, (CommandFilter, CommandGroupFilter))
            for handler in event.get_extra("activated_handlers") or []
            for item in handler.event_filters
        )
        if not is_command:
            event.should_call_llm(True)
        await self._prepare(chat, event)
        settings = self.settings_of(chat)
        group = getattr(event.message_obj, "group", None)
        self._name_chat(chat, getattr(group, "group_name", "") or "", event)
        plains = [c.text for c in event.get_messages() if isinstance(c, Plain)]
        parts, reply_to = parse_segments(
            raw.get("message"),
            names={
                str(c.qq): c.name or ""
                for c in event.get_messages()
                if isinstance(c, At)
            },
            voice_text=voice_transcript(plains),
            forward_texts=forward_bodies(plains),
        )
        qq.mark_self(parts, self_id)
        if reply_to:
            self._remember_quoted(chat, event, reply_to, settings)
        message = Message(
            chat=chat,
            uid=uid,
            name=event.get_sender_name() or uid,
            ts=float(raw.get("time") or time.time()),
            parts=parts,
            mid=str(event.message_obj.message_id),
            reply_to=reply_to,
            hidden=uid in settings.ignore,
            note=event.get_extra(NOTE_KEY) or "",
        )
        self.store.note_role(chat, uid, (raw.get("sender") or {}).get("role") or "")
        if not self.store.add(message):
            return
        self._fetch_images(message, event.bot)
        early = self.early_recalls.pop((chat, message.mid), None)
        if early is not None:
            # Taken back while a voice or forward was still being read.
            self.store.recall(chat, message.mid, by=early[1], ts=early[0])
        if early is not None or message.hidden:
            return
        self._maybe_learn(chat)
        self._check_mute(chat, message, settings)
        if not is_command:
            event.set_extra(MESSAGE_KEY, message)

    @filter.event_message_type(filter.EventMessageType.ALL, priority=-1000)
    async def decide(self, event: AstrMessageEvent):
        """Hold the event until it is clear whether it carries a reply.

        Runs after every other plugin, so none of them has to wait.

        Args:
            event: An event whose message was stored by ``remember``.
        """
        message: Message | None = event.get_extra(MESSAGE_KEY)
        if message is None or event.get_result():
            return
        called, named = self.call_of(message)
        if event._has_send_oper and not called:
            # Another plugin already reacted, for example to a link.
            return
        if self.muted_until(message.chat) > time.time():
            return
        stored = self.store.by_no(message.chat, message.no)
        if stored is None or stored.recalled:
            return
        held = Held(
            message,
            called=called,
            future=asyncio.get_running_loop().create_future(),
            payload=event,
            named=named,
            rank=int(event.is_admin()),
        )
        self.loop_of(message.chat).submit(held)
        try:
            run: Run | None = await held.future
        except asyncio.CancelledError:
            # AstrBot is going down.
            if called:
                self._note_missed(message.chat, [message])
            if not held.future.cancel() and (run := held.future.result()) is not None:
                run.done.set()
            raise
        if run is None:
            return
        # The task running this handler is the event's whole pipeline, so its
        # end is the end of the reply, whatever goes wrong in between.
        task = asyncio.current_task()
        if task is not None:
            task.add_done_callback(
                lambda done: self._finish(run, event, cut=done.cancelled())
            )
            run.stop = task.cancel
        if run.cancelled:
            return
        CURRENT_RUN.set(run)
        event.set_extra(RUN_KEY, run)
        self._guard_sends(event, run)
        event.should_call_llm(False)
        event.is_at_or_wake_command = True
        event._has_send_oper = False
        # A reply is checked as a whole before it goes out, and what the model
        # was thinking is for the page, not for the group.
        event.set_extra("enable_streaming", False)
        event.set_extra("enable_reasoning", False)
        # A ready request keeps AstrBot from downloading and describing the
        # attachments again; fill_request completes it. Without a conversation
        # AstrBot would leave out the persona and all tools.
        event.set_extra(
            "provider_request",
            ProviderRequest(
                prompt="（见聊天记录）", conversation=await self._conversation(event)
            ),
        )

    async def _conversation(self, event: AstrMessageEvent) -> Any:
        """The AstrBot conversation a reply belongs to."""
        manager, origin = self.context.conversation_manager, event.unified_msg_origin
        current = await manager.get_curr_conversation_id(origin)
        if not current:
            current = await manager.new_conversation(origin, event.get_platform_id())
        return await manager.get_conversation(
            origin, current, create_if_not_exists=True
        )

    def chat_of(self, event: AstrMessageEvent) -> str:
        """Chat ID of an event."""
        platform = event.get_platform_id()
        group = event.get_group_id()
        if group:
            return qq.group_chat(platform, group)
        return qq.private_chat(platform, event.get_session_id())

    def in_scope(self, chat: str) -> bool:
        """Whether the plugin runs a chat."""
        settings = self.settings
        _, kind, target = chat.split(":", 2)
        if kind == "GroupMessage":
            return not settings.groups or target in settings.groups
        return settings.private and target not in settings.ignore

    def joins(self, chat: str) -> bool:
        """Whether it takes part in a chat, or only answers when it is called.

        In groups nobody chose it only answers. That it joins in everywhere,
        and reads everything with models that cost money, would be a surprise
        right after the installation.
        """
        _, kind, target = chat.split(":", 2)
        return kind != "GroupMessage" or target in self.settings.groups

    def call_of(self, message: Message) -> tuple[bool, bool]:
        """Whether a message addresses the bot, and whether only by its name.

        A mention, a quote and everything in private must be answered. A name
        may just be somebody talking about the bot.
        """
        if message.has("poke"):
            # That may also be answered with a poke, or not at all.
            return False, False
        if ":FriendMessage:" in message.chat:
            return True, False
        if any(part.get("self") for part in message.parts):
            return True, False
        if message.reply_to:
            quoted = self.store.by_mid(message.chat, message.reply_to)
            if quoted is not None and quoted.is_self:
                return True, False
        said = message.text() + "".join(
            str(part.get("text") or "")
            for part in message.parts
            if part["t"] == "voice"
        )
        named = any(name in said for name in self.settings_of(message.chat).names)
        return named, named

    def _name_chat(self, chat: str, name: str, event: AstrMessageEvent) -> None:
        name = name or (event.get_sender_name() if event.is_private_chat() else "")
        if name and self.store.get_meta(f"name:{chat}") != name:
            self.store.set_meta(f"name:{chat}", name)

    async def _note_notice(
        self, chat: str, raw: dict[str, Any], bot: Any
    ) -> Message | None:
        """Store what a notice says.

        Returns:
            A poke the bot has to think about, if it was one.
        """
        kind = raw.get("notice_type")
        if kind in ("group_recall", "friend_recall"):
            self._note_recall(chat, raw)
        elif kind == "group_msg_emoji_like":
            self._note_reactions(chat, raw)
        elif raw.get("sub_type") == "poke":
            return await self._note_poke(chat, raw, bot)
        return None

    async def _note_poke(
        self, chat: str, raw: dict[str, Any], bot: Any
    ) -> Message | None:
        """Remember who poked whom, also when the bot did it.

        Returns:
            The poke when it was meant for the bot. One that only adds to the
            count of an earlier one is not reported again.
        """
        me = str(raw.get("self_id") or "")
        names = {member["uid"]: member["name"] for member in self.store.members(chat)}
        uid, poke = qq.poke_part(raw, names)
        for one in {uid, poke["uid"]} - {me, *names}:
            # Someone who never wrote anything here.
            names[one] = await qq.nickname(bot, raw.get("group_id"), one)
        uid, poke = qq.poke_part(raw, names)
        by_bot = uid == me
        message = Message(
            chat=chat,
            uid="" if by_bot else uid,
            name=self.settings_of(chat).bot if by_bot else names[uid],
            ts=float(raw.get("time") or time.time()),
            parts=[poke],
            is_self=by_bot,
            hidden=uid in self.settings.ignore,
        )
        last = next(iter(self.store.window(chat, limit=1, everything=True)), None)
        if (
            last is not None
            and (last.uid, last.is_self) == (message.uid, message.is_self)
            and message.ts - last.ts < POKE_SECONDS
            and last.has("poke")
            and {**last.parts[0], "count": 1} == poke
        ):
            last.parts[0]["count"] += 1
            self.store.save_parts(last)
            return None
        self.store.add(message)
        return message if poke["self"] and not by_bot else None

    def _note_reactions(self, chat: str, raw: dict[str, Any]) -> None:
        """Remember who put what below a message, also when the bot did it."""
        uid = str(raw.get("user_id") or "0")
        if uid in self.settings.ignore:
            return
        who = "" if uid == str(raw.get("self_id")) else uid
        for like in raw.get("likes") or []:
            code = str(like.get("emoji_id") or "")
            if code.isdecimal():
                self.store.react(
                    chat,
                    str(raw.get("message_id") or ""),
                    who,
                    code,
                    on=raw.get("sub_type") != "remove",
                )

    def _note_recall(self, chat: str, raw: dict[str, Any]) -> None:
        """Mark a withdrawn message, and stop whatever was about to answer it."""
        mid, now = str(raw.get("message_id") or ""), time.time()
        author, operator = (
            str(raw.get("user_id") or ""),
            str(raw.get("operator_id") or ""),
        )
        by = operator if operator != author else ""
        message = self.store.recall(chat, mid, by=by)
        if message is not None:
            if chat in self.loops:
                self.loops[chat].withdraw(message.id)
            return
        self.early_recalls = {
            key: value
            for key, value in self.early_recalls.items()
            if now - value[0] < EARLY_RECALL_SECONDS
        }
        self.early_recalls[chat, mid] = (now, by)

    def _remember_quoted(
        self, chat: str, event: AstrMessageEvent, mid: str, settings: Settings
    ) -> None:
        """Store a quoted message from before the plugin saw this chat."""
        if self.store.by_mid(chat, mid):
            return
        quote = next((c for c in event.get_messages() if isinstance(c, Reply)), None)
        uid = str(quote.sender_id or "") if quote is not None else ""
        if quote is None or not quote.chain or uid in settings.ignore:
            return
        parts: list[dict[str, Any]] = []
        for comp in quote.chain:
            if isinstance(comp, Plain):
                parts.append({"t": "text", "text": comp.text})
            elif isinstance(comp, At):
                parts.append({"t": "at", "uid": str(comp.qq), "name": comp.name or ""})
            elif comp.type == "Image":
                parts.append(
                    {
                        "t": "image",
                        "key": "",
                        "sticker": False,
                        "hint": "",
                        "url": comp.url or comp.file or "",
                    }
                )
        if not parts:
            return
        message = Message(
            chat=chat,
            uid=uid,
            name=quote.sender_nickname or uid,
            ts=float(quote.time or time.time() - 1),
            parts=parts,
            mid=mid,
            is_self=uid == str(event.get_self_id()),
        )
        if self.store.add(message):
            self._fetch_images(message)

    def _prepare(self, chat: str, event: AstrMessageEvent) -> asyncio.Task:
        """Catch up with a chat, once after every start."""
        if chat not in self.prepared:
            self.prepared[chat] = self._spawn(self._catch_up(chat, event))
        return self.prepared[chat]

    async def _catch_up(self, chat: str, event: AstrMessageEvent) -> None:
        self.store.set_meta(f"me:{chat}", str(event.get_self_id()))
        since = time.time() - REOPEN_SECONDS
        for message in self.store.closed_forwards(chat, since, REOPEN_COUNT):
            self._fetch_images(message, event.bot)
        await self._fetch_own_name(chat, event)
        await self._fetch_history(chat, event)

    async def _fetch_own_name(self, chat: str, event: AstrMessageEvent) -> None:
        """Ask QQ what the bot is called in a chat."""
        if event.is_private_chat():
            question = event.bot.call_action("get_login_info")
        else:
            question = event.bot.call_action(
                "get_group_member_info",
                group_id=int(event.get_group_id()),
                user_id=int(event.get_self_id()),
            )
        try:
            info = await asyncio.wait_for(question, DOWNLOAD_TIMEOUT)
        except Exception as error:
            logger.warning(f"Could not ask for the bot's name in {chat}: {error}")
            return
        shown = [str((info or {}).get(key) or "") for key in ("card", "nickname")]
        # A single character would turn up in messages that mean something else.
        names = [name for raw in shown if raw and len(name := clean_name(raw)) > 1]
        if names:
            names = list(dict.fromkeys(names))
            self.store.set_meta(f"self:{chat}", json.dumps(names, ensure_ascii=False))

    async def _fetch_history(self, chat: str, event: AstrMessageEvent) -> None:
        if event.is_private_chat():
            return
        self_id = str(event.get_self_id())
        try:
            data = await asyncio.wait_for(
                event.bot.call_action(
                    "get_group_msg_history",
                    group_id=int(event.get_group_id()),
                    count=HISTORY_COUNT,
                ),
                DOWNLOAD_TIMEOUT,
            )
        except Exception as error:
            logger.warning(f"Could not fetch the history of {chat}: {error}")
            return
        items = data.get("messages") if isinstance(data, dict) else None
        ignored, added = self.settings.ignore, 0
        last = next(iter(self.store.window(chat, limit=1, everything=True)), None)
        missed: list[Message] = []
        for item in items or []:
            sender = item.get("sender") or {}
            uid = str(item.get("user_id") or sender.get("user_id") or "")
            mid = str(item.get("message_id") or "")
            # The message being handled right now is stored with its details.
            if not mid or mid == str(event.message_obj.message_id):
                continue
            parts, reply_to = parse_segments(item.get("message"))
            qq.mark_self(parts, self_id)
            message = Message(
                chat=chat,
                uid=uid,
                name=sender.get("card") or sender.get("nickname") or uid,
                ts=float(item.get("time") or 0),
                parts=parts,
                mid=mid,
                reply_to=reply_to,
                is_self=uid == self_id,
                hidden=uid in ignored,
            )
            self.store.note_role(chat, uid, sender.get("role") or "")
            if parts and not self.store.resembles(message) and self.store.add(message):
                added += 1
                self._fetch_images(message, event.bot)
                if message.is_self:
                    # Something else spoke for the bot, so it was not away.
                    missed = []
                elif (
                    last is not None
                    and message.ts > last.ts
                    and not message.hidden
                    and self.call_of(message)[0]
                ):
                    missed.append(message)
        self.store.set_note(
            missed, prompts.OFFLINE.format(bot=self.settings_of(chat).bot)
        )
        logger.info(f"Fetched {added} earlier messages of {chat}")

    # ---- pictures ----

    def _fetch_images(self, message: Message, bot: Any = None) -> None:
        """Get what a message only refers to: pictures and merged forwards.

        Args:
            message: The stored message.
            bot: The QQ connection, needed to open merged forwards.
        """
        forwarded = bot is not None and message.has("forward")
        if not forwarded and not any(part.get("url") for part in message.images()):
            return
        task = asyncio.create_task(self._download(message, bot))
        self.fetching[message.id] = task
        task.add_done_callback(lambda _: self.fetching.pop(message.id, None))

    async def _download(self, message: Message, bot: Any) -> None:
        if bot is not None and await self._open_forwards(message, bot):
            # The words can be read while the pictures are still on their way.
            self.store.save_parts(message)
        at_once = asyncio.Semaphore(4)
        looks = self.joins(message.chat) and not message.hidden

        async def keep(part: dict[str, Any], look: bool) -> None:
            url = part.pop("url", "")
            part.pop("file", None)
            if not url:
                return
            path = ""
            try:
                async with at_once:
                    path = await asyncio.wait_for(
                        download_image_by_url(url), DOWNLOAD_TIMEOUT
                    )
                data = await asyncio.to_thread(Path(path).read_bytes)
                part["key"] = await self.captioner.add(
                    data,
                    sticker=bool(part.get("sticker")),
                    ts=message.ts,
                    look=look,
                )
            except Exception as error:
                logger.warning(f"Could not read a picture of #{message.no}: {error}")
            finally:
                if path:
                    Path(path).unlink(missing_ok=True)

        await asyncio.gather(
            *(
                # In a group nobody chose it looks when it is called.
                keep(part, looks and index < MAX_DESCRIBED)
                for index, part in enumerate(message.images())
            )
        )
        self.store.save_parts(message)

    async def _open_forwards(self, message: Message, bot: Any) -> bool:
        """Fetch the messages inside merged forwards, and forwards in those.

        Args:
            message: The message; its parts are filled in.
            bot: The QQ connection.

        Returns:
            Whether anything was added.
        """
        opened = False

        async def fill(parts: list[dict[str, Any]], depth: int) -> None:
            nonlocal opened
            for part in parts:
                if part.get("t") != "forward":
                    continue
                if "items" not in part:
                    # One stored without its ID can be asked for by its message.
                    asked = (
                        {"id": part["id"]}
                        if part.get("id")
                        else {"message_id": message.mid}
                    )
                    if depth > 1 and "id" not in asked:
                        continue
                    try:
                        data = await asyncio.wait_for(
                            bot.call_action("get_forward_msg", **asked),
                            DOWNLOAD_TIMEOUT,
                        )
                    except Exception as error:
                        logger.warning(f"Could not open #{message.no}: {error}")
                        continue
                    data = data if isinstance(data, dict) else {}
                    nodes = data.get("messages") or data.get("message")
                    items = forward_items(nodes)
                    if not items:
                        continue
                    part["private"] = nodes[0].get("message_type") == "private"
                    for done in ("id", "text"):
                        part.pop(done, None)
                    part["items"] = items
                    opened = True
                if depth < FORWARD_DEPTH:
                    for item in part["items"]:
                        await fill(item["parts"], depth + 1)

        await fill(message.parts, 1)
        me = self.store.get_meta(f"me:{message.chat}")
        shown = json.loads(self.store.get_meta(f"self:{message.chat}", "[]"))
        names = [*self.settings.names, *shown]
        bot_itself = {"uid": me, "name": None, "names": names}
        members = [*self.store.members(message.chat), bot_itself]
        for part in message.parts:
            identify(part.get("items") or [], members)
        qq.mark_forwarded(message.parts, me)
        return opened

    async def _images_ready(
        self, messages: list[Message], timeout: float = IMAGE_WAIT
    ) -> None:
        """Wait a moment for the descriptions of some messages' pictures."""
        deadline = time.monotonic() + timeout
        downloads = [self.fetching[m.id] for m in messages if m.id in self.fetching]
        if downloads:
            await asyncio.wait(downloads, timeout=timeout)
        fresh = [self.store.by_no(m.chat, m.no) or m for m in messages]
        keys = [
            part["key"]
            for message in fresh
            for part in message.images()[:MAX_DESCRIBED]
            if part.get("key")
        ]
        await self.captioner.wait(keys, max(0.1, deadline - time.monotonic()))

    async def _describe(self, key: str, path: Path, sticker: bool) -> str:
        model = self.provider_id(self.settings.vision_model)
        if not can_see(self.context.get_provider_by_id(model)):
            raise RuntimeError(f"「{model}」看不了图")
        files, pieces = await asyncio.to_thread(
            self.captioner.files.for_models, key, path
        )
        text, _, _ = await self._ask(
            "vision",
            self.settings.vision_model,
            system=prompts.VISION_SYSTEM,
            prompt=vision_prompt(
                sticker,
                path.stem.endswith("-a"),
                self.settings.bot,
                self.settings.texts,
                shown=len(files),
                pieces=pieces,
            ),
            images=[str(file) for file in files],
            timeout=VISION_TIMEOUT,
        )
        return text

    async def attach(
        self, view: View, targets: list[Message], *, called: bool, limit: int
    ) -> list[Attached]:
        """The pictures that go along with a reply, with their files."""
        wanted = target_images(view, targets, limit, called=called)
        return await asyncio.to_thread(self.captioner.attach, wanted)

    # ---- small model calls ----

    def provider_id(self, configured: str, chat: str = "") -> str:
        """The model to use: the configured one, or the chat's own."""
        if configured:
            return configured
        provider = self.context.get_using_provider(chat or None)
        if provider is None:
            raise RuntimeError("没有可用的对话模型")
        return provider.meta().id

    async def _ask(
        self,
        purpose: str,
        provider_id: str,
        *,
        system: str,
        prompt: str,
        timeout: float,
        images: list[str] | None = None,
        chat: str = "",
    ) -> tuple[str, dict[str, Any], str]:
        """One plain model call, counted under its purpose.

        Returns:
            The text, the call's duration and tokens, and what the model was
            thinking, when its provider tells.

        Raises:
            RuntimeError: The model answered with an error.
        """
        started = time.monotonic()
        response = await asyncio.wait_for(
            self.context.llm_generate(
                chat_provider_id=self.provider_id(provider_id, chat),
                system_prompt=system,
                prompt=prompt,
                image_urls=images or [],
            ),
            timeout,
        )
        if response.role == "err":
            raise RuntimeError(response.completion_text or "模型返回了错误")
        stats = {"seconds": round(time.monotonic() - started, 1), **tokens(response)}
        self._count(purpose, stats)
        return response.completion_text or "", stats, response.reasoning_content or ""

    def _count(self, purpose: str, stats: dict[str, Any]) -> None:
        self.store.add_usage(
            day_key(time.time()),
            purpose,
            {key: stats.get(key, 0) for key in ("input", "cached", "output")},
        )

    # ---- deciding ----

    def _view(self, chat: str, limit: int = 0) -> View:
        """What the models may see of a chat.

        Args:
            chat: Chat ID.
            limit: Most messages; the configured number when left out.
        """
        settings = self.settings_of(chat)
        return load_view(
            self.store,
            chat,
            settings.bot,
            limit=limit or settings.max_messages,
            since=time.time() - settings.max_hours * 3600,
            step=1 if limit else WINDOW_STEP,
            after_id=self.start_of(chat),
        )

    def start_of(self, chat: str) -> int:
        """ID of the last message the bot was told to forget, or 0."""
        return int(self.store.get_meta(f"start:{chat}", "0"))

    def forget(self, chat: str, undo: bool = False) -> None:
        """Hide everything said so far from the models; nothing is deleted."""
        start = 0 if undo else self.store.newest_id(chat)
        self.store.set_meta(f"start:{chat}", str(start))

    def loop_of(self, chat: str) -> ChatLoop:
        """The queue of a chat."""
        if chat not in self.loops:
            self.loops[chat] = ChatLoop(
                chat,
                self._judge,
                self._timing,
                on_decision=self._log_decision,
                on_error=lambda error: logger.error(
                    f"[{chat}] {type(error).__name__}: {error}", exc_info=error
                ),
            )
        return self.loops[chat]

    def _timing(self) -> Timing:
        settings = self.settings
        return Timing(
            called_wait=settings.called_wait,
            called_max=settings.called_wait * 3 + 1,
            follow_wait=settings.called_wait + 1,
            quiet_wait=settings.quiet_wait,
            quiet_max=settings.quiet_wait * 4,
            max_redo=int(settings.redo),
        )

    def muted_until(self, chat: str) -> float:
        """When the bot may speak again in a chat."""
        return float(self.store.get_meta(f"mute:{chat}", "0"))

    def _check_mute(self, chat: str, message: Message, settings: Settings) -> None:
        text = message.text()
        if settings.heard(settings.mute_off, text):
            self.store.set_meta(f"mute:{chat}", "0")
        elif settings.heard(settings.mute_on, text):
            until = time.time() + settings.mute_minutes * 60
            self.store.set_meta(f"mute:{chat}", str(until))

    async def _judge(self, chat: str, batch: list[Held]) -> Decision:
        """Ask the small model whether to join in."""
        if not self.joins(chat):
            return Decision(False, source="off")
        settings = self.settings_of(chat)
        new = [held.message for held in batch]
        await self._images_ready(new)
        view = self._view(chat, GATE_MESSAGES)
        numbers = {message.no for message in new}
        first = next((m.no for m in view.messages if m.no in numbers), new[0].no)
        pokes = {message.no for message in new if message.has("poke")}
        if is_trivial(new) and not pokes and not just_spoke(view.messages, first):
            return Decision(False, reason="只有图、链接或语气词", source="skip")
        system, prompt = gate_prompt(
            view,
            settings.bot,
            level=settings.level,
            new_from=first,
            joined=self.store.replies_since(chat, time.time() - 3600, "gate"),
            texts=await self.texts_of(chat, settings),
            poked=bool(pokes),
            report=settings.report and not self.missing,
        )
        data: dict[str, Any] = {"system": system, "log": prompt}
        try:
            text, stats, thinking = await self._ask(
                "gate",
                settings.gate_model,
                system=system,
                prompt=prompt,
                timeout=GATE_TIMEOUT,
                chat=chat,
            )
        except Exception as error:
            logger.warning(f"[{chat}] Deciding failed, staying quiet: {error}")
            return Decision(False, error=f"判断模型出错：{error}", data=data)
        decision = parse_gate(text, numbers, pokes)
        decision.data = {**data, "raw": text, "thinking": thinking, "stats": stats}
        return decision

    def _log_decision(self, chat: str, batch: list[Held], decision: Decision) -> None:
        if decision.source == "off":
            return
        stats = {
            f"gate_{key}": value
            for key, value in decision.data.pop("stats", {}).items()
        }
        stats["seen"] = [held.message.no for held in batch]
        if decision.optional:
            stats["named"] = True
        if decision.reply:
            state = "writing"
        elif decision.poke:
            state = "poked"
            back = next(held for held in batch if held.message.no == decision.poke)
            self._spawn(self._poke(chat, back.payload.bot, back.message.uid))
        elif decision.source == "skip":
            state = "skip"
        else:
            state = "error" if decision.error else "quiet"
        decision.log = self.store.add_decision(
            chat,
            source=decision.source,
            reply=decision.reply,
            state=state,
            targets=decision.to
            or ([decision.poke] if decision.poke else [])
            or [held.message.no for held in batch][-3:],
            point=decision.point,
            reason=decision.error or decision.reason,
            stats=stats,
            detail={"gate": decision.data} if decision.data else {},
        )
        if decision.log % 50 == 0:
            self.store.trim_decisions(
                time.time() - KEEP_DETAILS_SECONDS, KEEP_DECISIONS
            )

    # ---- replying ----

    def _can_see(self, chat: str) -> bool:
        """Whether the model that replies in a chat takes pictures."""
        return can_see(self.context.get_using_provider(chat or None))

    def features(self, chat: str = "") -> Features:
        """What can be used in replies right now."""
        settings = self.settings
        return Features(
            remark=settings.remark,
            face=settings.faces,
            sticker=settings.stickers > 0
            and self._star("astrbot_plugin_stealer") is not None,
            # QQ has no reactions in private chats.
            react=settings.reactions and ":FriendMessage:" not in chat,
            poke=settings.pokes,
            look=settings.look and self._can_see(chat),
        )

    async def _poke(self, chat: str, bot: Any, uid: str) -> bool:
        """Poke somebody, unless that just happened.

        Returns:
            Whether QQ took it.
        """
        now = time.monotonic()
        if now - self.poked.get((chat, uid), -POKE_REST) < POKE_REST:
            return False
        self.poked[chat, uid] = now
        try:
            await qq.poke(bot, chat, uid)
        except Exception as error:
            logger.warning(f"[{chat}] Could not poke: {error}")
            return False
        return True

    def _star(self, name: str) -> Any:
        """A running plugin's instance, or None."""
        star = self.context.get_registered_star(name)
        return star.star_cls if star is not None and star.activated else None

    @filter.on_llm_request(priority=50)
    async def fill_request(self, event: AstrMessageEvent, req: ProviderRequest):
        """Replace AstrBot's conversation with the chat log.

        Args:
            event: The event that carries the reply, or a scheduled task.
            req: The request AstrBot prepared, with persona and tools.
        """
        run: Run | None = event.get_extra(RUN_KEY)
        try:
            if run is not None:
                await self._fill(run, req)
            elif isinstance(event, AgentWakeupEvent):
                await self._fill_wakeup(event, req)
        except Exception as error:
            logger.error(f"Could not build the request: {error}", exc_info=True)
            if run is not None:
                run.data.update(state="error", error=f"拼请求时出错：{error}")
                event.stop_event()

    async def _fill(self, run: Run, req: ProviderRequest) -> None:
        settings, features = self.settings, self.features(run.chat)
        ids = {target.no for target in run.targets}
        quoted = [
            found
            for target in run.targets
            if target.reply_to
            and (found := self.store.by_mid(run.chat, target.reply_to)) is not None
        ]
        recent = self.store.window(run.chat, limit=5)
        about = [*run.targets, *quoted]
        forwarded = any(message.has("forward") for message in about)
        await self._images_ready(
            [*about, *recent], FORWARD_WAIT if forwarded else IMAGE_WAIT
        )
        view = self._view(run.chat)
        targets = [message for message in view.messages if message.no in ids]
        targets = targets or run.targets
        mine = next((m for m in reversed(view.messages) if m.is_self), None)
        just_sent = mine is not None and any(
            part.get("sticker") for part in mine.images()
        )
        offered = features.sticker and not just_sent
        hint = (
            prompts.HINT_STICKER
            if offered and random.random() * 100 < settings.stickers
            else ""
        )
        attached = await self.attach(
            view,
            targets,
            called=run.called,
            limit=settings.photos if self._can_see(run.chat) else 0,
        )
        try:
            attached = self.paintings.prepare(run, attached, view)
        except Exception as exc:
            run.data["painting_candidates"] = []
            logger.warning(f"[读空气] 本轮不提供绘图工具 {type(exc).__name__}")
        built = reply_prompt(
            view,
            run.decision,
            targets,
            features=features,
            now=time.time(),
            attached=attached,
            texts=settings.texts,
            facts=settings.memory,
            diary=diary_text(self.store, run.chat, time.time())
            if settings.memory
            else "",
            hint=hint,
            added=run.redo > 0,
        )
        run.data["view"] = view
        run.data["features"] = features
        run.data["seen"] = [one.picture for one in attached]
        run.data["written_at"] = time.time()
        req.system_prompt = f"{req.system_prompt or ''}\n\n{built.rules}".strip()
        req.contexts = self._contexts(req, built.log)
        req.prompt = built.now
        req.image_urls = [path for one in attached for path in one.files]
        req.audio_urls = []
        self._drop_redundant(req)
        # These are written into the reply instead, which needs no second request.
        spare = [
            *(STICKER_TOOLS if features.sticker else ()),
            *(REACTION_TOOLS if features.react else ()),
            *(POKE_TOOLS if features.poke else ()),
            *(AVATAR_TOOLS if features.look else (LOOK_TOOL,)),
            # Ours knows messages by number, the other needs them quoted.
            "qq_recall" if settings.recall else "recall_message",
            *(() if settings.report else (REPORT_TOOL,)),
        ]
        tools = req.func_tool
        for name in spare if tools is not None else ():
            tools.remove_tool(name)
        if tools is not None and (send := copy.copy(tools.get_tool(SEND_TOOL))):
            send.description, send.parameters = prompts.SEND_FILES, SEND_PARAMETERS
            tools.add_tool(send)

    def _errand(self, chat: str) -> Run:
        """A reply to nobody, for what the model says on its own in a chat."""
        run = Run(chat, Decision(True, source="called"), [], newest_id=0, woken=True)
        run.data["view"] = self._view(chat)
        # Without a message to answer, words and pictures are all it has.
        run.data["features"] = replace(
            self.features(chat), remark=False, sticker=False, react=False, poke=False
        )
        return run

    async def _fill_wakeup(self, event: AgentWakeupEvent, req: ProviderRequest) -> None:
        """Let a scheduled task see the chat it will speak in."""
        chat = event.unified_msg_origin
        if not self.store.window(chat, limit=1) or not self.in_scope(chat):
            return
        run = self._errand(chat)
        CURRENT_RUN.set(run)
        event.set_extra(RUN_KEY, run)
        settings, features = self.settings, run.data["features"]
        built = reply_prompt(
            run.data["view"],
            run.decision,
            [],
            features=features,
            now=time.time(),
            texts=settings.texts,
            facts=settings.memory,
            diary=diary_text(self.store, chat, time.time()) if settings.memory else "",
        )
        req.system_prompt = f"{req.system_prompt or ''}\n\n{built.rules}".strip()
        req.contexts = self._contexts(req, built.log)
        self._drop_redundant(req)
        spare = [
            *(() if features.look else (LOOK_TOOL,)),
            *(() if settings.report else (REPORT_TOOL,)),
        ]
        for name in spare if req.func_tool is not None else ():
            req.func_tool.remove_tool(name)

    @staticmethod
    def _contexts(req: ProviderRequest, log: str) -> list[dict[str, Any]]:
        """The chat log in place of AstrBot's history, after the persona's examples."""
        examples = [
            item
            for item in req.contexts
            if isinstance(item, dict) and "_no_save" in item
        ]
        return [*examples, {"role": "user", "content": log, "_no_save": True}]

    @staticmethod
    def _drop_redundant(req: ProviderRequest) -> None:
        req.extra_user_content_parts = [
            part
            for part in req.extra_user_content_parts
            if not (
                isinstance(part, TextPart) and part.text.startswith(REDUNDANT_PARTS)
            )
        ]

    @filter.on_agent_begin()
    async def keep_request(self, event: AstrMessageEvent, run_context: Any):
        """Keep the final request, after every plugin added its part.

        Args:
            event: The event that carries the reply.
            run_context: The agent run, holding the messages about to be sent.
        """
        run: Run | None = event.get_extra(RUN_KEY)
        if run is None:
            return
        run.data["context"] = run_context
        if not run.decision.log:
            return
        sent = [(m.role, message_text(m)) for m in run_context.messages]
        tools = getattr(run_context, "tools", None)
        self.store.update_decision(
            run.decision.log,
            detail={
                "reply": {
                    "messages": [{"role": role, "text": text} for role, text in sent],
                    "tools": [tool.name for tool in tools.tools] if tools else [],
                }
            },
        )

    @filter.on_using_llm_tool()
    async def note_tool(self, event: AstrMessageEvent, tool: Any, tool_args: Any):
        """Send what the model says before it uses a tool, and note which one.

        Args:
            event: The event that carries the reply.
            tool: The tool that is about to run.
            tool_args: Its arguments.
        """
        if (run := event.get_extra(RUN_KEY)) is None:
            return
        # AstrBot shows its hooks no answer that asks for tools, but it already
        # stands in the conversation. It may ask for several.
        asking = run.data["context"].messages[-1]
        if asking.role == "assistant" and asking is not run.data.get("asking"):
            run.data["asking"] = asking
            self._note_searches(run, lookups(None, message_text(asking)))
            if not run.woken:
                await self._hear_aside(event, run, asking)
        run.data["tool"] = tool.name
        asked = {
            key: value[:MAX_ARGUMENT] if isinstance(value, str) else value
            for key, value in (tool_args or {}).items()
        }
        run.data.setdefault("calls", []).append({"name": tool.name, "args": asked})
        run.data["tool_since"] = time.monotonic()

    @filter.on_llm_tool_respond()
    async def forget_tool(
        self, event: AstrMessageEvent, tool: Any, tool_args: Any, tool_result: Any
    ):
        """The tool is done and the model goes on.

        Args:
            event: The event that carries the reply.
            tool: The tool that ran.
            tool_args: Its arguments.
            tool_result: What it returned.
        """
        if (run := event.get_extra(RUN_KEY)) is None or not run.data.get("calls"):
            return
        run.data.pop("tool", None)
        run.data["calls"][-1] |= {
            "seconds": round(time.monotonic() - run.data["tool_since"], 1),
            "result": result_text(tool_result)[:MAX_RESULT],
        }

    @filter.on_llm_response(priority=200000)
    async def keep_response(self, event: AstrMessageEvent, response: LLMResponse):
        """Read the answer before other plugins change it.

        Runs before GPT 联网 (priority 100000) takes its record out.

        Args:
            event: The event that carries the reply.
            response: The model's final answer.
        """
        run: Run | None = event.get_extra(RUN_KEY)
        if run is None:
            return
        run.data["raw"] = response.completion_text or ""
        run.data["thinking"] = response.reasoning_content or ""
        self._note_searches(
            run, lookups(response.raw_completion, response.completion_text or "")
        )
        run.data["stats"] = {
            **tokens(response),
            "seconds": round(time.time() - run.data.get("written_at", time.time()), 1),
        }

    @filter.on_llm_response(priority=-100000)
    async def keep_pictures(self, event: AstrMessageEvent, response: LLMResponse):
        """Have something to send when the model only drew and said nothing.

        AstrBot drops an empty answer, and the pictures would go with it. Runs
        after GPT 联网, which takes remarks out that nobody should see.

        Args:
            event: The event that carries the reply.
            response: The model's final answer.
        """
        run: Run | None = event.get_extra(RUN_KEY)
        if run is None or not run.data.get("pictures"):
            return
        if not (response.completion_text or "").strip():
            response.completion_text = "[图1]"

    @filter.on_agent_done()
    async def keep_outcome(
        self, event: AstrMessageEvent, run_context: Any, response: LLMResponse | None
    ):
        """Note how the run ended and what the model was thinking.

        Args:
            event: The event that carries the reply.
            run_context: The finished agent run.
            response: The final answer, if there is one.
        """
        run: Run | None = event.get_extra(RUN_KEY)
        if run is None:
            return
        run.data["end"] = run_context.run_end_reason
        if run_context.run_end_reason == "error":
            run.data["error"] = str(run_context.run_error or "模型没有给出回复")[:500]
        thinking: list[str] = []
        for message in run_context.messages:
            if message.role == "assistant":
                thinking += thoughts(message)
        if thinking:
            # Between tool calls too, not only before the final answer.
            run.data["thinking"] = "\n\n".join(dict.fromkeys(thinking))

    @staticmethod
    def _note_searches(run: Run, found: list[str]) -> None:
        """Keep what the model looked up with tools of its provider."""
        known = run.data.setdefault("lookups", [])
        known += [note for note in dict.fromkeys(found) if note not in known]

    # ---- sending ----

    async def _hear_aside(self, event: AstrMessageEvent, run: Run, asking: Any) -> None:
        """Send what the model says before it goes and looks something up."""
        text = without_record(message_text(asking))
        if not text:
            return
        # AstrBot delivers these words as well, alone or in front of the reply.
        run.data.setdefault("asides", []).append("".join(text.split()))
        slow = any(
            call.function.name not in INSTANT_TOOLS for call in asking.tool_calls or ()
        )
        if slow and await self._remark(event, run, text):
            return
        # Nobody read it, so the model must not believe that it was said.
        content = asking.content
        if isinstance(content, str):
            asking.content = only_record(content) or None
            return
        for part in content:
            if part.type == "text":
                part.text = only_record(part.text)
        asking.content = [p for p in content if p.type != "text" or p.text] or None

    async def _remark(self, event: AstrMessageEvent, run: Run, text: str) -> bool:
        """Say something before the reply, at most once.

        The reply stays open: it can still be written again or given up.

        Args:
            event: The event that carries the reply.
            run: The reply.
            text: What the model said.

        Returns:
            Whether the chat got to see it.
        """
        if (
            run.remarked
            or run.cancelled
            or not self.settings.remark
            or self.muted_until(run.chat) > time.time()
        ):
            return False
        reply = self._parse(run, text)
        words = "" if reply.silent else without_pictures(reply.text)
        reacted = await self._react(event, run, reply)
        if not words:
            return reacted
        run.remarked = True
        remark, *more = self._messages(run, words)
        for message in more:
            # One message, however it was written.
            remark += [Plain(" "), *(p for p in message if not isinstance(p, Reply))]
        flag = REMARK.set(True)
        try:
            await event.send(MessageChain(remark))
        except Exception as error:
            logger.warning(f"[{run.chat}] Could not send a remark: {error}")
            return False
        finally:
            REMARK.reset(flag)
        return True

    def _without_asides(self, run: Run, chain: list[Any]) -> list[Any]:
        """Leave out what the model said before it used tools.

        By now that was sent, or it was not worth sending.
        """
        asides: list[str] = run.data.get("asides", [])
        kept = []
        for piece in chain:
            words = without_record(piece.text) if isinstance(piece, Plain) else ""
            words = "".join(words.split())
            if words and asides and asides[0].startswith(words):
                asides[0] = asides[0][len(words) :]
                if not asides[0]:
                    del asides[0]
            else:
                kept.append(piece)
        return kept

    @filter.on_decorating_result(priority=350)
    async def compose(self, event: AstrMessageEvent):
        """Check the finished reply and send it the way people write in QQ.

        AstrBot sends the last message itself, and calls ``follow_up`` then.

        Args:
            event: The event that carries the reply.
        """
        run: Run | None = event.get_extra(RUN_KEY)
        result = event.get_result()
        if run is None or result is None or not result.is_llm_result():
            return
        if run.woken:
            # AstrBot sends it to the chat, where _unasked takes over.
            CURRENT_RUN.set(run)
            return
        chain = self._without_asides(run, result.chain)
        # Whatever goes wrong from here on, nothing unchecked gets out.
        result.chain = []
        if not chain:
            return
        pictures: list[Picture] = run.data.get("pictures", [])
        if run.data.get("end") == "error":
            logger.warning(f"[{run.chat}] No reply: {run.data.get('error')}")
            excuse = event.get_extra(PERSONA_ERROR_EXTRA)
            chain = [Plain(excuse)] if excuse and run.called and not pictures else []
            if not pictures:
                result.chain = chain
                return
            # What somebody asked to see is there, only the words are missing.
        if self.muted_until(run.chat) > time.time():
            run.data["state"] = "muted"
            return
        if 0 < len(pictures) <= TOGETHER:
            # Whoever asked may still add something meanwhile.
            await self._wait_for(run, pictures)
        if not self.loop_of(run.chat).may_send(run):
            return
        text = "".join(piece.text for piece in chain if isinstance(piece, Plain))
        others = [piece for piece in chain if not isinstance(piece, Plain)]
        reply = self._parse(run, text)
        run.data["reply"] = reply
        self._fix_captions(run, reply.fixes)
        if reply.silent:
            run.data.setdefault("state", "silent")
            return
        if 0 < len(pictures) <= TOGETHER:
            reply.text = with_pictures(reply.text, [one.number for one in pictures])
        else:
            reply.text = without_pictures(reply.text)
        if pictures and not reply.text and not others:
            # Without words nothing else is sent that they could follow.
            await self._send_folded(event, run)
            return
        done = await self._react(event, run, reply)
        extras = reply.sticker or reply.pokes or reply.reactions
        if extras and not reply.text and not others:
            if not await self._send_extras(event, run, reply) and not done:
                # Nothing fits the mood; being called still deserves a sign.
                face = FACE_IDS.get(reply.sticker, FACE_IDS["汪汪"])
                result.chain = [Face(id=face)] if run.called else []
            return
        messages = self._messages(run, reply.text) if reply.text else [[]]
        messages[-1] += others
        messages = [qq.inline_faces(message) for message in messages]
        try:
            for message, following in itertools.pairwise(messages):
                await event.send(MessageChain(message))
                await asyncio.sleep(typing_time(following))
        except Exception as error:
            logger.warning(f"[{run.chat}] Could not send a reply: {error}")
            run.data["error"] = f"没发出去：{error}"
            return
        if not run.cancelled:
            result.chain = messages[-1]

    def _parse(self, run: Run, text: str) -> ParsedReply:
        """Clean the model's text and apply the rules it tends to forget."""
        settings = self.settings_of(run.chat)
        view: View = run.data["view"]
        reply = parse_reply(
            text,
            bot=settings.bot,
            names=name_index(view.members, view.log.labels),
            features=run.data["features"],
            numbers={message.no for message in view.messages},
        )
        # Someone among those being answered took their message back.
        gone = {target.no for target in run.targets if target.recalled}
        reply.text = drop_parts(reply.text, gone)
        if gone and not reply.text and not reply.sticker:
            run.data["state"] = "recalled"
            reply.silent = True
        mine = [m for m in self.store.window(run.chat, limit=60) if m.is_self]
        if settings.limit_faces and mine:
            shown = "".join(
                f"/{p['name']}" if p["t"] == "face" else str(p.get("text") or "")
                for p in mine[-1].parts
            )
            reply.text = limit_faces(reply.text, shown)
        if not run.called and reply.text in {m.text() for m in mine[-5:]}:
            # Joining in with the same words again is worse than silence.
            reply.silent = True
        return reply

    def _fix_captions(self, run: Run, fixes: list[Fix]) -> None:
        """Take over better descriptions of pictures the model saw for itself.

        What the user wrote stays, and so do the exact numbers of a picture
        that was drawn here.
        """
        for fix in fixes:
            keys = {
                seen.key
                for seen in run.data.get("seen", [])
                if seen.number == fix.number and fix.place in (0, seen.place)
            }
            row = self.store.image(keys.pop()) if len(keys) == 1 else None
            caption = clean_caption(fix.text)
            if (
                row is None
                or row["edited"] == BY_USER
                or row["caption"].startswith(DRAWN)
                or caption == row["caption"]
            ):
                continue
            self.store.set_caption(row["key"], caption, edited=BY_BOT)
            run.data.setdefault("fixed", []).append(fix.number)
            logger.info(f"[{run.chat}] Corrected the description of #{fix.number}")

    def _messages(self, run: Run, text: str) -> list[list[Any]]:
        """The messages a reply is sent as, made of AstrBot's components."""
        last = next((t for t in reversed(run.targets) if not t.recalled), None)
        private = ":FriendMessage:" in run.chat
        quote = False
        if last is not None and not private:
            # What it said before looking something up already stands below that
            # message, with a quote of its own if it needed one.
            above = [last, *run.data.get("remark", [])][-1]
            quote = interrupted(last, self.store.newer(run.chat, above)) or (
                run.called and len({target.uid for target in run.targets}) > 1
            )
        pictures = {one.number: one for one in run.data.get("pictures", [])}

        def find(number: int) -> str:
            found = self.store.by_no(run.chat, number)
            return found.mid if found is not None and not found.recalled else ""

        messages = []
        for mid, piece in split_quotes(text, find, default=last.mid if quote else ""):
            message: list[Any] = [Reply(id=mid)] if mid else []
            for kind, content in take_apart(piece):
                if kind == "text":
                    message.append(Plain(content))
                elif kind == "face":
                    message.append(Face(id=int(content)))
                elif kind == "picture":
                    picture = pictures[int(content)]
                    data = self._finished(picture)
                    # The numbers are still worth something without the picture.
                    message.append(
                        Image.fromBytes(data)
                        if data
                        else Plain(f"\n（图没画成）{picture.facts}\n")
                    )
                elif not private:
                    message.append(At(qq=content))
            messages.append(message)
        return messages

    async def _unasked(
        self, chat: str, message: MessageChain
    ) -> AsyncIterator[MessageChain]:
        """Write what the model sends by itself the way a reply is written.

        That is what a scheduled task says, or what goes out with a file.

        Args:
            chat: Where it goes.
            message: What AstrBot was about to send there.

        Yields:
            The messages to send instead.
        """
        run = CURRENT_RUN.get()
        if run is None or not self.in_scope(chat):
            yield message
            return
        if run.chat != chat or "view" not in run.data:
            run = self._errand(chat)
        messages: list[list[Any]] = [[]]
        for piece in message.chain:
            if not isinstance(piece, Plain):
                messages[-1].append(piece)
            elif words := without_pictures(self._parse(run, piece.text).text):
                first, *more = self._messages(run, words)
                messages[-1] += first
                messages += more
        messages = [one for one in messages if one]
        for index, one in enumerate(messages):
            if index:
                await asyncio.sleep(typing_time(one))
            yield MessageChain(qq.inline_faces(one))

    @filter.after_message_sent()
    async def follow_up(self, event: AstrMessageEvent):
        """Send what comes after the words of a reply, and follow /reset and /new.

        Args:
            event: The event whose result was sent.
        """
        if event.get_extra(RESET_EXTRA) and qq.raw_event(event) is not None:
            self.forget(self.chat_of(event))
            return
        run: Run | None = event.get_extra(RUN_KEY)
        reply: ParsedReply | None = run.data.get("reply") if run is not None else None
        if reply is not None and len(run.data.get("pictures", [])) > TOGETHER:
            await self._send_folded(event, run)
        if reply is not None and (reply.sticker or reply.pokes):
            asked = ParsedReply(sticker=reply.sticker, pokes=reply.pokes)
            reply.sticker, reply.pokes = "", []
            await self._send_extras(event, run, asked)

    # ---- pictures about the chat ----

    async def draw(self, chat: str, picture: Picture) -> bytes:
        """Draw a picture, and remember what it says for when it is sent."""
        data = await self.painter.draw(chat, picture.data)
        self.drawn[image_key(data)] = clean_caption(picture.caption)
        for old in list(self.drawn)[:-100]:
            del self.drawn[old]
        return data

    async def _wait_for(self, run: Run, pictures: list[Picture]) -> None:
        run.data["tool"] = REPORT_TOOL
        await asyncio.wait([one.drawing for one in pictures if one.drawing])
        run.data.pop("tool", None)

    @staticmethod
    def _finished(picture: Picture) -> bytes | None:
        """The drawn picture, or None when that did not work."""
        done = picture.drawing
        if done is None or not done.done() or done.cancelled():
            return None
        if error := done.exception():
            logger.warning(f"Could not draw a picture: {error}")
            return None
        return done.result()

    async def _send_folded(self, event: AstrMessageEvent, run: Run) -> None:
        """Send many pictures as one merged forward."""
        pictures: list[Picture] = run.data.pop("pictures")
        await self._wait_for(run, pictures)
        run.data["pictures"] = []
        ready = [
            (one.heading(pictures), data)
            for one in pictures
            if (data := self._finished(one)) is not None
        ]
        if not ready:
            run.data["error"] = "图都没画成"
            return
        bot = self.settings_of(run.chat).bot
        when = pictures[0].data["when"]["name"]
        try:
            await qq.send_forward(
                event.bot,
                run.chat,
                ready,
                uid=self.store.get_meta(f"me:{run.chat}"),
                name=bot,
                title=f"{bot}的群报，{when}",
                summary=f"一共 {len(ready)} 张，点开看",
            )
        except Exception as error:
            logger.warning(f"[{run.chat}] Could not send a merged forward: {error}")
            for at in range(0, len(ready), TOGETHER):
                chain: list[Any] = []
                for text, data in ready[at : at + TOGETHER]:
                    chain += [Plain(text), Image.fromBytes(data)]
                await event.send(MessageChain(chain))

    async def _react(
        self, event: AstrMessageEvent, run: Run, reply: ParsedReply
    ) -> bool:
        """Put the reactions of a reply below the messages they are for.

        Returns:
            Whether any of them worked.
        """
        done = False
        for number, code in reply.reactions:
            if number:
                message = self.store.by_no(run.chat, number)
            else:
                message = next(
                    (t for t in reversed(run.targets) if not t.recalled), None
                )
            if message is None or not message.mid or message.recalled:
                continue
            try:
                await qq.react(event.bot, message.mid, code)
            except Exception as error:
                logger.warning(f"[{run.chat}] Could not react to a message: {error}")
                continue
            self.store.react(run.chat, message.mid, "", code)
            run.data.setdefault("reacted", []).append((message.no, code))
            done = True
        return done

    async def _send_extras(
        self, event: AstrMessageEvent, run: Run, reply: ParsedReply
    ) -> bool:
        """Send what comes with the words of a reply, or instead of them.

        Returns:
            Whether anything of it worked.
        """
        done = bool(reply.sticker) and await self._send_sticker(
            event, run, reply.sticker
        )
        for uid in reply.pokes:
            if await self._poke(run.chat, event.bot, uid):
                run.data.setdefault("poked", []).append(uid)
                done = True
        return done

    async def _send_sticker(
        self, event: AstrMessageEvent, run: Run, meaning: str
    ) -> bool:
        """Pick a sticker by its meaning from 表情包小偷 and send it."""
        stealer = self._star("astrbot_plugin_stealer")
        if stealer is None:
            return False
        try:
            if not stealer.is_send_enabled_for_event(event):
                return False
            index = await asyncio.to_thread(stealer.db_service.get_index_cache_readonly)
            selector = stealer.meme_selector
            found = await asyncio.wait_for(
                selector.smart_search(meaning, limit=5, idx=index, event=event), 10
            )
            used = run.data.setdefault(
                "recent_stickers", self._recent_stickers(run.chat)
            )
            for path, description, *_ in found:
                if path in used or not selector.is_path_allowed_for_event(path, event):
                    continue
                run.data["sticker"] = f"{meaning}（{description}）"
                if not await selector.send_emoji_message(event, path):
                    return False
                self._keep_recent_sticker(run.chat, path)
                await selector.record_emoji_usage(path, trigger="auto")
                return True
        except Exception as error:
            logger.warning(f"[{run.chat}] Could not send a sticker: {error}")
        return False

    def _recent_stickers(self, chat: str) -> list[str]:
        return self.store.get_meta(f"stickers:{chat}").splitlines()

    def _keep_recent_sticker(self, chat: str, path: str) -> None:
        recent = [path, *self._recent_stickers(chat)][:10]
        self.store.set_meta(f"stickers:{chat}", "\n".join(recent))

    def _guard_sends(self, event: AstrMessageEvent, run: Run) -> None:
        """Look at everything that is sent while a reply is being written.

        Nothing of a reply that was given up goes out any more, and neither do
        AstrBot's error reports.
        """
        original = event.send

        async def send(message: MessageChain) -> None:
            if run.cancelled:
                return
            text = message.get_plain_text()
            if message.type == COMMENTARY:
                await self._remark(event, run, text)
                return
            excuse = event.get_extra(PERSONA_ERROR_EXTRA)
            if text.startswith(ERROR_TEXTS) or text == event.get_extra(ERROR_EXTRA):
                run.data["error"] = text[:500]
                logger.warning(f"[{run.chat}] Error not sent to the chat: {text[:300]}")
                return
            if text == excuse and not run.called:
                return
            await original(message)

        event.send = send

    def _note_missed(self, chat: str, calls: list[Message]) -> None:
        """Remember that these called the bot and got no answer.

        Nobody in the chat is told. But when somebody asks later, the bot
        should know that it did not ignore them.
        """
        note = prompts.MISSED.format(bot=self.settings_of(chat).bot)
        self.store.set_note(calls, note)

    def _finish(self, run: Run, event: AstrMessageEvent, *, cut: bool) -> None:
        """The event is through; write down how it went and let the chat go on.

        Args:
            run: The reply.
            event: The event that carried it.
            cut: Whether the work was stopped from outside.
        """
        for picture in run.data.get("pictures", []):
            # Nobody waits for it any more, if it is not done yet.
            picture.drawing.cancel()
        sent: list[Message] = run.data.get("sent", [])
        reply: ParsedReply | None = run.data.get("reply")
        painting = run.data.get("painting")
        if painting:
            # The job may finish before or after this pipeline's last hook.
            # Its receipt and outcome are maintained by Paintings.progress.
            state = None
        elif sent:
            state = "sent"
        elif run.data.get("poked"):
            state = "poked"
        elif run.data.get("reacted"):
            state = "reacted"
        elif run.data.get("state"):
            state = run.data["state"]
        elif event.is_stopped() or event.get_extra("agent_user_aborted"):
            state = "stopped"
        else:
            state = "error"
        if state == "error":
            why = "写到一半被打断了，多半是正在重启" if cut else "没有发出任何消息"
            run.data.setdefault("error", why)
        stats = {f"reply_{k}": v for k, v in run.data.get("stats", {}).items()}
        if sent:
            stats["wait"] = round(run.data["sent_at"] - run.first_seen, 1)
            stats["sent"] = [message.no for message in sent]
            if run.data.get("state") == "recalled":
                stats["cut"] = True
        if run.redo:
            stats["redo"] = run.redo
        if run.data.get("stats"):
            self._count("reply", run.data["stats"])
        output = reply.text.replace(SPLIT, "\n") if reply is not None else ""
        remark: list[Message] = run.data.get("remark", [])
        view = make_view(
            self.store,
            run.chat,
            self.settings_of(run.chat).bot,
            [*remark, *sent],
        )
        if remark:
            stats["remark"] = round(run.data["remark_at"] - run.first_seen, 1)
        poked = self.store.members(run.chat, run.data.get("poked", []))
        did = [f"（戳了戳{m['call'] or clean_name(m['name'])}）" for m in poked]
        did += [
            f"（给 #{number} 贴了 {reaction_label(code)}）"
            for number, code in run.data.get("reacted", [])
        ]
        if sent or did:
            output = "\n".join([*map(view.log.body, sent), *did])
        try:
            self.store.update_decision(
                run.decision.log,
                state=state,
                output=None if painting else output,
                stats=stats,
                detail={
                    "raw": run.data.get("raw", ""),
                    "remark": "\n".join(map(view.log.body, remark)),
                    "thinking": run.data.get("thinking", ""),
                    "error": run.data.get("error", ""),
                    "lookups": run.data.get("lookups", []),
                    "calls": run.data.get("calls", []),
                    "fixed": run.data.get("fixed", []),
                },
            )
            if state in ("error", "timeout"):
                calls = [target for target in run.targets if target.no in run.calls]
                self._note_missed(run.chat, calls)
        except Exception as error:
            logger.error(f"Could not log a reply: {error}", exc_info=True)
        finally:
            run.done.set()

    # ---- the bot's own messages ----

    def _record_sent(
        self, platform_id: str, action: str, params: dict[str, Any], mid: str
    ) -> None:
        """Store a message that just went out, whoever sent it."""
        if params.get("group_id"):
            chat = qq.group_chat(platform_id, params["group_id"])
        else:
            chat = qq.private_chat(platform_id, params.get("user_id"))
        if not self.in_scope(chat):
            return
        parts, reply_to = qq.sent_parts(action, params)
        if not parts:
            return
        qq.mark_forwarded(parts, self.store.get_meta(f"me:{chat}"))
        run = CURRENT_RUN.get()
        run = run if run is not None and run.chat == chat else None
        before = REMARK.get()
        note = ""
        if run is not None and not before:
            # Below the first message that came after it.
            told = run.data.setdefault("told", [])
            did = run.data.get("lookups", []) + tool_notes(run.data.get("calls", []))
            note = note_text([one for one in did if one not in told])
            told += did
            if denied := run.data.pop("paint_denied", ""):
                note = f"{note}。{denied}" if note else denied
        message = Message(
            chat=chat,
            uid="",
            name=self.settings_of(chat).bot,
            ts=time.time(),
            parts=parts,
            mid=mid,
            reply_to=reply_to,
            is_self=True,
            note=note,
        )
        meaning = run.data.pop("sticker", "") if run is not None else ""
        pictures = []
        for part in message.images():
            data = qq.image_bytes(part)
            caption = meaning
            if data and run and run.data.get("painting_captions"):
                caption = run.data["painting_captions"].get(image_key(data), meaning)
            elif data and self.drawn:
                caption = self.drawn.get(image_key(data), meaning)
            part.pop("url", None)
            part.pop("file", None)
            # Readable at once, also while the picture is being looked at.
            part["hint"] = caption or part.get("hint") or ""
            pictures.append((part, data, caption))
        self.store.add(message)
        if run is not None and before:
            run.data.setdefault("remark", []).append(message)
            run.data.setdefault("remark_at", time.monotonic())
        elif run is not None:
            run.data.setdefault("sent", []).append(message)
            run.data.setdefault("sent_at", time.monotonic())
            self.loop_of(chat).answered(run)
        if any(data for _, data, _ in pictures):
            self._spawn(self._keep_own_images(message, pictures))

    async def _keep_own_images(
        self, message: Message, pictures: list[tuple[Any, bytes | None, str]]
    ) -> None:
        for part, data, caption in pictures:
            if data is None:
                continue
            try:
                part["key"] = await self.captioner.add(
                    data,
                    sticker=bool(part.get("sticker")),
                    ts=message.ts,
                    caption=caption,
                )
            except Exception as error:
                logger.warning(f"Could not keep a sent picture: {error}")
        self.store.save_parts(message)

    # ---- remembering people ----

    def _maybe_learn(self, chat: str) -> None:
        settings = self.settings
        if not settings.memory or not self.joins(chat) or chat in self.learning:
            return
        if self._tidy_due(chat):
            self._spawn(self.tidy(chat))
            return
        if self._resting(chat):
            return
        last = int(self.store.get_meta(f"learned:{chat}", "0"))
        if self.store.count_after(chat, last) >= settings.memory_every:
            self._spawn(self.learn(chat))

    def _resting(self, key: str) -> bool:
        """Whether a round failed so recently that it is not tried again yet."""
        return time.time() - self.learn_failures.get(key, (0, 0))[1] < (
            LEARN_RETRY_SECONDS
        )

    def _gave_up(self, key: str) -> bool:
        """Count a failed round; true when it is time to go on without it."""
        failures = self.learn_failures.get(key, (0, 0))[0] + 1
        done = failures >= LEARN_ATTEMPTS
        self.learn_failures[key] = (0 if done else failures, time.time())
        return done

    def _keep_report(self, key: str, report: dict[str, Any]) -> None:
        """Keep what a round read and wrote, for the page."""
        if "prompt" in report:
            self.store.set_meta(key, json.dumps(report, ensure_ascii=False))

    def _tidy_due(self, chat: str) -> bool:
        """Whether the memory of a chat has not been tidied today."""
        last = float(self.store.get_meta(f"tidied:{chat}", "0"))
        return day_key(last) != day_key(time.time()) and not self._resting(
            f"tidy:{chat}"
        )

    async def tidy(self, chat: str, again: bool = False) -> dict[str, Any]:
        """Go through everything remembered in a chat and let go of the rest.

        Facts whose last day is over go without asking. The model is only
        asked when there is something it has not seen.

        Args:
            chat: Chat ID.
            again: Ask even when nothing is new.

        Returns:
            How many facts are gone and how many people changed, or an error text.
        """
        if chat in self.learning:
            return {"error": "正在整理，等一下再试"}
        self.learning.add(chat)
        settings, now = self.settings_of(chat), time.time()
        report: dict[str, Any] = {"ts": now}
        dropped = people = 0
        try:
            self.store.trim_dropped(chat, now - KEEP_DROPPED_SECONDS)
            for member in self.store.members(chat):
                left, over = memory.split_expired(member["facts"], day_key(now))
                if over:
                    self.store.update_member(
                        chat, member["uid"], facts=left, dropped=over
                    )
                    dropped, people = dropped + len(over), people + 1
            members = self.store.members(chat)
            since = float(self.store.get_meta(f"tidied:{chat}", "0"))
            if again or memory.has_news(members, since):
                asked = memory.tidy_prompt(
                    members,
                    settings.bot,
                    day=day_key(now),
                    since=since,
                    texts=settings.texts,
                )
                if asked.facts:
                    report.update(system=asked.system, prompt=asked.prompt)
                    text, stats, thinking = await self._ask(
                        "memory",
                        settings.memory_model,
                        system=asked.system,
                        prompt=asked.prompt,
                        timeout=MEMORY_TIMEOUT,
                        chat=chat,
                    )
                    report.update(raw=text, thinking=thinking, stats=stats)
                    learned = memory.parse_memory(text)
                    gone, changed = memory.apply_tidy(
                        self.store, chat, asked, learned, now
                    )
                    dropped, people = dropped + gone, people + changed
            self.store.set_meta(f"tidied:{chat}", str(now))
            self.learn_failures.pop(f"tidy:{chat}", None)
            if dropped or people:
                logger.info(f"[{chat}] Tidied the memory, {dropped} facts are gone")
            return {"dropped": dropped, "people": people}
        except Exception as error:
            logger.warning(f"[{chat}] Tidying the memory failed: {error}")
            report["error"] = str(error) or type(error).__name__
            if self._gave_up(f"tidy:{chat}"):
                self.store.set_meta(f"tidied:{chat}", str(now))
            return {"error": report["error"]}
        finally:
            self.learning.discard(chat)
            self._keep_report(f"tidying:{chat}", report)

    async def learn(self, chat: str) -> dict[str, Any]:
        """Read the messages since the last time and update the memory.

        Args:
            chat: Chat ID.

        Returns:
            Counts for the page, or an error text.
        """
        if chat in self.learning:
            return {"error": "正在整理，等一下再试"}
        self.learning.add(chat)
        settings = self.settings_of(chat)
        report: dict[str, Any] = {"ts": time.time()}
        new: list[Message] = []
        try:
            last = int(self.store.get_meta(f"learned:{chat}", "0"))
            new = self.store.after_id(chat, last, settings.memory_every + 50)
            if not new:
                return {"messages": 0, "people": 0}
            # One diary entry covers one day, so a batch ends at midnight.
            day = day_key(new[0].ts)
            new = [m for m in new if day_key(m.ts) == day] or new[:1]
            lead = self.store.window(chat, limit=MEMORY_OVERLAP, before_id=new[0].id)
            view = make_view(self.store, chat, settings.bot, [*lead, *new])
            asked = memory.memory_prompt(
                self.store, chat, view, settings.bot, day=day, texts=settings.texts
            )
            source = (new[0].no, new[-1].no)
            report.update(
                day=day,
                first=source[0],
                last=source[1],
                system=asked.system,
                prompt=asked.prompt,
            )
            text, stats, thinking = await self._ask(
                "memory",
                settings.memory_model,
                system=asked.system,
                prompt=asked.prompt,
                timeout=MEMORY_TIMEOUT,
                chat=chat,
            )
            report.update(raw=text, thinking=thinking, stats=stats)
            learned = memory.parse_memory(text)
            changed = memory.apply_memory(
                self.store, chat, view, asked, learned, settings.names, source
            )
            if learned.diary:
                self.store.set_diary(chat, day, learned.diary)
            self.store.set_meta(f"learned:{chat}", str(max(m.id for m in new)))
            self.learn_failures.pop(chat, None)
            await asyncio.to_thread(self.captioner.files.trim, MAX_IMAGE_BYTES)
            logger.info(f"[{chat}] Read {len(new)} messages, {changed} people changed")
            return {"messages": len(new), "people": changed, **stats}
        except Exception as error:
            logger.warning(f"[{chat}] Updating the memory failed: {error}")
            report["error"] = str(error) or type(error).__name__
            if self._gave_up(chat) and new:
                # Something in these messages keeps failing; go on without them.
                self.store.set_meta(f"learned:{chat}", str(max(m.id for m in new)))
            return {"error": report["error"]}
        finally:
            self.learning.discard(chat)
            self._keep_report(f"learning:{chat}", report)

    # ---- tools for the model ----

    def _chat_here(self, event: AstrMessageEvent) -> str:
        """The chat a tool is used in, also by a scheduled task."""
        if qq.raw_event(event) is not None:
            return self.chat_of(event)
        return event.unified_msg_origin

    @filter.llm_tool(name="search_chat")
    async def search_chat(
        self,
        event: AstrMessageEvent,
        keywords: str = "",
        person: str = "",
        day: str = "",
        around: int = 0,
        page: int = 1,
    ):
        """查这个聊天以前的全部记录，哪天的都有，是原话，也会翻你的日记和记得的事。眼前的聊天记录里没有、又聊到以前的事时用：昨天聊了什么、谁说过什么、之前发过什么图、某件事的经过。

        Args:
            keywords(string): 关键词，用空格分开，要同时出现。图片用画面内容搜。只想看某天聊了什么就留空。
            person(string): 只看谁说的，填名字或 QQ 号。不限就留空。
            day(string): 只看哪天，写「昨天」「前天」，或者 2026-12-17 这样的日期。不限就留空。
            around(number): 填一条消息的编号，看它前后各 20 条。不用就填 0。
            page(number): 第几页，从 1 开始。
        """
        chat = self._chat_here(event)
        run = event.get_extra(RUN_KEY)
        painting = run.data.get("paint_context") if run and run.chat == chat else None
        return look_up(
            self.store,
            chat,
            self.settings_of(chat).bot,
            keywords=str(keywords or ""),
            person=str(person or ""),
            day=str(day or ""),
            around=int(around or 0),
            page=int(page or 1),
            now=time.time(),
            on_messages=painting.include if painting else None,
        )

    @filter.llm_tool(name=LOOK_TOOL)
    async def look_at_picture(
        self,
        event: AstrMessageEvent,
        number: int = 0,
        which: int = 0,
        part: int = 0,
        person: str = "",
    ):
        """亲眼看聊天里的一张图，或者某个群友的头像。聊天记录里的 [图片：…] 是看图的程序写的一句话，会漏掉东西，也会认错字。有人问到说明里没写的细节、说你看错了，或者大家说的和说明对不上时，先看一眼再说。说明已经够用、图已经附在后面了，就不用再看。

        Args:
            number(number): 图在哪条消息里，填编号，就是聊天记录里 # 后面的数字。看头像就填 0。
            which(number): 那条消息里有好几张图时，填第几张，表情包也算。只有一张就填 0。
            part(number): 第一次看填 0。长图想接着看后面，或者想放大一角，按上次告诉你的数字填。
            person(string): 要看谁的头像，填名字或 QQ 号。看聊天里的图就留空。
        """
        if not self.settings.look:
            return "没看：看图的功能关着。"
        looks = int(event.get_extra(LOOKS_KEY) or 0) + 1
        event.set_extra(LOOKS_KEY, looks)
        if looks > MAX_LOOKS:
            return f"这次已经看了 {MAX_LOOKS} 回，不能再看了。就按看到的说，没看清的照实说。"
        chat, run = self._chat_here(event), event.get_extra(RUN_KEY)
        if str(person or "").strip():
            answer, looked = await self._look_at_avatar(chat, str(person))
        else:
            wanted = int(number or 0)
            message = self.store.by_no(chat, wanted)
            if message and (
                message.id <= self.start_of(chat) or message.uid in self.settings.ignore
            ):
                return "这条消息已清空或不可用。"
            if message is not None and message.id in self.fetching:
                await asyncio.wait([self.fetching[message.id]], timeout=IMAGE_WAIT)
            answer = await asyncio.to_thread(
                look_at,
                self.store,
                self.captioner.files,
                chat,
                wanted,
                which=int(which or 0),
                part=int(part or 0),
            )
            looked = f"看了 #{wanted} 的原图"
        if not answer.views:
            return answer.text
        if run is not None:
            run.data.setdefault("seen", []).extend(answer.seen)
            if (
                (painting := run.data.get("paint_context"))
                and answer.seen
                and (looked_up := self.store.by_no(chat, answer.seen[0].number))
            ):
                painting.include([looked_up])
            run.data["calls"][-1]["note"] = looked
        return CallToolResult(
            content=[
                TextContent(type="text", text=answer.text),
                *(
                    ImageContent(
                        type="image",
                        data=base64.b64encode(view).decode(),
                        mimeType="image/jpeg",
                    )
                    for view in answer.views
                ),
            ]
        )

    async def _look_at_avatar(self, chat: str, person: str) -> tuple[Answer, str]:
        """Fetch somebody's avatar, and say for the log that it was looked at."""
        uid, name = find_face(self.store, chat, person, self.settings_of(chat).bot)
        if not uid:
            return Answer(name), ""
        path, url = "", AVATAR_URL.format(uid=uid)
        try:
            path = await asyncio.wait_for(download_image_by_url(url), DOWNLOAD_TIMEOUT)
            look = await asyncio.to_thread(look_closely, Path(path))
        except Exception as error:
            logger.warning(f"[{chat}] Could not fetch an avatar: {error}")
            return Answer("头像没拿到，照实说就行。"), ""
        finally:
            if path:
                Path(path).unlink(missing_ok=True)
        # With the link, AstrBot's own tool can send it when somebody wants that.
        text = f"这是{name}现在的 QQ 头像，链接是 {url} 。{prompts.LOOKED}"
        return Answer(text, look.views), f"看了{name}的头像"

    @filter.llm_tool(name=REPORT_TOOL)
    async def draw_report(
        self,
        event: AstrMessageEvent,
        what: str = "",
        when: str = "",
        who: str = "",
        style: str = "",
        number: int = 0,
    ):
        """把这个聊天的统计画成图发出来，数字都是现算的。有人好奇群里的数据时用：来个群报、谁话最多、我排第几、谁和谁玩得好、我和谁熟不熟、看看我的、谁是夜猫子、最近都在聊什么、爱用什么表情、几点最热闹，或者问你能看什么数据。换个画风、换个时间、换个人重画刚才那张，也用它。想知道某件事的经过、谁说过什么，用 search_chat。

        Args:
            what(string): 画什么。从这些词里挑，照着写，不用自己描述，要好几种就用顿号隔开：总览（群里整体怎么样、来个群报）、发言榜、关系图（谁和谁玩得好）、称号（谁是夜猫子、谁最爱撤回，也可以直接写那个称号）、热词（都在聊什么）、表情、时段（几点热闹）、个人图（一个人的）、两个人（两个人熟不熟）、菜单（问你能看什么数据）。全都要就只写「全套」。
            when(string): 哪段时间，比如「今天」「昨天」「上周」「近 30 天」「12-20」「全部」。没说就留空，是近 7 天。
            who(string): 只看某个人、某两个人时，填名字或 QQ 号，用顿号隔开，问的人说「我」就写「我」。不是就留空。
            style(string): 画风，有泡泡、大字、抽卡、结算、漫画、格子。有人点了哪种就填哪种，说换一个就填「换一个」，六种都要就填「都要」；接着刚才那张图往下问，就跟它一样。别的时候留空。
            number(number): 是哪条消息要看的，填编号，就是聊天记录里 # 后面的数字。
        """
        chat, run = self._chat_here(event), event.get_extra(RUN_KEY)
        settings = self.settings_of(chat)
        if not settings.report:
            return "没画：这个功能关着。"
        made: list[Picture] = run.data.setdefault("pictures", []) if run else []
        room = MAX_PICTURES - len(made)
        if room <= 0:
            return f"没画：这次已经有 {len(made)} 张了，不能再多。"
        try:
            pictures = await asyncio.to_thread(
                self.painter.ask,
                chat,
                names=settings.all_names,
                usual=self.usual_style(chat, settings),
                asker=self._asker(event, int(number or 0)) or None,
                what=str(what or ""),
                when=str(when or ""),
                who=str(who or ""),
                style=str(style or ""),
            )
        except NotUnderstood as reason:
            return f"没画：{reason}"
        finally:
            self.statistics.rest_later()
        pictures = pictures[:room]
        if self.missing:
            said = "\n".join(f"{one.name}：{one.facts}" for one in pictures)
            return prompts.REPORT_WORDS.format(pictures=said)
        self.store.set_meta(f"report:{chat}", pictures[-1].data["style"])
        if run is None or run.woken:
            return await self._draw_files(chat, pictures)
        for picture in pictures:
            made.append(picture)
            picture.number = len(made)
            picture.drawing = self._spawn(self.draw(chat, picture))
        where = prompts.REPORT_MANY
        if len(made) <= TOGETHER:
            marks = " ".join(f"[图{one.number}]" for one in made)
            where = prompts.REPORT_ONE if len(made) == 1 else prompts.REPORT_FEW
            where = where.format(marks=marks)
        said = "\n".join(
            f"[图{one.number}] {one.name}：{one.facts}" for one in pictures
        )
        return prompts.REPORT_DRAWING.format(pictures=said, where=where)

    def usual_style(self, chat: str, settings: Settings) -> str:
        """The look of a picture when nobody asks for a certain one."""
        if not settings.rotate:
            return settings.style
        styles, last = list(STYLES), self.store.get_meta(f"report:{chat}")
        return styles[(styles.index(last) + 1) % len(styles) if last in styles else 0]

    async def _draw_files(self, chat: str, pictures: list[Picture]) -> str:
        """Draw for a scheduled task, which sends its messages by itself."""
        said = []
        for picture in pictures:
            try:
                data = await self.draw(chat, picture)
            except RuntimeError as error:
                logger.warning(f"[{chat}] Could not draw a picture: {error}")
                said.append(f"{picture.name}没画成，用嘴说：{picture.facts}")
                continue
            suffix = "png" if data.startswith(b"\x89PNG") else "jpg"
            path = Path(get_astrbot_temp_path()) / f"{image_key(data)}.{suffix}"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            said.append(f"{path}\n{picture.name}：{picture.facts}")
        return prompts.REPORT_PATHS.format(pictures="\n".join(said))

    @filter.llm_tool(name="recall_message")
    async def recall_message(self, event: AstrMessageEvent, number: int):
        """撤回你自己发过的一条消息。有人让你撤回，或者你发现自己刚才说错了、发错了时用。别人只是笑你、逗你，不用撤。

        Args:
            number(number): 那条消息的编号，就是聊天记录里 # 后面的数字。只能是你自己发的。
        """
        chat, bot = self.chat_of(event), getattr(event, "bot", None)
        if not self.settings.recall or bot is None:
            return "没撤：撤回功能关着。"
        message = self.store.by_no(chat, int(number or 0))
        if message is None or not message.is_self or not message.mid:
            return "没撤：这个编号不是你发的消息。"
        if message.recalled:
            return "这条已经撤回过了。"
        try:
            await asyncio.wait_for(
                bot.call_action("delete_msg", message_id=int(message.mid)),
                DOWNLOAD_TIMEOUT,
            )
        except Exception as error:
            logger.warning(f"[{chat}] Could not withdraw #{message.no}: {error}")
            age = span_label(time.time() - message.ts)
            return (
                f"没撤成，照实说就行。QQ 一般只让撤回两分钟内的，这条是 {age}前发的。"
            )
        self.store.recall(chat, message.mid)
        return "撤回了。"

    def _asker(self, event: AstrMessageEvent, number: int) -> str:
        """Who told the bot to do something.

        The model only points at a message; whose it is comes from QQ. So
        "青柠说可以删" gives nobody the rights of 青柠.

        Args:
            event: The event that carries the reply.
            number: The message the model says it was asked in.

        Returns:
            The QQ number, or an empty string when that is not certain.
        """
        run: Run | None = event.get_extra(RUN_KEY)
        if run is None:
            # A scheduled task speaks for nobody.
            waking = isinstance(event, AgentWakeupEvent)
            return "" if waking else str(event.get_sender_id())
        senders = {target.no: target.uid for target in run.targets}
        if number in senders:
            return senders[number]
        uids = set(senders.values())
        return uids.pop() if len(uids) == 1 else ""

    def _admins(self, chat: str) -> list[str]:
        """QQ numbers of AstrBot's admins in a chat."""
        return [str(uid) for uid in self.context.get_config(chat)["admins_id"]]

    @filter.llm_tool(name="remember")
    async def remember_fact(
        self,
        event: AstrMessageEvent,
        person: str,
        fact: str,
        instead_of: str = "",
        number: int = 0,
    ):
        """长期记住关于某个群友的一件事，包括他希望你怎么叫他。只在对方明确要你记住，或者说你记错了、告诉你对的是什么时用；平时聊到的事会自动记，不用管。

        Args:
            person(string): 关于谁，填名字或 QQ 号。
            fact(string): 要记住的事，一句话，只写对的，不用写「不是……」。
            instead_of(string): 你记错了、情况变了时，填原来那条，照抄你记得的原文，会直接换成新的。只是新记一件事就留空。
            number(number): 是哪条消息要你记的，填编号，就是聊天记录里 # 后面的数字。
        """
        chat = self.chat_of(event)
        return forget.remember(
            self.store,
            chat,
            self._asker(event, int(number or 0)),
            str(person or ""),
            str(fact or ""),
            str(instead_of or ""),
            self._admins(chat),
        )

    @filter.llm_tool(name="forget")
    async def forget_fact(
        self, event: AstrMessageEvent, person: str, facts: list[str], number: int = 0
    ):
        """忘掉记得的关于某个群友的事，马上生效。有人让你忘掉、删掉、别再记某件事，或者说你记错了、又没说对的是什么时用。说了对的是什么，就用 remember 换掉。只是嘴上说忘了没有用。忘掉以后就当没这回事，别再提那件事是什么。

        Args:
            person(string): 关于谁，填名字或 QQ 号。
            facts(array[string]): 要忘掉的事，一条一句，照抄你记得的原文。不知道原文就给空列表，会把记着的都列出来，挑好了再来一次。
            number(number): 是哪条消息要你忘的，填编号，就是聊天记录里 # 后面的数字。
        """
        chat = self.chat_of(event)
        wanted = [facts] if isinstance(facts, str) else facts or []
        return forget.forget(
            self.store,
            chat,
            self._asker(event, int(number or 0)),
            str(person or ""),
            [str(text) for text in wanted if str(text).strip()],
            self._admins(chat),
        )


def tokens(response: LLMResponse) -> dict[str, int]:
    """Token counts of a model call."""
    usage = response.usage
    if usage is None:
        return {}
    return {
        "input": usage.input,
        "cached": usage.input_cached,
        "output": usage.output,
    }


def typing_time(message: list[Any]) -> float:
    """How long somebody would type at a message, in seconds."""
    chars = sum(len(piece.text) for piece in message if isinstance(piece, Plain))
    return min(TYPING_MAX, TYPING_START + TYPING_CHAR * chars)


def message_text(message: Any) -> str:
    """The text of an agent message, with other content as markers."""
    content = message.content
    if isinstance(content, str) or content is None:
        return content or ""
    pieces = []
    for part in content:
        kind = getattr(part, "type", "")
        if kind == "text":
            pieces.append(part.text)
        elif kind == "image_url":
            pieces.append("[图片原图]")
    return "\n".join(pieces)


def result_text(result: Any) -> str:
    """What a tool answered, with pictures as markers."""
    return "\n".join(
        part.text if part.type == "text" else "[图片]"
        for part in getattr(result, "content", None) or []
        if part.type in ("text", "image")
    )


def thoughts(message: Any) -> list[str]:
    """What a model was thinking before one of its messages."""
    content = message.content if isinstance(message.content, list) else []
    return [part.think for part in content if part.type == "think" and part.think]
