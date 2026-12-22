"""Turn OneBot message segments into parts.

The raw segments are used instead of AstrBot's components because the QQ
adapter drops store stickers ("mface") and the fields that tell a sticker
from a photo.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .faces import FACE_NAMES
from .models import Part

# OneBot image sub types that are stickers: custom emoji, 斗图, sticker.
STICKER_SUB_TYPES = {"1", "3", "7"}
URL_FIELDS = ("jumpUrl", "qqdocurl", "url")
FORWARD_START = "[合并转发]"
FORWARD_END = "[合并转发结束]"
VOICE_TAG = "[语音]"
SIMPLE_SEGMENTS = {
    "dice": "[骰子]",
    "rps": "[猜拳]",
    "shake": "[窗口抖动]",
    "location": "[位置]",
    "music": "[音乐分享]",
    "contact": "[推荐联系人]",
}


def is_sticker(data: dict[str, Any]) -> bool:
    """Whether an image segment is a sticker rather than a photo."""
    sub_type = data.get("sub_type", data.get("subType"))
    return str(sub_type) in STICKER_SUB_TYPES or "表情" in str(
        data.get("summary") or ""
    )


def card_text(payload: Any) -> str:
    """The readable part of a share card: title, description and link."""
    try:
        card = json.loads(payload) if isinstance(payload, str) else payload
    except ValueError:
        return ""
    if not isinstance(card, dict):
        return ""
    prompt = str(card.get("prompt") or "").strip()
    title = description = url = ""
    meta = card.get("meta")
    for body in meta.values() if isinstance(meta, dict) else []:
        if not isinstance(body, dict):
            continue
        title = title or str(body.get("title") or "").strip()
        description = description or str(body.get("desc") or "").strip()
        for key in URL_FIELDS:
            link = str(body.get(key) or "").strip()
            if link and not url:
                url = link if "://" in link else f"https://{link}"
    pieces: list[str] = []
    for piece in (prompt, title, description):
        # The prompt usually repeats the title inside brackets.
        if piece and not any(piece in seen for seen in pieces):
            pieces.append(piece)
    text = " / ".join(pieces)[:200]
    # Links carry tracking parameters that are longer than the rest.
    url = url.split("?", 1)[0][:200]
    return f"{text} {url}".strip()


def forward_items(nodes: Any) -> list[dict[str, Any]]:
    """The messages inside a merged forward.

    Args:
        nodes: What QQ returned for it, or the ``node`` segments that are
            being sent.

    Returns:
        Sender, time and parts of every message with content.
    """
    items = []
    for node in nodes if isinstance(nodes, list) else []:
        data = node.get("data") if isinstance(node, dict) and "data" in node else node
        if not isinstance(data, dict):
            continue
        sender = data.get("sender")
        sender = sender if isinstance(sender, dict) else {}
        parts, _ = parse_segments(data.get("message") or data.get("content"))
        if not parts:
            continue
        uid = data.get("user_id") or data.get("uin") or sender.get("user_id") or ""
        name = (
            sender.get("card")
            or sender.get("nickname")
            or data.get("nickname")
            or data.get("name")
            or ""
        )
        items.append(
            {
                "uid": str(uid),
                "name": str(name)[:60],
                "ts": float(data.get("time") or 0),
                "parts": parts,
            }
        )
    return items


def parse_segments(
    segments: Any,
    *,
    names: dict[str, str] | None = None,
    voice_text: str = "",
    forward_texts: list[str] | None = None,
) -> tuple[list[Part], str]:
    """Convert raw segments to parts.

    Args:
        segments: The ``message`` list of a OneBot event or send request.
        names: Known nicknames by QQ number, for @ mentions.
        voice_text: Transcript of the voice message, when there is one.
        forward_texts: Expanded text of each merged forward, in order.

    Returns:
        The parts and the ID of the quoted message, or an empty string.
    """
    names = names or {}
    forwards = list(forward_texts or [])
    parts: list[Part] = []
    reply_to = ""
    if isinstance(segments, str):
        segments = [{"type": "text", "data": {"text": segments}}]
    for segment in segments if isinstance(segments, list) else []:
        if not isinstance(segment, dict):
            continue
        kind = str(segment.get("type") or "")
        data = segment.get("data")
        data = data if isinstance(data, dict) else {}
        if kind == "text":
            text = str(data.get("text") or "")
            if text:
                parts.append({"t": "text", "text": text})
        elif kind == "reply":
            reply_to = str(data.get("id") or "")
        elif kind == "at":
            uid = str(data.get("qq") or "")
            name = names.get(uid) or str(data.get("name") or "").lstrip("@")
            parts.append({"t": "at", "uid": uid, "name": name})
        elif kind == "face":
            raw = data.get("raw")
            label = str(raw.get("faceText") or "") if isinstance(raw, dict) else ""
            try:
                name = FACE_NAMES.get(int(data.get("id") or -1), "")
            except (TypeError, ValueError):
                name = ""
            parts.append({"t": "face", "name": name or label.lstrip("/") or "表情"})
        elif kind in ("image", "mface"):
            parts.append(
                {
                    "t": "image",
                    "key": "",
                    "sticker": kind == "mface" or is_sticker(data),
                    "hint": str(data.get("summary") or "").strip("[] "),
                    "url": str(data.get("url") or ""),
                    "file": str(data.get("file") or ""),
                }
            )
        elif kind == "record":
            parts.append({"t": "voice", "text": voice_text})
        elif kind == "video":
            parts.append({"t": "video"})
        elif kind == "file":
            name = data.get("name") or data.get("file_name") or data.get("file") or ""
            parts.append({"t": "file", "name": str(name)[:80]})
        elif kind in ("json", "xml", "share"):
            text = card_text(data.get("data")) if kind == "json" else ""
            if kind == "share":
                text = f"{data.get('title') or ''} {data.get('url') or ''}".strip()
            parts.append({"t": "card", "text": text})
        elif kind == "node":
            if not parts or parts[-1].get("t") != "forward":
                parts.append({"t": "forward", "items": []})
            parts[-1]["items"] += forward_items([segment])
        elif kind == "forward":
            part = {"t": "forward", "text": forwards.pop(0) if forwards else ""}
            # Some QQ clients send the content along, others only an ID.
            if items := forward_items(data.get("content")):
                part = {"t": "forward", "items": items}
            elif data.get("id"):
                part["id"] = str(data["id"])
            parts.append(part)
        elif kind == "markdown":
            text = str(data.get("content") or data.get("markdown") or "")
            if text:
                parts.append({"t": "text", "text": text})
        elif kind == "poke":
            parts.append({"t": "other", "text": "[戳一戳]"})
        else:
            parts.append({"t": "other", "text": SIMPLE_SEGMENTS.get(kind, f"[{kind}]")})
    return parts, reply_to


def forward_bodies(texts: list[str]) -> list[str]:
    """Merged-forward bodies that QQ 消息增强 expanded into plain text."""
    bodies = []
    for text in texts:
        for match in re.finditer(
            re.escape(FORWARD_START) + r"(.*?)" + re.escape(FORWARD_END), text, re.S
        ):
            bodies.append(match.group(1).strip())
    return bodies


def voice_transcript(texts: list[str]) -> str:
    """Speech-to-text result left in the processed message, without its tag."""
    for text in texts:
        if text.strip():
            return text.strip().removeprefix(VOICE_TAG).strip()
    return ""
