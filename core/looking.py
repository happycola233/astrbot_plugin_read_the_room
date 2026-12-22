"""Let the reply model look at a picture itself when words are not enough.

The log says in one line what a picture shows. That line was written once,
before anybody knew what would be asked about it. From the number in the log
this finds the picture and makes a version that can be read.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import prompts
from .models import Message, Seen
from .people import clean_name, find_members
from .pictures import PIECES, PictureFiles, look_closely
from .store import Store

# With more pictures than this in a message, the model has to say which.
AT_ONCE = 3
# So much of each description is repeated when there are many to choose from.
CHOICE_CHARS = 40
MYSELF = frozenset(("你", "我", "自己", "你自己", "我自己"))


@dataclass(slots=True)
class Answer:
    """What one look brought: a text, and the pictures that go with it."""

    text: str
    views: list[bytes] = field(default_factory=list)
    seen: list[Seen] = field(default_factory=list)


def _without_pictures(store: Store, message: Message) -> str:
    text = f"#{message.no} 里没有图片。"
    quoted = store.by_mid(message.chat, message.reply_to) if message.reply_to else None
    if quoted is not None and quoted.images() and not quoted.hidden:
        text += f"它引用的 #{quoted.no} 里有。"
    return text


def look_at(
    store: Store,
    files: PictureFiles,
    chat: str,
    number: int,
    *,
    which: int = 0,
    part: int = 0,
) -> Answer:
    """Show the pictures of a message.

    Args:
        store: The database.
        files: The picture files.
        chat: Chat ID.
        number: Number of the message.
        which: Which of its pictures, from 1; 0 for all of them.
        part: See ``look_closely``.

    Returns:
        The pictures, or only a text saying why there are none.
    """
    message = store.by_no(chat, number)
    if message is None or message.hidden:
        return Answer(f"没有 #{number} 这条消息。")
    if message.recalled:
        return Answer(f"#{number} 撤回了，不能再看。")
    pictures = message.images()
    if not pictures:
        return Answer(_without_pictures(store, message))
    captions = store.captions([message])
    said = [captions.get(str(part.get("key") or ""), "") for part in pictures]
    if which < 0 or which > len(pictures):
        return Answer(f"#{number} 里只有 {len(pictures)} 张图。")
    if not which and len(pictures) > AT_ONCE:
        choices = [
            f"{place}. {text[:CHOICE_CHARS] or '（没有说明）'}"
            for place, text in enumerate(said, 1)
        ]
        head = f"#{number} 里有 {len(pictures)} 张图，把 which 填成第几张再看："
        return Answer("\n".join([head, *choices]))
    chosen = [which] if which else list(range(1, len(pictures) + 1))
    lines, answer = [], Answer("")
    for place in chosen:
        key = str(pictures[place - 1].get("key") or "")
        row = store.image(key) if key else None
        path = files.closest(key, row["path"]) if row is not None else None
        name = f"第 {place} 张" if len(pictures) > 1 else f"#{number} 的图"
        if path is None:
            lines.append(f"{name}：文件已经不在了，看不了，只剩说明：{said[place - 1]}")
            continue
        look = look_closely(path, part, PIECES if len(chosen) == 1 else 1)
        more = f"{look.more}。" if look.more else ""
        # The description is in the log already. Repeating it here would only
        # invite reading its mistakes into the picture.
        lines.append(f"{name}：{'、'.join(look.names)}。{more}")
        answer.views += look.views
        answer.seen.append(Seen(number, place, key))
    if answer.views:
        lines += [prompts.LOOKED, prompts.NOTE_FIX]
    answer.text = "\n".join(lines)
    return answer


def find_face(store: Store, chat: str, person: str, bot: str) -> tuple[str, str]:
    """Whose avatar is meant.

    Args:
        store: The database.
        chat: Chat ID.
        person: The name or QQ number the model gave.
        bot: The bot's name.

    Returns:
        QQ number and name; without a number, a text saying what is wrong.
    """
    person = person.strip().lstrip("@")
    if person in MYSELF or person == bot:
        return store.get_meta(f"me:{chat}"), "你自己"
    found = find_members(store.members(chat), person)
    if not found:
        return "", f"没有找到叫「{person}」的人。"
    names = [member["call"] or clean_name(member["name"]) for member in found]
    if len(found) > 1:
        return "", f"叫「{person}」的不止一个：{'、'.join(names[:8])}。写清楚是谁。"
    return found[0]["uid"], names[0]
