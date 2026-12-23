"""What goes on in a chat, in numbers: who talks, when, with whom, about what.

Each day is summed up once and kept, and any span is the sum of its days. So
the page opens quickly however much has been said over the months.
"""

from __future__ import annotations

import asyncio
import json
import re
import statistics as numbers
import threading
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .people import clean_name
from .render import local_time
from .store import Store
from .words import IDLE_SECONDS, WordCounter

# How many days each choice on the page covers; "all" grows.
SPANS = {"today": 1, "yesterday": 1, "week": 7, "month": 30, "all": 0}
# Somebody answers whoever spoke before them this shortly.
TURN_SECONDS = 120
# A pause this long ends a row of messages by one person.
ROW_SECONDS = 600
# Before this hour the night is not over yet.
MORNING = 5
# So long after midnight nothing about a day changes any more.
SETTLED_SECONDS = 6 * 3600
# More than this would only blur the weekly rhythm and what is talked about.
RHYTHM_DAYS = 60
WORD_DAYS = 60
MAX_PEOPLE = 60
MAX_BONDS = 40
MAX_WORDS = 60
MAX_FACES = 12
MAX_STICKERS = 12
MAX_DIARY = 1
# Full rows of three or four on the page.
MAX_TITLES = 12
# How the page knows the bot among the members.
BOT = ""
QUESTION = re.compile(r"[?？]\s*$|[吗嘛]\s*[~～。!！]*\s*$")
# How much each kind of contact says about two people.
BOND_WEIGHTS = {"reply": 3.0, "at": 2.0, "poke": 1.5, "turn": 0.5}
# From before pokes were stored with who and how.
OLD_POKE = "（戳了戳你）"


@dataclass(slots=True)
class Day:
    """Everything that is counted about one day of a chat, by QQ number."""

    messages: Counter[str] = field(default_factory=Counter)
    chars: Counter[str] = field(default_factory=Counter)
    questions: Counter[str] = field(default_factory=Counter)
    recalls: Counter[str] = field(default_factory=Counter)
    repeats: Counter[str] = field(default_factory=Counter)
    pokes: Counter[str] = field(default_factory=Counter)
    # The longest row of messages without anybody else in between.
    rows: Counter[str] = field(default_factory=Counter)
    # Messages by (who, hour), and contacts by (who, whom, kind).
    hours: Counter[tuple[str, int]] = field(default_factory=Counter)
    contacts: Counter[tuple[str, str, str]] = field(default_factory=Counter)
    # QQ faces by (who, name).
    faces: Counter[tuple[str, str]] = field(default_factory=Counter)
    # Pictures by (who, key, whether QQ calls it a sticker).
    pictures: Counter[tuple[str, str, bool]] = field(default_factory=Counter)
    # The same by who, once it is known what each picture is.
    photos: Counter[str] = field(default_factory=Counter)
    stickers: Counter[str] = field(default_factory=Counter)
    # Who spoke first in the morning.
    early: str | None = None
    # First and last message of every hour, by number.
    numbers: dict[int, tuple[int, int]] = field(default_factory=dict)
    # When it began and ended, and its longest pause.
    first: float = 0.0
    last: float = 0.0
    pause: tuple[float, float] = (0.0, 0.0)


