"""Describe every picture once, in words, so all later requests can read it."""

from __future__ import annotations

import asyncio
import hashlib
import io
import re
import time
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path

from PIL import Image

from . import prompts
from .store import Store

PHOTO_SIDE = 1024
FRAME_SIDE = 320
FRAMES = 4
MAX_CAPTION = 260
# A failed picture may be tried again after this long.
RETRY_SECONDS = 600
# Formatting the models add around the answer.
CAPTION_NOISE = re.compile(
    r"^\s*(?:(?:[-*#>]+|意思[：:]|图片[：:]|表情包[：:]|描述[：:]|这是一?[张幅个])\s*)+"
)

Describe = Callable[[str, Path, bool], Awaitable[str]]


def image_key(data: bytes) -> str:
    """Identity of a picture: the same file sent twice is described once."""
    return hashlib.sha1(data).hexdigest()


def prepare_image(data: bytes) -> tuple[bytes, bool]:
    """Shrink a picture for the vision model.

    Args:
        data: The original file.

    Returns:
        JPEG bytes and whether the picture is animated. Animated pictures
        become a strip of frames from left to right.
    """

    def flat(frame: Image.Image, side: int) -> Image.Image:
        # Transparent stickers would otherwise turn black.
        rgba = frame.convert("RGBA")
        sheet = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        sheet.alpha_composite(rgba)
        result = sheet.convert("RGB")
        result.thumbnail((side, side))
        return result

    with Image.open(io.BytesIO(data)) as image:
        count = getattr(image, "n_frames", 1)
        if count > 1:
            frames = []
            for index in sorted(
                {i * (count - 1) // (FRAMES - 1) for i in range(FRAMES)}
            ):
                image.seek(index)
                frames.append(flat(image, FRAME_SIDE))
            result = Image.new(
                "RGB",
                (sum(f.width for f in frames), max(f.height for f in frames)),
                (255, 255, 255),
            )
            left = 0
            for frame in frames:
                result.paste(frame, (left, 0))
                left += frame.width
        else:
            result = flat(image, PHOTO_SIDE)
    buffer = io.BytesIO()
    result.save(buffer, "JPEG", quality=85)
    return buffer.getvalue(), count > 1


def vision_prompt(
    sticker: bool, animated: bool, bot: str, texts: prompts.Texts = prompts.BUILTIN
) -> str:
    """The question asked about a picture.

    Args:
        sticker: Whether QQ says the picture is a sticker. Otherwise the model
            is asked to tell a sticker from a photo first.
        animated: Whether the picture is a strip of frames.
        bot: The bot's name.
        texts: The editable texts.
    """
    template = prompts.VISION_STICKER if sticker else prompts.VISION_EITHER
    return template.format(
        animated=prompts.VISION_ANIMATED if animated else "",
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
    """One tidy line from the vision model's answer."""
    text = re.sub(r"\s*\n\s*", " ", (text or "").strip())
    text = CAPTION_NOISE.sub("", text, count=1)
    # Square brackets would end the "[图片：…]" marker early.
    text = text.replace("[", "「").replace("]", "」").strip(" 「」") if text else ""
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
        parallel: int = 3,
    ):
        self.store = store
        self.folder = folder
        self.describe = describe
        self.on_error = on_error
        self.limit = asyncio.Semaphore(parallel)
        self.running: dict[str, asyncio.Task] = {}
        self.failed_at: dict[str, float] = {}
        folder.mkdir(parents=True, exist_ok=True)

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
        path = Path(row["path"]) if row is not None and row["path"] else None
        if path is None or not path.exists():
            prepared, animated = await asyncio.to_thread(prepare_image, data)
            # The name tells later retries that this is a strip of frames.
            path = self.folder / f"{key}{'-a' if animated else ''}.jpg"
            path.write_bytes(prepared)
        row = self.store.see_image(key, sticker=sticker, path=str(path), ts=ts)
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
                self.store.set_caption(key, "", error=str(error)[:300])
                self.on_error(f"图片 {key[:8]} 描述失败：{error}")
                return
        self.failed_at.pop(key, None)
        self.store.set_caption(key, caption)
        self.store.set_sticker(key, sticker)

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
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def trim(self, max_bytes: int) -> int:
        """Delete the oldest picture files beyond a total size.

        Descriptions are kept.

        Returns:
            How many files were deleted.
        """
        files = sorted(self.folder.glob("*.jpg"), key=lambda path: path.stat().st_mtime)
        total = sum(path.stat().st_size for path in files)
        removed = 0
        for path in files:
            if total <= max_bytes:
                break
            total -= path.stat().st_size
            path.unlink(missing_ok=True)
            removed += 1
        return removed
