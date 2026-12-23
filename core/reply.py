"""Build the reply request and take the model's answer apart."""

from __future__ import annotations

import re
from collections.abc import Callable, Container, Iterable, Sequence
from dataclasses import dataclass

from . import prompts
from .faces import FACE_IDS, reaction_code
from .models import Attached, Decision, Fix, Message, Reply
from .render import Log, day_label, local_time

SILENT_PATTERN = re.compile(r"[\[【]\s*不回\s*[\]】]")
FIX_PATTERN = re.compile(
    r"\s*[\[【]\s*改说明\s*#?\s*(\d+)(?:\s*-\s*(\d+))?\s*[:：]\s*(.{1,600}?)\s*[\]】]"
    r"[ \t]*(?=\n|$|[\[【])",
    re.S,
)
# The same marker without its end. Nobody in the chat should see it either.
BROKEN_FIX_PATTERN = re.compile(r"\s*[\[【]\s*改说明[^\n]*")
STICKER_PATTERN = re.compile(
    r"\s*[\[【]\s*表情包\s*[:：]\s*([^\[\]【】\n]{1,60})[\]】]\s*"
)
POKE_PATTERN = re.compile(
    r"\s*[\[【]\s*戳一戳\s*[:：]\s*@?\s*([^\[\]【】\n]{1,40}?)\s*[\]】]\s*"
)
# The way pokes look in the log, copied by the model as a line of its own.
LOG_POKE_PATTERN = re.compile(
    r"^[ \t]*[（(]\s*(?:戳了戳|拍了拍|捏了捏|揉了揉|摸了摸)\s*([^（）()\n]{1,40}?)\s*[）)][ \t]*$",
    re.M,
)
MAX_POKES = 2
REACTION_PATTERN = re.compile(
    r"\s*[\[【]\s*贴表情\s*(?:#\s*(\d+))?\s*[:：]\s*([^\[\]【】\n]{1,20}?)\s*[\]】]\s*"
)
MAX_REACTIONS = 2
SPLIT = "[分段]"
SPLIT_PATTERN = re.compile(r"\s*[\[【]\s*分段\s*[\]】]\s*")
QUOTE_PATTERN = re.compile(
    r"[\[【]\s*(?:(?:回复?|引用)[^\[\]【】\n#]{0,24})?#\s*(\d+)\s*[\]】]\s*"
)
# The same marker when the model forgets the brackets: "#12 在呢".
BARE_QUOTE_PATTERN = re.compile(
    r"(?:回复[^\n#：:]{0,24})?#(\d+)(?![0-9A-Za-z])\s*[：:]?\s*"
)
# A message number in the middle of a sentence; nobody else can see those.
NUMBER_PATTERN = re.compile(r"(?<![0-9A-Za-z/.=&?-])[ \t]*#(\d+)(?![0-9A-Za-z])[ \t]*")
# Some models turn the mention into a Markdown link: [@name](mention).
AT_PATTERN = re.compile(
    r"[\[【]\s*@\s*([^\[\]【】\n]{1,40}?)\s*[\]】](?:\([^()\n]{0,40}\))?"
)
# Things the model copies from the look of the log.
LOG_HEAD_PATTERN = re.compile(
    r"^\s*(?:#\d+\s+)?(?:\d{1,2}:\d{2}\s+)?[^\s：:\n]{1,24}\(你\)(?:\[被撤回\])?\s*"
    r"(?:回复[^\n：:「]{0,40}(?:「[^\n」]*」)?)?\s*[：:]\s*",
    re.M,
)
LOG_NOTE_PATTERN = re.compile(
    r"[\[【](?:图片|语音|视频|表情包|分享|文件)(?:[:：][^\[\]【】]*)?[\]】]"
)
# Where a picture about the chat goes: [图1].
PICTURE_PATTERN = re.compile(
    r"\s*[\[【]\s*图\s*(\d{1,2})(?:\s*[：:，,][^\[\]【】\n]{0,40})?\s*[\]】]\s*"
)
# A small QQ face: "/赞", but not "/赞说得好".
FACE_PATTERN = re.compile(
    r"(?<![/:])/("
    + "|".join(sorted(map(re.escape, FACE_IDS), key=len, reverse=True))
    + r")(?!\w)"
)
# Faces such as "/OK" and "/doge" also occur in paths: "src/doge".
PATH_PATTERN = re.compile(r"[A-Za-z0-9_]/[A-Za-z0-9+]")
MARK_PATTERN = re.compile(r"\[@(\d{5,12})\] ?|\[图(\d+)\]")
# A stray tag on a line of its own. Inside a sentence or in code it is meant.
LINE_BREAK_PATTERN = re.compile(
    r"\n[ \t]*(?:</br>|\n[ \t]*<br ?/?>)[ \t]*(?=\n|$|[\[【])"
)
URL_PATTERN = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
# Blank lines in a short chat reply mean separate messages.
SHORT_REPLY_CHARS = 200
# A longer answer is sent in one piece, except for a short line around it.
LONG_ANSWER_CHARS = 300
SHORT_LINE_CHARS = 40