def sum_up(rows: Iterable[Any], authors: dict[str, str]) -> Day:
    """Count one day.

    Args:
        rows: The day's messages, oldest first.
        authors: Who wrote the messages that are quoted, by platform ID.

    Returns:
        The counts.
    """
    day = Day()
    known = dict(authors)
    before: tuple[str, float, str] | None = None
    row_length = 0
    for row in rows:
        who = BOT if row["is_self"] else row["uid"]
        known[row["mid"]] = who
        parts = json.loads(row["parts"])
        kinds = {part.get("t") for part in parts}
        text = "".join(p.get("text") or "" for p in parts if p.get("t") == "text")
        text = text.strip()
        if "poke" in kinds or any(part.get("text") == OLD_POKE for part in parts):
            part = parts[0]
            count = int(part.get("count") or 1)
            whom = BOT if part.get("self") or "uid" not in part else part["uid"]
            day.pokes[who] += count
            if who != whom:
                day.contacts[who, whom, "poke"] += count
            continue
        ts = row["ts"]
        hour = local_time(ts).hour
        day.messages[who] += 1
        day.chars[who] += len(re.sub(r"\s+", "", text))
        day.hours[who, hour] += 1
        first, _ = day.numbers.get(hour, (row["no"], 0))
        day.numbers[hour] = (first, row["no"])
        day.questions[who] += bool(QUESTION.search(text))
        day.recalls[who] += bool(row["recalled"]) and not row["recalled_by"]
        for part in parts:
            if part.get("t") == "image":
                key = str(part.get("key") or "")
                day.pictures[who, key, bool(part.get("sticker"))] += 1
            elif part.get("t") == "face":
                day.faces[who, part.get("name") or ""] += 1
            elif part.get("t") == "at":
                whom = BOT if part.get("self") else str(part.get("uid") or "")
                if whom not in ("all", who) and (whom or part.get("self")):
                    day.contacts[who, whom, "at"] += 1
        if row["reply_to"]:
            whom = known.get(row["reply_to"])
            if whom is not None and whom != who:
                day.contacts[who, whom, "reply"] += 1
        if day.early is None and hour >= MORNING and who != BOT:
            day.early = who
        # The words, or what pictures are shown, to notice who says it again.
        said = text or " ".join(str(p.get("key") or "") for p in parts).strip()
        if before is None:
            day.first = ts
            row_length = 1
        else:
            other, since, words = before
            if ts - since > day.pause[1] - day.pause[0]:
                day.pause = (since, ts)
            if who != other and ts - since <= TURN_SECONDS:
                day.contacts[who, other, "turn"] += 1
            if who != other and said and said == words:
                day.repeats[who] += 1
            close = who == other and ts - since <= ROW_SECONDS
            row_length = row_length + 1 if close else 1
        day.rows[who] = max(day.rows[who], row_length)
        day.last = ts
        before = (who, ts, said)
    return day


@dataclass(slots=True)
class Period:
    """Some days of a chat with everything that was counted about them."""

    dates: list[datetime]
    days: list[Day]
    whole: Day
    # What everybody is called, by QQ number.
    names: dict[str, str]
    # The stickers members like best.
    stickers: list[dict[str, Any]]
    # In how many messages each word occurs, by who typed it.
    words: dict[str, Counter[str]]


