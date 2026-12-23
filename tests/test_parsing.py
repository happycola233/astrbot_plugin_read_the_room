"""Answers of the small models, QQ's message segments and stored settings."""

import json

import pytest
from astrbot_plugin_read_the_room.core import memory
from astrbot_plugin_read_the_room.core.context import load_view, make_view
from astrbot_plugin_read_the_room.core.gate import is_trivial, parse_gate
from astrbot_plugin_read_the_room.core.models import Message
from astrbot_plugin_read_the_room.core.people import identify
from astrbot_plugin_read_the_room.core.records import (
    after_searching,
    lookups,
    note_text,
    tool_notes,
)
from astrbot_plugin_read_the_room.core.render import Log
from astrbot_plugin_read_the_room.core.segments import forward_items, parse_segments
from astrbot_plugin_read_the_room.core.settings import SCHEMA, Settings
from astrbot_plugin_read_the_room.core.vision import clean_caption, parse_vision
from astrbot_plugin_read_the_room.qq import poke_part

from .helpers import CHAT, HUA, LI, WANG, chat_with, message


def test_gate_answer_must_point_at_a_new_message():
    answer = parse_gate('{"reply": true, "to": ["#7", 3], "point": "笑他"}', {7, 8})
    assert answer.reply and answer.to == [7]
    for text in (
        '{"reply": true, "to": [3]}',
        '{"reply": true}',
        '{"reply": "false", "to": [7]}',
        "我觉得可以回",
        '{"reply": true, "to": [7]',
        "",
    ):
        assert not parse_gate(text, {7, 8}).reply, text


def test_only_somebody_who_poked_is_poked_back():
    text = '{"reply": false, "poke": "#8", "reason": "逗回去"}'
    assert parse_gate(text, {7, 8}, {8}).poke == 8
    assert not parse_gate(text, {7, 8}, {7}).poke and not parse_gate(text, {7, 8}).poke


def test_gate_answer_after_thinking_aloud_is_the_last_one():
    text = '先看 {"reply": true, "to": [7]}，不对。\n```json\n{"reply": false, "reason": "说过了"}\n```'
    answer = parse_gate(text, {7})
    assert not answer.reply and answer.reason == "说过了"


def test_trivial_messages_do_not_cost_a_request():
    picture = {"t": "image", "key": "k", "sticker": True}
    assert is_trivial(
        [message(WANG, "？"), message(LI, "哈哈哈哈"), message(LI, parts=[picture])]
    )
    assert is_trivial([message(WANG, "https://a.com/v/BV1?p=2"), message(LI, "a.cn/x")])
    assert not is_trivial([message(WANG, "？"), message(LI, "考过了")])
    assert not is_trivial([message(WANG, "https://a.com/v/BV1 这个好看吗")])
    assert not is_trivial(
        [message(WANG, "v4.30.4"), message(LI, "https://a.com/赞一个")]
    )
    assert not is_trivial([message(WANG, parts=[{"t": "voice", "text": ""}])])


def learn(store, answer, meanwhile=None, source=(1, 2)):
    """One round of remembering with a made-up answer of the model."""
    view = load_view(store, CHAT, "云朵", limit=99)
    asked = memory.memory_prompt(store, CHAT, view, "云朵", day="2026-03-02")
    if meanwhile:
        meanwhile()
    learned = memory.parse_memory("好的：\n" + json.dumps(answer, ensure_ascii=False))
    memory.apply_memory(store, CHAT, view, asked, learned, ["云朵"], source)
    return {
        member["uid"]: [fact["text"] for fact in member["facts"]]
        for member in store.members(CHAT)
    }


def knowing(*facts):
    """A chat where some facts about 青柠 are stored, the first one pinned."""
    store = chat_with(message(WANG, "早"), message(LI, "青柠早"))
    stored = [{"text": text, "pinned": not n} for n, text in enumerate(facts)]
    store.update_member(CHAT, WANG, facts=stored)
    return store


def test_memory_changes_only_what_the_model_names():
    store = knowing("生日 3 月 3 日", "在读大三", "养猫", "会修车")
    answer = {"new": {f"QQ {WANG}": ["会修车", "考上研了"]}}
    answer["fix"] = {WANG: {"1": "在读大四", "2": "", "9": "没有这条", "x": "乱写"}}
    assert learn(store, answer)[WANG] == [
        "生日 3 月 3 日",
        "在读大四",
        "会修车",
        "考上研了",
    ]