@dataclass(slots=True)
class Features:
    """What the bot can do in its replies besides plain text."""

    # Saying something before it goes and looks something up.
    remark: bool = True
    # Being told about QQ's small faces; the persona may do that better.
    face: bool = True
    sticker: bool = True
    react: bool = True
    poke: bool = True
    # Looking at pictures from the log by itself.
    look: bool = True


def writing_format(features: Features) -> str:
    """The markers a reply may use, depending on what is installed."""
    lines = [
        prompts.WRITING_HEAD,
        prompts.WRITING_SPLIT,
        prompts.WRITING_QUOTE,
        prompts.WRITING_AT,
    ]
    if features.face:
        lines.append(prompts.WRITING_FACE)
    if features.sticker:
        lines.append(prompts.WRITING_STICKER)
    if features.react:
        lines.append(prompts.WRITING_REACTION)
    if features.poke:
        lines.append(prompts.WRITING_POKE)
    if features.remark:
        lines.append(prompts.WRITING_REMARK)
    return "\n".join(lines)


def writing_rules(bot: str, features: Features, texts: prompts.Texts) -> str:
    """How to read the log and how to write, for the system prompt."""
    return "\n\n".join(
        [
            f"{prompts.READING_HEAD}\n{prompts.own(texts, 'reading', bot)}",
            f"{prompts.JOKES_HEAD}\n{prompts.own(texts, 'jokes', bot)}",
            writing_format(features),
        ]
    )


def image_notes(attached: Sequence[Attached], look: bool) -> list[str]:
    """What the pictures are that go along with a request.

    Args:
        attached: The pictures.
        look: Whether the model can look at more by itself.
    """
    notes = []
    for template, aside in ((prompts.NOTE_IMAGES, False), (prompts.NOTE_ASIDE, True)):
        numbers = {one.picture.number for one in attached if one.aside == aside}
        if numbers:
            shown = "、".join(f"#{number}" for number in sorted(numbers))
            notes.append(template.format(numbers=shown))
    for one in attached:
        shown = len(one.files)
        if one.pieces > shown:
            note = prompts.NOTE_PIECES.format(
                number=one.picture.number, pieces=one.pieces, shown=shown
            )
            if look:
                note += prompts.NOTE_PIECES_LEFT.format(next=shown + 1)
            notes.append(note)
    if notes:
        notes.append(prompts.NOTE_FIX)
    return notes


