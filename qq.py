"""The OneBot side: reading raw events and noticing everything the bot sends."""

from __future__ import annotations

import asyncio
import base64
import binascii
from collections.abc import Callable
from typing import Any

from astrbot.api import logger

from .core.models import Part
from .core.segments import parse_segments

ORIGINAL = "_read_the_room_original"
SEND_ACTIONS = {
    "send_group_msg",
    "send_private_msg",
    "send_msg",
    "send_group_forward_msg",
    "send_private_forward_msg",
}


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


def sent_parts(action: str, params: dict[str, Any]) -> tuple[list[Part], str]:
    """What a send request shows in the chat.

    Returns:
        The parts and the quoted message ID.
    """
    if "forward" in action:
        lines = []
        for node in params.get("messages") or []:
            data = node.get("data") or {} if isinstance(node, dict) else {}
            parts, _ = parse_segments(data.get("content") or data.get("message"))
            text = "".join(str(part.get("text") or "") for part in parts).strip()
            if text:
                lines.append(text)
        return [{"t": "forward", "text": "\n".join(lines)}], ""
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