def test_reworded_facts_keep_where_they_were_first_heard():
    store = knowing("生日 3 月 3 日")
    learn(store, {"new": {WANG: ["在读大三"]}}, source=(1, 2))
    learn(store, {"fix": {WANG: {"1": "在读大四"}}}, source=(3, 4))
    learn(store, {"fix": {WANG: {"1": "考上研了"}}}, source=(5, 6))
    fact = store.members(CHAT, [WANG])[0]["facts"][-1]
    assert (fact["text"], fact["from"], fact["first"]) == ("考上研了", [5, 6], [1, 2])


def test_memory_edited_by_hand_meanwhile_is_not_mixed_up():
    store = knowing("生日 3 月 3 日", "在读大三", "养猫")

    def edit():
        store.update_member(CHAT, WANG, facts=[{"text": "养猫"}, {"text": "爱钓鱼"}])

    # Number 1 was 在读大三 when the model was asked, and is gone now.
    assert learn(store, {"fix": {WANG: {"1": ""}}}, edit)[WANG] == ["养猫", "爱钓鱼"]


def test_memory_neither_grows_without_end_nor_is_wiped_at_once():
    store = knowing("固定的", *(f"事{n}" for n in range(memory.CROWDED - 1)))
    facts = learn(store, {"new": {WANG: ["新事甲", "新事乙"]}})[WANG]
    # The pinned one is extra, or pinning many would leave nothing to learn.
    assert len(facts) == memory.CROWDED + 1
    assert facts[:2] == ["固定的", "事1"] and facts[-2:] == ["新事甲", "新事乙"]
    everything = {str(n): "" for n in range(1, memory.CROWDED + 1)}
    left = learn(store, {"fix": {WANG: everything}})[WANG]
    assert len(left) == memory.CROWDED + 1 - memory.MAX_DROPS


def test_memory_ignores_invented_people_and_reports_broken_answers():
    store = chat_with(message(WANG, "早"))
    answer = {"new": {"99999": ["编出来的人"], LI: "不是列表"}, "diary": "有人说早"}
    assert learn(store, answer) == {WANG: []}
    for broken in ("这次没什么可记的", '{"new": {"10001": ["写到一半'):
        with pytest.raises(ValueError):
            memory.parse_memory(broken)


def test_stickers_photos_and_unknown_segments():
    parts, quoted = parse_segments(
        [
            {"type": "reply", "data": {"id": 5}},
            {"type": "image", "data": {"sub_type": 1, "url": "u"}},
            {"type": "image", "data": {"sub_type": 0, "url": "u"}},
            {"type": "mface", "data": {"summary": "[贴贴]"}},
            {"type": "dice", "data": {}},
            {"type": "brand_new", "data": None},
            "garbage",
        ]
    )
    assert quoted == "5"
    assert [part.get("sticker") for part in parts[:3]] == [True, False, True]
    assert parts[2]["hint"] == "贴贴"
    assert [part["text"] for part in parts[3:]] == ["[骰子]", "[brand_new]"]


def test_share_cards_do_not_need_to_be_well_formed():
    card = {
        "prompt": "[分享]标题",
        "meta": {"x": {"title": "标题", "jumpUrl": "b23.tv/a?from=1"}},
    }
    for data, text in (
        (json.dumps(card, ensure_ascii=False), "[分享]标题 https://b23.tv/a"),
        ("{broken", ""),
        (json.dumps({"meta": ["list"]}), ""),
        ("[1]", ""),
    ):
        assert (
            parse_segments([{"type": "json", "data": {"data": data}}])[0][0]["text"]
            == text
        )


def test_captions_cannot_end_their_marker_early():
    caption = clean_caption("**描述：**[截图] 写着「好」\n第二行")
    assert "[" not in caption and "]" not in caption and "\n" not in caption
    assert "写着「好」 第二行" in caption


def test_the_model_sorts_stickers_that_qq_calls_pictures():
    assert parse_vision("表情包\n无语（猫翻白眼）", False) == (True, "无语（猫翻白眼）")
    assert parse_vision("图片\n照片：湖边", False) == (False, "照片：湖边")
    assert parse_vision("无语（猫翻白眼）", True) == (True, "无语（猫翻白眼）")