class Statistics:
    """Answers what the page and the pictures ask about a chat.

    Args:
        store: The database.
    """

    def __init__(self, store: Store):
        self.store = store
        self.words = WordCounter()
        self.lock = threading.Lock()
        # By chat and day: what the day looked like when it was counted.
        self._days: dict[tuple[str, str], tuple[Any, Day]] = {}
        self._texts: dict[tuple[str, str], tuple[Any, dict[str, Counter[str]]]] = {}

    # ---- days ----

    def _stamp(self, chat: str, start: datetime, now: float) -> tuple[int, ...]:
        """What tells whether a day has to be counted again; empty without messages."""
        since, until = start.timestamp(), next_day(start).timestamp()
        count, newest = self.store.day_stamp(chat, since, until)
        if not count:
            return ()
        # A message is only taken back, and a poke repeated, shortly after.
        fresh = now - until < SETTLED_SECONDS
        return (count, newest, self.store.changes) if fresh else (count, newest)

    def _day(self, chat: str, start: datetime, now: float) -> Day:
        """One day, counted again only when something happened to it."""
        stamp = self._stamp(chat, start, now)
        if not stamp:
            return Day()
        key = (chat, f"{start:%Y-%m-%d}")
        kept = self._days.get(key)
        if kept is not None and kept[0] == stamp:
            return kept[1]
        since, until = start.timestamp(), next_day(start).timestamp()
        rows = self.store.day_rows(chat, since, until)
        ids = {row["mid"] for row in rows}
        quoted = {row["reply_to"] for row in rows if row["reply_to"]} - ids
        day = sum_up(rows, self.store.authors(chat, quoted))
        self._days[key] = (stamp, day)
        return day

    def _day_words(self, chat: str, start: datetime) -> dict[str, Counter[str]]:
        """In how many messages each word occurs, by who typed it."""
        since, until = start.timestamp(), next_day(start).timestamp()
        stamp = self.store.day_stamp(chat, since, until)
        if not stamp[0]:
            return {}
        key = (chat, f"{start:%Y-%m-%d}")
        kept = self._texts.get(key)
        if kept is not None and kept[0] == stamp:
            return kept[1]
        texts: dict[str, list[str]] = {}
        for row in self.store.day_rows(chat, since, until):
            if not row["is_self"]:
                parts = json.loads(row["parts"])
                said = " ".join(p["text"] for p in parts if p.get("t") == "text")
                texts.setdefault(row["uid"], []).append(said)
        found = {uid: self.words.count(said) for uid, said in texts.items()}
        self._texts[key] = (stamp, found)
        return found

    # ---- the answers ----

    def _dates(self, chat: str, span: str, now: float) -> list[datetime]:
        """Midnight of every day in a span, oldest first."""
        today = local_time(now).replace(hour=0, minute=0, second=0, microsecond=0)
        if span == "yesterday":
            return [day_before(today)]
        if span == "all":
            first = local_time(self.store.oldest(chat) or now)
            dates = [first.replace(hour=0, minute=0, second=0, microsecond=0)]
            while dates[-1] < today:
                dates.append(next_day(dates[-1]))
            return dates
        dates = [today]
        while len(dates) < SPANS[span]:
            dates.append(day_before(dates[-1]))
        return dates[::-1]

    def read(self, chat: str, span: str, now: float) -> dict[str, Any]:
        """Everything the page shows about a span of time, except the words.

        Args:
            chat: Chat ID.
            span: One of ``SPANS``.
            now: Current time.

        Returns:
            The numbers, with people by QQ number and the bot as "".
        """
        with self.lock:
            return self._read(chat, span, now)

    def _read(self, chat: str, span: str, now: float) -> dict[str, Any]:
        dates = self._dates(chat, span, now)
        since, until = dates[0].timestamp(), min(next_day(dates[-1]).timestamp(), now)
        days = [self._day(chat, date, now) for date in dates]
        whole = add_up(days)
        stickers = self._sort_pictures(whole)
        names = self._names(chat)
        # One day says nothing about the rhythm of a week.
        rhythm = [
            (date, day) for date, day in zip(dates, days, strict=True) if day.messages
        ][-RHYTHM_DAYS:]
        if len(dates) < 7:
            month = self._dates(chat, "month", now)
            found = [(date, self._day(chat, date, now)) for date in month]
            rhythm = [(date, day) for date, day in found if day.messages]
        first, last = f"{dates[0]:%Y-%m-%d}", f"{dates[-1]:%Y-%m-%d}"
        return {
            "span": {
                "name": span,
                "from": since,
                "to": until,
                "days": len(dates),
                "spoken": sum(1 for day in days if day.messages),
            },
            "totals": self._totals(chat, whole, since, until, span),
            "trend": trend(dates, days, now),
            "heat": heat(rhythm),
            "people": people(whole, names),
            "bonds": bonds(whole),
            "titles": titles(days, whole),
            "faces": faces(whole),
            "stickers": stickers,
            "moments": moments(dates, days),
            "bot": self._bot(chat, since, until, names),
            "diary": [
                entry
                for entry in self.store.diary(chat, 60)
                if first <= entry["day"] <= last
            ][:MAX_DIARY],
        }

    def talk(
        self, chat: str, span: str, now: float, without: list[str]
    ) -> list[dict[str, Any]]:
        """The words that stand out in a span of time.

        Args:
            chat: Chat ID.
            span: One of ``SPANS``.
            now: Current time.
            without: Words to leave out, such as the bot's names.

        Returns:
            Words with count and weight, the most telling first.
        """
        with self.lock:
            counts: Counter[str] = Counter()
            for date in self._dates(chat, span, now)[-WORD_DAYS:]:
                for found in self._day_words(chat, date).values():
                    counts.update(found)
            return self.words.telling(counts, MAX_WORDS, without) if counts else []

    def period(self, chat: str, first: datetime, last: datetime, now: float) -> Period:
        """Count some days in every way the pictures need.

        Args:
            chat: Chat ID.
            first: Midnight of the first day.
            last: Midnight of the last day.
            now: Current time.

        Returns:
            The days one by one and together, with names and words.
        """
        dates = [first]
        while dates[-1] < last:
            dates.append(next_day(dates[-1]))
        with self.lock:
            days = [self._day(chat, date, now) for date in dates]
            whole = add_up(days)
            stickers = self._sort_pictures(whole)
            words: dict[str, Counter[str]] = {}
            for date in dates[-WORD_DAYS:]:
                for uid, found in self._day_words(chat, date).items():
                    words.setdefault(uid, Counter()).update(found)
            return Period(dates, days, whole, self._names(chat), stickers, words)

    def rest_later(self) -> None:
        """Free the dictionary once nobody needed it for a while.

        To be called in the event loop after something that needed words.
        """
        asyncio.get_running_loop().call_later(IDLE_SECONDS + 1, self.words.rest)

    def telling(
        self, counts: Counter[str], limit: int, without: Iterable[str]
    ) -> list[dict[str, Any]]:
        """The words that stand out among counted ones; see ``WordCounter``."""
        with self.lock:
            return self.words.telling(counts, limit, without) if counts else []

    def _names(self, chat: str) -> dict[str, str]:
        return {
            member["uid"]: member["call"] or clean_name(member["name"])
            for member in self.store.members(chat)
        }

    def _sort_pictures(self, whole: Day) -> list[dict[str, Any]]:
        """Tell stickers from photos, and find the stickers members like best."""
        known = self.store.pictures({key for _, key, _ in whole.pictures if key})
        used: Counter[str] = Counter()
        people: dict[str, set[str]] = {}
        for (who, key, sticker), count in whole.pictures.items():
            if key in known:
                sticker = bool(known[key]["sticker"])
            (whole.stickers if sticker else whole.photos)[who] += count
            if sticker and key in known and who != BOT:
                used[key] += count
                people.setdefault(key, set()).add(who)
        return [
            {
                "key": key,
                "caption": known[key]["caption"],
                "count": count,
                "people": len(people[key]),
            }
            for key, count in used.most_common(MAX_STICKERS)
        ]

    def _totals(
        self, chat: str, whole: Day, since: float, until: float, span: str
    ) -> dict[str, Any]:
        said = whole.messages[BOT]
        total = whole.messages.total() - said
        before = None
        if span != "all":
            # As long a time right before; today is compared up to the same hour.
            shift = SPANS[span] * 86400
            if self.store.oldest(chat) <= since - shift:
                before = self.store.count_between(chat, since - shift, until - shift)
        return {
            "messages": total,
            "before": before,
            "people": sum(1 for uid in whole.messages if uid != BOT),
            "bot": said,
            "chars": whole.chars.total() - whole.chars[BOT],
            "photos": whole.photos.total() - whole.photos[BOT],
            "stickers": whole.stickers.total() - whole.stickers[BOT],
            "recalls": whole.recalls.total() - whole.recalls[BOT],
            "pokes": whole.pokes.total() - whole.pokes[BOT],
            **{
                name: sum(
                    count
                    for (who, _, kind), count in whole.contacts.items()
                    if kind == wanted and who != BOT
                )
                for name, wanted in (("replies", "reply"), ("ats", "at"))
            },
        }

    def _bot(
        self, chat: str, since: float, until: float, names: dict[str, str]
    ) -> dict[str, Any]:
        """What the bot did, and who wanted something from it."""
        result: Counter[str] = Counter()
        waits, called = [], []
        for row in self.store.decisions_between(chat, since, until):
            if row["state"] == "sent":
                result["called" if row["source"] == "called" else "joined"] += 1
                if wait := json.loads(row["stats"]).get("wait"):
                    waits.append(wait)
            elif row["state"] in ("poked", "quiet"):
                result[row["state"]] += 1
            elif row["state"] in ("error", "timeout"):
                result["problem"] += 1
            if row["source"] == "called" and row["state"] in ("sent", "poked"):
                called += json.loads(row["targets"])[-1:]
        found = (self.store.by_no(chat, number) for number in called)
        callers = Counter(m.uid for m in found if m is not None and not m.is_self)
        oldest = self.store.oldest_decision()
        return {
            **{
                key: result[key]
                for key in ("called", "joined", "poked", "quiet", "problem")
            },
            "wait": numbers.median(waits) if waits else None,
            # Old decisions are thrown away, so the span may reach further back.
            "since": oldest if oldest - since > 86400 else 0,
            "callers": [
                {"uid": uid, "name": names.get(uid, ""), "count": count}
                for uid, count in callers.most_common(5)
                if uid
            ],
        }


