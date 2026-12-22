"""The bot knows what it said, also when a reply was stopped halfway."""

import asyncio

import pytest
from astrbot_plugin_read_the_room.qq import SendRecorder, sent_parts


class Bot:
    def __init__(self):
        self.calls, self.error = [], None
        self.confirmed = asyncio.Event()
        self.confirmed.set()

    async def call_action(self, action, **params):
        self.calls.append(action)
        await self.confirmed.wait()
        if self.error:
            raise self.error
        return {"message_id": len(self.calls)}


async def soon():
    """Let everything that is ready run."""
    for _ in range(5):
        await asyncio.sleep(0)


def watched():
    bot, seen = Bot(), []
    recorder = SendRecorder(lambda *args: seen.append(args))
    recorder.attach(bot, "qq")
    recorder.attach(bot, "qq")
    return bot, seen, recorder


def test_sends_are_reported_once_and_other_actions_are_not():
    async def go():
        bot, seen, _ = watched()
        assert await bot.call_action("send_group_msg", group_id=1, message="在") == {
            "message_id": 1
        }
        await bot.call_action("get_group_info", group_id=1)
        await soon()
        assert seen == [("qq", "send_group_msg", {"group_id": 1, "message": "在"}, "1")]

    asyncio.run(go())


def test_a_stopped_reply_still_records_what_is_already_out():
    async def go():
        bot, seen, _ = watched()
        bot.confirmed.clear()
        task = asyncio.create_task(
            bot.call_action("send_group_msg", group_id=1, message="在")
        )
        await soon()
        assert bot.calls
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        bot.confirmed.set()
        await soon()
        assert len(seen) == 1 and seen[0][3] == "1"

    asyncio.run(go())


def test_timeouts_count_as_sent_and_refusals_do_not():
    async def go():
        bot, seen, _ = watched()
        for error in (
            RuntimeError("WebSocket API call timeout"),
            RuntimeError("group is muted"),
        ):
            bot.error = error
            with pytest.raises(RuntimeError):
                await bot.call_action("send_group_msg", group_id=1, message="在")
        await soon()
        assert [entry[3] for entry in seen] == [""]

    asyncio.run(go())


def test_reloading_leaves_the_connection_as_it_was():
    async def go():
        bot, seen, recorder = watched()
        recorder.detach()
        await bot.call_action("send_group_msg", group_id=1, message="在")
        await soon()
        assert not seen and bot.call_action.__func__ is Bot.call_action

    asyncio.run(go())


def test_forwards_are_remembered_message_by_message():
    nodes = [
        {"type": "node", "data": {"content": [{"type": "text", "data": {"text": t}}]}}
        for t in "甲乙"
    ]
    (part,), _ = sent_parts("send_group_forward_msg", {"messages": nodes})
    assert [item["parts"] for item in part["items"]] == [
        [{"t": "text", "text": "甲"}],
        [{"t": "text", "text": "乙"}],
    ]
