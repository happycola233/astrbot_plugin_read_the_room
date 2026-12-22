"""The picture files on disk.

Every picture is kept up to three times: shrunk for the models, as it was sent
for the page, and as a small preview for the page's lists. Only the first one
is ever sent to a model, so only that one is worth keeping when space runs out.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterator
from pathlib import Path

from PIL import Image

PHOTO_SIDE = 1024
FRAME_SIDE = 320
FRAMES = 4
# Twice the size they are shown at, for sharp screens.
PREVIEW_SIDE = 480
STICKER_SIDE = 240
# An animated preview longer than this skips frames.
PREVIEW_FRAMES = 30
MAX_ORIGINAL = 20 * 1024 * 1024
# The formats every browser shows.
SUFFIXES = {"JPEG": ".jpg", "PNG": ".png", "GIF": ".gif", "WEBP": ".webp"}
# Marks a shrunk file that is a strip of frames.
STRIP = "-a"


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


def make_preview(path: Path, side: int) -> bytes:
    """A small WebP version of a picture that still moves if the picture does.

    Args:
        path: The picture as it was sent, or the shrunk one.
        side: Longest side in pixels.
    """
    frames, durations = [], []
    with Image.open(path) as image:
        count = getattr(image, "n_frames", 1)
        step = -(-count // PREVIEW_FRAMES)
        for index in range(count):
            image.seek(index)
            duration = int(image.info.get("duration") or 100)
            if index % step:
                # The frame before stays on screen for this one too.
                durations[-1] += duration
                continue
            frame = image.convert("RGBA")
            if path.stem.endswith(STRIP):
                frame = frame.crop((0, 0, frame.width // FRAMES, frame.height))
            frame.thumbnail((side, side))
            frames.append(frame)
            durations.append(duration)
    buffer = io.BytesIO()
    moving = (
        {"save_all": True, "append_images": frames[1:], "duration": durations}
        if len(frames) > 1
        else {}
    )
    frames[0].save(buffer, "WEBP", quality=68, method=3, loop=0, **moving)
    return buffer.getvalue()


class PictureFiles:
    """Keeps and finds the files of every picture.

    Args:
        folder: Where the files go; created when missing.
    """

    def __init__(self, folder: Path):
        self.folder = folder
        self.originals = folder / "originals"
        self.previews = folder / "previews"
        # QQ's own small faces: few and tiny, so they stay.
        self.faces = folder / "faces"
        self.sizes: dict[str, tuple[int, int]] = {}
        for path in (folder, self.originals, self.previews, self.faces):
            path.mkdir(parents=True, exist_ok=True)

    def keep(self, key: str, data: bytes, shrunk: Path | None) -> Path:
        """Store a picture that was just sent.

        Args:
            key: The picture's key.
            data: The file as it was sent.
            shrunk: The shrunk version from an earlier time, if any.

        Returns:
            The path of the shrunk version.
        """
        if shrunk is None or not shrunk.is_file():
            prepared, animated = prepare_image(data)
            # The name tells later retries that this is a strip of frames.
            shrunk = self.folder / f"{key}{STRIP if animated else ''}.jpg"
            shrunk.write_bytes(prepared)
        if self.original(key) is None and len(data) <= MAX_ORIGINAL:
            with Image.open(io.BytesIO(data)) as image:
                suffix = SUFFIXES.get(image.format or "")
            if suffix:
                (self.originals / f"{key}{suffix}").write_bytes(data)
                # An older preview was made from the shrunk version.
                self._preview_path(key).unlink(missing_ok=True)
                self.sizes.pop(key, None)
        return shrunk

    def _preview_path(self, key: str) -> Path:
        return self.previews / f"{key}.webp"

    def original(self, key: str) -> Path | None:
        """The picture as it was sent, unless it is gone."""
        for suffix in SUFFIXES.values():
            path = self.originals / f"{key}{suffix}"
            if path.is_file():
                return path
        return None

    def size(self, key: str, shrunk: str) -> tuple[int, int] | None:
        """Width and height to show a picture at, or None when it is gone.

        Args:
            key: The picture's key.
            shrunk: Path of the shrunk version.
        """
        if key not in self.sizes:
            path = self.original(key) or Path(shrunk)
            if not path.is_file():
                return None
            with Image.open(path) as image:
                width, height = image.size
            if path.stem.endswith(STRIP):
                width //= FRAMES
            self.sizes[key] = (width, height)
        return self.sizes[key]

    def preview(self, key: str, shrunk: str, sticker: bool) -> bytes | None:
        """The small version for lists, made when it is first asked for."""
        cached = self._preview_path(key)
        if not cached.is_file():
            path = self.original(key) or Path(shrunk)
            if not path.is_file():
                return None
            data = make_preview(path, STICKER_SIDE if sticker else PREVIEW_SIDE)
            cached.write_bytes(data)
            return data
        return cached.read_bytes()

    def trim(self, max_bytes: int) -> int:
        """Delete the oldest files beyond a total size.

        What only the page needs goes first. Descriptions are kept.

        Returns:
            How many files were deleted.
        """

        def oldest_first(*folders: Path) -> Iterator[tuple[Path, int]]:
            found = [
                (path, path.stat())
                for folder in folders
                for path in folder.iterdir()
                if path.is_file()
            ]
            for path, stat in sorted(found, key=lambda item: item[1].st_mtime):
                yield path, stat.st_size

        files = [
            *oldest_first(self.originals, self.previews),
            *oldest_first(self.folder),
        ]
        total = sum(size for _, size in files)
        removed = 0
        for path, size in files:
            if total <= max_bytes:
                break
            total -= size
            path.unlink(missing_ok=True)
            removed += 1
        if removed:
            self.sizes.clear()
        return removed