def test_searches_are_noticed_for_every_provider():
    for raw in (
        {"output": [{"type": "web_search_call", "action": {"query": "天气"}}]},
        {"content": [{"type": "server_tool_use", "input": {"query": "天气"}}]},
        {"candidates": [{"grounding_metadata": {"web_search_queries": ["天气"]}}]},
    ):
        assert lookups(raw) == ["搜了「天气」"]
    assert lookups(None) == lookups(object()) == []


def test_the_note_says_what_was_looked_up_but_not_the_titles():
    found = lookups(
        None,
        '<工具记录 说明="…">\nweb_search「云朵 1.2」→ 共 9 条：云朵 1.1 发布｜云朵\n'
        "web_fetch https://example.com/a →「云朵 - 首页」\n</工具记录>\n是 1.2",
    )
    assert note_text(found).endswith("：看了 https://example.com/a；搜了「云朵 1.2」")
    # With too many of them, the page it read is still there.
    many = note_text([*(f"搜了「{'云' * 60}{n}」" for n in range(9)), *found[1:]])
    assert "看了 https://example.com/a；搜了" in many and many.endswith("；还有 5 次")
    # A failed lookup must not count as proof.
    failed = lookups(
        None,
        "<工具记录>web_search「天气」→ 失败：unavailable\n"
        "web_fetch https://a.b → 没有拿到结果</工具记录>",
    )
    assert note_text(failed) == "你当时查过：搜「天气」没成功；没打开 https://a.b"
    assert note_text([]) == ""


def test_phrases_work_with_every_name_of_the_bot():
    settings = Settings.read({"name": {"names": ["云朵", "朵朵"]}})
    assert settings.heard(settings.mute_on, "朵朵闭嘴！")
    assert not settings.heard(settings.mute_on, "{bot}闭嘴")
    assert not settings.heard("", "朵朵")
    assert Settings.read({}).heard("{bot}闭嘴", "机器人闭嘴")


def test_broken_settings_fall_back_instead_of_crashing():
    settings = Settings.read(
        {
            "talk": {"level": "很多"},
            "scope": {"groups": "123"},
            "context": {"messages": 10**9},
            "x": 1,
        }
    )
    assert settings.level == 3 and settings.groups == []
    for group in SCHEMA.values():
        for key, item in group["items"].items():
            assert "default" in item and "description" in item, key


def test_every_tool_leaves_a_note_whoever_made_it():
    def call(name, result="", **arguments):
        return {"name": name, "args": arguments, "result": result}

    found = tool_notes(
        [
            call("read_web_page", "《甲》 正文", url="https://example.com/a"),
            call(
                "read_web_page", "没打开：网站返回了 403", url="https://example.com/b"
            ),
            call("web_search_tavily", "error: no key", query="天气"),
            call("search_chat", "没找到", keywords="云朵", person="青柠", page=1),
            call("add_reminder", "ok", text="明天八点", every=0),
            call("add_reminder", "error: 时间不对", text="昨天"),
        ]
    )
    assert found == [
        "看了 https://example.com/a",
        "没打开 https://example.com/b",
        "搜「天气」没成功",
        "翻了以前的聊天记录「云朵 青柠」",
        "用了 add_reminder（明天八点）",
        "用了 add_reminder（昨天），没成功",
    ]
    # The provider does not say that its own try failed.
    assert "看了" not in note_text(["看了 https://example.com/b", found[1]])
    assert note_text(found[4:5]) == "你当时真的做过：用了 add_reminder（明天八点）"


def test_what_was_remembered_is_not_repeated_in_the_log():
    calls = [
        {"name": "remember", "args": {"fact": "怕黑"}, "result": "记住了。"},
        {"name": "forget", "args": {"facts": ["怕黑"]}, "result": "没删。不是你说了算"},
        {"name": "recall_message", "args": {"number": 5}, "result": "撤回了"},
    ]
    assert tool_notes(calls) == ["记下了一件事"]


def test_only_what_claude_says_after_its_searches_is_the_answer():
    def said(text):
        return {"type": "text", "text": text}

    search = {"type": "server_tool_use", "id": "s", "input": {"query": "天气"}}
    result = {"type": "web_search_tool_result", "tool_use_id": "s", "content": []}
    blocks = [said("我查查"), search, result, said("明天"), said("有雨")]
    assert after_searching(blocks) == "明天有雨"
    assert lookups({"content": blocks}) == ["搜了「天气」"]
    # Without a word after the search, the last ones are all there is.
    assert after_searching([said("我查查"), search, result]) == "我查查"
    assert after_searching([said("在呢")]) is None


