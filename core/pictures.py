"""The picture files on disk, and how a model gets to see them.

Every picture is kept up to three times: shrunk for the models, as it was sent
for the page and for a closer look, and as a small preview for the page's lists.
The models can do with the first one, so that one goes last when space runs out.

Models see little on a picture much longer than wide, such as a scrolling
screenshot: shrunk as a whole, its writing is gone. Those are cut into pieces.
"""

from __future__ import annotations

import hashlib
import io
import math
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

# AstrBot shrinks whatever goes to a model to this size, and re-encodes
# files that are larger than about this.
SIDE = 1280
MAX_VIEW_BYTES = 500 * 1024
# So many times longer than wide, a picture is never shown as a whole.
LONG = 2.6
# The same when somebody wants to look closely: phone screenshots count too.
TALL = 1.8
# A piece of a long picture is at most this much longer than wide, and shares
# a little with the one before, so no line of text is cut in half for good.
PIECE = 1.5
OVERLAP = 0.06
# Most pieces shown at once.
PIECES = 3
# A picture this much larger than what a model sees is worth zooming into.
WORTH_ZOOMING = 1.5
CORNERS = ("左上", "右上", "左下", "右下")
FRAME_SIDE = SIDE // 4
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


Box = tuple[int, int, int, int]


def cut_long(width: int, height: int) -> list[Box]:
    """Cut a picture along its longer side into pieces of the same size.

    Returns:
        The pieces from the top, or from the left; one when it is not long.
    """
    short, long = sorted((width, height))
    count = math.ceil(long / (short * PIECE))
    size = long / (count - (count - 1) * OVERLAP)
    boxes = []
    for index in range(count):
        start = round(index * size * (1 - OVERLAP))
        end = min(long, round(start + size))
        boxes.append(
            (0, start, width, end) if height >= width else (start, 0, end, height)
        )
    return boxes


def cut_corners(width: int, height: int) -> list[Box]:
    """The four quarters of a picture in reading order, a little over the middle."""
    across, down = (round(side * (1 + OVERLAP) / 2) for side in (width, height))
    return [
        (left, top, left + across, top + down)
        for top in (0, height - down)
        for left in (0, width - across)
    ]


def _is_long(width: int, height: int, ratio: float) -> bool:
    return max(width, height) > ratio * min(width, height)


def _flat(frame: Image.Image, side: int) -> Image.Image:
    # Transparent stickers would otherwise turn black.
    rgba = frame.convert("RGBA")
    sheet = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    sheet.alpha_composite(rgba)
    result = sheet.convert("RGB")
    result.thumbnail((side, side), Image.Resampling.LANCZOS)
    return result


def _jpeg(image: Image.Image) -> bytes:
    """Encode a picture for a model, in the best quality that is small enough."""
    for quality in (85, 75, 60):
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=quality)
        if buffer.tell() < MAX_VIEW_BYTES:
            break
    return buffer.getvalue()