def next_day(date: datetime) -> datetime:
    """Midnight of the following day.

    Adding a day moves the clock on the wall, so it is right in every zone,
    also when a day has 23 or 25 hours.
    """
    return date + timedelta(days=1)


def day_before(date: datetime) -> datetime:
    """Midnight of the day before."""
    return date - timedelta(days=1)


def add_up(days: Iterable[Day]) -> Day:
    """Several days as one."""
    whole = Day()
    for day in days:
        for name in (
            "messages",
            "chars",
            "pictures",
            "questions",
            "recalls",
            "repeats",
            "pokes",
            "hours",
            "contacts",
            "faces",
        ):
            getattr(whole, name).update(getattr(day, name))
        for uid, length in day.rows.items():
            whole.rows[uid] = max(whole.rows[uid], length)
    return whole


def trend(dates: list[datetime], days: list[Day], now: float) -> dict[str, Any]:
    """Messages over time, in steps that fit the span.

    Args:
        dates: Midnight of every day.
        days: Their counts.
        now: Current time; hours still to come are left out.

    Returns:
        The size of a step, and for each its start, messages of members and of
        the bot, and the numbers of its first and last message.
    """

    def bar(start: datetime, parts: list[tuple[Day, int]]) -> dict[str, Any]:
        found = [day.numbers[hour] for day, hour in parts if hour in day.numbers]
        bot = sum(day.hours[BOT, hour] for day, hour in parts)
        every = sum(
            count
            for day, hour in parts
            for (_, at), count in day.hours.items()
            if at == hour
        )
        return {
            "ts": start.timestamp(),
            "messages": every - bot,
            "bot": bot,
            "range": [found[0][0], found[-1][1]] if found else None,
        }

    if len(dates) == 1:
        bars = [
            bar(start, [(days[0], hour)])
            for hour in range(24)
            if (start := dates[0] + timedelta(hours=hour)).timestamp() <= now
        ]
        return {"step": "hour", "bars": bars}
    # About as many bars as fit next to each other.
    step = 1 if len(dates) <= 45 else 7 if len(dates) <= 310 else 30
    hours = range(24)
    groups = [
        (dates[index], days[index : index + step])
        for index in range(0, len(dates), step)
    ]
    bars = [
        bar(date, [(day, h) for day in part for h in hours]) for date, part in groups
    ]
    return {"step": {1: "day", 7: "week", 30: "month"}[step], "bars": bars}


