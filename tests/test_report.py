"""Members ask in their own words; the right numbers of the right people must come out."""

import asyncio
import hashlib
import io
import tarfile
import time
from datetime import datetime
from pathlib import Path

import pytest
from aiohttp import web
from astrbot_plugin_read_the_room.core import fonts as fetched
from astrbot_plugin_read_the_room.core.painter import Painter
from astrbot_plugin_read_the_room.core.render import CST
from astrbot_plugin_read_the_room.core.report import (
    KINDS,
    NotUnderstood,
    plan,
    read_kinds,
    read_span,
    read_styles,
)
from astrbot_plugin_read_the_room.core.statistics import Statistics
from astrbot_plugin_read_the_room.drawing import CHAT as THE_CHAT
from astrbot_plugin_read_the_room.drawing import STYLES

from .conftest import FONTS
from .helpers import CHAT, HUA, LI, WANG, chat_with, message

BOT = ""


def day(month: int, date: int, hour: int = 0) -> datetime:
    return datetime(2026, month, date, hour, tzinfo=CST)


# A Wednesday; the record of the chat begins on 20 February.
NOW, OLDEST = day(3, 18, 12).timestamp(), day(2, 20, 9).timestamp()


@pytest.mark.parametrize(
    ("text", "first", "last", "name"),
    [
        ("", (3, 12), (3, 18), "近 7 天"),
        ("今天", (3, 18), (3, 18), "今天"),
        ("昨天", (3, 17), (3, 17), "昨天"),
        ("这周", (3, 16), (3, 18), "这周"),
        ("上周", (3, 9), (3, 15), "上周"),
        ("上周三", (3, 11), (3, 11), "3 月 11 日"),
        ("周五", (3, 13), (3, 13), "3 月 13 日"),
        ("上周末", (3, 14), (3, 15), "周末"),
        ("最近十五天", (3, 4), (3, 18), "近 15 天"),
        ("两天", (3, 17), (3, 18), "近 2 天"),
        # Never before the record begins.
        ("近 30 天", (2, 20), (3, 18), "近 30 天"),
        ("上个月", (2, 20), (2, 28), "2 月"),
        ("全部", (2, 20), (3, 18), "有记录以来"),
        ("3-2", (3, 2), (3, 2), "3 月 2 日"),
        ("3-5 到 3-2", (3, 2), (3, 5), "3 月 2 日到 3 月 5 日"),
    ],
)
def test_times_people_name(text, first, last, name):
    span = read_span(text, NOW, OLDEST)
    assert (span.first, span.last, span.name) == (day(*first), day(*last), name)


@pytest.mark.parametrize("text", ["改天", "2026-01-05", "1 月", "35-90"])
def test_times_without_a_record_are_refused(text):
    with pytest.raises(NotUnderstood):
        read_span(text, NOW, OLDEST)


@pytest.mark.parametrize(
    ("text", "kinds"),
    [
        ("", [("overview", "")]),
        ("来个群报", [("overview", "")]),
        ("发言榜、热词", [("ranking", ""), ("topics", "")]),
        ("谁和谁玩得最好", [("bonds", "")]),
        # A title is meant, not the kind of picture with a similar name.
        ("表情包大户", [("titles", "stickers")]),
        ("表情", [("faces", "")]),
        ("谁最爱撤回", [("titles", "recalls")]),
        ("你能看什么", [("menu", "")]),
        # The model likes to describe what it wants.
        ("能看哪些群聊统计数据（功能一览）", [("menu", "")]),
        ("青柠的单人报告", [("person", "")]),
        ("我（青柠）和星屿熟不熟，双人互动关系", [("pair", "")]),
    ],
)
def test_pictures_people_name(text, kinds):
    assert read_kinds(text) == kinds


def test_looks_people_name():
    assert read_styles("", "泡泡", "漫画") == ["泡泡"]
    assert read_styles("换成漫画版、抽卡", "泡泡", "") == ["漫画", "抽卡"]
    assert read_styles("六种都要", "泡泡", "") == list(STYLES)
    # Another one is never the one they just saw.
    assert all(read_styles("换一个", "泡泡", "漫画") != ["漫画"] for _ in range(40))
    for unknown in (
        lambda: read_styles("水墨", "泡泡", ""),
        lambda: read_kinds("天气"),
    ):
        with pytest.raises(NotUnderstood):
            unknown()


