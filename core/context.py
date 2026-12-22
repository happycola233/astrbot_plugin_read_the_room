"""Collect what the models get to see of a chat."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from . import prompts
from .gate import gate_status, gate_system, gate_user
from .models import Attached, Decision, Message, Seen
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
# How far away a photo may be that is meant without quoting it.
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
    return make_view(store, chat, bot, messages, known_people(store, chat))


def known_people(store: Store, chat: str) -> list[Member]:
    """Everybody in a chat with what is remembered about them.

    To a private chat this adds what the groups remember about the very person
    it is with, but nothing about anybody else there. The other way round
    nothing is passed on: what is said in private stays there.
    """
    members = store.members(chat)
    platform, _, uid = chat.partition(":FriendMessage:")
    for member in members:
        if member["uid"] != uid:
            continue
        for group in store.groups_of(uid):
            if not group.startswith(f"{platform}:"):
                continue
            there = store.members(group, [uid])[0]
            texts = {fact["text"] for fact in member["facts"]}
            more = [fact for fact in there["facts"] if fact["text"] not in texts]
            member["facts"] = [*member["facts"], *more]
            member["call"] = member["call"] or there["call"]
    return members


def make_view(
    store: Store,
    chat: str,
    bot: str,
    messages: list[Message],
    members: list[Member] | None = None,
) -> View:
    """Add quoted messages, names and image descriptions to some messages.

    Args:
        store: The database.
        chat: Chat ID.
        bot: The bot's name in the log.
        messages: The messages, oldest first.
        members: Everybody in the chat; those stored for it when left out.
    """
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
    members = store.members(chat) if members is None else members
    labels = label_members(everything, {member["uid"]: member for member in members})
    return View(messages, quoted, Log(bot, store.captions(everything), labels), members)


def _pictures(message: Message, stickers: bool = False) -> list[Seen]:
    """The photos of a message, and its stickers when asked for."""
    return [
        Seen(message.no, place, str(part["key"]))
        for place, part in enumerate(message.images(), 1)
        if part.get("key") and (stickers or not part.get("sticker"))
    ]


def target_images(
    view: View, targets: list[Message], limit: int, *, called: bool
) -> list[Attached]:
    """Pictures worth sending as pixels: photos being answered or asked about.

    A sticker is only sent when somebody quotes it; otherwise its description
    says what it means, and seeing the picture only tempts the model to
    describe it.

    Photos posted around the same time count too: people post a picture and
    then ask "这是啥". When the bot joins in by itself, nobody asked about
    them, so they are only there to keep it from getting them wrong.

    Args:
        view: The chat.
        targets: The messages being answered.
        limit: Most pictures to send.
        called: Whether somebody asked the bot.

    Returns:
        The pictures, oldest first, still without files.
    """
    if limit <= 0 or not targets:
        return []
    asked: list[Seen] = []
    for target in targets:
        quoted = view.quoted.get(target.reply_to)
        for message, stickers in ((quoted, True), (target, False)):
            if message is None or message.recalled:
                continue
            pictures = _pictures(message, stickers)
            if message.has("forward") and len(pictures) > limit:
                # A few out of many would not say which ones they are.
                continue
            asked += pictures
    about = list(dict.fromkeys(asked))[-limit:]
    # Whoever quotes something means that and nothing else.
    quoting = any(target.reply_to in view.quoted for target in targets)
    around: list[Seen] = []
    if not (called and (about or quoting)):
        first, last = view.position(targets[0]), view.position(targets[-1])
        until = last + (0 if called else NEARBY_MESSAGES)
        around = [
            picture
            for message in view.messages[max(0, first - NEARBY_MESSAGES) : until + 1]
            if abs(targets[0].ts - message.ts) < NEARBY_SECONDS
            and not (message.is_self or message.recalled or message.has("forward"))
            for picture in _pictures(message)
            if picture not in asked
        ]
    room = limit - len(about)
    around = around[-room:] if room else []
    attached = [
        *(Attached(picture) for picture in about),
        *(Attached(picture, aside=not called) for picture in around),
    ]
    return sorted(attached, key=lambda one: (one.picture.number, one.picture.place))


def gate_prompt(
    view: View,
    bot: str,
    *,
    level: int,
    new_from: int,
    joined: int,
    texts: prompts.Texts = prompts.BUILTIN,
    poked: bool = False,
    report: bool = False,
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
        report: Whether the bot can draw the numbers of the chat.

    Returns:
        The two prompts.
    """
    return (
        gate_system(bot, level, texts, report),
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
    attached: Sequence[Attached] = (),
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
        attached: The pictures that go along with the request.
        texts: The editable texts.
        facts: Whether to add what is remembered about people.
        diary: Text from ``diary_text``.
        hint: See ``now_text``.
        added: See ``now_text``.

    Returns:
        The pieces of the request.
    """
    newer = view.messages[view.position(targets[-1]) + 1 :] if targets else []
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
            attached=attached,
            look=features.look,
            joining=prompts.own(texts, "joining", view.log.bot_name),
            hint=hint,
            added=added,
        ),
    )
