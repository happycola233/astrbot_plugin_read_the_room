"""The OneBot side: reading raw events and noticing everything the bot sends."""

from __future__ import annotations

import asyncio
import base64
import binascii
from collections.abc import AsyncIterator, Callable
from typing import Any

from astrbot.api import logger
from astrbot.api.message_components import Face, Image

from .core.models import Part
from .core.segments import forward_items, parse_segments

ORIGINAL = "_read_the_room_original"
NAME_TIMEOUT = 5
# For pokes and reactions.
POKE_TIMEOUT = 10
SEND_ACTIONS = {
    "send_group_msg",
    "send_private_msg",
    "send_msg",
    "send_group_forward_msg",
    "send_private_forward_msg",
}


class _SmallFace(Face):
    # AstrBot's Face ignores undeclared constructor arguments. Declare the
    # field here so its OneBot serializer actually includes large=false.
    large: bool = False


def inline_faces(parts: list[Any]) -> list[Any]:
    """Use small QQ faces in a single message that also contains pictures."""
    # Work around a SnowLuma 2.4.2 compatibility issue. It sends supported
    # faces such as /比心 as animated (service 37) even in mixed messages.
    # QQ can then hide the following image despite a successful upload.
    # With large=false the same face uses service 33 and the image appears.
    if not any(isinstance(part, Image) for part in parts):
        return parts
    # Leave custom components with their own serialization alone.
    return [_SmallFace(id=part.id) if type(part) is Face else part for part in parts]


def group_chat(platform_id: str, group_id: Any) -> str:
    """Chat ID of a group, the same as AstrBot's unified message origin."""
    return f"{platform_id}:GroupMessage:{group_id}"


def private_chat(platform_id: str, user_id: Any) -> str:
    """Chat ID of a private chat."""
    return f"{platform_id}:FriendMessage:{user_id}"


def raw_event(event: Any) -> dict[str, Any] | None:
    """The OneBot event behind an AstrBot event, or None on other platforms."""
    if event.get_platform_name() != "aiocqhttp":
        return None
    raw = getattr(event.message_obj, "raw_message", None)
    return raw if isinstance(raw, dict) and raw.get("post_type") else None


def mark_self(parts: list[Part], self_id: str) -> bool:
    """Flag @ mentions of the bot; returns whether there are any."""
    found = False
    for part in parts:
        if part.get("t") == "at" and part.get("uid") == self_id:
            part["self"] = found = True
    return found


def mark_forwarded(parts: list[Part], self_id: str) -> None:
    """Flag the bot's own messages, and mentions of it, inside merged forwards."""
    for part in parts:
        for item in part.get("items") or []:
            item["self"] = item["uid"] == self_id
            mark_self(item["parts"], self_id)
            mark_forwarded(item["parts"], self_id)


async def nickname(bot: Any, group_id: Any, uid: str) -> str:
    """What QQ calls somebody, or an empty string; private chats have no group."""
    action, where = "get_stranger_info", {}
    if group_id:
        action, where = "get_group_member_info", {"group_id": int(group_id)}
    try:
        info = await asyncio.wait_for(
            bot.call_action(action, **where, user_id=int(uid)), NAME_TIMEOUT
        )
    except Exception as error:
        logger.warning(f"Could not ask for the name of someone: {error}")
        return ""
    info = info if isinstance(info, dict) else {}
    return str(info.get("card") or info.get("nickname") or "")


async def poke(bot: Any, chat: str, uid: str) -> None:
    """Poke somebody.

    Args:
        bot: The QQ connection.
        chat: The chat it happens in.
        uid: Who gets poked.

    Raises:
        Exception: When QQ refuses or does not answer.
    """
    _, kind, target = chat.split(":", 2)
    if kind == "GroupMessage":
        call = bot.call_action("group_poke", group_id=int(target), user_id=int(uid))
    else:
        call = bot.call_action("friend_poke", user_id=int(uid))
    await asyncio.wait_for(call, POKE_TIMEOUT)


async def react(bot: Any, mid: str, code: str) -> None:
    """Put a small face or an emoji below a message.

    Args:
        bot: The QQ connection.
        mid: Platform ID of the message.
        code: What QQ calls the reaction.

    Raises:
        Exception: When QQ refuses or does not answer.
    """
    call = bot.call_action(
        "set_msg_emoji_like", message_id=int(mid), emoji_id=code, set=True
    )
    await asyncio.wait_for(call, POKE_TIMEOUT)


async def send_forward(
    bot: Any,
    chat: str,
    messages: list[tuple[str, bytes]],
    *,
    uid: str,
    name: str,
    title: str,
    summary: str,
) -> None:
    """Send lines with a picture each, folded into one merged forward.

    Args:
        bot: The QQ connection.
        chat: The chat it goes to.
        messages: Text and picture of each message inside.
        uid: QQ number of the bot, who seems to have written them.
        name: What the bot is called.
        title: What the card says at the top.
        summary: What it says at the bottom.

    Raises:
        Exception: When QQ refuses or does not answer.
    """
    _, kind, target = chat.split(":", 2)
    group = kind == "GroupMessage"
    nodes = [
        {
            "type": "node",
            "data": {
                "user_id": uid,
                "nickname": name,
                "content": [
                    {"type": "text", "data": {"text": text}},
                    {
                        "type": "image",
                        "data": {
                            "file": f"base64://{base64.b64encode(picture).decode()}"
                        },
                    },
                ],
            },
        }
        for text, picture in messages
    ]
    await bot.call_action(
        "send_group_forward_msg" if group else "send_private_forward_msg",
        **{"group_id" if group else "user_id": int(target)},
        messages=nodes,
        source=title,
        prompt=title,
        summary=summary,
        # QQ shows the first four lines of the card.
        news=[{"text": text} for text, _ in messages[:4]],
    )


