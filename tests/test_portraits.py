"""All names and chat data here are local fixtures."""

import pytest
from astrbot_plugin_read_the_room.core.portraits import mentions, resolve

from .helpers import CHAT, HUA, LI, WANG, chat_with, message

BOT = "10086"


def scene():
    row = message(
        WANG,
        parts=[
            {"t": "at", "uid": BOT},
            {"t": "text", "text": "画我和鹿鹿、小雨、阿屿的合照"},
            {"t": "at", "uid": LI, "name": "星屿"},
            {"t": "at", "uid": "all"},
            {
                "t": "forward",
                "items": [
                    {
                        "name": "外群成员",
                        "uid": "7777",
                        "parts": [{"t": "at", "uid": "8888"}],
                    }
                ],
            },
            {"t": "at", "uid": HUA, "name": "鹿鸣"},
        ],
    )
    store = chat_with(message(HUA, "在"), message(LI, "在"), row)
    store.set_meta("me:" + CHAT, BOT)
    store.update_member(CHAT, HUA, aliases=[{"text": "鹿鹿"}])
    store.update_member(CHAT, LI, call="阿屿")
    return store, row


def test_at_order_excludes_bot_everyone_and_nested_forwards():
    store, row = scene()
    assert mentions(row, BOT) == [(LI, "星屿"), (HUA, "鹿鸣")]
    assert resolve(store, row, ["@2", "@1", "本人"], "云朵", ()) == [
        (HUA, "鹿鸣"),
        (LI, "星屿"),
        (WANG, "青柠"),
    ]


def test_roles_are_from_requesters_perspective():
    store, row = scene()
    assert resolve(store, row, ["我", "你"], "云朵", ()) == [
        (WANG, "青柠"),
        (BOT, "云朵"),
    ]
    assert resolve(store, row, ["阿屿", "鹿鹿"], "云朵", ()) == [
        (LI, "阿屿"),
        (HUA, "鹿鹿"),
    ]
    assert resolve(store, row, ["机器人", "@鹿鸣"], "云朵", ()) == [
        (BOT, "云朵"),
        (HUA, "鹿鸣"),
    ]


@pytest.mark.parametrize(
    "names",
    [
        ["@3"],
        ["@0"],
        ["鹿"],
        ["小雨"],
        [HUA],
        ["https://example.org/p.png"],
        ["@1", "阿屿"],
        ["机器人", "你"],
        ["@8888"],
        ["@全体成员"],
    ],
)
def test_invalid_or_duplicate_never_resolves(names):
    store, row = scene()
    with pytest.raises(ValueError):
        resolve(store, row, names, "云朵", ())


def test_ignored_ambiguous_unmentioned_and_other_group():
    store, row = scene()
    with pytest.raises(ValueError):
        resolve(store, row, ["@1"], "云朵", {LI})
    store.update_member(CHAT, HUA, call="阿屿")
    with pytest.raises(ValueError, match="重名"):
        resolve(store, row, ["阿屿"], "云朵", ())
    assert resolve(store, row, ["@1"], "云朵", ())[0][0] == LI
    store.add(message("5599", "在", name="小雨", chat="qq:GroupMessage:2"))
    with pytest.raises(ValueError):
        resolve(store, row, ["小雨"], "云朵", ())
    store.add(message("6688", "在", name="晚风"))
    with pytest.raises(ValueError):
        resolve(store, row, ["晚风"], "云朵", ())


def test_an_unnamed_at_matches_its_actual_member_only():
    store, row = scene()
    row.parts = [{"t": "at", "uid": LI}]
    assert resolve(store, row, ["@阿屿"], "云朵", ()) == [(LI, "阿屿")]
    with pytest.raises(ValueError):
        resolve(store, row, ["鹿鹿"], "云朵", ())


def test_private_only_requester_and_bot():
    store, row = scene()
    row.chat = f"qq:FriendMessage:{WANG}"
    store.set_meta("me:" + row.chat, BOT)
    assert not mentions(row, BOT)
    for name in ("@1", "阿屿", "鹿鹿"):
        with pytest.raises(ValueError):
            resolve(store, row, [name], "云朵", ())
    assert [uid for uid, _ in resolve(store, row, ["本人", "机器人"], "云朵", ())] == [
        WANG,
        BOT,
    ]
