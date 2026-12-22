"""What is remembered can be taken back, by those it is about, and stays gone."""

import json
import sqlite3
import time

import pytest
from astrbot_plugin_read_the_room.core import memory
from astrbot_plugin_read_the_room.core.context import load_view
from astrbot_plugin_read_the_room.core.forget import forget, remember
from astrbot_plugin_read_the_room.core.store import MIGRATIONS, Store

from .helpers import CHAT, HUA, LI, WANG, chat_with, message

PRIVATE = f"qq:FriendMessage:{WANG}"
ADMIN = [HUA]


def fact(text, **more):
    return {"text": text, "ts": 1.0, "from": [1, 2], **more}


def knowing(*facts, uid=WANG):
    """A group of three where some facts about one of them are stored."""
    store = chat_with(message(WANG, "早"), message(LI, "早"), message(HUA, "早"))
    store.update_member(CHAT, uid, facts=[fact(text) for text in facts])
    return store


def texts(store, uid=WANG, chat=CHAT):
    return [f["text"] for f in store.members(chat, [uid])[0]["facts"]]


def learn(store, **answer):
    view = load_view(store, CHAT, "云朵", limit=99)
    asked = memory.memory_prompt(store, CHAT, view, "云朵", day="2026-03-02")
    learned = memory.parse_memory(json.dumps(answer, ensure_ascii=False))
    memory.apply_memory(store, CHAT, view, asked, learned, ["云朵"], (3, 4))
    return asked


def tidy(store, since=0.0, **answer):
    asked = memory.tidy_prompt(
        store.members(CHAT), "云朵", day="2026-03-02", since=since
    )
    learned = memory.parse_memory(json.dumps(answer, ensure_ascii=False))
    memory.apply_tidy(store, CHAT, asked, learned, 99.0)
    return asked


def test_what_somebody_had_forgotten_never_comes_back():
    store = knowing("爱刷短视频", "养猫")
    assert forget(store, CHAT, WANG, "青柠", ["爱刷短视频。"], []).startswith("忘掉了")
    assert texts(store) == ["养猫"]
    # Neither again nor turned around, whatever the model makes of the request.
    asked = learn(store, new={WANG: ["爱刷短视频", "不爱刷短视频", "会修车"]})
    assert "× 爱刷短视频" in asked.prompt
    learn(store, fix={WANG: {"1": "养猫，也爱刷短视频"}})
    assert texts(store) == ["养猫", "会修车"]


def test_a_removed_fact_is_welcome_when_somebody_asks_for_it():
    store = knowing("养猫")
    forget(store, CHAT, WANG, "我", ["养猫"], [])
    assert remember(store, CHAT, WANG, "青柠", "养猫", "", []) == "记住了。"
    assert not store.unwanted(CHAT) and texts(store) == ["养猫"]


def test_only_the_person_the_owner_and_admins_decide():
    for asker, allowed in ((WANG, True), (LI, False), (HUA, True), ("", False)):
        store = knowing("养猫")
        answer = forget(store, CHAT, asker, "青柠", ["养猫"], ADMIN)
        assert (texts(store) == []) is allowed, answer
        answer = remember(store, CHAT, asker, "青柠", "是笨蛋", "", ADMIN)
        assert ("是笨蛋" in texts(store)) is allowed, answer
    store = knowing("养猫")
    store.note_role(CHAT, LI, "owner")
    assert forget(store, CHAT, LI, "青柠", ["养猫"], []).startswith("忘掉了")


def test_a_private_chat_reaches_what_the_groups_remember():
    store = knowing("养猫", "在读大三")
    store.update_member(CHAT, LI, facts=[fact("怕辣")])
    store.add(message(WANG, "在吗", chat=PRIVATE))
    # Nobody has to know where it was remembered.
    assert "- 养猫" in forget(store, PRIVATE, WANG, "我", [], [])
    assert forget(store, PRIVATE, WANG, "青柠", ["养猫"], []).startswith("忘掉了")
    assert texts(store) == ["在读大三"]
    # But it is no way to read or change what is known about others.
    assert "怕辣" not in forget(store, PRIVATE, WANG, "星屿", [], [])
    # A correction told in private is not passed on to the group.
    remember(store, PRIVATE, WANG, "我", "其实在读大四", "在读大三", [])
    assert texts(store) == [] and texts(store, chat=PRIVATE) == ["其实在读大四"]


