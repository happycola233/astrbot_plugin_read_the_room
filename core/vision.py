"""Describe every picture once, in words, so all later requests can read it."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any

from . import prompts
from .models import Attached
from .pictures import PIECES, PictureFiles, image_key
from .store import Store

MAX_CAPTION = 260
# A failed picture may be tried again after this long.
RETRY_SECONDS = 600
# So many failures in a row mean that describing does not work right now.
OUT_OF_ORDER = 2
# Formatting the models add around the answer.
CAPTION_NOISE = re.compile(
    r"^\s*(?:(?:[-*#>]+|意思[：:]|图片[：:]|表情包[：:]|描述[：:]|这是一?[张幅个])\s*)+"
)

# A description inside the marker it has in the log.
CAPTION_MARKER = re.compile(r"[\[【]\s*(?:图片|表情包)\s*[：:]\s*(.*?)\s*[\]】]")

Describe = Callable[[str, Path, bool], Awaitable[str]]


def can_see(provider: Any) -> bool:
    """Whether a model takes pictures, as far as its entry in AstrBot says."""
    senses = provider.provider_config.get("modalities") if provider else None
    return not senses or "image" in senses


def vision_prompt(
    sticker: bool,
    animated: bool,
    bot: str,
    texts: prompts.Texts = prompts.BUILTIN,
    *,
    shown: int = 1,
    pieces: int = 1,
) -> str:
    """The question asked about a picture.

    Args:
        sticker: Whether QQ says the picture is a sticker. Otherwise the model
            is asked to tell a sticker from a photo first.
        animated: Whether the picture is a strip of frames.
        bot: The bot's name.
        texts: The editable texts.
        shown: How many pieces of a long picture the model gets to see.
        pieces: Into how many pieces the whole picture was cut.
    """
    template = prompts.VISION_STICKER if sticker else prompts.VISION_EITHER
    note = prompts.VISION_ANIMATED if animated else ""
    if pieces > 1:
        note = prompts.VISION_LONG.format(shown=shown, pieces=pieces)
    return template.format(
        note=note,
        sticker=prompts.own(texts, "sticker", bot),
        photo=prompts.own(texts, "photo", bot),
    )


def parse_vision(text: str, sticker: bool) -> tuple[bool, str]:
    """Read the vision model's answer.

    Args:
        text: The answer to ``vision_prompt``.
        sticker: Whether QQ says the picture is a sticker.

    Returns:
        Whether the picture is a sticker, and its description.
    """
    kind, _, rest = (text or "").strip().partition("\n")
    label = re.sub(r"[\W_]+", "", kind)
    if not sticker and label in ("表情包", "图片") and rest.strip():
        return label == "表情包", clean_caption(rest)
    return sticker, clean_caption(text)


def clean_caption(text: str) -> str:
    """One tidy line from a model's description."""
    text = re.sub(r"\s*\n\s*", " ", (text or "").strip())
    if marker := CAPTION_MARKER.fullmatch(text):
        text = marker.group(1)
    text = CAPTION_NOISE.sub("", text, count=1)
    # Square brackets would end the "[图片：…]" marker early.
    text = text.replace("[", "「").replace("]", "」").strip()
    if text.startswith("「") and text.find("」") == len(text) - 1:
        # All of it is quoted.
        text = text[1:-1]
    return text[:MAX_CAPTION]


