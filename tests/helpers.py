"""Short ways to make chat data. All names and numbers are made up."""

from itertools import count

from astrbot_plugin_read_the_room.core.models import Message
from astrbot_plugin_read_the_room.core.store import Store

CHAT = "qq:GroupMessage:1"
# 2026-03-02 12:00 in China.
NOON = 1772424000
WANG, LI, HUA = "10001", "10002", "10003"
NAMES = {WANG: "青柠", LI: "星屿", HUA: "鹿鸣"}
_ids = count(1)


def message(uid: str, text: str = "", **fields) -> Message:
    """A message of one person, or of the bot when ``uid`` is empty."""
    number = next(_ids)
    parts = fields.pop("parts", None) or [{"t": "text", "text": text}]
    return Message(
        chat=fields.pop("chat", CHAT),
        uid=uid,
        name=fields.pop("name", NAMES.get(uid, "云朵")),
        ts=fields.pop("ts", NOON + number),
        parts=parts,
        mid=fields.pop("mid", f"m{number}"),
        is_self=not uid,
        **fields,
    )


def chat_with(*messages: Message) -> Store:
    """A database in memory that holds some messages."""
    store = Store(":memory:")
    for item in messages:
        store.add(item)
    return store
