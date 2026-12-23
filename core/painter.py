"""Makes the pictures members ask for: finds out what goes into them, has them drawn."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from ..drawing import CHAT
from .fonts import Fonts
from .people import find_members
from .pictures import PictureFiles
from .qq_pictures import QQPictures
from .report import (
    KINDS,
    NotUnderstood,
    Wish,
    about_pair,
    about_person,
    describe,
    gather,
    headline,
    hints,
    plan,
    questions,
    read_span,
    split_names,
)
from .statistics import BOT, Period, Statistics
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
# Draws the pictures; see requirements.txt.
RENDERER = "resvg_py"
# Each picture takes one core for a few seconds and up to 200 MB.
PARALLEL = max(1, min(3, (os.cpu_count() or 2) - 1))
TIMEOUT = 40
ATTEMPTS = 2
# What a small group may have nothing of, by kind of picture.
SHOWN = {
    "bonds": ("bonds",),
    "titles": ("titles",),
    "topics": ("topics",),
    "faces": ("stickers", "faces"),
}
# How the description of a drawn picture begins in the chat log.
DRAWN = "群报，"
ASKER = frozenset(("我", "自己", "我自己", "本人", "俺"))
MYSELF = frozenset(("你", "你自己", "机器人", "bot"))
EVERYBODY = frozenset(("大家", "全群", "群里", "群友", "所有人", "全部", "全体"))


@dataclass(slots=True)
class Picture:
    """One picture about a chat."""

    # What it is drawn from; see ``drawing``.
    data: dict[str, Any]
    # What it is, such as 发言榜，近 7 天，泡泡版.
    name: str
    # What it says, in full and as one short line.
    facts: str
    line: str
    # Its place among the pictures of a reply, from 1.
    number: int = 0
    drawing: asyncio.Task[bytes] | None = field(default=None, repr=False)

    @property
    def caption(self) -> str:
        """What the chat log says instead of the picture."""
        return f"{DRAWN}{self.name}：{self.facts}"

    def heading(self, among: list[Picture]) -> str:
        """The line above it among several pictures, which tells them apart."""
        style = f"{self.data['style']}版"
        if len({one.data["style"] for one in among}) == 1:
            return self.line
        same = len({one.data["kind"] for one in among}) == 1
        return style if same else f"{style}，{self.line}"


@dataclass(slots=True)
class Counted:
    """The numbers of a chat in some time, as many pictures show them."""

    period: Period
    data: dict[str, Any]
    now: float


class Painter:
    """Turns questions about a chat into pictures.

    Args:
        store: The database.
        statistics: Counts the messages.
        files: The pictures members sent, for the stickers.
        web: Fetches avatars and faces.
        fonts: The fonts, which have to be there before anything is drawn.
    """

    def __init__(
        self,
        store: Store,
        statistics: Statistics,
        files: PictureFiles,
        web: QQPictures,
        fonts: Fonts,
    ):
        self.store = store
        self.statistics = statistics
        self.files = files
        self.web = web
        self.fonts = fonts
        self.free = asyncio.Semaphore(PARALLEL)

    @property
    def installed(self) -> bool:
        """Whether the renderer is there."""
        return find_spec(RENDERER) is not None

    # ---- what goes into a picture ----

    def _find(self, chat: str, who: str, asker: str | None, bot: set[str]) -> list[str]:
        """QQ numbers of the people the model named, the bot as "".

        Raises:
            NotUnderstood: If somebody is unknown or could be several people.
        """
        members = self.store.members(chat)
        names: list[str] = []
        for name in split_names(who):
            both = [half.strip() for half in re.split(r"[和跟与]", name)]
            # 青柠和星屿, unless somebody is really called that.
            two = len(both) == 2 and all(both) and not find_members(members, name)
            names += both if two else [name]
        found = []
        for name in names:
            name = name.lstrip("@")
            if name in EVERYBODY:
                continue
            if name in ASKER:
                if asker is None:
                    raise NotUnderstood(
                        "不知道「我」是谁，把 number 填上，或者写名字。"
                    )
                found.append(asker)
            elif name.lower() in MYSELF or name in bot:
                found.append(BOT)
            else:
                fitting = find_members(members, name)
                if not fitting:
                    raise NotUnderstood(f"没有找到叫「{name}」的人。")
                if len(fitting) > 1:
                    fits = "、".join(m["call"] or m["name"] for m in fitting[:8])
                    raise NotUnderstood(f"叫「{name}」的不止一个：{fits}。写清楚是谁。")
                found.append(fitting[0]["uid"])
        return list(dict.fromkeys(found))

    def ask(
        self,
        chat: str,
        *,
        names: list[str],
        usual: str,
        asker: str | None = None,
        what: str = "",
        when: str = "",
        who: str = "",
        style: str = "",
    ) -> list[Picture]:
        """Find out which pictures are meant, and what they show.

        Args:
            chat: Chat ID.
            names: What the bot is called; the first one is written.
            usual: The look to use when nobody asked for one.
            asker: Who wants to see it, if that is known.
            what: Kinds of pictures, as the model wrote them.
            when: The time they are about.
            who: The people they are about.
            style: The looks they should have.

        Returns:
            The pictures, not yet drawn.

        Raises:
            NotUnderstood: If something is unclear, or there is nothing to
                show; the text says what.
        """
        people = self._find(chat, who, asker, set(names))
        counted = self._count(chat, when, names)
        wishes = plan(
            what,
            style,
            people,
            asker,
            usual=usual,
            last=self.store.get_meta(f"report:{chat}"),
            active=lambda uid: bool(counted.period.whole.messages[uid]),
            empty=[
                kind
                for kind, shown in SHOWN.items()
                if not any(counted.data[key] for key in shown)
            ],
        )
        marked = people[0] if people else asker
        return [self._picture(counted, wish, asker, marked) for wish in wishes]

    def sample(self, chat: str, kind: str, style: str, names: list[str]) -> Picture:
        """One kind of picture in one look, from what the chat has to offer.

        Args:
            chat: Chat ID.
            kind: One of ``KINDS``.
            style: One of ``STYLES``.
            names: What the bot is called; the first one is written.

        Returns:
            The picture, not yet drawn.

        Raises:
            NotUnderstood: If hardly anything was ever said there.
        """
        try:
            counted = self._count(chat, "", names)
        except NotUnderstood:
            counted = self._count(chat, "全部", names)
        order = [one["uid"] for one in counted.data["people"] if one["uid"]]
        who: tuple[str, ...] = ()
        if kind == "person":
            who = (order[0],)
        elif kind == "pair":
            close = counted.data["bonds"]
            who = tuple(close[0]["between"] if close else [*order, BOT][:2])
        return self._picture(counted, Wish(kind, style, who), None, None)

    def _count(self, chat: str, when: str, names: list[str]) -> Counted:
        """All the numbers of a chat in some time."""
        now = time.time()
        span = read_span(when, now, self.store.oldest(chat))
        period, data = gather(
            self.statistics,
            chat,
            span,
            now,
            group=self.store.get_meta(f"name:{chat}") or "这个聊天",
            bot=names[0],
            without=names,
        )
        data["stickers"] = self._with_files(data["stickers"])
        return Counted(period, data, now)

    def _picture(
        self, counted: Counted, wish: Wish, asker: str | None, marked: str | None
    ) -> Picture:
        """One picture with everything that is written on it.

        Args:
            counted: The numbers.
            wish: What to show.
            asker: Who gets to see it.
            marked: Whose place is marked in a list of many.
        """
        period, data, now = counted.period, counted.data, counted.now
        own: dict[str, Any] = {
            "kind": wish.kind,
            "style": wish.style,
            "title": wish.title,
            "me": marked,
            "menu": questions(data, asker or ""),
            "hints": hints(wish.kind, data, asker or "", wish.style),
        }
        name = KINDS[wish.kind][0]
        if wish.kind == "person":
            own["person"] = person = about_person(
                self.statistics, period, data, now, wish.who[0]
            )
            person["liked"] = self._with_files(person["liked"])
            name = f"{person['name']}的{name}"
        elif wish.kind == "pair":
            own["pair"] = about_pair(self.statistics, period, data, now, *wish.who)
            name = f"{'和'.join(data['names'][uid] for uid in wish.who)}，{name}"
        whole = {**data, **own}
        return Picture(
            data=whole,
            name=f"{name}，{data['when']['name']}，{wish.style}版",
            facts=describe(wish.kind, whole, wish.title),
            line=headline(wish.kind, whole, wish.title),
        )

    def _with_files(self, stickers: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The stickers whose picture is still there."""
        return [sticker for sticker in stickers if self._sticker(sticker["key"])]

    def _sticker(self, key: str) -> Path | None:
        row = self.store.image(key)
        return self.files.closest(key, row["path"]) if row is not None else None

    async def _files(self, chat: str, data: dict[str, Any]) -> dict[str, Any]:
        """The paths of all the small pictures that go into a picture."""
        person, pair = data.get("person") or {}, data.get("pair") or {}
        shown = {
            BOT,
            *(one["uid"] for one in data["people"]),
            *(uid for bond in data["bonds"] for uid in bond["between"]),
            *(title["uid"] for title in data["titles"]),
            *(friend["uid"] for friend in person.get("friends", ())),
            *(pair[side] for side in ("a", "b") if pair),
            *([person["uid"]] if person else []),
        }
        numbers = {uid: uid or self.store.get_meta(f"me:{chat}") for uid in shown}
        _, kind, target = chat.split(":", 2)
        if kind != "GroupMessage":
            # A private chat has the face of whoever it is with.
            numbers[CHAT] = target
        faces: Iterable[str] = (
            face["name"] for face in (*data["faces"], *person.get("faces", ()))
        )
        avatars, drawn = await asyncio.gather(
            self.web.avatars(set(numbers.values())), self.web.faces(set(faces))
        )
        paths = {
            uid: str(avatars[number])
            for uid, number in numbers.items()
            if number in avatars
        }
        if kind == "GroupMessage" and (own := await self.web.group_avatar(target)):
            paths[CHAT] = str(own)
        stickers = [*data["stickers"], *person.get("liked", ())]
        return {
            "avatars": paths,
            "faces": {name: str(path) for name, path in drawn.items()},
            "stickers": {
                one["key"]: str(self._sticker(one["key"])) for one in stickers
            },
        }

    # ---- drawing ----

    async def draw(self, chat: str, data: dict[str, Any], wide: int = 0) -> bytes:
        """Draw a picture in a process of its own.

        Args:
            chat: Chat ID.
            data: What it shows, from ``ask``.
            wide: Width of a small preview; the full size when left out.

        Returns:
            The picture as a file.

        Raises:
            RuntimeError: If it cannot be drawn.
        """
        files = await self._files(chat, data)
        payload = json.dumps({**data, "files": files, "wide": wide}).encode()
        for attempt in range(1, ATTEMPTS + 1):
            try:
                async with self.free:
                    return await self._run(payload)
            except (RuntimeError, OSError, TimeoutError) as error:
                if attempt == ATTEMPTS:
                    raise RuntimeError(str(error) or "画得太久") from error
        raise AssertionError("unreachable")

    async def _run(self, payload: bytes) -> bytes:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "drawing",
            cwd=ROOT,
            env={
                **os.environ,
                # The renderer may be installed where only this process looks.
                "PYTHONPATH": os.pathsep.join(filter(None, sys.path)),
                "READ_THE_ROOM_FONTS": str(self.fonts.folder),
            },
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            picture, problem = await asyncio.wait_for(
                process.communicate(payload), TIMEOUT
            )
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        if process.returncode or not picture:
            lines = problem.decode(errors="replace").strip().splitlines()
            raise RuntimeError(lines[-1] if lines else f"exit {process.returncode}")
        return picture