def poke_part(raw: dict[str, Any], names: dict[str, str]) -> tuple[str, Part]:
    """Read a poke notice.

    Args:
        raw: The notice.
        names: Known nicknames by QQ number.

    Returns:
        Who poked, and the poke.
    """
    # In private chats "user_id" is always the other person.
    uid = str(raw.get("sender_id") or raw.get("user_id") or "")
    target = str(raw.get("target_id") or "")
    return uid, {
        "t": "poke",
        "uid": target,
        "name": names.get(target, ""),
        "self": target == str(raw.get("self_id") or ""),
        "action": str(raw.get("action") or "戳了戳")[:20],
        "suffix": str(raw.get("suffix") or "")[:40],
        # The little picture QQ shows for the action.
        "img": str(raw.get("action_img_url") or "")[:300],
        "count": 1,
    }


def sent_parts(action: str, params: dict[str, Any]) -> tuple[list[Part], str]:
    """What a send request shows in the chat.

    Returns:
        The parts and the quoted message ID.
    """
    if "forward" in action:
        items = forward_items(params.get("messages"))
        return [{"t": "forward", "items": items}] if items else [], ""
    message = params.get("message")
    if isinstance(message, dict):
        message = [message]
    return parse_segments(message)


def image_bytes(part: Part) -> bytes | None:
    """Picture data embedded in a send request."""
    source = str(part.get("file") or "")
    if not source.startswith("base64://"):
        return None
    try:
        return base64.b64decode(source.removeprefix("base64://"))
    except (ValueError, binascii.Error):
        return None


class SendRecorder:
    """Reports every message that leaves through the QQ connection.

    All sends of AstrBot and its plugins end in the bot object's
    ``call_action``, so wrapping it there also catches stickers and
    scheduled messages that no hook would show.

    Args:
        on_sent: Called with platform ID, action, parameters and the message
            ID QQ returned (empty when QQ did not confirm in time).
    """

    def __init__(self, on_sent: Callable[[str, str, dict[str, Any], str], None]):
        self.on_sent: Callable[..., None] | None = on_sent
        self.bots: list[Any] = []

    def attach(self, bot: Any, platform_id: str) -> None:
        """Start watching a connection; does nothing when already watched."""
        if bot is None or any(known is bot for known in self.bots):
            return
        current = bot.call_action
        # A wrapper left behind by an earlier load of this plugin.
        original = getattr(current, ORIGINAL, current)

        async def call_action(action: str, **params: Any) -> Any:
            if action not in SEND_ACTIONS:
                return await original(action, **params)
            # A reply may be stopped while QQ is still confirming a message
            # that is already out, so the confirmation is awaited separately.
            sending = asyncio.ensure_future(original(action, **params))
            sending.add_done_callback(
                lambda done: self._settle(done, platform_id, action, params)
            )
            return await asyncio.shield(sending)

        setattr(call_action, ORIGINAL, original)
        bot.call_action = call_action
        self.bots.append(bot)

    def _settle(
        self,
        done: asyncio.Future,
        platform_id: str,
        action: str,
        params: dict[str, Any],
    ) -> None:
        if self.on_sent is None or done.cancelled():
            return
        error, mid = done.exception(), ""
        if error is None:
            result = done.result()
            if isinstance(result, dict) and result.get("message_id"):
                mid = str(result["message_id"])
        elif "timeout" not in str(error).lower():
            return
        # After a timeout QQ only failed to echo the message; it usually arrives.
        try:
            self.on_sent(platform_id, action, params, mid)
        except Exception as problem:
            logger.error(f"Failed to record a sent message: {problem}", exc_info=True)

    def detach(self) -> None:
        """Put the original functions back and stop reporting for good."""
        # Another plugin may have wrapped ours, which then stays in place.
        self.on_sent = None
        for bot in self.bots:
            original = getattr(bot.call_action, ORIGINAL, None)
            if original is not None:
                bot.call_action = original
        self.bots.clear()


class SessionSender:
    """Rewrites what is sent to a chat without answering a message there.

    Scheduled tasks and AstrBot's tool for sending files use
    ``send_by_session``, which none of its hooks shows.

    Args:
        rewrite: Gets the chat and the message, and yields what to send
            instead, one message after the other.
    """

    def __init__(self, rewrite: Callable[[str, Any], AsyncIterator[Any]]):
        self.rewrite = rewrite
        self.platforms: list[Any] = []

    def attach(self, platform: Any) -> None:
        """Take over a platform; does nothing when that already happened."""
        if any(known is platform for known in self.platforms):
            return

        async def send_by_session(session: Any, message: Any) -> None:
            async for part in self.rewrite(str(session), message):
                await type(platform).send_by_session(platform, session, part)

        platform.send_by_session = send_by_session
        self.platforms.append(platform)

    def detach(self) -> None:
        """Let the platforms send by themselves again."""
        for platform in self.platforms:
            vars(platform).pop("send_by_session", None)
        self.platforms.clear()