def now_text(
    log: Log,
    decision: Decision,
    targets: list[Message],
    quoted: dict[str, Message],
    *,
    now: float,
    newer: list[Message],
    joining: str,
    attached: Sequence[Attached] = (),
    look: bool = False,
    hint: str = "",
    added: bool = False,
) -> str:
    """The last user message: who is being answered, right now.

    Args:
        log: Renders the messages.
        decision: Why the bot speaks.
        targets: The messages being answered, oldest first.
        quoted: Quoted messages by platform ID.
        now: Current time.
        newer: The messages after the last target.
        joining: What to mind when nobody asked the bot.
        attached: The pictures that go along with the request.
        look: Whether the model can look at more pictures by itself.
        hint: A last reminder about the answer, such as its length.
        added: Whether the person added something while a first answer was
            being written.

    Returns:
        The instruction.
    """
    speakers = list(dict.fromkeys(log.speaker(target) for target in targets))
    notes = image_notes(attached, look)
    if len(speakers) > 1:
        notes.append(prompts.NOTE_SEVERAL)
    elif added:
        notes.append(prompts.NOTE_ADDED)
    if newer:
        notes.append(prompts.NOTE_NEWER.format(count=len(newer), last=newer[-1].no))
    moment = local_time(now)
    template = prompts.NOW_JOINED
    if decision.source == "called":
        template = prompts.NOW_NAMED if decision.optional else prompts.NOW_CALLED
    text = template.format(
        time=f"{day_label(now)} {moment:%H:%M}",
        people="、".join(speakers),
        pronoun="他们" if len(speakers) > 1 else "他",
        targets="\n".join(
            log.line(target, quoted.get(target.reply_to), shown=set(), limit=4000)
            for target in targets
        ),
        notes="\n".join(notes),
        point=decision.point,
        silent=prompts.SILENT_MARK,
        joining=joining,
        hint=hint,
    )
    return re.sub(r"\n{2,}", "\n", text)


def parse_reply(
    text: str,
    *,
    bot: str,
    names: dict[str, str],
    features: Features,
    numbers: Container[int] = (),
) -> Reply:
    """Clean up the model's answer and pull out its markers.

    ``[分段]`` and leading ``[#n]`` markers stay in the text; everything the
    model only copied from the log's formatting is removed.

    Args:
        text: The model's answer.
        bot: The bot's name.
        names: QQ number by displayed nickname, for @ mentions.
        features: What the platform side can send.
        numbers: Numbers of the messages the model saw.

    Returns:
        The cleaned reply.
    """
    text = text or ""
    fixes = [
        Fix(int(number), int(place or 0), words)
        for number, place, words in FIX_PATTERN.findall(text)
    ]
    text = BROKEN_FIX_PATTERN.sub("", FIX_PATTERN.sub("", text)).strip()
    reactions = [
        (int(number or 0), code)
        for number, name in REACTION_PATTERN.findall(text)
        if features.react and (code := reaction_code(name))
    ]
    reactions = list(dict.fromkeys(reactions))[:MAX_REACTIONS]
    text = REACTION_PATTERN.sub(" ", text).strip()
    if SILENT_PATTERN.search(text):
        rest = SILENT_PATTERN.sub("", text)
        if len(re.sub(r"[\W_]+", "", rest)) < 4 or SILENT_PATTERN.match(text):
            return Reply(silent=not reactions, reactions=reactions, fixes=fixes)
        text = rest
    text = LINE_BREAK_PATTERN.sub("", text)
    text = LOG_HEAD_PATTERN.sub("", text)
    text = re.sub(rf"^\s*{re.escape(bot)}\s*[：:]\s*", "", text)

    stickers = [match.group(1).strip() for match in STICKER_PATTERN.finditer(text)]
    text = STICKER_PATTERN.sub(" ", text)
    text = LOG_NOTE_PATTERN.sub("", text)

    def number_of(name: str) -> str:
        uid = names.get(name) or (name if name.isdigit() else "")
        if not uid:
            # Nicknames are often shortened; accept the only one that fits.
            fits = {number for label, number in names.items() if name in label}
            uid = fits.pop() if len(fits) == 1 else ""
        return uid

    pokes: list[str] = []

    def poke(match: re.Match) -> str:
        name = match.group(1)
        if match.re is LOG_POKE_PATTERN:
            # The log goes on with where: "（捏了捏星屿的脸）".
            starts = [label for label in names if name.startswith(label)]
            name = max(starts, key=len, default=name)
        if uid := number_of(name):
            pokes.append(uid)
        return " "

    if features.poke:
        text = POKE_PATTERN.sub(poke, text)
        text = LOG_POKE_PATTERN.sub(poke, text)
    else:
        text = POKE_PATTERN.sub(" ", text)

    def mention(match: re.Match) -> str:
        name = match.group(1)
        if uid := number_of(name):
            return f"[@{uid}]"
        return f"@{name} " if not name.isdigit() else ""

    text = AT_PATTERN.sub(mention, text)
    # Models also write "@名字" the way it looks in the log.
    for label in sorted(names, key=len, reverse=True):
        if f"@{label}" in text:
            text = re.sub(
                rf"(?<![\w\[])@{re.escape(label)}(?!\w)", f"[@{names[label]}]", text
            )
    text = SPLIT_PATTERN.sub(SPLIT, text)
    if len(text) <= SHORT_REPLY_CHARS:
        text = re.sub(r"\s*\n\s*\n\s*", SPLIT, text)
    pieces = []
    quoted = called = ""
    for piece in text.split(SPLIT):
        piece = piece.strip()
        while lead := QUOTE_PATTERN.match(piece) or BARE_QUOTE_PATTERN.match(piece):
            if lead.re is BARE_QUOTE_PATTERN and int(lead.group(1)) not in numbers:
                break
            quoted, piece = lead.group(1), piece[lead.end() :]
        body = QUOTE_PATTERN.sub("", piece)
        body = NUMBER_PATTERN.sub(
            lambda match: "前面" if int(match.group(1)) in numbers else match.group(0),
            body,
        ).strip()
        if not MARK_PATTERN.sub("", body).strip():
            # Nobody sends a quote or an @ alone; it belongs to what follows.
            called += body
            continue
        pieces.append((f"[#{quoted}]" if quoted else "") + called + body)
        quoted = called = ""
    if called:
        pieces = [*pieces[:-1], "".join(pieces[-1:]) + called]
    return Reply(
        text=SPLIT.join(pieces),
        sticker=stickers[0] if stickers and features.sticker else "",
        pokes=list(dict.fromkeys(pokes))[:MAX_POKES],
        reactions=reactions,
        fixes=fixes,
    )


