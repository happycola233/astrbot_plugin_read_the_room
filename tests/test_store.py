"""What was said stays in the database, findable, and never comes back twice."""

import sqlite3

from astrbot_plugin_read_the_room.core.models import Message
from astrbot_plugin_read_the_room.core.store import Store

from .helpers import CHAT, HUA, LI, NOON, WANG, chat_with, message


def texts(messages):
    return [item.text() for item in messages]


def test_numbers_run_per_chat_and_repeats_are_ignored():
    first, other, second = (
        message(WANG, "一"),
        message(WANG, "别处", chat="qq:GroupMessage:2"),
        message(LI, "二"),
    )
    store = chat_with(first, other, second)
    assert (first.no, other.no, second.no) == (1, 1, 2)
    again = message(LI, "二", mid=second.mid)
    assert not store.add(again)
    assert again.no == 2 and store.members(CHAT, [LI])[0]["messages"] == 1


def test_messages_without_an_id_are_all_kept():
    # Sends that QQ did not confirm have no message ID.
    store = chat_with(message("", "发了", mid=""), message("", "又发了", mid=""))
    assert len(store.window(CHAT, limit=9)) == 2


def test_withdrawn_message_keeps_its_content_and_first_time():
    store = chat_with(message(WANG, "说错了", mid="a"))
    store.recall(CHAT, "a", ts=100)
    found = store.recall(CHAT, "a", by=LI, ts=200)
    assert (found.text(), found.recalled, found.recalled_by) == ("说错了", 100, "")
    assert store.recall(CHAT, "unknown") is None


def test_reactions_can_be_taken_away_again():
    store = chat_with(message(WANG, "在吗", mid="a"))
    for uid, code, on in (
        (LI, "76", True),
        (LI, "76", True),
        ("", "76", True),
        (HUA, "66", True),
        (HUA, "66", False),
        (LI, "76", False),
    ):
        store.react(CHAT, "a", uid, code, on)
    store.react(CHAT, "unknown", LI, "76")
    assert store.by_mid(CHAT, "a").reactions == [{"code": "76", "uids": [""]}]


def test_models_see_withdrawn_messages_but_not_ignored_people():
    store = chat_with(
        message(WANG, "撤回的", mid="a"), message(LI, "广告", hidden=True)
    )
    store.recall(CHAT, "a")
    assert texts(store.window(CHAT, limit=9)) == ["撤回的"]
    assert texts(store.window(CHAT, limit=9, everything=True)) == ["撤回的", "广告"]
    assert texts(store.after_id(CHAT, 0, 9)) == ["撤回的"]
    assert store.count_after(CHAT, 0) == 1
    assert not store.members(CHAT, [LI])


def test_window_follows_the_clock_not_the_order_of_arrival():
    # Messages fetched after a restart are older than some stored ones.
    store = chat_with(message(WANG, "新", ts=NOON + 60), message(LI, "旧", ts=NOON))
    assert texts(store.window(CHAT, limit=9)) == ["旧", "新"]


def test_messages_of_one_second_keep_the_order_they_came_in():
    # QQ counts whole seconds, the bot's own clock does not.
    store = chat_with(message("", "在呢", ts=NOON + 0.7), message(WANG, "哦", ts=NOON))
    assert texts(store.window(CHAT, limit=9)) == ["在呢", "哦"]


def test_window_start_stays_put_for_a_whole_step():
    store = chat_with(*(message(WANG, str(number)) for number in range(1, 24)))
    starts = set()
    for number in range(24, 30):
        starts.add(store.window(CHAT, limit=20, step=10)[0].no)
        store.add(message(WANG, str(number)))
    assert starts == {11}


def test_search_takes_the_words_literally():
    store = chat_with(
        message(WANG, "打了 100% 的折"),
        message(LI, "打了 100 下"),
        message(HUA, "a_b"),
        message(HUA, "acb"),
    )
    assert store.search(CHAT, ["100%"])[1] == 1
    assert store.search(CHAT, ["a_b"])[1] == 1
    assert store.search(CHAT, ["'; DROP TABLE messages; --"])[1] == 0


def test_search_finds_pictures_by_what_they_show():
    picture = message(WANG, parts=[{"t": "image", "key": "k1", "sticker": False}])
    late = message(LI, parts=[{"t": "image", "key": "", "sticker": False}])
    store = chat_with(picture, late, message(HUA, "好看"))
    store.see_image("k1", sticker=False, path="", ts=NOON)
    store.see_image("k2", sticker=False, path="", ts=NOON)
    # The key is only known once the download is through.
    late.parts[0]["key"] = "k2"
    store.save_parts(late)
    store.set_caption("k1", "照片：一只橘猫")
    store.set_caption("k2", "截图：橘猫的账单")
    found, total = store.search(CHAT, ["橘猫"])
    assert total == 2 and [item.uid for item in found] == [WANG, LI]
    assert store.search(CHAT, ["橘猫", "账单"])[1] == 1


