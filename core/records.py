"""Remember what the model looked up, whatever provider answered.

Providers run web searches on their own servers and AstrBot keeps only the
final text. Without a trace the bot later believes it made things up, so the
calls are noted next to its message in the chat log.
"""

from __future__ import annotations

import json
import re
from typing import Any

# The block "Claude 工具记录" and "GPT 联网" put in front of a reply.
RECORD_PATTERN = re.compile(r"<工具记录[^>]*>(.*?)</工具记录>", re.S)
# One line of it: the tool, what it was asked and what came of it.
CALL_PATTERN = re.compile(r"(web_search|web_fetch) ?(「.*?」|\S+)(?:\s*→\s*(.*))?")
# Function tools that search the web or open pages, whichever plugin has them.
WEB_TOOL_PATTERN = re.compile(r"web|page|fetch|browse|url", re.I)
FAILED_PATTERN = re.compile(r"\s*(?:没打开|没搜到|error\b)", re.I)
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
    items = [*_list(_get(raw, "output")), *_list(_get(raw, "content"))]
    for item in [] if match else items:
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


def tool_lookups(messages: list[Any]) -> list[str]:
    """Searches and pages that went through AstrBot's function tools.

    Args:
        messages: The messages of an agent run.

    Returns:
        Notes like those of :func:`lookups`.
    """
    answers = {
        _get(m, "tool_call_id"): str(_get(m, "content") or "")
        for m in messages
        if _get(m, "role") == "tool"
    }
    notes = []
    for message in messages:
        for call in _list(_get(message, "tool_calls")):
            function = _get(call, "function")
            if not WEB_TOOL_PATTERN.search(str(_get(function, "name") or "")):
                continue
            try:
                asked = json.loads(_get(function, "arguments") or "{}")
            except ValueError:
                continue
            failed = FAILED_PATTERN.match(answers.get(_get(call, "id"), ""))
            if url := _get(asked, "url"):
                notes.append(f"没打开 {url}" if failed else f"看了 {url}")
            elif query := _get(asked, "query"):
                notes.append(f"搜「{query}」没成功" if failed else f"搜了「{query}」")
    return list(dict.fromkeys(notes))


def _without_results(note: str) -> str:
    """One lookup without the titles it found."""
    call = CALL_PATTERN.fullmatch(note)
    if call is None:
        return note
    tool, target, outcome = call.groups()
    failed = (outcome or "").startswith(("失败", "没有"))
    if tool == "web_search":
        return f"搜{target}没成功" if failed else f"搜了{target}"
    return f"没打开 {target}" if failed else f"看了 {target}"


def note_text(notes: list[str]) -> str:
    """The notes as one line for the chat log.

    Titles stay out: they are a fraction of what the model read. Asked later,
    it misses its own facts in them and takes back what was right.

    Args:
        notes: What :func:`lookups` found.

    Returns:
        The line, or an empty string without lookups.
    """
    if not notes:
        return ""
    calls = list(dict.fromkeys(map(_without_results, notes)))
    # A provider does not tell when its own try at a page failed.
    failed = {call.removeprefix("没打开 ") for call in calls if "没打开 " in call}
    calls = [call for call in calls if call.removeprefix("看了 ") not in failed]
    text = "；".join(calls)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "…"
    if any(call.startswith(("搜了", "看了")) for call in calls):
        return f"你当时真的查过，上面的话是照查到的内容说的：{text}"
    return f"你当时查过：{text}"