def wishes(what="", style="", who=(), asker=WANG, silent=(), empty=()):
    found = plan(
        what,
        style,
        list(who),
        asker,
        usual="泡泡",
        last="",
        active=lambda uid: uid not in silent,
        empty=empty,
    )
    return [(wish.kind, wish.who) for wish in found]


def looks(**wish) -> list[str]:
    found = plan(
        **wish, who=[], asker=WANG, usual="泡泡", last="", active=lambda uid: True
    )
    return [one.style for one in found]


def test_whom_the_pictures_are_about():
    assert wishes("个人图") == [("person", (WANG,))]
    # Naming people is enough.
    assert wishes(who=[LI]) == [("person", (LI,))]
    assert wishes(who=[LI, HUA]) == [("pair", (LI, HUA))]
    # "我和星屿": the other one is whoever asks.
    assert wishes("两个人", who=[LI]) == [("pair", (WANG, LI))]
    assert wishes("关系图", who=[LI]) == [("person", (LI,))]
    assert wishes("关系图") == [("bonds", ())]
    for unclear in (
        lambda: wishes("两个人"),
        lambda: wishes("两个人", who=[WANG]),
        lambda: wishes("个人图", asker=None),
    ):
        with pytest.raises(NotUnderstood):
            unclear()


def test_the_full_set_is_complete_and_has_an_end():
    whole = wishes("全套")
    assert wishes("全套群报，每项单独一张：总览、发言榜、双人报告") == whole
    assert {kind for kind, _ in whole} == set(KINDS) - {"pair", "menu"}
    assert whole[-1] == ("person", (WANG,))
    # Somebody who only reads along still gets all the others.
    assert wishes("全套", silent=[WANG]) == whole[:-1]
    # An empty picture is only drawn for somebody who asks for just that.
    assert ("faces", ()) not in wishes("全套", empty=["faces"])
    assert wishes("表情", empty=["faces"]) == [("faces", ())]
    # All of it in all looks would be dozens; so the looks take turns.
    assert wishes("全套", style="都要") == whole
    assert set(looks(what="全套", style="都要")) == set(STYLES)
    assert looks(what="热词、时段", style="都要") == [*STYLES, *STYLES]
    with pytest.raises(NotUnderstood):
        wishes("热词、时段、表情", style="都要")


def painter(*said, **meta) -> Painter:
    store = chat_with(*said)
    for key, value in meta.items():
        store.set_meta(f"{key}:{CHAT}", value)
    return Painter(store, Statistics(store), files=None, web=None, fonts=None)


def ask(asked: Painter, asker=WANG, **wish):
    return asked.ask(CHAT, names=["云朵", "小云"], usual="泡泡", asker=asker, **wish)


def talk() -> list:
    """青柠 seeks 星屿 three times and is answered once; 鹿鸣 says one thing."""
    now = time.time()
    first = message(LI, "骑车去吗", ts=now - 900)
    tries = [
        message(WANG, "骑车算我一个", ts=now - 800 + n, reply_to=first.mid)
        for n in range(3)
    ]
    back = message(LI, "好", ts=now - 700, reply_to=tries[-1].mid)
    return [first, *tries, back, message(HUA, "你们去吧", ts=now - 90)]


def test_the_numbers_belong_to_whoever_is_asked_about():
    chat = painter(*talk())
    (one,) = ask(chat, who="我")
    assert one.name.startswith("青柠的个人图") and one.data["person"]["uid"] == WANG
    (one,) = ask(chat, who="@星屿", asker=HUA)
    assert one.data["person"]["uid"] == LI and one.data["person"]["messages"] == 2
    (pair,) = ask(chat, what="两个人", who="我、星屿")
    assert pair.data["pair"]["reply"] == [3, 1]
    (pair,) = ask(chat, who="青柠和星屿", asker=HUA)
    assert pair.data["pair"]["reply"] == [3, 1]
    assert ask(chat, what="两个人", who="星屿、我")[0].data["pair"]["reply"] == [1, 3]
    for unclear in (
        {"who": "白桃乌龙"},
        {"who": "我", "asker": None},
        # The bot has said nothing yet.
        {"who": "你"},
        {"what": "两个人", "who": "我、小云"},
    ):
        with pytest.raises(NotUnderstood):
            ask(chat, **unclear)