def test_a_private_chat_gives_no_rights_elsewhere():
    store = knowing("怕辣", uid=LI)
    store.add(message(WANG, "在吗", chat=PRIVATE))
    store.update_member(PRIVATE, LI, facts=[fact("怕辣")])
    # What is told about others there only concerns that chat.
    forget(store, PRIVATE, WANG, LI, ["怕辣"], [])
    assert texts(store, LI, PRIVATE) == [] and texts(store, LI) == ["怕辣"]


def test_a_group_does_not_reveal_a_private_chat_but_clears_copies_there():
    store = knowing("养猫")
    store.add(message(WANG, "在吗", chat=PRIVATE))
    store.update_member(PRIVATE, WANG, facts=[fact("养猫"), fact("偷偷减肥")])
    assert "减肥" not in forget(store, CHAT, WANG, "青柠", [], [])
    forget(store, CHAT, WANG, "青柠", ["养猫"], [])
    assert texts(store, chat=PRIVATE) == ["偷偷减肥"]


def test_nothing_is_forgotten_by_guessing():
    store = knowing("养了一只猫", "猫叫豆包", "会修车")
    for wanted in (["猫"], ["会弹琴"], []):
        answer = forget(store, CHAT, WANG, "青柠", wanted, [])
        assert "- 会修车" in answer and len(texts(store)) == 3
    answer = forget(store, CHAT, WANG, "青柠", ["修车", "会弹琴"], [])
    assert answer.startswith("忘掉了 1 条") and "没对上「会弹琴」" in answer
    assert "没有记着什么" in forget(store, CHAT, LI, "星屿", ["养猫"], [])


def test_a_correction_replaces_the_fact_even_a_pinned_one():
    store = knowing()
    store.update_member(CHAT, WANG, facts=[fact("在读大三", pinned=True), fact("养猫")])
    remember(store, CHAT, WANG, "青柠", "在读大四", "在读大三", [])
    remember(store, CHAT, WANG, "青柠", "养狗", "养猫", [])
    stored = store.members(CHAT, [WANG])[0]["facts"]
    assert [(f["text"], bool(f.get("pinned"))) for f in stored] == [
        ("在读大四", True),
        ("养狗", False),
    ]
    assert remember(store, CHAT, WANG, "青柠", "考研了", "会弹琴", []).startswith(
        "还没改"
    )
    assert "考研了" not in texts(store)


def test_a_clean_up_lets_go_of_trifles_and_says_why():
    store = knowing("养猫", "吃了面", "在读大三", "也养着猫")
    drop = {WANG: {"2": "琐事", "4": "重复"}}
    until = {WANG: {"1": "以后", "2": "2026-06-30", "3": "2026-06-30", "9": ""}}
    asked = tidy(store, drop=drop, until=until)
    assert "2. 吃了面" in asked.prompt and "，留过）" not in asked.prompt
    # What stays is not new, only its last day is.
    assert store.members(CHAT, [WANG])[0]["facts"] == [
        fact("养猫"),
        fact("在读大三", until="2026-06-30"),
    ]
    gone = [
        (row["fact"]["text"], row["why"], row["note"]) for row in store.dropped(CHAT)
    ]
    assert sorted(gone) == [("也养着猫", "tidy", "重复"), ("吃了面", "tidy", "琐事")]
    # It was no wish of anybody, so it may be remembered again.
    assert not store.unwanted(CHAT)


