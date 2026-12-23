"""Nobody who calls the bot is forgotten, and nothing withdrawn is answered.

The queue runs while messages keep arriving, so each test fixes one order of
events that once went wrong or could silently stop working.
"""

import asyncio
from collections import deque

from astrbot_plugin_read_the_room.core.loop import ChatLoop, Held, Timing
from astrbot_plugin_read_the_room.core.models import Decision

from .helpers import HUA, LI, WANG, message

TIMING = Timing(
    called_wait=0.02,
    called_max=0.06,
    quiet_wait=0.03,
    quiet_max=0.09,
    rest=0,
    run_timeout=1,
)


class Chat:
    """A loop with a scripted judge, and a writer that answers on request."""

    def __init__(self, judge=None):
        self.number = 0
        self.judged: list[list[int]] = []
        self.decisions: list[Decision] = []
        self.runs = deque()
        self.errors: list[Exception] = []
        self.script = judge or (lambda numbers: Decision(False, reason="在聊自己的"))
        self.loop = ChatLoop(
            "c",
            self._judge,
            lambda: TIMING,
            on_decision=lambda chat, batch, decision: self.decisions.append(decision),
            on_error=self.errors.append,
        )

    async def _judge(self, chat, batch):
        self.judged.append([held.message.no for held in batch])
        answer = self.script([held.message.no for held in batch])
        return await answer if asyncio.iscoroutine(answer) else answer

    def say(self, uid, text="", called=False, named=False):
        """Queue a message; its future tells whether it carries a reply."""
        self.number += 1
        item = message(
            uid, text or f"第 {self.number} 句", no=self.number, id=self.number
        )
        future = asyncio.get_running_loop().create_future()
        held = Held(item, called or named, future, named=named)
        held.future.add_done_callback(self._carried)
        self.loop.submit(held)
        return held

    def _carried(self, future):
        if not future.cancelled() and future.result() is not None:
            run = future.result()
            run.stop = run.done.set
            self.runs.append(run)

    async def next_run(self):
        """The next reply that is being written."""
        async with asyncio.timeout(5):
            while not self.runs:  # noqa: ASYNC110
                await asyncio.sleep(0.002)
        return self.runs.popleft()

    async def settled(self):
        """Wait until nothing is queued or written any more."""
        async with asyncio.timeout(5):
            while self.loop.state != "idle" or self.loop.pending:  # noqa: ASYNC110
                await asyncio.sleep(0.002)
        assert not self.errors
        return self


def numbers(run):
    return [target.no for target in run.targets]


def test_call_is_answered_without_asking_the_judge():
    async def go():
        chat = Chat()
        chat.say(HUA)
        chat.say(WANG, called=True)
        run = await chat.next_run()
        assert numbers(run) == [2] and run.called and not chat.judged
        run.done.set()
        await chat.settled()

    asyncio.run(go())


def test_closing_stops_the_writing_and_tells_who_still_waited():
    async def go():
        chat = Chat()
        chat.say(WANG, called=True)
        run = await chat.next_run()
        chat.say(HUA)
        late = chat.say(LI, called=True)
        assert await chat.loop.close() == [late.message]
        assert run.cancelled and run.done.is_set()
        assert late.future.result() is None

    asyncio.run(go())


def test_call_during_the_judging_overrides_it():
    async def go():
        asked = asyncio.Event()

        async def slow():
            asked.set()
            await asyncio.sleep(0.05)
            return Decision(True, to=[1], point="接一句")

        chat = Chat(lambda numbers: slow())
        chat.say(HUA)
        await asked.wait()
        chat.say(WANG, called=True)
        run = await chat.next_run()
        assert run.called and numbers(run) == [2]
        run.done.set()
        await chat.settled()
        # The overridden decision never shows up in the log.
        assert len(chat.decisions) == 1

    asyncio.run(go())


def test_whoever_was_just_answered_need_not_wait_for_a_lull(monkeypatch):
    async def go():
        for field, value in {"quiet_wait": 9, "rest": 9, "follow_wait": 0.02}.items():
            monkeypatch.setattr(TIMING, field, value)
        chat = Chat(lambda numbers: Decision(True, to=numbers[-1:]))
        chat.say(WANG, called=True)
        run = await chat.next_run()
        for _ in range(2):
            chat.loop.answered(run)
            run.done.set()
            await chat.settled()
            # The second time right after it joined in by itself.
            chat.say(HUA)
            chat.say(WANG)
            run = await chat.next_run()
            assert not run.called and numbers(run) == [chat.number]
        run.done.set()
        await chat.settled()
        # Others still wait until it is quiet, and so does somebody it left
        # without an answer.
        chat.loop.talking.clear()
        chat.say(HUA)
        chat.say(WANG)
        await asyncio.sleep(0.1)
        assert len(chat.judged) == 2 and not chat.runs
        await chat.loop.close()

    asyncio.run(go())


def test_only_its_name_does_not_oblige_it_to_answer():
    async def go():
        chat = Chat()

        async def answer(*said):
            for uid, how in said:
                chat.say(uid, **how)
            run = await chat.next_run()
            assert run.called
            run.done.set()
            await chat.settled()
            return run.decision.optional

        assert await answer((WANG, {"named": True}))
        assert await answer((WANG, {"named": True}), (WANG, {}))
        assert not await answer((WANG, {"called": True}))
        # Somebody else is waiting for an answer.
        assert not await answer((WANG, {"named": True}), (LI, {"called": True}))

        # Added while the first answer was being written.
        for first, second, optional in (
            ("named", {}, True),
            ("named", {"called": True}, False),
            ("called", {"named": True}, False),
        ):
            chat.say(HUA, **{first: True})
            await chat.next_run()
            chat.say(HUA, "再说一句", **second)
            chat.loop.run.done.set()
            run = await chat.next_run()
            assert run.redo == 1 and run.decision.optional is optional
            run.done.set()
            await chat.settled()

    asyncio.run(go())


