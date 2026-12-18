"""One person, one name: the log, mentions and memory must mean the same one."""

from astrbot_plugin_read_the_room.core import people
from astrbot_plugin_read_the_room.core.context import (
    make_view,
    people_text,
    reply_prompt,
)
from astrbot_plugin_read_the_room.core.memory import memory_prompt
from astrbot_plugin_read_the_room.core.models import Decision
from astrbot_plugin_read_the_room.core.reply import Features

from .helpers import CHAT, HUA, LI, NOON, WANG, chat_with, message


def test_decoration_goes_and_the_readable_part_stays():
    for raw, plain in {
        "꧁༺晚星༻꧂": "晚星",
        "Ｔｏｍ～": "Tom~",
        "\u202e鹿\u200b鸣\u3000": "鹿鸣",
        "云朵(你)：#3": "云朵3",
        "🐱🐱": "🐱🐱",
        "\u200b\u200d": "群友",
    }.items():
        assert people.clean_name(raw) == plain, raw


def test_everyone_keeps_one_name_through_the_whole_log():
    store = chat_with(
        message(WANG, "早", name="青柠"),
        message(WANG, "改名了", name="今天不修车"),
        message(LI, "喂", name="今天不修车"),
    )
    view = make_view(store, CHAT, "云朵", store.window(CHAT, limit=9))
    names = {view.log.speaker(item) for item in view.messages if item.uid == WANG}
    other = view.log.speaker(view.messages[2])
    assert len(names) == 1 and other not in names
    store.update_member(CHAT, WANG, call="阿柠")
    view = make_view(store, CHAT, "云朵", view.messages)
    assert {view.log.speaker(m) for m in view.messages} == {"阿柠", "今天不修车"}


def test_chosen_name_is_used_in_mentions_and_quotes():
    asked = message(WANG, "在吗")
    store = chat_with(
        asked,
        message(
            LI, reply_to=asked.mid, parts=[{"t": "at", "uid": WANG, "name": "青柠"}]
        ),
    )
    store.update_member(CHAT, WANG, call="阿柠")
    view = make_view(store, CHAT, "云朵", store.window(CHAT, limit=9))
    assert "星屿 回复阿柠#1：@阿柠" in view.log.lines(view.messages, view.quoted)


def test_other_names_are_explained_next_to_the_log():
    store = chat_with(
        message(WANG, "早"), message(LI, "柠檬精呢"), message(HUA, "不知道")
    )
    store.update_member(CHAT, WANG, call="阿柠", aliases=[{"text": "柠檬精"}])
    store.update_member(CHAT, WANG, facts=[{"text": "会修车"}])
    view = make_view(store, CHAT, "云朵", store.window(CHAT, limit=9))
    assert (
        people_text(view, [], facts=True)
        == "- 阿柠（昵称「青柠」，也叫柠檬精）：会修车"
    )
    assert people_text(view, [], facts=False) == "- 阿柠（昵称「青柠」，也叫柠檬精）"


def test_the_group_owner_is_known_and_can_change():
    store = chat_with(message(WANG, "早"), message(LI, "早"))

    def owners():
        view = make_view(store, CHAT, "云朵", store.window(CHAT, limit=9))
        return people_text(view, [], facts=False)

    store.note_role(CHAT, WANG, "owner")
    store.note_role(CHAT, LI, "admin")
    assert owners() == "- 青柠（群主）"
    # The old owner has not said anything since handing the group over.
    store.note_role(CHAT, LI, "owner")
    store.note_role(CHAT, WANG, "admin")
    assert owners() == "- 星屿（群主）"
    store.note_role(CHAT, LI, "admin")
    assert owners() == ""


def test_somebody_who_is_only_talked_about_is_explained_too():
    store = chat_with(message(WANG, "早", ts=NOON - 90000), message(LI, "青柠去哪了"))
    store.update_member(CHAT, WANG, facts=[{"text": "周末去爬山"}])
    view = make_view(store, CHAT, "云朵", store.window(CHAT, limit=1))
    built = reply_prompt(
        view,
        Decision(True, to=[2], source="called"),
        view.messages,
        features=Features(),
        now=NOON,
        max_images=0,
        facts=True,
    )
    assert "- 青柠（最近没说话）：周末去爬山" in built.log


def known_facts(store, limit, targets=()):
    view = make_view(store, CHAT, "云朵", store.window(CHAT, limit=limit))
    return people_text(view, [m for m in view.messages if m.no in targets], facts=True)


def test_a_project_brings_up_whoever_made_it():
    store = chat_with(message(HUA, "早"), message(WANG, "TinyCloud 怎么用"))
    cloud = "做了个网盘 TinyCloud，在 https://example.com/python"
    facts = [{"text": cloud}, {"text": "养了只橘猫"}]
    store.update_member(CHAT, HUA, facts=facts)
    assert known_facts(store, 1) == f"- 鹿鸣（最近没说话）：{cloud}"
    store.add(message(LI, "轻松一刻"))
    for said in ("看看 https://example.com/python 这个", "这个是什么的呢"):
        for _ in range(5):
            store.add(message(WANG, said))
        assert known_facts(store, 1) == "", said


