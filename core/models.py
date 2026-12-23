"""Plain data passed between the plugin's modules.

Nothing under ``core`` imports AstrBot, so everything here can be tested and
replayed against real chat logs without a running bot.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

# A message is a list of parts, each a small JSON-serialisable dict:
#   {"t": "text", "text": "..."}
#   {"t": "at", "uid": "123", "name": "..."}          uid "all" = everyone
#   {"t": "face", "name": "汪汪"}
#   {"t": "image", "key": "<sha1>", "sticker": bool, "hint": "[贴贴]"}
#   {"t": "voice", "text": "..."}   {"t": "video"}   {"t": "file", "name": ""}
#   {"t": "card", "text": "..."}
#   {"t": "forward", "items": [{"uid": "", "name": "", "ts": 0, "parts": [...]}]}
#       or {"t": "forward", "text": "..."} when it could not be opened
#   {"t": "poke", "uid": "123", "name": "", "action": "戳了戳", "suffix": "",
#    "img": "https://...", "count": 1}
#   {"t": "other", "text": "[骰子]"}
Part = dict[str, Any]


def pictures_in(parts: Iterable[Part]) -> Iterator[Part]:
    """All image parts in reading order, also those inside merged forwards."""
    for part in parts:
        if part.get("t") == "image":
            yield part
        for item in part.get("items") or []:
            yield from pictures_in(item["parts"])


@dataclass(slots=True)
class Message:
    """One chat message, as it is stored and shown to the models."""

    chat: str
    uid: str
    name: str
    ts: float
    parts: list[Part] = field(default_factory=list)
    mid: str = ""
    reply_to: str = ""
    is_self: bool = False
    # When it was withdrawn, and by whom when not by its sender.
    recalled: float = 0
    recalled_by: str = ""
    # Kept for the page only: the sender is on the ignore list.
    hidden: bool = False
    # For the bot's own messages: what it looked up, or who sent it.
    note: str = ""
    # What people put below it, in that order: {"code": "76", "uids": ["123"]}.
    # The bot is in there with an empty QQ number, like in ``uid``.
    reactions: list[dict[str, Any]] = field(default_factory=list)
    # Running number within the chat, shown to the models as "#no".
    no: int = 0
    id: int = 0

    def images(self) -> list[Part]:
        """The image parts of the message, also those inside merged forwards."""
        return list(pictures_in(self.parts))

    def has(self, kind: str) -> bool:
        """Whether the message has a part of this kind."""
        return any(part.get("t") == kind for part in self.parts)

    def text(self) -> str:
        """The typed text only, without markers for other content."""
        return "".join(
            str(part.get("text") or "")
            for part in self.parts
            if part.get("t") == "text"
        ).strip()


@dataclass(slots=True)
class Decision:
    """Whether to speak now, to whom, and about what."""

    reply: bool
    to: list[int] = field(default_factory=list)
    # Instead of an answer: number of the message whose sender gets a poke.
    poke: int = 0
    point: str = ""
    reason: str = ""
    # "called" when someone addressed the bot, "gate" when a model decided,
    # "skip" when the messages were too trivial to ask.
    source: str = "gate"
    # They only used its name, so it may turn out that nobody asked the bot.
    optional: bool = False
    error: str = ""
    # ID in the decision log, and what to show there.
    log: int = 0
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Seen:
    """A picture the model really saw, not only its description."""

    # The message it is in, and which of its pictures it is, from 1.
    number: int
    place: int
    key: str


@dataclass(slots=True)
class Attached:
    """A picture that goes along with a reply request."""

    picture: Seen
    # Nobody asked about it; it only was posted around the same time.
    aside: bool = False
    # The files the model gets, and how many pieces there are of a long picture.
    files: list[str] = field(default_factory=list)
    pieces: int = 1


@dataclass(frozen=True, slots=True)
class Fix:
    """A better description for a picture; ``place`` is 0 when left out."""

    number: int
    place: int
    text: str


@dataclass(slots=True)
class Reply:
    """The model's answer after its markers were taken apart."""

    text: str = ""
    sticker: str = ""
    # QQ numbers of the people to poke.
    pokes: list[str] = field(default_factory=list)
    # What to put below which message: its number, 0 for the one that is being
    # answered, and what QQ calls the reaction.
    reactions: list[tuple[int, str]] = field(default_factory=list)
    silent: bool = False
    fixes: list[Fix] = field(default_factory=list)
