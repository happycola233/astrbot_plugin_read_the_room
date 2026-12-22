"""Decide whether to speak: build the question and read the answer."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Container

from . import prompts
from .models import Decision, Message
from .render import Log, span_label

FILLER_PATTERN = re.compile(r"[\W_哈草嗯啊哦呃hH]+")
# A message that is nothing but a link.
LINK_PATTERN = re.compile(r"\s*(?:https?://|(?:[a-z0-9-]+\.)+[a-z]+/)[!-~]+\s*", re.I)
# The bot counts as part of the conversation for this long after it spoke.
JUST_SPOKE_MESSAGES = 3
JUST_SPOKE_SECONDS = 300


def speak_lines(text: str, level: int) -> str:
    """The reasons to speak that count at a level of talkativeness.

    Args:
        text: One reason per line, the most important first.
        level: How talkative the bot is, 1 to 5; 5 uses all of them.

    Returns:
        The lines from the top.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    return "\n".join(lines[: math.ceil(len(lines) * (level + 1) / 6)])


def gate_system(
    bot: str, level: int, texts: prompts.Texts, report: bool = False
) -> str:
    """System prompt of the deciding model.

    Args:
        bot: The bot's name.
        level: How talkative the bot is, 1 to 5.
        texts: The editable texts.
        report: Whether the bot can draw the numbers of the chat.

    Returns:
        The prompt.
    """
    speak = speak_lines(prompts.own(texts, "speak", bot), level)
    if report and level > 1:
        speak += "\n" + prompts.GATE_REPORT.format(bot=bot)
    rules = prompts.GATE_SYSTEM.format(
        bot=bot,
        brief=prompts.own(texts, "brief", bot),
        speak=speak,
        quiet=prompts.own(texts, "quiet", bot),
        doubt=prompts.DOUBT.get(level, prompts.DOUBT[3]),
    )
    return rules + prompts.GATE_FORMAT.replace("{bot}", bot)


def gate_status(bot: str, messages: list[Message], joined: int) -> str:
    """What the bot did lately, in one line.

    Args:
        bot: The bot's name.
        messages: The messages shown to the model.
        joined: How often the bot joined in by itself in the last hour.

    Returns:
        The status line.
    """
    later = 0
    for last in reversed(messages):
        if last.is_self:
            break
        later += 1
    else:
        return f"{bot}最近没说过话。"
    text = (
        f"{bot}上次说话是 {span_label(messages[-1].ts - last.ts)}前的 #{last.no}，"
        f"之后群里说了 {later} 条。"
    )
    if joined:
        text += f"最近一小时{bot}主动插话 {joined} 次。"
    return text


def is_trivial(messages: list[Message]) -> bool:
    """Whether some messages hold nothing worth asking the model about.

    That is pictures or links without a word, "？", "哈哈哈" and the like.
    """
    for message in messages:
        if any(part.get("t") in ("voice", "card", "forward") for part in message.parts):
            return False
        text = LINK_PATTERN.sub("", message.text())
        if len(FILLER_PATTERN.sub("", text)) > 1:
            return False
    return True


def just_spoke(messages: list[Message], first_new: int) -> bool:
    """Whether the bot took part in the chat right before a message.

    Args:
        messages: The chat, oldest first.
        first_new: Number of the message.
    """
    index = next((i for i, m in enumerate(messages) if m.no == first_new), 0)
    return any(
        m.is_self and messages[index].ts - m.ts < JUST_SPOKE_SECONDS
        for m in messages[max(0, index - JUST_SPOKE_MESSAGES) : index]
    )


def gate_user(
    log: Log,
    messages: list[Message],
    quoted: dict[str, Message],
    new_from: int,
    status: str,
    people: str,
    note: str = "",
) -> str:
    """The chat log with the undecided messages marked.

    Args:
        log: Renders the messages.
        messages: The messages, oldest first.
        quoted: Quoted messages by platform ID.
        new_from: Number of the first undecided message.
        status: See ``gate_status``.
        people: Other names of the people in the log, one per line.
        note: What else to mind this time.
    """
    return prompts.GATE_USER.format(
        people=f"{prompts.GATE_PEOPLE_HEAD}\n{people}\n\n" if people else "",
        log=log.lines(
            messages,
            quoted,
            new_from=new_from,
            new_label=prompts.GATE_NEW_LABEL,
            limit=200,
        ),
        status=f"{status}\n{note}".strip(),
    )


def parse_gate(text: str, allowed: set[int], pokes: Container[int] = ()) -> Decision:
    """Read the model's JSON answer.

    Args:
        text: The model's reply.
        allowed: Numbers of the messages that may be answered; a decision to
            speak must point at one of them.
        pokes: Numbers of the messages that were pokes at the bot; only those
            may be answered with a poke.

    Returns:
        The decision. Anything unreadable means staying quiet.
    """
    data = None
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text or ""):
        try:
            found, _ = decoder.raw_decode(text, match.start())
        except ValueError:
            continue
        # A model that thinks aloud puts its final answer last.
        if isinstance(found, dict) and "reply" in found:
            data = found
    if data is None:
        return Decision(False, error="没有读到判断结果")
    reason = str(data.get("reason") or "").strip()[:60]
    reply = data.get("reply")
    if isinstance(reply, str):
        reply = reply.strip().lower() in ("true", "yes", "1", "是")
    if not reply:
        poke = re.search(r"\d+", str(data.get("poke") or ""))
        number = int(poke.group()) if poke else 0
        return Decision(False, poke=number if number in pokes else 0, reason=reason)
    raw = data.get("to")
    targets = []
    for item in raw if isinstance(raw, list) else [raw]:
        match = re.search(r"\d+", str(item))
        if (
            match
            and int(match.group()) in allowed
            and int(match.group()) not in targets
        ):
            targets.append(int(match.group()))
    if not targets:
        return Decision(False, reason=reason, error="没说清要接哪条消息")
    return Decision(
        True,
        to=targets[:3],
        point=str(data.get("point") or "").strip()[:120],
        reason=reason,
    )
