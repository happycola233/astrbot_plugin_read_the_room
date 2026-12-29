"""The order things happen in one chat.

Every incoming message is held here until it is decided whether the bot
answers it. One reply runs at a time. Messages that arrive while a reply is
being written stay queued, so nobody who calls the bot is forgotten. When the
person being answered adds something before the reply is out, it is written
again, once. When they take their message back, nothing answers it any more.
Whoever it just talked with need not wait for a lull to be heard again.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from .models import Decision, Message

# Most uncalled messages of the same person that are answered along with a call.
MAX_EXTRA = 5
# How long a reply may take to end when the plugin is switched off.
CLOSE_SECONDS = 5


@dataclass(slots=True)
class Timing:
    """How long to wait for what, in seconds."""

    # After someone calls the bot, wait for them to finish typing.
    called_wait: float = 3.0
    called_max: float = 10.0
    # The same for somebody it just answered, who does not have to call again.
    follow_wait: float = 4.0
    # So long after the answer they are still talking with each other.
    follow_seconds: float = 120.0
    # Otherwise wait for a lull before deciding, but not forever.
    quiet_wait: float = 8.0
    quiet_max: float = 30.0
    # Pause after the bot joined in by itself.
    rest: float = 20.0
    # A reply taking longer than this no longer blocks the chat.
    run_timeout: float = 180.0
    # How often one reply may be rewritten because the person added something.
    max_redo: int = 1


@dataclass(eq=False, slots=True)
class Held:
    """A message waiting for a decision, with the event that carries it."""

    message: Message
    called: bool
    future: asyncio.Future
    payload: Any = None
    # Called only by its name. Maybe they are just talking about the bot.
    named: bool = False
    # Lower ranks are preferred as the event that carries the reply, so tools
    # run with the rights of the least privileged person being answered.
    rank: int = 0
    arrived: float = field(default_factory=time.monotonic)

    @property
    def personal(self) -> bool:
        """Whether it is meant for the bot, so nobody should wait long for it.

        A poke is, but unlike a call it may go without an answer.
        """
        return self.called or self.message.has("poke")


@dataclass(eq=False, slots=True)
class Run:
    """One reply being written."""

    chat: str
    decision: Decision
    targets: list[Message]
    # Newest message at the moment the reply was started.
    newest_id: int
    redo: int = 0
    # It already told them that it is looking something up.
    remarked: bool = False
    # A scheduled task or the like: it answers nobody.
    woken: bool = False
    started: float = field(default_factory=time.monotonic)
    first_seen: float = field(default_factory=time.monotonic)
    done: asyncio.Event = field(default_factory=asyncio.Event)
    cancelled: bool = False
    sending: bool = False
    # Set by whoever writes the reply: ends that work at once.
    stop: Callable[[], Any] | None = None
    # Free for the caller: log ID, notes, timing.
    data: dict[str, Any] = field(default_factory=dict)
    # Numbers of the targets that called the bot.
    calls: set[int] = field(default_factory=set)

    @property
    def obsolete(self) -> bool:
        """Whether everything that asked for this reply was withdrawn."""
        return not any(
            not target.recalled and (not self.calls or target.no in self.calls)
            for target in self.targets
        )

    def cancel(self, state: str) -> None:
        """Give up on this reply.

        Args:
            state: Why, for the decision log.
        """
        self.cancelled = True
        self.data["state"] = state
        if self.stop is not None:
            self.stop()

    @property
    def called(self) -> bool:
        """Whether someone addressed the bot, so it has to answer."""
        return self.decision.source == "called"


Judge = Callable[[str, list[Held]], Awaitable[Decision]]
Decided = Callable[[str, list[Held], Decision], None]


class ChatLoop:
    """Queue and reply order of one chat.

    Args:
        chat: Chat ID.
        judge: Decides whether the bot joins in; only asked when nobody
            called the bot.
        timing: Waiting times. Read on every use, so changes apply at once.
        on_decision: Told about every decision that counts, before the reply
            starts. A decision that a call overrode is never reported.
        on_error: Called with exceptions the loop survives.
    """

    def __init__(
        self,
        chat: str,
        judge: Judge,
        timing: Callable[[], Timing],
        on_decision: Decided = lambda chat, batch, decision: None,
        on_error: Callable[[Exception], None] = lambda error: None,
    ):
        self.chat = chat
        self.judge = judge
        self.timing = timing
        self.on_decision = on_decision
        self.on_error = on_error
        self.pending: list[Held] = []
        self.run: Run | None = None
        self.carry: Run | None = None
        self.state = "idle"
        # When that began.
        self.since = time.monotonic()
        self.rest_until = 0.0
        # Until when somebody counts as talking with the bot, by QQ number.
        self.talking: dict[str, float] = {}
        self.closed = False
        self._changed = asyncio.Event()
        self._task: asyncio.Task | None = None

    # ---- called by the plugin ----

    def submit(self, held: Held) -> None:
        """Queue a message; its future gets a Run to carry, or None."""
        if self.closed:
            held.future.set_result(None)
            return
        self.pending.append(held)
        self._changed.set()
        run = self.run
        if (
            run is not None
            and not run.sending
            and not run.data.get("painting")
            and not run.cancelled
            and run.redo < self.timing().max_redo
            and self._adds_to(held, run)
        ):
            # The reply being written misses this; start over with it.
            self.carry = run
            run.cancel("redo")
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._work())

    def withdraw(self, message_id: int) -> None:
        """React to a member taking a message back.

        A queued message is no longer judged or answered. A reply to nothing
        else is stopped, even halfway through its parts.

        Args:
            message_id: Database ID of the message.
        """
        run = self.run
        known = [held.message for held in self.pending]
        known += [
            *(run.targets if run else ()),
            *(self.carry.targets if self.carry else ()),
        ]
        found = [message for message in known if message.id == message_id]
        for message in found:
            message.recalled = message.recalled or time.time()
        if run is not None and not run.cancelled and run.obsolete:
            run.cancel("recalled")
        if found:
            self._changed.set()

    def may_send(self, run: Run) -> bool:
        """Ask right before a finished reply goes out.

        From then on the reply counts as said and is no longer rewritten.

        Args:
            run: The reply about to be sent.

        Returns:
            False when the reply was given up and must not be sent.
        """
        if run.cancelled or run is not self.run:
            return False
        run.sending = True
        return True

    def answered(self, run: Run) -> None:
        """Note that a message of a reply went out."""
        until = time.monotonic() + self.timing().follow_seconds
        self.talking |= {target.uid: until for target in run.targets}

    async def close(self) -> list[Message]:
        """Stop the reply being written and let every held message go.

        Returns:
            The queued messages that called the bot in vain.
        """
        self.closed = True
        waiting = [held.message for held in self.pending if held.called]
        if self.run is not None:
            done = self.run.done
            if not self.run.sending:
                self.run.cancel("error")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(done.wait(), CLOSE_SECONDS)
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._release(self.pending)
        self.pending = []
        return waiting

    # ---- internals ----

    def _enter(self, state: str) -> None:
        self.state = state
        self.since = time.monotonic()

    @staticmethod
    def _release(items: list[Held], run: Run | None = None) -> None:
        for held in items:
            if not held.future.done():
                held.future.set_result(run)

    @staticmethod
    def _adds_to(held: Held, run: Run) -> bool:
        return (
            held.message.id > run.newest_id
            and held.message.uid in {target.uid for target in run.targets}
            and (
                held.called
                or bool(held.message.text())
                or any(not part.get("sticker") for part in held.message.images())
            )
        )

    def _due(self) -> float:
        timing = self.timing()
        live = [held for held in self.pending if not held.message.recalled]
        waiting_for = {held.message.uid for held in live if held.personal}
        if self.carry is not None:
            waiting_for |= {target.uid for target in self.carry.targets}
        theirs = [h.arrived for h in self.pending if h.message.uid in waiting_for]
        if theirs:
            return min(theirs[-1] + timing.called_wait, theirs[0] + timing.called_max)
        if not live:
            return 0
        due = min(
            live[-1].arrived + timing.quiet_wait, live[0].arrived + timing.quiet_max
        )
        due = max(due, self.rest_until)
        now = time.monotonic()
        follows = [
            held.arrived for held in live if self.talking.get(held.message.uid, 0) > now
        ]
        if follows:
            due = min(
                due, follows[-1] + timing.follow_wait, follows[0] + timing.called_max
            )
        return due

    async def _settle(self) -> None:
        while (delay := self._due() - time.monotonic()) > 0:
            self._changed.clear()
            try:
                await asyncio.wait_for(self._changed.wait(), delay)
            except TimeoutError:
                return

    async def _decide(self, batch: list[Held], carry: Run | None) -> Decision:
        called = [held for held in batch if held.called]
        if carry is None and not called:
            return await self.judge(self.chat, batch)
        earlier = (
            [t for t in carry.targets if not t.recalled] if carry is not None else []
        )
        # What the same person typed around the call belongs to it.
        uids = {message.uid for message in earlier}
        uids |= {held.message.uid for held in called}
        theirs = [held for held in batch if held.called or held.message.uid in uids]
        extra = [held for held in theirs if not held.called][-MAX_EXTRA:]
        # What was owed an answer before still is.
        unsure = carry.decision.optional if carry and carry.called else bool(called)
        optional = unsure and all(held.named for held in called)
        reason = "有人提到它" if optional else "有人在叫"
        return Decision(
            True,
            to=[message.no for message in earlier]
            + [held.message.no for held in theirs if held.called or held in extra],
            point=carry.decision.point if carry is not None else "",
            reason="对方又补充了" if carry is not None else reason,
            source="called" if called or carry is None else carry.decision.source,
            optional=optional,
        )

    async def _work(self) -> None:
        while self.pending and not self.closed:
            self._enter("waiting")
            await self._settle()
            everything = list(self.pending)
            batch = [held for held in everything if not held.message.recalled]
            carry, self.carry = self.carry, None
            if carry is not None and carry.obsolete:
                carry = None
            if carry is None and not batch:
                self.pending = []
                self._release(everything)
                continue
            self._enter("deciding")
            had_call = carry is not None or any(held.called for held in batch)
            try:
                decision = await self._decide(batch, carry)
            except Exception as error:
                self.on_error(error)
                decision = Decision(False, error=str(error))
            if not had_call and any(held.called for held in self.pending):
                # Someone called the bot while it was still making up its mind.
                continue
            self.pending = [held for held in self.pending if held not in everything]
            if all(held.future.done() for held in everything):
                # AstrBot is going down, so nothing is left that could carry a
                # reply. Whoever called was told so by whoever stopped it.
                continue
            gone = {held.message.no for held in batch if held.message.recalled}
            if decision.reply and gone.intersection(decision.to):
                decision.to = [number for number in decision.to if number not in gone]
                if not decision.to:
                    decision.reply, decision.reason = False, "那条撤回了"
            try:
                self.on_decision(self.chat, batch, decision)
            except Exception as error:
                self.on_error(error)
            if not decision.reply:
                self._release(everything)
                continue
            await self._reply(everything, decision, carry)
        self._enter("idle")

    async def _reply(
        self, batch: list[Held], decision: Decision, carry: Run | None
    ) -> None:
        wanted = set(decision.to)
        targets = [held for held in batch if held.message.no in wanted]
        # An event whose pipeline was stopped meanwhile cannot carry anything.
        alive = [held for held in batch if not held.future.done()]
        carrier = min(
            [held for held in alive if held in targets] or alive,
            key=lambda held: (held.rank, -held.message.id),
        )
        called = [held for held in targets if held.called]
        run = Run(
            chat=self.chat,
            decision=decision,
            targets=[
                *(
                    t
                    for t in (carry.targets if carry is not None else ())
                    if not t.recalled
                ),
                *(held.message for held in targets),
            ],
            calls={held.message.no for held in called}
            | (carry.calls if carry is not None else set()),
            newest_id=batch[-1].message.id,
            redo=carry.redo + 1 if carry is not None else 0,
            remarked=carry is not None and carry.remarked,
            first_seen=(
                carry.first_seen
                if carry is not None
                else min(held.arrived for held in called or targets or batch)
            ),
        )
        self.run = run
        self._enter("replying")
        self._release([held for held in batch if held is not carrier])
        self._release([carrier], run)
        try:
            await asyncio.wait_for(run.done.wait(), self.timing().run_timeout)
        except TimeoutError:
            if not run.sending:
                run.cancel("timeout")
        finally:
            self.run = None
            if not run.called:
                self.rest_until = time.monotonic() + self.timing().rest