def heat(days: list[tuple[datetime, Day]]) -> dict[str, Any]:
    """How much is said on average, by weekday (Monday first) and hour."""
    sums = [[0] * 24 for _ in range(7)]
    seen = Counter(date.weekday() for date, _ in days)
    for date, day in days:
        for (who, hour), count in day.hours.items():
            if who != BOT:
                sums[date.weekday()][hour] += count
    cells = [
        [round(count / seen[weekday], 1) if seen[weekday] else 0 for count in row]
        for weekday, row in enumerate(sums)
    ]
    return {"days": len(days), "cells": cells}


def people(whole: Day, names: dict[str, str]) -> list[dict[str, Any]]:
    """Everybody who said something, the most talkative first."""
    total = whole.messages.total() or 1
    return [
        {
            "uid": uid,
            "name": names.get(uid, ""),
            "messages": count,
            "share": round(count / total, 4),
            "chars": whole.chars[uid],
            "pictures": whole.photos[uid] + whole.stickers[uid],
            "hours": [whole.hours[uid, hour] for hour in range(24)],
        }
        for uid, count in whole.messages.most_common(MAX_PEOPLE)
    ]


def faces(whole: Day, limit: int = MAX_FACES) -> list[dict[str, Any]]:
    """The QQ faces members use most."""
    used: Counter[str] = Counter()
    for (who, name), count in whole.faces.items():
        if name and who != BOT:
            used[name] += count
    return [{"name": name, "count": n} for name, n in used.most_common(limit)]