def find_faces(text: str) -> list[re.Match]:
    """QQ faces in a text, leaving out slashes inside links and paths."""
    links = [match.span() for match in URL_PATTERN.finditer(text)]
    return [
        match
        for match in FACE_PATTERN.finditer(text)
        if not PATH_PATTERN.match(text, max(0, match.start() - 1))
        and not any(start <= match.start() < end for start, end in links)
    ]


def take_apart(text: str) -> list[tuple[str, str]]:
    """What one message of a reply consists of, in order.

    Args:
        text: The message with ``[@QQ号]``, ``[图n]`` and ``/表情名`` in it.

    Returns:
        Kind and content: ``text``, ``at`` with a QQ number, ``face`` with its
        ID, and ``picture`` with its number.
    """
    marks = [
        (match, "at" if match[1] else "picture", match[1] or match[2])
        for match in MARK_PATTERN.finditer(text)
    ]
    marks += [(match, "face", str(FACE_IDS[match[1]])) for match in find_faces(text)]
    result, cursor = [], 0
    for match, kind, content in sorted(marks, key=lambda mark: mark[0].start()):
        if match.start() > cursor:
            result.append(("text", text[cursor : match.start()]))
        result.append((kind, content))
        cursor = match.end()
    if cursor < len(text):
        result.append(("text", text[cursor:]))
    return result


def cut(text: str) -> list[str]:
    """Cut a reply into the messages it is sent as.

    Nobody wants to read a long answer in slices, so it stays in one piece.
    Only a short line before or after it is sent on its own. So is the answer
    to somebody else, which begins with a quote of its own.

    Args:
        text: Reply text with ``[分段]`` and ``[#n]`` markers.

    Returns:
        The text of every message, still with its quote marker.
    """
    answers: list[list[str]] = []
    for piece in text.split(SPLIT):
        if not answers or QUOTE_PATTERN.match(piece):
            answers.append([])
        answers[-1].append(piece)
    result: list[str] = []
    for pieces in answers:
        if sum(map(len, pieces)) > LONG_ANSWER_CHARS:
            first = len(QUOTE_PATTERN.sub("", pieces[0])) <= SHORT_LINE_CHARS
            start = 1 if first and len(pieces) > 1 else 0
            last = len(pieces[-1]) <= SHORT_LINE_CHARS
            end = len(pieces) - 1 if last and len(pieces) - start > 1 else len(pieces)
            pieces = [*pieces[:start], "\n".join(pieces[start:end]), *pieces[end:]]
        result += pieces
    return result


