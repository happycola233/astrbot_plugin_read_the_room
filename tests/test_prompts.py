"""The prompts a user can rewrite."""

from astrbot_plugin_read_the_room.core import prompts
from astrbot_plugin_read_the_room.core.context import (
    gate_prompt,
    make_view,
    reply_prompt,
)
from astrbot_plugin_read_the_room.core.gate import speak_lines
from astrbot_plugin_read_the_room.core.memory import memory_prompt
from astrbot_plugin_read_the_room.core.models import Decision
from astrbot_plugin_read_the_room.core.reply import Features
from astrbot_plugin_read_the_room.core.settings import SCHEMA, Settings
from astrbot_plugin_read_the_room.core.vision import vision_prompt

from .helpers import CHAT, NOON, WANG, chat_with, message


def test_braces_in_a_rewritten_text_break_no_request():
    texts = dict.fromkeys(prompts.BUILTIN, '{bot}看着办，{"a": 1} {} %s')
    written = '云朵看着办，{"a": 1} {} %s'
    said = message(WANG, "在吗")
    store = chat_with(said)
    view = make_view(store, CHAT, "云朵", [said])
    decision = Decision(True, to=[1], point="打招呼", source="gate")
    reply = reply_prompt(
        view,
        decision,
        [said],
        features=Features(),
        now=NOON,
        texts=texts,
    )
    gate, _ = gate_prompt(view, "云朵", level=5, new_from=1, joined=0, texts=texts)
    memory = memory_prompt(store, CHAT, view, "云朵", day="2026-03-02", texts=texts)
    for built in (
        reply.rules,
        reply.now,
        gate,
        memory.system,
        vision_prompt(True, False, "云朵", texts),
        vision_prompt(False, True, "云朵", texts),
        vision_prompt(False, False, "云朵", texts, shown=3, pieces=8),
    ):
        assert written in built


def test_only_rewritten_texts_replace_the_built_in_ones():
    assert set(SCHEMA["prompts"]["items"]) == set(prompts.BUILTIN)
    texts = Settings.read({"prompts": {"jokes": "都当玩笑", "quiet": ""}}).texts
    assert texts == {**prompts.BUILTIN, "jokes": "都当玩笑"}


def test_the_deciding_model_sees_how_the_persona_starts():
    persona = "你叫云朵，{随便}。\n" + "喜欢猫。" * 99 + "说话很短"
    store = chat_with(message(WANG, "在吗"))
    view = make_view(store, CHAT, "云朵", store.window(CHAT, limit=1))
    texts = {**prompts.BUILTIN, "brief": prompts.brief_from(persona)}
    gate, _ = gate_prompt(view, "云朵", level=3, new_from=1, joined=0, texts=texts)
    assert "里面的「你」就是云朵：你叫云朵，{随便}。 喜欢猫。" in gate
    assert gate.count("喜欢猫。") < 99 and "喜欢猫\n" not in gate
    assert prompts.brief_from("没有标点" * 99).endswith("……")


def test_a_quieter_bot_keeps_the_most_important_reasons_to_speak():
    text = "\n".join("abcdef")
    kept = [speak_lines(text, level).replace("\n", "") for level in range(1, 6)]
    assert kept == ["ab", "abc", "abcd", "abcde", "abcdef"]
    assert speak_lines("只有一条", 1) == "只有一条"