def test_a_clean_up_never_rewords():
    store = knowing("自己做了个记账网页，能多端同步", "记账网页开源了")
    merged = {"text": "记账网页开源了，多端", "until": "2026-06-30"}
    until = {WANG: {"2": "2026-07-31"}}
    tidy(store, fix={WANG: {"1": merged, "2": "开源了"}}, until=until)
    assert texts(store) == ["自己做了个记账网页，能多端同步", "记账网页开源了"]
    known = store.members(CHAT, [WANG])[0]["facts"]
    assert [f["until"] for f in known] == ["2026-06-30", "2026-07-31"]
    assert not store.dropped(CHAT)


def test_what_a_fact_said_before_can_be_brought_back():
    store = knowing("养猫", "会修车", "吃了面", "在读大三", "爱喝茶")
    drop = {WANG: {"2": "", "3": "", "4": "", "5": ""}}
    learn(store, fix={WANG: {"1": "养了两只猫"}}, drop=drop)
    # It does not count as one of the few that may be deleted at once.
    assert texts(store) == ["养了两只猫", "爱喝茶"]
    known = store.members(CHAT, [WANG])[0]["facts"][0]
    assert known["from"] == [3, 4] and known["first"] == [1, 2]
    rows = {row["fact"]["text"]: row for row in store.dropped(CHAT)}
    assert rows["养猫"]["why"] == "reworded" and rows["养猫"]["fact"] == fact("养猫")
    assert rows["会修车"]["why"] == "learn"
    # Nobody asked for it to be forgotten.
    assert not store.unwanted(CHAT)


def test_a_clean_up_knows_what_it_has_seen():
    store = knowing("养猫")
    assert "（1970-01-01 记，留过）" in tidy(store, since=2.0).prompt
    assert memory.has_news(store.members(CHAT), 0.5)
    assert not memory.has_news(store.members(CHAT), 2.0)
    store.update_member(CHAT, WANG, facts=[fact("养猫", pinned=True)])
    assert not memory.has_news(store.members(CHAT), 0.0)
    assert not tidy(store).facts


def test_a_clean_up_cannot_wipe_somebody_and_enforces_the_limit():
    store = knowing(*(f"事{n}" for n in range(10)))
    store.update_member(CHAT, LI, facts=[fact(f"别的{n}") for n in range(8)])
    # Half of what is known about one person at most.
    tidy(store, drop={WANG: {str(n): "" for n in range(1, 11)}})
    assert len(texts(store)) == 5 and len(texts(store, LI)) == 8
    # Most of everything is a mistake, so nothing is done.
    everything = {str(n): "" for n in range(1, 9)}
    with pytest.raises(ValueError):
        tidy(store, drop={WANG: everything, LI: everything})
    assert len(texts(store)) == 5 and len(texts(store, LI)) == 8
    store = knowing(*(f"事{n}" for n in range(memory.MAX_FACTS + 3)))
    assert "青柠记了 15 条，最多留 12 条" in tidy(store).prompt
    assert texts(store)[0] == "事3" and len(texts(store)) == memory.MAX_FACTS
    assert {row["why"] for row in store.dropped(CHAT)} == {"full"}


def test_facts_with_a_last_day_leave_on_their_own():
    store = knowing("养猫")
    exam = {"text": "2026-03-05 考数学", "until": "2026-03-08"}
    learn(store, new={WANG: [exam, {"text": "会修车", "until": "以后"}]})
    learn(store, fix={WANG: {"1": {"until": "2026-03-04"}}})
    facts = store.members(CHAT, [WANG])[0]["facts"]
    assert [f.get("until") for f in facts] == ["2026-03-04", "2026-03-08", None]
    assert facts[0]["text"] == "养猫"
    left, gone = memory.split_expired(facts, "2026-03-08")
    assert [item.fact["text"] for item in gone] == ["养猫"] and len(left) == 2
    # Pinned means for good.
    assert memory.split_expired(
        [fact("养猫", until="2020-01-01", pinned=True)], "2026"
    )[0]


