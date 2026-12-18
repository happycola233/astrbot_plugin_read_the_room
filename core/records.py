"""Remember what the model looked up, whatever provider answered.

Providers run web searches on their own servers and AstrBot keeps only the
final text. Without a trace the bot later believes it made things up, so the
calls are noted next to its message in the chat log.
"""

from __future__ import annotations

import re
from typing import Any

# The block the "Claude 工具记录" plugin puts in front of a reply.
RECORD_PATTERN = re.compile(r"<工具记录[^>]*>(.*?)</工具记录>", re.S)
MAX_CHARS = 300


def _get(source: Any, key: str, default: Any = None) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


def lookups(raw: Any, text: str = "") -> list[str]:
    """Searches and pages behind one model answer.

    Args:
        raw: The provider's raw response: OpenAI Responses, Anthropic
            Messages or Gemini.
        text: The answer text, which may hold a ``<工具记录>`` block.

    Returns:
        Short notes such as ``搜了「…」``, without duplicates.
    """
    notes: list[str] = []
    match = RECORD_PATTERN.search(text or "")
    if match:
        notes += [line.strip() for line in match.group(1).splitlines() if line.strip()]
    # OpenAI Responses: output items; Anthropic: content blocks.
    for item in _list(_get(raw, "output")) + (
        [] if match else _list(_get(raw, "content"))
    ):
        kind = str(_get(item, "type") or "")
        if kind == "web_search_call":
            action = _get(item, "action")
            for query in _list(_get(action, "queries")) or [_get(action, "query")]:
                if query:
                    notes.append(f"搜了「{query}」")
            if _get(action, "url"):
                notes.append(f"看了 {_get(action, 'url')}")
        elif kind == "server_tool_use":
            payload = _get(item, "input") or {}
            if _get(payload, "query"):
                notes.append(f"搜了「{_get(payload, 'query')}」")
            elif _get(payload, "url"):
                notes.append(f"看了 {_get(payload, 'url')}")
    # Gemini: grounding metadata of the first candidate.
    for candidate in _list(_get(raw, "candidates"))[:1]:
        metadata = _get(candidate, "grounding_metadata")
        for query in _list(_get(metadata, "web_search_queries")):
            notes.append(f"搜了「{query}」")
    return list(dict.fromkeys(notes))


def note_text(notes: list[str]) -> str:
    """The notes as one line for the chat log."""
    if not notes:
        return ""
    text = "；".join(notes)
    return "你当时查过：" + (text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "…")