def limit_faces(text: str, previous: str) -> str:
    """Keep small QQ faces from ending up in every message.

    At most one face per reply, and none right after a message that had one,
    unless the reply is nothing but the face. Models do not keep to such a
    rule when it is only written in the prompt.

    Args:
        text: The reply.
        previous: The bot's previous message.

    Returns:
        The reply with surplus faces removed.
    """
    found = find_faces(text)
    if not found:
        return text
    if not re.sub(r"[\W_]+", "", FACE_PATTERN.sub("", text).replace(SPLIT, "")):
        return found[0].group()
    keep = None if find_faces(previous) else found[0]
    result, cursor = [], 0
    for match in found:
        result.append(text[cursor : match.start()])
        if match is keep:
            result.append(match.group())
        cursor = match.end()
    result.append(text[cursor:])
    # A removed face may leave the punctuation that separated it.
    pieces = [
        re.sub(r"^[，,。、 ]+", "", piece).strip()
        for piece in "".join(result).split(SPLIT)
    ]
    return SPLIT.join(piece for piece in pieces if piece)


def interrupted(target: Message, later: Iterable[Message]) -> bool:
    """Whether somebody else spoke in between, so a reply needs a quote.

    Args:
        target: The message being answered.
        later: What came after it.
    """
    return any(
        message.uid != target.uid
        and not (message.is_self or message.recalled or message.has("poke"))
        for message in later
    )


def split_quotes(
    text: str, find: Callable[[int], str], default: str = ""
) -> list[tuple[str, str]]:
    """Cut a reply into its messages and resolve the quote marker of each.

    Args:
        text: Reply text with ``[分段]`` and ``[#n]`` markers.
        find: Platform message ID for a running number, or an empty string.
        default: Message ID quoted by the first message when it has no marker.

    Returns:
        (quoted message ID or empty, text) for every message.
    """
    result = []
    previous = ""
    for index, piece in enumerate(cut(text)):
        lead = QUOTE_PATTERN.match(piece)
        mid = find(int(lead.group(1))) if lead else ""
        if not mid and index == 0:
            mid = default
        # Quoting the same message twice in a row looks odd.
        result.append(("" if mid == previous else mid, QUOTE_PATTERN.sub("", piece)))
        previous = mid or previous
    return result


def with_pictures(text: str, numbers: Iterable[int]) -> str:
    """Put a reply and its pictures into one message.

    Only the answer to somebody else, which begins with a quote of its own,
    still becomes another message.

    Args:
        text: Reply text with ``[分段]``, ``[#n]`` and ``[图n]`` markers.
        numbers: The pictures that go with it.

    Returns:
        The text with exactly one ``[图n]`` for each picture; those the model
        forgot are at the end.
    """
    left = list(numbers)

    def place(match: re.Match) -> str:
        number = int(match.group(1))
        if number not in left:
            return " "
        left.remove(number)
        return f"[图{number}]"

    text = re.sub(rf"{re.escape(SPLIT)}(?!\[#)", "\n", text)
    text = PICTURE_PATTERN.sub(place, text).strip()
    return text + "".join(f"[图{number}]" for number in left)


def without_pictures(text: str) -> str:
    """A reply without the places of its pictures, which are sent apart."""
    pieces = (PICTURE_PATTERN.sub(" ", piece).strip() for piece in text.split(SPLIT))
    return SPLIT.join(piece for piece in pieces if piece)


def drop_parts(text: str, numbers: set[int]) -> str:
    """Leave out the parts of a reply that answer certain messages.

    Args:
        text: Reply text with ``[分段]`` and ``[#n]`` markers.
        numbers: Numbers of messages nobody should answer any more.

    Returns:
        The remaining parts.
    """
    kept = []
    for piece in text.split(SPLIT):
        lead = QUOTE_PATTERN.match(piece)
        if lead is None or int(lead.group(1)) not in numbers:
            kept.append(piece)
    return SPLIT.join(kept)
