"""Group edits use the visible transcript, never a chat-wide numeric lookup."""

import pytest
from astrbot_plugin_read_the_room.core.lookup import look_up
from astrbot_plugin_read_the_room.core.paint_context import GroupContext, usable
from astrbot_plugin_read_the_room.core.portraits import resolve
from astrbot_plugin_read_the_room.core.render import Log

from .helpers import CHAT, HUA, LI, NOON, WANG, chat_with, message

BOT = "10086"
OTHER = "qq:GroupMessage:2"


def photo(key, **opts):
    return {"t": "image", "key": key, **opts}


def exchange():
    original = message(HUA, parts=[photo("original")])
    old = message(HUA, "把我的头像画到这张照片里", reply_to=original.mid)
    refused = message("", "今天额度不够了", reply_to=old.mid)
    unrelated = message(LI, parts=[photo("unrelated")])
    retry = message(WANG, "再试一次", reply_to=refused.mid)
    store = chat_with(original, old, refused, unrelated, retry)
    store.set_meta("me:" + CHAT, BOT)
    store.update_member(CHAT, HUA, aliases=[{"text": "鹿鹿"}])
    ctx = GroupContext(store, CHAT, 0, set())
    return ctx, original, old, refused, unrelated, retry


def test_quote_chain_reaches_refused_request_and_its_photo_outside_window():
    ctx, original, old, refused, unrelated, retry = exchange()
    ctx.include([unrelated, retry])
    target = ctx.describe(retry, Log("云朵"))
    assert target["_chain"] == [(3, refused.mid), (2, old.mid), (1, original.mid)]
    assert "#5 → #3 → #2 → #1" in target["_hint"]
    assert "把我的头像画到这张照片里" in target["_hint"]
    assert target["_aliases"] == {"1": "#1:1"}
    assert ctx.request(2, retry.no) == old
    assert ctx.picture("#1:1") == (original, 1)
    assert ctx.picture("#4") == (unrelated, 1)
    assert resolve(ctx.store, retry, ["#2", "本人", "你"], "云朵", (), context=ctx) == [
        (HUA, "鹿鸣"),
        (WANG, "青柠"),
        (BOT, "云朵"),
    ]
    assert resolve(ctx.store, retry, ["鹿鹿"], "云朵", (), context=ctx) == [
        (HUA, "鹿鹿")
    ]
    # No opt-in means the previous per-request policy still applies.
    with pytest.raises(ValueError):
        resolve(ctx.store, retry, ["鹿鹿"], "云朵", ())


def test_old_mentions_are_anchored_and_do_not_depend_on_the_new_caller():
    ctx, _, old, _, _, retry = exchange()
    old.parts.extend(
        [
            {"t": "at", "uid": BOT},
            {"t": "at", "uid": LI, "name": "星屿"},
        ]
    )
    ctx.store.save_parts(old)
    ctx.include([old])
    assert resolve(ctx.store, retry, ["#2@1"], "云朵", (), context=ctx) == [
        (LI, "星屿")
    ]
    for selector in [
        "#2@2",
        "@1",
        "#1",
        "#2@0",
        "#0",
        "#-2",
        HUA,
        "@" + LI,
        "星",
        "https://example.org",
    ]:
        with pytest.raises(ValueError):
            resolve(ctx.store, retry, [selector], "云朵", (), context=ctx)
    for selectors in [["#2", "鹿鹿"], ["#2@1", "星屿"]]:
        with pytest.raises(ValueError, match="重复"):
            resolve(ctx.store, retry, selectors, "云朵", (), context=ctx)


def test_ambiguous_name_can_be_resolved_by_visible_speaker_but_not_by_guess():
    ctx, _, old, _, _, retry = exchange()
    ctx.include([old])
    ctx.store.update_member(CHAT, LI, call="鹿鹿")
    with pytest.raises(ValueError, match="重名"):
        resolve(ctx.store, retry, ["鹿鹿"], "云朵", (), context=ctx)
    assert resolve(ctx.store, retry, ["#2"], "云朵", (), context=ctx)[0][0] == HUA
    with pytest.raises(ValueError):
        resolve(ctx.store, retry, ["#2"], "云朵", {HUA}, context=ctx)
    ctx.store.recall(CHAT, old.mid)
    with pytest.raises(ValueError):
        resolve(ctx.store, retry, ["#2"], "云朵", (), context=ctx)


def test_private_other_group_and_unseen_message_numbers_are_not_sources():
    ctx, original, old, _, _, retry = exchange()
    private = message(WANG, chat=f"qq:FriendMessage:{WANG}")
    other = message("88888", name="晚风", parts=[photo("other")], chat=OTHER)
    ctx.store.add(other)
    ctx.store.add(private)
    ctx.include([other, private])
    assert other.no == original.no and not ctx.visible
    with pytest.raises(ValueError):
        ctx.picture("#1:1")
    with pytest.raises(ValueError):
        ctx.request(old.no, retry.no)
    with pytest.raises(ValueError):
        resolve(ctx.store, retry, ["晚风"], "云朵", (), context=ctx)
    with pytest.raises(ValueError):
        GroupContext(ctx.store, private.chat, 0, ())
    for row in [private, other]:
        with pytest.raises(ValueError):
            resolve(ctx.store, row, ["鹿鹿"], "云朵", (), context=ctx)