def test_call_during_a_reply_to_somebody_else_waits_its_turn():
    async def go():
        chat = Chat()
        chat.say(WANG, called=True)
        first = await chat.next_run()
        chat.say(LI, called=True)
        await asyncio.sleep(0.05)
        assert not first.cancelled and not chat.runs
        first.done.set()
        second = await chat.next_run()
        assert numbers(second) == [2]
        second.done.set()
        await chat.settled()

    asyncio.run(go())


def test_addition_by_the_same_person_rewrites_the_reply_once():
    async def go():
        chat = Chat()
        chat.say(WANG, called=True)
        first = await chat.next_run()
        first.remarked = True
        chat.say(WANG, "还有一件事")
        assert first.cancelled and not chat.loop.may_send(first)
        second = await chat.next_run()
        assert numbers(second) == [1, 2] and second.redo == 1
        # They were told already that it is looking something up.
        assert second.remarked
        chat.say(WANG, "再补一句")
        assert not second.cancelled
        second.done.set()
        await chat.settled()

    asyncio.run(go())


def test_addition_after_the_reply_went_out_does_not_stop_it():
    async def go():
        chat = Chat()
        chat.say(WANG, called=True)
        run = await chat.next_run()
        assert chat.loop.may_send(run)
        chat.say(WANG, "还有一件事")
        assert not run.cancelled
        run.done.set()
        await chat.settled()
        assert chat.judged == [[2]]

    asyncio.run(go())


def test_event_that_ended_early_does_not_block_the_chat():
    async def go():
        chat = Chat()
        chat.say(WANG, called=True).future.cancel()
        await chat.settled()
        # The page would show a decision as being written for ever.
        assert not chat.decisions
        chat.say(LI, called=True)
        run = await chat.next_run()
        assert 2 in numbers(run)
        run.done.set()
        await chat.settled()

    asyncio.run(go())


def test_withdrawn_before_anything_happened():
    async def go():
        chat = Chat()
        chat.say(WANG, called=True)
        chat.loop.withdraw(1)
        await chat.settled()
        assert not chat.runs and not chat.judged and not chat.decisions

    asyncio.run(go())


def test_withdrawn_message_is_not_judged_but_the_others_are():
    async def go():
        chat = Chat()
        chat.say(HUA)
        chat.say(LI)
        chat.loop.withdraw(1)
        await chat.settled()
        assert chat.judged == [[2]]

    asyncio.run(go())


def test_withdrawn_while_being_judged():
    async def go():
        asked = asyncio.Event()

        async def slow():
            asked.set()
            await asyncio.sleep(0.04)
            return Decision(True, to=[1], point="接一句")

        chat = Chat(lambda numbers: slow())
        chat.say(HUA)
        await asked.wait()
        chat.loop.withdraw(1)
        await chat.settled()
        assert not chat.runs and not chat.decisions[0].reply

    asyncio.run(go())


def test_withdrawn_while_the_reply_is_written():
    async def go():
        chat = Chat()
        chat.say(WANG, called=True)
        run = await chat.next_run()
        chat.loop.withdraw(1)
        assert run.cancelled and run.data["state"] == "recalled"
        assert not chat.loop.may_send(run)
        # Taking it back to write it better is common; only the new one counts.
        chat.say(WANG, called=True)
        again = await chat.next_run()
        assert numbers(again) == [2]
        again.done.set()
        await chat.settled()

    asyncio.run(go())


def test_withdrawn_between_two_parts_of_the_reply():
    async def go():
        chat = Chat()
        chat.say(WANG, called=True)
        run = await chat.next_run()
        assert chat.loop.may_send(run)
        chat.loop.withdraw(1)
        assert run.cancelled
        await chat.settled()

    asyncio.run(go())


def test_one_of_two_callers_withdraws():
    async def go():
        chat = Chat()
        chat.say(WANG, called=True)
        chat.say(LI, called=True)
        run = await chat.next_run()
        assert numbers(run) == [1, 2]
        chat.loop.withdraw(1)
        assert not run.cancelled
        assert [target.no for target in run.targets if target.recalled] == [1]
        chat.loop.withdraw(2)
        assert run.cancelled
        await chat.settled()

    asyncio.run(go())


def test_call_withdrawn_but_the_text_next_to_it_stays():
    async def go():
        chat = Chat()
        chat.say(WANG, "看看这个")
        chat.say(WANG, called=True)
        run = await chat.next_run()
        assert numbers(run) == [1, 2]
        chat.loop.withdraw(2)
        assert run.cancelled
        await chat.settled()

    asyncio.run(go())


def test_withdrawn_addition_does_not_lose_the_question():
    async def go():
        chat = Chat()
        chat.say(WANG, called=True)
        await chat.next_run()
        chat.say(WANG, "打错了")
        chat.loop.withdraw(2)
        run = await chat.next_run()
        assert numbers(run) == [1]
        run.done.set()
        await chat.settled()

    asyncio.run(go())


def test_failing_judge_stays_quiet_and_the_chat_goes_on():
    async def go():
        def broken(numbers):
            raise RuntimeError("relay is down")

        chat = Chat(broken)
        held = chat.say(HUA)
        async with asyncio.timeout(5):
            assert await held.future is None
        assert chat.decisions[0].error and len(chat.errors) == 1
        chat.errors.clear()
        chat.say(WANG, called=True)
        run = await chat.next_run()
        run.done.set()
        await chat.settled()

    asyncio.run(go())