def test_a_tie_has_the_same_winner_everywhere():
    """The ranking had one member first, and the title went to the other."""
    start = time.time() - 900
    both = [(n, uid) for n in range(12) for uid in (WANG, LI)]
    said = [message(uid, f"第 {n} 句", ts=start + n) for n, uid in both]
    (one,) = ask(painter(*said), what="称号")
    ranking = [person["uid"] for person in one.data["people"]]
    title = one.data["titles"][0]
    assert (title["key"], title["value"]) == ("most", 12)
    assert ranking == [title["uid"], *(uid for uid, _ in title["next"])]


def test_the_menu_does_not_give_the_answers_away():
    (menu,) = ask(painter(*talk()), what="你能看什么", asker=HUA)
    asked = menu.data["menu"]
    assert {row["kind"] for row in asked} >= {"overview", "ranking", "person", "pair"}
    # The pair is a suggestion, so it names somebody, but not who asks.
    names = [row["ask"] for row in asked if row["kind"] == "pair"]
    assert "鹿鸣" not in "".join(names)
    assert not any(name in row["tease"] for row in asked for name in ("青柠", "星屿"))


class Web:
    """QQ's servers, which have a picture of everybody and of every group."""

    async def avatars(self, uids):
        return {uid: Path(f"person {uid}") for uid in uids}

    async def group_avatar(self, group):
        return Path(f"group {group}")

    async def faces(self, names):
        return {}


@pytest.mark.parametrize(
    ("chat", "face"),
    [(CHAT, "group 1"), (f"qq:FriendMessage:{HUA}", f"person {HUA}")],
)
def test_next_to_the_name_of_a_chat_stands_its_own_picture(chat, face):
    """It was the bot's, which looked as if that were the group's."""
    asked = painter(*talk(), me="10000")
    asked.web = Web()
    (one,) = ask(asked)
    avatars = asyncio.run(asked._files(chat, one.data))["avatars"]
    assert (avatars[THE_CHAT], avatars[LI]) == (face, f"person {LI}")


@pytest.mark.skipif(not FONTS.is_dir(), reason="needs the fonts")
@pytest.mark.parametrize("style", STYLES)
def test_every_picture_can_be_made_of_very_little(style):
    """A small group on its first day: no faces, no stickers, hardly any words."""
    pytest.importorskip("resvg_py")
    from importlib import import_module

    from astrbot_plugin_read_the_room.drawing.facts import Facts

    module = import_module(f"astrbot_plugin_read_the_room.drawing.{STYLES[style]}")
    chat = painter(*talk(), name="周末骑行")
    for kind in KINDS:
        (one,) = ask(
            chat,
            what=KINDS[kind][0],
            who={"pair": "我、星屿", "person": "鹿鸣"}.get(kind, ""),
            when="今天" if kind == "hours" else "",
            style=style,
        )
        files = {"avatars": {}, "faces": {}, "stickers": {}}
        assert module.PICTURES[kind](Facts({**one.data, "files": files}))


def test_the_fonts_come_from_the_first_place_that_really_has_them(
    tmp_path, monkeypatch
):
    """Mirrors come and go, and some answer with a page of their own."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:xz") as archive:
        info = tarfile.TarInfo("Sans700.ttf")
        info.size = 4
        archive.addfile(info, io.BytesIO(b"font"))
    good = packed.getvalue()
    monkeypatch.setattr(fetched, "SHA256", hashlib.sha256(good).hexdigest())

    async def answer(request):
        return web.Response(body=good if request.path == "/good" else b"<html>")

    async def run():
        app = web.Application()
        app.router.add_get("/{name:page|good}", answer)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        address = f"http://127.0.0.1:{runner.addresses[0][1]}"
        bad = [f"{address}/gone", f"{address}/page"]
        nowhere = fetched.Fonts(tmp_path / "a", bad)
        with pytest.raises(RuntimeError, match="回了 404.*给的文件不对"):
            await nowhere.fetch()
        found = fetched.Fonts(tmp_path / "b", [*bad, f"{address}/good"])
        await found.fetch()
        await runner.cleanup()
        return nowhere, found

    nowhere, found = asyncio.run(run())
    assert not nowhere.ready
    assert found.ready and (found.folder / "Sans700.ttf").read_bytes() == b"font"
    assert list((tmp_path / "b").iterdir()) == [found.folder]
