"""Claude's own searches, which AstrBot's provider throws away.

It keeps the text of an answer, but neither what Claude looked up on
Anthropic's servers nor where in the answer that happened. So the raw answer
is caught on its way in, for replies of this plugin only.
"""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

from astrbot.api import logger

from .core.records import after_searching, lookups

ORIGINAL = "_read_the_room_original"
# Collects the raw answers of the call that is running.
_answers: ContextVar[list[Any] | None] = ContextVar(
    "read_the_room_claude", default=None
)


class ClaudeSearches:
    """Wraps AstrBot's Anthropic provider.

    Args:
        wanted: Whether the call that is about to run belongs to a reply.
        on_searched: Told what was looked up for it.
    """

    def __init__(
        self, wanted: Callable[[], bool], on_searched: Callable[[list[str]], None]
    ):
        self.wanted = wanted
        self.on_searched = on_searched
        self.wrapped: list[tuple[Any, str, Any]] = []

    def attach(self) -> None:
        """Start listening. Should AstrBot change, only the notes are missing."""
        try:
            from anthropic.resources.messages import AsyncMessages
            from astrbot.core.provider.sources.anthropic_source import (
                ProviderAnthropic,
            )

            self._wrap(AsyncMessages, "create", self._catching)
            self._wrap(ProviderAnthropic, "text_chat", self._reading)
        except (ImportError, AttributeError) as error:
            logger.warning(f"Claude's own searches cannot be noted: {error}")
            self.detach()

    def detach(self) -> None:
        """Give the original functions back."""
        for owner, name, wrapper in self.wrapped:
            if getattr(owner, name) is wrapper:
                setattr(owner, name, getattr(wrapper, ORIGINAL))
        self.wrapped.clear()

    def _wrap(self, owner: Any, name: str, wrap: Callable[[Any], Any]) -> None:
        current = getattr(owner, name)
        # A wrapper left behind by an earlier load of this plugin.
        original = getattr(current, ORIGINAL, current)
        wrapper = wrap(original)
        setattr(wrapper, ORIGINAL, original)
        setattr(owner, name, wrapper)
        self.wrapped.append((owner, name, wrapper))

    def _catching(self, original: Any) -> Any:
        async def create(messages: Any, *args: Any, **kwargs: Any) -> Any:
            answer = await original(messages, *args, **kwargs)
            if (answers := _answers.get()) is not None:
                answers.append(answer)
            return answer

        return create

    def _reading(self, original: Any) -> Any:
        async def text_chat(provider: Any, *args: Any, **kwargs: Any) -> Any:
            # Only AstrBot's tool loop passes an abort signal.
            if "abort_signal" not in kwargs or not self.wanted():
                return await original(provider, *args, **kwargs)
            answers: list[Any] = []
            token = _answers.set(answers)
            try:
                response = await original(provider, *args, **kwargs)
            finally:
                _answers.reset(token)
            for raw in answers[-1:]:
                blocks = getattr(raw, "content", None) or []
                if (text := after_searching(blocks)) is not None:
                    response.completion_text = text
                    self.on_searched(lookups(raw))
            return response

        return text_chat
