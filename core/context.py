"""Collect what the models get to see of a chat."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import prompts
from .gate import gate_status, gate_system, gate_user
from .models import Decision, Message
from .people import (
    Member,
    clean_name,
    describe,
    label_members,
    mentioned,
    on_topic,
)
from .render import Log, day_key
from .reply import Features, now_text, writing_rules
from .store import Store

# The start of the window moves in steps of this many messages.
WINDOW_STEP = 50
# People who spoke this recently are shown with what is remembered about them.
RECENT_MESSAGES = 60
# A few facts for those around, everything for those it is about.
FACTS_NEARBY = 4
# Someone named in one of the last messages is being talked about.
TOPIC_MESSAGES = 5
DIARY_DAYS = 3
# Older entries are no longer "the last days", however quiet it was since.
DIARY_SECONDS = 7 * 86400
# How far back a question may refer to a photo without quoting it.
NEARBY_MESSAGES = 4
NEARBY_SECONDS = 180


@dataclass(slots=True)
class View:
    """Part of a chat, ready to be rendered."""

    messages: list[Message]
    quoted: dict[str, Message]
    log: Log
    # Everybody in the chat, whether they appear here or not.
    members: list[Member]

    def position(self, message: Message) -> int:
        """Index of a message in the view; its end when the message is older."""
        for index, other in enumerate(self.messages):
            if other.no == message.no:
                return index
        return len(self.messages)


@dataclass(slots=True)
class ReplyPrompt:
    """Everything the plugin puts into a reply request."""

    rules: str
    log: str
    now: str
    # (message number, image key) of pictures sent along as pixels.
    images: list[tuple[int, str]] = field(default_factory=list)


def load_view(
    store: Store,
    chat: str,
    bot: str,
    *,
    limit: int,
    since: float = 0,
    step: int = 1,
    before_id: int = 0,
    after_id: int = 0,
) -> View:
    """Read the latest messages with everything needed to show them.

    Args:
        store: The database.
        chat: Chat ID.
        bot: The bot's name in the log.
        limit: Most messages to include.
        since: Leave out older messages.
        step: See ``Store.window``.
        before_id: Only messages stored before this ID, when set.
        after_id: Only messages stored after this ID.

    Returns:
        The view.
    """
    messages = store.window(
        chat,
        limit=limit,
        since=since,
        step=step,
        before_id=before_id,
        after_id=after_id,
    )
    return make_view(store, chat, bot, messages)


def make_view(store: Store, chat: str, bot: str, messages: list[Message]) -> View:
    """Add quoted messages, names and image descriptions to some messages."""
    known = {message.mid: message for message in messages if message.mid}
    quoted: dict[str, Message] = {}
    for message in messages:
        mid = message.reply_to
        if not mid or mid in quoted:
            continue
        found = known.get(mid) or store.by_mid(chat, mid)
        if found is not None and not found.hidden:
            quoted[mid] = found
    everything = sorted([*quoted.values(), *messages], key=lambda message: message.id)
    members = store.members(chat)
    labels = label_members(everything, {member["uid"]: member for member in members})
    return View(messages, quoted, Log(bot, store.captions(everything), labels), members)


def target_images(
    view: View, targets: list[Message], limit: int, *, nearby: bool
) -> list[tuple[int, str]]:
    """Pictures worth sending as pixels: photos being answered or asked about.

    A sticker is only sent when somebody quotes it; otherwise its description
    says what it means, and seeing the picture only tempts the model to
    describe it.

    Args:
        view: The chat.
        targets: The messages being answered.
        limit: Most pictures to send.
        nearby: Also look at photos posted shortly before the first target,
            because people post a picture and then ask "这是啥". Not needed
            when they quote what they mean.

    Returns:
        (message number, image key) pairs, oldest first.
    """
    sources: list[tuple[Message, bool]] = []
    clear = any(target.images() or target.reply_to in view.quoted for target in targets)
    if nearby and targets and not clear:
        first = view.position(targets[0])
        sources += [
            (message, False)
            for message in view.messages[max(0, first - NEARBY_MESSAGES) : first]
            if targets[0].ts - message.ts < NEARBY_SECONDS and not message.is_self
        ]
    for target in targets:
        sources.append((target, False))
        if target.reply_to in view.quoted:
            sources.append((view.quoted[target.reply_to], True))
    found: list[tuple[int, str]] = []
    for message, stickers in sources:
        worth = [
            str(part["key"])
            for part in message.images()
            if part.get("key") and (stickers or not part.get("sticker"))
        ]
        if message.has("forward") and len(worth) > limit:
            # A few out of many would not say which ones they are.
            continue
        for key in worth:
            if (message.no, key) not in found:
                found.append((message.no, key))
    return found[-limit:] if limit > 0 else []


def gate_prompt(
    view: View,
    bot: str,
    *,
    level: int,
    new_from: int,
    joined: int,
    texts: prompts.Texts = prompts.BUILTIN,
    poked: bool = False,
) -> tuple[str, str]:
    """System and user prompt that ask whether to speak.

    Args:
        view: The chat as the model will see it.
        bot: The bot's name.
        level: How talkative the bot is, 1 to 5.
        new_from: Number of the first undecided message.
        joined: How often the bot joined in by itself in the last hour.
        texts: The editable texts.
        poked: Whether somebody poked the bot and it may poke back.

    Returns:
        The two prompts.
    """
    return (
        gate_system(bot, level, texts),
        gate_user(
            view.log,
            view.messages,
            view.quoted,
            new_from,
            gate_status(bot, view.messages, joined),
            people_text(view, [], facts=False),
            prompts.GATE_POKED.format(bot=bot) if poked else "",
        ),
    )


def people_text(view: View, targets: list[Message], *, facts: bool) -> str:
    """Who is who in the log, with what is remembered about them.

    Args:
        view: The chat as the model will see it.
        targets: The messages being answered.
        facts: Whether to add remembered facts.

    Returns:
        One line per person who has anything to add to their name.
    """
    quoted = [view.quoted[m.reply_to] for m in targets if m.reply_to in view.quoted]
    topic = [*quoted, *targets, *view.messages[-TOPIC_MESSAGES:]]
    said = "\n".join(message.text() for message in topic)
    about = {message.uid for message in [*quoted, *targets]}
    about |= mentioned(view.members, said)
    about |= {str(p["uid"]) for message in topic for p in message.parts if p.get("uid")}
    around = {message.uid for message in view.messages[-RECENT_MESSAGES:]}
    present = {message.uid for message in view.messages}
    lines = []
    for member in view.members:
        uid = member["uid"]
        known = [fact["text"] for fact in member["facts"]] if facts else []
        if uid not in about:
            shown = on_topic(known, said)
            if uid in around:
                shown.update(known[:FACTS_NEARBY])
            known = [text for text in known if text in shown]
        if uid not in about | present and not known:
            continue
        label = view.log.labels.get(uid) or member["call"] or clean_name(member["name"])
        if line := describe(member, label, known, absent=uid not in present):
            lines.append(f"- {line}")
    return "\n".join(lines)


def diary_text(store: Store, chat: str, now: float) -> str:
    """What happened in the last days, oldest first."""
    since = day_key(now - DIARY_SECONDS)
    entries = [e for e in store.diary(chat, DIARY_DAYS) if e["day"] >= since]
    return "\n".join(
        f"- {entry['day'][5:]}：{entry['text']}" for entry in reversed(entries)
    )


def reply_prompt(
    view: View,
    decision: Decision,
    targets: list[Message],
    *,
    features: Features,
    now: float,
    max_images: int,
    texts: prompts.Texts = prompts.BUILTIN,
    facts: bool = False,
    diary: str = "",
    hint: str = "",
    added: bool = False,
) -> ReplyPrompt:
    """Put the reply request together.

    Args:
        view: The chat as the model will see it.
        decision: Why the bot speaks.
        targets: The messages being answered.
        features: What the bot can do in replies.
        now: Current time.
        max_images: Most pictures to send as pixels.
        texts: The editable texts.
        facts: Whether to add what is remembered about people.
        diary: Text from ``diary_text``.
        hint: See ``now_text``.
        added: See ``now_text``.

    Returns:
        The pieces of the request.
    """
    newer = view.messages[view.position(targets[-1]) + 1 :] if targets else []
    images = target_images(
        view, targets, max_images, nearby=decision.source == "called"
    )
    blocks = [f"{prompts.LOG_HEAD}\n{view.log.lines(view.messages, view.quoted)}"]
    if people := people_text(view, targets, facts=facts):
        blocks.append(f"{prompts.PEOPLE_HEAD}\n{people}")
    if diary:
        blocks.append(f"{prompts.DIARY_HEAD}\n{diary}")
    return ReplyPrompt(
        rules=writing_rules(view.log.bot_name, features, texts),
        log="\n\n".join(blocks),
        now=now_text(
            view.log,
            decision,
            targets,
            view.quoted,
            now=now,
            newer=newer,
            image_numbers=sorted({number for number, _ in images}),
            joining=prompts.own(texts, "joining", view.log.bot_name),
            hint=hint,
            added=added,
        ),
        images=images,
    )
