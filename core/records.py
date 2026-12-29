"""Remember which tools the bot used, whatever model answered.

Models search the web on their provider's servers, and AstrBot keeps only the
final text. Without a trace the bot later believes it made things up, so what
it did is noted below its message in the chat log.
"""

from __future__ import annotations

import re
from typing import Any

# The block "GPT 联网" puts in front of an answer it stores in AstrBot's history.
RECORD_PATTERN = re.compile(r"\s*<工具记录[^>]*>(.*?)</工具记录>\s*", re.S)
# One line of it: the tool, what it was asked and what came of it.
CALL_PATTERN = re.compile(r"(web_search|web_fetch) ?(「.*?」|\S+)(?:\s*→\s*(.*))?")
# Function tools that search the web or open pages, whichever plugin has them.
WEB_TOOL_PATTERN = re.compile(r"web|page|fetch|browse|url", re.I)
FAILED_PATTERN = re.compile(r"\s*(?:没打开|没搜到|error\b)", re.I)
# What the log shows without a note: a message taken back, the picture drawn,
# or the text that was sent.
SHOWN = frozenset(("recall_message", "draw_report", "paint_image", "send_message_to_user"))
LOOKED = ("搜了", "看了", "翻了")
MISSED = ("搜「", "没打开 ")
MAX_ASKED = 60
MAX_CHARS = 300


def _get(source: Any, key: str, default: Any = None) -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


def _searched(query: Any, failed: bool) -> str:
    return f"搜「{query}」没成功" if failed else f"搜了「{query}」"


def _opened(url: Any, failed: bool) -> str:
    return f"没打开 {url}" if failed else f"看了 {url}"


def without_record(text: str) -> str:
    """An answer without the block that lists its searches."""
    return RECORD_PATTERN.sub("\n", text).strip()


def only_record(text: str) -> str:
    """The block that lists the searches of an answer, without the answer."""
    found = RECORD_PATTERN.search(text)
    return found.group().strip() if found else ""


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
        lines = map(str.strip, match.group(1).splitlines())
        notes += [_from_record(line) for line in lines if line]
    # OpenAI Responses: output items.
    for item in [] if match else _list(_get(raw, "output")):
        if _get(item, "type") != "web_search_call":
            continue
        action = _get(item, "action")
        for query in _list(_get(action, "queries")) or [_get(action, "query")]:
            if query:
                notes.append(_searched(query, False))
        if _get(action, "url"):
            notes.append(_opened(_get(action, "url"), False))
    if not match:
        notes += _claude_lookups(_list(_get(raw, "content")))
    # Gemini: grounding metadata of the first candidate.
    for candidate in _list(_get(raw, "candidates"))[:1]:
        metadata = _get(candidate, "grounding_metadata")
        for query in _list(_get(metadata, "web_search_queries")):
            notes.append(_searched(query, False))
    return list(dict.fromkeys(notes))


def _claude_lookups(blocks: list[Any]) -> list[str]:
    errors = {
        _get(block, "tool_use_id"): str(_get(_get(block, "content"), "error_code", ""))
        for block in blocks
        if str(_get(block, "type")).endswith("_tool_result")
    }
    notes = []
    for block in blocks:
        error = errors.get(_get(block, "id"), "")
        # Claude gets the arguments wrong at times and tries again at once.
        if _get(block, "type") != "server_tool_use" or error == "invalid_tool_input":
            continue
        asked = _get(block, "input") or {}
        if query := _get(asked, "query"):
            notes.append(_searched(query, bool(error)))
        elif url := _get(asked, "url"):
            notes.append(_opened(url, bool(error)))
        else:
            notes.append("运行了代码")
    return notes