def _frames(image: Image.Image, side: int) -> list[Image.Image]:
    """A few frames of an animated picture, spread over its whole length."""
    last = image.n_frames - 1
    frames = []
    for index in sorted({i * last // (FRAMES - 1) for i in range(FRAMES)}):
        image.seek(index)
        frames.append(_flat(image, side))
    return frames


def _side_by_side(frames: list[Image.Image], columns: int) -> Image.Image:
    width, height = (max(side) for side in zip(*(f.size for f in frames), strict=True))
    columns = min(columns, len(frames))
    rows = -(-len(frames) // columns)
    sheet = Image.new("RGB", (width * columns, height * rows), (255, 255, 255))
    for index, frame in enumerate(frames):
        sheet.paste(frame, (index % columns * width, index // columns * height))
    return sheet


def prepare_image(data: bytes) -> tuple[bytes, bool]:
    """Shrink a picture for the models.

    Args:
        data: The original file.

    Returns:
        JPEG bytes and whether the picture is animated. Animated pictures
        become a strip of frames from left to right. A long picture stays as
        large as its pieces need it.
    """
    with Image.open(io.BytesIO(data)) as image:
        if getattr(image, "n_frames", 1) > 1:
            return _jpeg(_side_by_side(_frames(image, FRAME_SIDE), FRAMES)), True
        side = SIDE
        if _is_long(*image.size, LONG):
            left, top, right, bottom = cut_long(*image.size)[0]
            whole, piece = max(image.size), max(right - left, bottom - top)
            side = round(whole * SIDE / piece)
        result = _flat(image, side)
    if side > SIDE:
        buffer = io.BytesIO()
        result.save(buffer, "JPEG", quality=85)
        return buffer.getvalue(), False
    return _jpeg(result), False


@dataclass(slots=True)
class Look:
    """What a model gets to see when it looks at a picture closely."""

    # The pictures, and in words what each of them is.
    views: list[bytes] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    # What else there is to see of it.
    more: str = ""


def look_closely(path: Path, part: int = 0, most: int = PIECES) -> Look:
    """Make the clearest version of a picture a model can take.

    Args:
        path: The picture as it was sent, or the shrunk one when that is gone.
        part: For long pictures the piece to begin with, for others the
            quarter to zoom into, both from 1; 0 for the first look.
        most: Most pieces of a long picture.

    Returns:
        The views.
    """
    with Image.open(path) as image:
        if getattr(image, "n_frames", 1) > 1:
            sheet = _side_by_side(_frames(image, SIDE // 2), 2)
            return Look([_jpeg(sheet)], ["动图，按先后抽了几帧，先左后右、先上后下"])
        if path.stem.endswith(STRIP):
            return Look([path.read_bytes()], ["动图，按先后抽了几帧，从左到右"])
        width, height = image.size
        longest = max(width, height)
        large = longest > SIDE * WORTH_ZOOMING
        if longest > SIDE and _is_long(width, height, TALL if large else LONG):
            boxes = cut_long(width, height)
            first = min(max(part, 1), len(boxes))
            shown = range(first, min(first + most, len(boxes) + 1))
            way = "从上往下" if height > width else "从左往右"
            total = f"这张图很长，{way}一共切成 {len(boxes)} 段"
            left = len(boxes) - shown[-1]
            return Look(
                [_jpeg(_flat(image.crop(boxes[number - 1]), SIDE)) for number in shown],
                [f"第 {number} 段" for number in shown],
                f"{total}，后面还有 {left} 段，要看就把 part 填成 {shown[-1] + 1}"
                if left
                else total,
            )
        if large and 1 <= part <= len(CORNERS):
            corner = image.crop(cut_corners(width, height)[part - 1])
            return Look([_jpeg(_flat(corner, SIDE))], [f"放大的{CORNERS[part - 1]}角"])
        zoom = "、".join(f"{n} {name}" for n, name in enumerate(CORNERS, 1))
        return Look(
            [_jpeg(_flat(image, SIDE))],
            ["整张"],
            f"还看不清就放大一角，part 填：{zoom}" if large else "",
        )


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
        # What the models see of long pictures.
        self.pieces = folder / "pieces"
        # QQ's own small faces: few and tiny, so they stay.
        self.faces = folder / "faces"
        self.sizes: dict[str, tuple[int, int]] = {}
        for path in (folder, self.originals, self.previews, self.pieces, self.faces):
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

    def for_models(
        self, key: str, shrunk: Path, most: int = PIECES
    ) -> tuple[list[Path], int]:
        """The files that show a picture to a model at a glance.

        Args:
            key: The picture's key.
            shrunk: The shrunk version.
            most: Most pieces of a long picture.

        Returns:
            The files, and into how many pieces the whole picture was cut.
        """
        if shrunk.stem.endswith(STRIP):
            return [shrunk], 1
        with Image.open(self.original(key) or shrunk) as image:
            if max(image.size) <= SIDE or not _is_long(*image.size, LONG):
                return [shrunk], 1
            boxes = cut_long(*image.size)
            files = []
            for number, box in enumerate(boxes[:most], 1):
                path = self.pieces / f"{key}-{number}.jpg"
                if not path.is_file():
                    path.write_bytes(_jpeg(_flat(image.crop(box), SIDE)))
                files.append(path)
        return files, len(boxes)

    def closest(self, key: str, shrunk: str) -> Path | None:
        """The best version of a picture that is left."""
        path = self.original(key) or Path(shrunk)
        return path if path.is_file() else None

    def size(self, key: str, shrunk: str) -> tuple[int, int] | None:
        """Width and height to show a picture at, or None when it is gone.

        Args:
            key: The picture's key.
            shrunk: Path of the shrunk version.
        """
        if key not in self.sizes:
            path = self.closest(key, shrunk)
            if path is None:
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
            path = self.closest(key, shrunk)
            if path is None:
                return None
            data = make_preview(path, STICKER_SIDE if sticker else PREVIEW_SIDE)
            cached.write_bytes(data)
            return data
        return cached.read_bytes()

    def trim(self, max_bytes: int) -> int:
        """Delete the oldest files beyond a total size.

        What the models can do without goes first. Descriptions are kept.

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
            *oldest_first(self.originals, self.previews, self.pieces),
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