class Captioner:
    """Keeps picture files and describes new ones in the background.

    Args:
        store: The database.
        folder: Where picture files are kept.
        describe: Asks the vision model about a prepared picture; gets the
            key, the path of the prepared file and whether it is a sticker.
        on_error: Told about failures.
        parallel: Most questions at the same time.
    """

    def __init__(
        self,
        store: Store,
        folder: Path,
        describe: Describe,
        on_error: Callable[[str], None] = lambda text: None,
        parallel: int = 6,
    ):
        self.store = store
        self.files = PictureFiles(folder)
        self.describe = describe
        self.on_error = on_error
        self.limit = asyncio.Semaphore(parallel)
        self.running: dict[str, asyncio.Task] = {}
        self.failed_at: dict[str, float] = {}
        self.catching_up: asyncio.Task | None = None

    async def add(
        self,
        data: bytes,
        *,
        sticker: bool,
        ts: float,
        caption: str = "",
        look: bool = True,
    ) -> str:
        """Keep a picture and have it described when it is new.

        Args:
            data: The file as it was sent.
            sticker: Whether it was sent as a sticker.
            ts: When it was sent.
            caption: A description that is already known.
            look: Whether to have it described; otherwise it is only kept.

        Returns:
            The picture's key.
        """
        key = image_key(data)
        row = self.store.image(key)
        shrunk = Path(row["path"]) if row is not None and row["path"] else None
        path = await asyncio.to_thread(self.files.keep, key, data, shrunk)
        row = self.store.see_image(
            key, sticker=sticker, path=str(path), ts=ts, look=look
        )
        if caption and not row["caption"]:
            self.store.set_caption(key, clean_caption(caption))
        elif look and not row["caption"]:
            self.request(key)
        return key

    def request(self, key: str, *, force: bool = False) -> asyncio.Task | None:
        """Start describing a picture unless it is already being done."""
        if key in self.running:
            return self.running[key]
        if not force and time.time() - self.failed_at.get(key, 0) < RETRY_SECONDS:
            return None
        row = self.store.image(key)
        if row is None or not row["path"] or not Path(row["path"]).exists():
            return None
        task = asyncio.create_task(
            self._describe(key, Path(row["path"]), bool(row["sticker"]))
        )
        self.running[key] = task
        task.add_done_callback(lambda _: self.running.pop(key, None))
        return task

    async def _describe(self, key: str, path: Path, sticker: bool) -> None:
        async with self.limit:
            try:
                sticker, caption = parse_vision(
                    await self.describe(key, path, sticker), sticker
                )
                if not caption:
                    raise ValueError("模型没有写出描述")
            except Exception as error:
                self.failed_at[key] = time.time()
                reason = str(error) or type(error).__name__
                self.store.caption_failed(key, reason[:300])
                self.on_error(f"图片 {key[:8]} 描述失败：{reason}")
                return
        self.failed_at.pop(key, None)
        self.store.set_caption(key, caption)
        self.store.set_sticker(key, sticker)
        if self.catching_up is None or self.catching_up.done():
            self.catching_up = asyncio.create_task(self._catch_up())

    async def _catch_up(self) -> None:
        """Look at what was missed, now that describing works again.

        One after the other, so that new pictures do not have to wait.
        """
        failures = 0
        for key in self.store.undescribed():
            task = self.request(key)
            if task is None:
                continue
            await asyncio.wait([task])
            failures = failures + 1 if key in self.failed_at else 0
            if failures == OUT_OF_ORDER:
                return

    def attach(self, wanted: list[Attached]) -> list[Attached]:
        """Find the files of pictures that go along with a request.

        Args:
            wanted: The pictures.

        Returns:
            Those that still have one.
        """
        found = []
        for one in wanted:
            row = self.store.image(one.picture.key)
            if row is None or not Path(row["path"]).is_file():
                continue
            # Several long ones at once would only be a heap of pieces.
            files, one.pieces = self.files.for_models(
                one.picture.key, Path(row["path"]), PIECES if len(wanted) == 1 else 1
            )
            one.files = [str(path) for path in files]
            found.append(one)
        return found

    async def wait(self, keys: Iterable[str], timeout: float) -> None:
        """Give running descriptions a moment to finish."""
        tasks = []
        for key in set(keys):
            row = self.store.image(key)
            if row is None or row["caption"]:
                continue
            task = self.request(key)
            if task is not None:
                tasks.append(task)
        if tasks:
            await asyncio.wait(tasks, timeout=timeout)

    async def close(self) -> None:
        """Stop all running descriptions."""
        tasks = list(self.running.values())
        if self.catching_up is not None:
            tasks.append(self.catching_up)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