def after_searching(blocks: list[Any]) -> str | None:
    """What Claude says once it is done with its own tools.

    Before each search it writes a line such as "let me check", and AstrBot
    glues all of it together.

    Args:
        blocks: The content of its raw answer.

    Returns:
        The text after the last search that anything was said after, or None
        when there was no search.
    """
    said, last, searched = "", "", False
    for block in blocks:
        kind = str(_get(block, "type") or "")
        if kind == "text":
            said += str(_get(block, "text") or "")
        elif kind == "server_tool_use" or kind.endswith("_tool_result"):
            searched, last, said = True, said if said.strip() else last, ""
    return (said if said.strip() else last).strip() if searched else None


def _asked(arguments: dict[str, Any]) -> str:
    """The arguments of a tool in a few words."""
    words = " ".join(str(value) for value in arguments.values() if value)
    words = " ".join(words.split())
    return words if len(words) <= MAX_ASKED else words[:MAX_ASKED] + "…"


def tool_notes(calls: list[dict[str, Any]]) -> list[str]:
    """What the bot did with function tools, its own and those of others.

    What it remembered or forgot is not repeated: somebody may have wanted
    just that not to be written anywhere.

    Args:
        calls: Name, arguments and result of every call, with a note when the
            tool itself knows best what it did.

    Returns:
        Notes like those of :func:`lookups`.
    """
    notes = []
    for call in calls:
        name, asked = call["name"], call.get("args") or {}
        result = str(call.get("result") or "")
        failed = bool(FAILED_PATTERN.match(result))
        if name in SHOWN:
            continue
        if name == "search_chat":
            around = f"#{asked['around']} 前后" if asked.get("around") else ""
            words = [asked.get(key) for key in ("keywords", "person", "day")]
            found = " ".join(str(word) for word in (around, *words) if word)
            notes.append("翻了以前的聊天记录" + (f"「{found}」" if found else ""))
        elif name == "look_at_picture":
            notes += [call["note"]] if call.get("note") else []
        elif name in ("remember", "forget"):
            if not result.startswith(("没", "还没")):
                notes.append("记下了一件事" if name == "remember" else "忘掉了一件事")
        elif WEB_TOOL_PATTERN.search(name) and asked.get("url"):
            notes.append(_opened(asked["url"], failed))
        elif WEB_TOOL_PATTERN.search(name) and asked.get("query"):
            notes.append(_searched(asked["query"], failed))
        else:
            words = _asked(asked)
            notes.append(
                f"用了 {name}"
                + (f"（{words}）" if words else "")
                + ("，没成功" if failed else "")
            )
    return list(dict.fromkeys(notes))


def _from_record(line: str) -> str:
    """One line of a ``<工具记录>`` block, without the titles that were found.

    They are a fraction of what the model read. Asked later, it misses its own
    facts in them and takes back what was right.
    """
    call = CALL_PATTERN.fullmatch(line)
    if call is None:
        return line
    tool, target, outcome = call.groups()
    failed = (outcome or "").startswith(("失败", "没有"))
    if tool == "web_search":
        return _searched(target.strip("「」"), failed)
    return _opened(target, failed)


def note_text(notes: list[str]) -> str:
    """The notes as one line for the chat log.

    Args:
        notes: What :func:`lookups` and :func:`tool_notes` found.

    Returns:
        The line, or an empty string without any.
    """
    if not notes:
        return ""
    # A provider does not tell when its own try at a page failed.
    failed = {note.removeprefix("没打开 ") for note in notes if "没打开 " in note}
    calls = [note for note in notes if note.removeprefix("看了 ") not in failed]
    # What it read says more than what it typed to find it, in case of too many.
    calls.sort(key=lambda note: not note.startswith("看了"))
    text = calls[0][:MAX_CHARS]
    for number, call in enumerate(calls[1:], 1):
        if len(text) + len(call) > MAX_CHARS:
            text += f"；还有 {len(calls) - number} 次"
            break
        text += f"；{call}"
    if any(call.startswith(LOOKED) for call in calls):
        return f"你当时真的查过，上面的话是照查到的内容说的：{text}"
    if any(call.startswith(MISSED) for call in calls):
        return f"你当时查过：{text}"
    return f"你当时真的做过：{text}"