def test_lookup_only_extends_the_turn_with_rows_actually_returned():
    ctx, original, old, _, _, retry = exchange()
    result = look_up(
        ctx.store, CHAT, "云朵", keywords="头像", now=NOON, on_messages=ctx.include
    )
    assert "#2 " in result and ctx.visible == {old.no: old.mid}
    with pytest.raises(ValueError):
        ctx.picture("#1")
    ctx.thread(ctx.request(old.no, retry.no))
    assert ctx.picture("#1") == (original, 1)
    look_up(ctx.store, CHAT, "云朵", around=old.no, now=NOON, on_messages=ctx.include)
    assert ctx.picture("#4")[1] == 1
    assert not GroupContext(ctx.store, CHAT, 0, ()).visible


def test_unavailable_sources_and_cycles_do_not_expand_a_quote():
    ctx, original, old, refused, _, retry = exchange()
    for stop in [original.id, old.id, refused.id]:
        cut = GroupContext(ctx.store, CHAT, stop, ())
        cut.describe(retry, Log("云朵"))
        with pytest.raises(ValueError):
            cut.picture("#1")
    assert not usable(original, CHAT, 0, [HUA])
    ctx.store.recall(CHAT, old.mid)
    assert ctx.thread(retry) == [retry, refused]
    ctx.store.recall(CHAT, refused.mid)
    assert ctx.describe(retry, Log("云朵"))["warning"]
    a = message(WANG, "环", mid="a", reply_to="b")
    b = message(LI, "环", mid="b", reply_to="a")
    ctx.store.add(a)
    ctx.store.add(b)
    assert ctx.thread(a) == [a, b]


def test_reject_sticker_forward_hidden_and_ignored_preserve_qq_positions():
    rows = [
        message(LI, parts=[photo("s", sticker=True), photo("usable")]),
        message(
            HUA,
            parts=[
                {"t": "forward", "items": [{"name": "转发", "parts": [photo("f")]}]}
            ],
        ),
        message(HUA, parts=[photo("hidden")], hidden=True),
        message(WANG, parts=[photo("ignored")]),
        message(LI, parts=[photo("missing")], mid=""),
        message(HUA, parts=[photo("withdrawn")], recalled=NOON),
        message(HUA, "文字里有 #1:2 也不算图"),
    ]
    ctx = GroupContext(chat_with(*rows), CHAT, 0, {WANG})
    ctx.include(rows)
    assert ctx.picture("#1:2") == (rows[0], 2)
    for selector in [
        "#1",
        "#1:0",
        "#1:1",
        "#1:3",
        "#2",
        "#3",
        "#4",
        "#5",
        "#6",
        "#7",
        "1",
        "file:/tmp/no",
        "#1:2tail",
        "#9" * 500,
    ]:
        with pytest.raises(ValueError):
            ctx.picture(selector)
    ctx.store.recall(CHAT, rows[0].mid)
    with pytest.raises(ValueError):
        ctx.picture("#1:2")


def test_new_sticker_classification_invalidates_an_already_visible_photo():
    ctx, original, _, _, _, retry = exchange()
    ctx.store.see_image("original", sticker=False, path="", ts=NOON)
    assert ctx.describe(retry, Log("云朵"))["_aliases"] == {"1": "#1:1"}
    ctx.store.set_sticker("original", True)
    with pytest.raises(ValueError, match="普通图片"):
        ctx.picture("#1:1")
    assert ctx.describe(retry, Log("云朵"))["_aliases"] == {}
    assert not original.images()[0].get("sticker")


def test_previous_request_is_never_a_bot_or_the_new_caller_message():
    ctx, _, _, refused, _, retry = exchange()
    ctx.describe(retry, Log("云朵"))
    for no in [refused.no, retry.no, retry.no + 1]:
        with pytest.raises(ValueError):
            ctx.request(no, retry.no)


def test_quota_note_preserves_roles_and_slots_without_unverified_tool_text():
    ctx, _, old, _, _, retry = exchange()
    ctx.describe(retry, Log("云朵"))
    refs = [{"number": 1, "place": 2, "original": "/private/photo.png"}]
    assert ctx.quota_note(old.no, refs, ["本人", "机器人"], 2) == (
        "#2 的绘图请求因额度不足未提交，原计划2张，参考图 #1:2，头像 #2 的作者，机器人头像"
    )
    note = ctx.quota_note(5, [], ["@1", "#2", "#8999999", "https://example.org"], 1)
    assert "#5@1" in note and "头像 #2" in note
    assert "8999999" not in note and "example" not in note