def test_search_leaves_out_what_models_must_not_dig_up():
    store = chat_with(
        message(WANG, "秘密一", mid="a"),
        message(LI, "秘密二", hidden=True),
        message(HUA, "秘密三"),
    )
    store.recall(CHAT, "a")
    assert texts(store.search(CHAT, ["秘密"])[0]) == ["秘密三"]
    assert store.search(CHAT, ["秘密"], everything=True)[1] == 3
    assert texts(store.search(CHAT, kind="recalled", everything=True)[0]) == ["秘密一"]


def test_pages_are_complete_and_in_chat_order():
    store = chat_with(*(message(WANG, f"第{number}条") for number in range(1, 8)))
    newest, total = store.search(CHAT, ["条"], limit=3)
    rest = [store.search(CHAT, ["条"], limit=3, page=page)[0] for page in (2, 3)]
    assert total == 7
    assert [item.no for item in newest] == [5, 6, 7]
    assert [[item.no for item in page] for page in rest] == [[2, 3, 4], [1]]
    assert [m.no for m in store.search(CHAT, limit=3, oldest_first=True)[0]] == [
        1,
        2,
        3,
    ]


def test_around_shows_both_sides():
    store = chat_with(*(message(WANG, str(number)) for number in range(1, 10)))
    middle = store.by_no(CHAT, 5)
    assert [item.no for item in store.around(CHAT, middle, 2)] == [3, 4, 5, 6, 7]


def test_names_and_facts_change_independently():
    store = chat_with(message(WANG, "在"))
    store.update_member(CHAT, WANG, call="阿柠")
    store.update_member(CHAT, WANG, facts=[{"text": "会修车"}])
    store.add(message(WANG, "改名了", name="青柠今天不修车"))
    member = store.members(CHAT)[0]
    assert member["call"] == "阿柠" and member["facts"][0]["text"] == "会修车"
    assert member["names"] == ["青柠今天不修车", "青柠"]


def test_a_name_copied_from_the_nickname_follows_it():
    store = chat_with(message(WANG, "在", name="青柠"), message(LI, "在", name="星屿"))
    store.update_member(CHAT, WANG, call="青柠")
    store.update_member(CHAT, LI, call="小岛")
    store.add(message(WANG, "换个名字", name="柚子"))
    store.add(message(LI, "我也换", name="银河"))
    wang, li = (store.members(CHAT, [uid])[0] for uid in (WANG, LI))
    assert (wang["name"], wang["call"]) == ("柚子", "")
    assert [alias["text"] for alias in wang["aliases"]] == ["青柠"]
    assert (li["name"], li["call"], li["aliases"]) == ("银河", "小岛", [])


def test_an_older_message_does_not_bring_back_a_former_name():
    store = chat_with(message(WANG, "在", name="柚子", ts=NOON + 9000))
    store.update_member(CHAT, WANG, call="柚子")
    store.add(message(WANG, "很早以前说的", name="青柠", ts=NOON))
    member = store.members(CHAT)[0]
    assert (member["name"], member["call"]) == ("柚子", "柚子")
    assert member["names"] == ["柚子", "青柠"] and member["last_ts"] == NOON + 9000


def test_requests_are_kept_for_a_while_and_the_log_for_longer():
    store = chat_with()
    ids = [
        store.add_decision(
            CHAT,
            source="gate",
            reply=False,
            state="quiet",
            targets=[],
            detail={"gate": {"log": str(number)}},
        )
        for number in range(4)
    ]
    for age, number in enumerate(reversed(ids)):
        store.db.execute(
            "UPDATE decisions SET ts=? WHERE id=?", (NOON - age * 100, number)
        )
    store.trim_decisions(NOON - 150, 3)
    left = {number: store.decision(number) for number in ids}
    assert left[ids[0]] is None and left[ids[1]]["detail"] == {}
    assert left[ids[2]]["detail"] and left[ids[3]]["detail"]


def test_an_old_file_is_opened_without_losing_anything(tmp_path):
    path = tmp_path / "chat.db"
    store = Store(path)
    store.add(Message(CHAT, WANG, "青柠", NOON, [{"t": "text", "text": "还在吗"}], "m"))
    store.close()
    again = Store(path)
    assert texts(again.window(CHAT, limit=9)) == ["还在吗"]
    again.close()
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] >= 1