def test_new_messages_can_correct_a_last_day():
    store = knowing()
    known = [
        fact("要考数学", until="2026-03-04"),
        fact("在画自己的角色", until="2026-03-20"),
        fact("在搬家", until="2026-03-09"),
        fact("在练琴", until="2026-03-30"),
        fact("养猫"),
    ]
    store.update_member(CHAT, WANG, facts=known)
    until = {WANG: {"1": "2026-04-10", "2": "", "3": "过几天", "5": None}}
    asked = learn(store, until=until, fix={WANG: {"4": "每天练琴"}})
    assert "1. 要考数学（到 2026-03-04 自动删）\n" in asked.prompt
    assert "5. 养猫\n" in asked.prompt
    facts = {f["text"]: f for f in store.members(CHAT, [WANG])[0]["facts"]}
    assert {text: f.get("until") for text, f in facts.items()} == {
        "要考数学": "2026-04-10",
        "在画自己的角色": None,
        # What makes no sense, or is not mentioned, changes nothing.
        "在搬家": "2026-03-09",
        "每天练琴": "2026-03-30",
        "养猫": None,
    }
    # It is still the same fact, so nothing was removed and it is not new.
    assert facts["要考数学"]["ts"] == 1.0
    assert [row["fact"]["text"] for row in store.dropped(CHAT)] == ["在练琴"]
    learn(store, fix={WANG: {"1": {"text": "考完数学了", "until": ""}}})
    assert "until" not in store.members(CHAT, [WANG])[0]["facts"][0]


def test_a_clean_up_leaves_a_last_day_as_it_is():
    store = knowing()
    known = [fact("要考数学", until="2026-03-04"), fact("养猫"), fact("在搬家")]
    store.update_member(CHAT, WANG, facts=known)
    tidy(store, until={WANG: {"1": "2026-04-10", "2": "", "3": "2026-03-09"}})
    tidy(store, until={WANG: {"1": "", "3": ""}})
    facts = store.members(CHAT, [WANG])[0]["facts"]
    assert [f.get("until") for f in facts] == ["2026-03-04", None, "2026-03-09"]
    # Deleting it is still possible.
    tidy(store, drop={WANG: {"1": "考完了"}})
    assert texts(store) == ["养猫", "在搬家"]


def test_the_page_only_deletes_what_it_showed():
    stored = [fact("养猫"), fact("会修车"), fact("刚学到的")]
    edited = [
        {"text": "养两只猫", "was": "养猫", "pinned": True},
        {"text": "清理掉了", "was": "清理掉了"},
        {"text": "新写的", "was": ""},
    ]
    facts, gone = memory.edit_facts(stored, edited, ["养猫", "会修车", "清理掉了"])
    assert [f["text"] for f in facts] == ["养两只猫", "新写的", "刚学到的"]
    assert facts[0]["from"] == [1, 2] and facts[0]["ts"] > 1
    assert [(item.fact["text"], item.why) for item in gone] == [("会修车", "page")]


def test_old_removals_are_deleted_but_wishes_are_kept():
    store = knowing("养猫", "吃了面")
    forget(store, CHAT, WANG, "青柠", ["养猫"], [])
    tidy(store, drop={WANG: {"1": "琐事"}})
    store.trim_dropped(CHAT, time.time() + 1)
    assert [row["fact"]["text"] for row in store.dropped(CHAT)] == ["养猫"]


def test_a_database_of_an_earlier_version_is_upgraded(tmp_path):
    path = tmp_path / "chat.db"
    old = sqlite3.connect(path)
    old.executescript(f"{MIGRATIONS[0]};PRAGMA user_version=1;")
    old.execute(
        "INSERT INTO members(chat, uid, name, facts) VALUES(?,?,?,?)",
        (CHAT, WANG, "青柠", json.dumps([fact("养猫")])),
    )
    old.commit()
    old.close()
    store = Store(path)
    forget(store, CHAT, WANG, "青柠", ["养猫"], [])
    assert len(store.dropped(CHAT)) == 1 and texts(store) == []
    store.see_image("k", sticker=False, path="", ts=0)
    store.caption_failed("k", "broken")
    assert store.undescribed() == ["k"]
    store.close()
