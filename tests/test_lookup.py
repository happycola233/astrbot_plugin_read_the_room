"""Yesterday is not gone: any day can be read back word for word."""

from datetime import datetime

from astrbot_plugin_read_the_room.core.context import diary_text
from astrbot_plugin_read_the_room.core.lookup import DAY_PER_PAGE, look_up, parse_day
from astrbot_plugin_read_the_room.core.render import CST, day_key, use_zone

from .helpers import CHAT, HUA, LI, NOON, WANG, chat_with, message

DAY = 86400


def ask(store, **question):
    return look_up(store, CHAT, "云朵", now=NOON, **question)


def test_days_in_the_ways_people_write_them():
    def day(text, now=NOON):
        found = parse_day(text, now)
        return found and found.strftime("%Y-%m-%d")

    assert day("今天") == "2026-03-02" and day("昨晚") == "2026-03-01"
    assert day("前天") == "2026-02-28"
    assert day("2026-2-5") == day("2月5日") == day("02/05") == "2026-02-05"
    assert day("12-30") == "2025-12-30"
    assert day("2月30日") is None and day("那天") is None
    # Just after midnight "昨天" is still the day that just ended.
    late = datetime(2026, 3, 2, 0, 10, tzinfo=CST).timestamp()
    assert day("昨天", late) == "2026-03-01"


def test_a_whole_day_from_its_start_with_its_diary():
    yesterday = [
        message(WANG, f"昨天第{number}条", ts=NOON - DAY + number)
        for number in range(1, DAY_PER_PAGE + 6)
    ]
    store = chat_with(*yesterday, message(LI, "今天的"))
    store.set_diary(CHAT, day_key(NOON - DAY), "青柠数了一天数")
    first = ask(store, day="昨天")
    assert "青柠数了一天数" in first and "这是第 1 页" in first
    assert "昨天第1条" in first and "昨天第101条" not in first and "今天的" not in first
    assert "昨天第105条" in ask(store, day="昨天", page=2)


def test_old_stories_are_found_but_not_shown_as_recent():
    store = chat_with(message(WANG, "早"), message(HUA, "早"))
    store.set_diary(CHAT, "2025-08-03", "青柠和星屿去爬云台山，青柠走丢了一只鞋")
    store.set_diary(CHAT, day_key(NOON - DAY), "聊了聊晚饭")
    store.update_member(CHAT, HUA, facts=[{"text": "老家在云台山脚下"}])
    assert diary_text(store, CHAT, NOON) == "- 03-01：聊了聊晚饭"
    # No message is left of that day.
    for question in ({"day": "2025-08-03"}, {"keywords": "云台山 鞋"}):
        assert "走丢了一只鞋" in ask(store, **question)
    found = ask(store, keywords="云台山")
    assert "- 鹿鸣：老家在云台山脚下" in found and "走丢" in found
    assert "走丢" in ask(store, keywords="云台山", person="青柠")
    assert "走丢" not in ask(store, keywords="云台山", person="鹿鸣")
    assert "没有找到" in ask(store, keywords="云台山", person="云朵")


def test_days_follow_the_time_zone_and_survive_a_wrong_one():
    late = datetime(2026, 3, 2, 23, 30, tzinfo=CST).timestamp()
    try:
        use_zone("Asia/Tokyo")
        assert day_key(late) == "2026-03-03"
        use_zone("Mars/Base")
        assert day_key(late) == "2026-03-02"
    finally:
        use_zone("")


def test_words_person_and_day_narrow_each_other_down():
    store = chat_with(
        message(WANG, "火锅店在人民路", ts=NOON - DAY),
        message(LI, "火锅好吃", ts=NOON - DAY),
        message(WANG, "又想吃火锅", ts=NOON),
        message("", "火锅算我一个", ts=NOON),
    )
    assert "一共找到 4 条" in ask(store, keywords="火锅")
    assert "人民路" in ask(store, keywords="火锅", person="青柠", day="昨天")
    assert "一共找到 1 条" in ask(store, keywords="火锅", person="青柠", day="昨天")
    assert "算我一个" in ask(store, keywords="火锅", person="云朵")


def test_unclear_questions_get_an_answer_the_model_can_act_on():
    store = chat_with(message(WANG, "早", name="王一"), message(LI, "早", name="王二"))
    assert "王一" in ask(store, person="王") and "不止一个" in ask(store, person="王")
    assert "没有找到叫" in ask(store, person="张三")
    assert "看不懂日期" in ask(store, day="上上周")
    assert "没有找到" in ask(store, keywords="从没说过的话")
    assert "记录从3月2日" in ask(store, day="前天")
    assert "没有 #99" in ask(store, around=99)


def test_withdrawn_messages_cannot_be_dug_up():
    store = chat_with(
        message(WANG, "前面"), message(WANG, "别看这条", mid="a"), message(LI, "后面")
    )
    store.recall(CHAT, "a")
    for question in (
        {"keywords": "别看"},
        {"day": "今天"},
        {"around": 2},
        {"person": "青柠"},
    ):
        assert "别看这条" not in ask(store, **question)