def test_quoting_somebody_makes_it_about_them():
    first = message(HUA, "早", ts=NOON - 90000)
    store = chat_with(first, message(WANG, "他说啥", reply_to=first.mid))
    store.update_member(CHAT, HUA, facts=[{"text": "在读大三"}])
    assert known_facts(store, 1, targets=[2]) == "- 鹿鸣（最近没说话）：在读大三"


def test_remembering_knows_who_is_talked_about():
    # Otherwise the model takes the name for whoever has a similar one.
    store = chat_with(message(HUA, "早"), message(WANG, "别欺负鹿鹿"))
    store.update_member(CHAT, HUA, aliases=[{"text": "鹿鹿"}])
    view = make_view(store, CHAT, "云朵", store.window(CHAT, limit=1))
    asked = memory_prompt(store, CHAT, view, "云朵", day="2026-03-02")
    assert f"鹿鸣（QQ {HUA}，也叫鹿鹿）" in asked.prompt


def heard(members, names, messages):
    return people.hear_names(members, names, messages, ["云朵"])


def test_a_heard_name_needs_a_second_time_unless_it_is_in_the_nickname():
    said = [message(LI, "车神来了，青柠也来"), message(HUA, "车神好")]
    store = chat_with(message(WANG, "早", name="青柠不熬夜"), *said)
    aliases = heard(store.members(CHAT), {WANG: ["车神", "青柠"]}, said)[WANG]
    store.update_member(CHAT, WANG, aliases=aliases)
    member = next(m for m in store.members(CHAT) if m["uid"] == WANG)
    assert people.other_names(member, "青柠不熬夜") == ["青柠"]
    aliases = heard(store.members(CHAT), {WANG: ["车神"]}, said)[WANG]
    store.update_member(CHAT, WANG, aliases=aliases)
    member = next(m for m in store.members(CHAT) if m["uid"] == WANG)
    assert people.other_names(member, "青柠不熬夜") == ["车神", "青柠"]


def test_made_up_foreign_own_and_common_names_are_not_learned():
    said = [message(LI, "鹿鸣在吗，云朵在吗，妈妈在吗")]
    own = message(WANG, "叫我修车小天才")
    store = chat_with(own, message(HUA, "在"), *said)
    names = {WANG: ["没人说过的", "鹿鸣", "云朵", "修车小天才", "青柠", "妈妈"]}
    assert not heard(store.members(CHAT), names, [own, *said])


def test_a_removed_name_stays_away():
    said = [message(LI, "车神来了")]
    store = chat_with(message(WANG, "早"), *said)
    store.update_member(CHAT, WANG, aliases=[{"text": "车神", "off": True}])
    assert not heard(store.members(CHAT), {WANG: ["车神"]}, said)


def test_a_name_somebody_uses_for_others_is_not_their_own():
    said = [message(WANG, "别欺负鹿鹿"), message(LI, "不许欺负鹿鹿")]
    store = chat_with(message(HUA, "早"), *said)
    assert not heard(store.members(CHAT), {WANG: ["鹿鹿"]}, said)


def test_a_name_given_to_the_wrong_person_finds_its_owner():
    said = [message(LI, "鹿鹿来了")]
    store = chat_with(message(WANG, "早"), message(HUA, "早"), *said)
    for wrong in ({"auto": True, "seen": 2}, {"off": True}):
        store.update_member(CHAT, WANG, aliases=[{"text": "鹿鹿", **wrong}])
        changed = heard(store.members(CHAT), {HUA: ["鹿鹿"]}, said)
        assert changed[HUA] == [{"text": "鹿鹿", "auto": True, "seen": 1}]
        assert changed.get(WANG, []) == []
    # What the user entered is not up for discussion.
    store.update_member(CHAT, WANG, aliases=[{"text": "鹿鹿"}])
    assert not heard(store.members(CHAT), {HUA: ["鹿鹿"]}, said)


def test_names_that_fit_two_people_lead_to_neither():
    store = chat_with(message(WANG, "早"), message(LI, "早", name="星屿"))
    for uid in (WANG, LI):
        store.update_member(CHAT, uid, aliases=[{"text": "班长"}])
    members = store.members(CHAT)
    index = people.name_index(members, {WANG: "青柠", LI: "星屿"})
    assert "班长" not in index and index["青柠"] == WANG
    assert len(people.find_members(members, "班长")) == 2
    assert [m["uid"] for m in people.find_members(members, "@青柠")] == [WANG]
    assert [m["uid"] for m in people.find_members(members, LI)] == [LI]