def test_a_forward_is_kept_message_by_message():
    """Pictures and nested forwards inside must not get lost or change order."""
    image = {"type": "image", "data": {"url": "http://x/1.png", "sub_type": 0}}
    nested = {"type": "forward", "data": {"id": "res-2"}}
    nodes = [
        {
            "user_id": 10001,
            "sender": {"nickname": "青柠", "card": "柠檬"},
            "time": 5,
            "message": [{"type": "text", "data": {"text": "看"}}, image],
        },
        {"user_id": 10002, "sender": {"nickname": "星屿"}, "message": [nested]},
        {"user_id": 10003, "sender": {"nickname": "空"}, "message": []},
    ]
    first, second = forward_items(nodes)
    assert (first["uid"], first["name"], first["ts"]) == ("10001", "柠檬", 5)
    assert [part["t"] for part in first["parts"]] == ["text", "image"]
    assert second["parts"] == [{"t": "forward", "text": "", "id": "res-2"}]
    second["parts"][0]["items"] = forward_items(
        [{"type": "node", "data": {"user_id": 1, "content": [image]}}]
    )
    message = Message(
        "c", "1", "a", 0, parts=[{"t": "forward", "items": [first, second]}]
    )
    assert len(message.images()) == 2


def test_forwarded_people_are_only_recognised_when_it_is_certain():
    store = chat_with(
        message(WANG, "在", name="青柠～"), message(LI, "在", name="星屿")
    )
    said = [{"t": "text", "text": "看"}]
    people = [("", "青柠～"), ("9", "星屿"), ("0", "路人"), (LI, "改了名")]
    items = [{"uid": u, "name": n, "ts": 0, "parts": said} for u, n in people]
    identify(items, store.members(CHAT))
    # The second one is a stranger who has the same nickname.
    assert [item["uid"] for item in items] == [WANG, "9", "", LI]


def test_the_model_reads_a_forward_line_by_line():
    log = Log("云朵", {"k": "一只猫"}, {"10001": "阿柠"})
    said = [{"t": "text", "text": "看"}, {"t": "image", "key": "k", "sticker": False}]
    items = [
        {"uid": "10001", "name": "青柠", "ts": 0, "parts": said},
        {"uid": "9", "name": "云朵", "ts": 0, "self": True, "parts": said[:1]},
    ]
    part = {"t": "forward", "items": items}
    assert log.part(part) == (
        "[转发的聊天记录：\n阿柠：看[图片：一只猫]\n云朵(你)：看\n]"
    )
    # A long one ends with how much is missing, not in the middle of a line.
    long = log.part({"t": "forward", "items": items * 400})
    assert len(long) < 2600 and "（后面还有 " in long
    # In a quote it only says what it is.
    assert log.part(part, limit=40) == "[转发的聊天记录]"


def test_reactions_stand_below_the_message():
    said = message(WANG, "在吗", mid="a")
    store = chat_with(said, message(LI, "在"), message(HUA, "在"))
    for uid, code in ((LI, "76"), ("", "76"), (HUA, "128077"), ("999", "9728")):
        store.react(CHAT, "a", uid, code)
    log = make_view(store, CHAT, "云朵", store.window(CHAT, limit=9)).log
    line = log.line(store.by_no(CHAT, said.no), None)
    assert line.endswith("在吗\n    （星屿、你贴了 /赞；鹿鸣贴了 👍；有人贴了 ☀）")


def test_pokes_say_who_is_meant():
    log = Log("云朵", {}, {"10002": "星屿"})
    raw = {"user_id": 10001, "target_id": 10002, "self_id": 1, "suffix": "的脸"}
    uid, poke = poke_part(raw, {"10002": "旧名"})
    assert (uid, log.part(poke)) == ("10001", "（戳了戳星屿的脸）")
    # In private chats "user_id" is the other person, whoever did it.
    uid, poke = poke_part(
        {"user_id": 10001, "sender_id": 1, "target_id": 10001, "self_id": 1}, {}
    )
    assert uid == "1" and not poke["self"]
    _, poke = poke_part({"user_id": 10001, "target_id": 1, "self_id": 1}, {})
    assert log.part({**poke, "count": 3}) == "（戳了戳你，连着 3 下）"