def bonds(whole: Day, limit: int | None = MAX_BONDS) -> list[dict[str, Any]]:
    """Who has to do with whom, the closest first."""
    pairs: dict[tuple[str, str], Counter[str]] = {}
    for (who, whom, kind), count in whole.contacts.items():
        if who in whole.messages and whom in whole.messages:
            pair = (who, whom) if who < whom else (whom, who)
            pairs.setdefault(pair, Counter())[kind] += count
    rows = [
        {
            "between": list(pair),
            **{kind: kinds[kind] for kind in BOND_WEIGHTS},
            "weight": round(
                sum(kinds[kind] * weight for kind, weight in BOND_WEIGHTS.items()), 1
            ),
        }
        for pair, kinds in pairs.items()
    ]
    return sorted(rows, key=lambda row: -row["weight"])[:limit]


def contenders(days: list[Day], whole: Day) -> dict[str, list[tuple[int, str]]]:
    """Who stands out for what, as far as there is enough to say so.

    Args:
        days: The days one by one.
        whole: All of them together.

    Returns:
        By title the numbers of everybody and whose they are; the first one
        holds the title.
    """
    talkers = {uid for uid, count in whole.messages.items() if count >= 10}
    wanted: Counter[str] = Counter()
    fans: Counter[str] = Counter()
    for (who, whom, kind), count in whole.contacts.items():
        if kind != "turn" and who != BOT:
            wanted[whom] += count
            if whom == BOT:
                fans[who] += count
    night = Counter()
    for (uid, hour), count in whole.hours.items():
        if hour < MORNING:
            night[uid] += count
    length = Counter(
        {uid: round(whole.chars[uid] / whole.messages[uid]) for uid in talkers}
    )
    candidates = (
        ("most", whole.messages, 10),
        ("stickers", whole.stickers, 3),
        ("photos", whole.photos, 3),
        ("night", night, 5),
        ("early", Counter(day.early for day in days if day.early), 1),
        ("wanted", wanted, 3),
        ("fan", fans, 3),
        ("questions", whole.questions, 3),
        ("long", length, 12),
        ("row", whole.rows, 6),
        ("repeats", whole.repeats, 2),
        ("recalls", whole.recalls, 2),
        ("pokes", whole.pokes, 3),
    )
    found = {}
    place = {uid: at for at, (uid, _) in enumerate(whole.messages.most_common())}
    for key, counts, least in candidates:
        order = sorted(
            ((count, uid) for uid, count in counts.items() if count and uid != BOT),
            # In a tie whoever is higher in the ranking comes first.
            key=lambda one: (-one[0], place.get(one[1], len(place))),
        )
        if order and order[0][0] >= least:
            found[key] = order
    return found


def titles(days: list[Day], whole: Day) -> list[dict[str, Any]]:
    """Each title with its key, whose it is and the number behind it."""
    return [
        {"key": key, "uid": order[0][1], "value": order[0][0]}
        for key, order in contenders(days, whole).items()
    ][:MAX_TITLES]


def moments(dates: list[datetime], days: list[Day]) -> dict[str, Any]:
    """The busiest hour and the longest silence."""
    busiest: tuple[int, float, list[int]] | None = None
    silence = (0.0, 0.0)
    last = 0.0
    for date, day in zip(dates, days, strict=True):
        by_hour: Counter[int] = Counter()
        for (who, hour), count in day.hours.items():
            if who != BOT:
                by_hour[hour] += count
        for hour, count in by_hour.items():
            if busiest is None or count > busiest[0]:
                start = (date + timedelta(hours=hour)).timestamp()
                busiest = (count, start, list(day.numbers[hour]))
        if not day.last:
            continue
        for pause in (day.pause, (last, day.first) if last else (0.0, 0.0)):
            if pause[1] - pause[0] > silence[1] - silence[0]:
                silence = pause
        last = day.last
    return {
        "busiest": {"messages": busiest[0], "ts": busiest[1], "range": busiest[2]}
        if busiest
        else None,
        "silence": list(silence) if silence[1] - silence[0] >= 3600 else None,
    }
