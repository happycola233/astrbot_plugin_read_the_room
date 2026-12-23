"""What a picture is drawn from: the numbers, and everybody's face."""

from __future__ import annotations

import base64
import io
import math
import re
import zlib
from collections import Counter
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import CHAT
from .color import lch, rgb, to_oklch
from .text import FONTS, runs

# Colours that are easy to tell from each other, as OKLCH hues.
HUES = (15, 48, 150, 200, 255, 295, 345)


class Count(int):
    """A number of the chat, which writes itself with commas: ``1,284``.

    Sums and differences do the same, so no picture has to think of it.
    """

    def __format__(self, spec: str) -> str:
        return format(int(self), spec or ",")

    def __str__(self) -> str:
        return format(int(self), ",")

    def __add__(self, other: Any) -> Any:
        return _counts(int.__add__(self, other))

    __radd__ = __add__

    def __sub__(self, other: Any) -> Any:
        return _counts(int.__sub__(self, other))


def _counts(value: Any) -> Any:
    """The same data with every whole number as a ``Count``."""
    if type(value) is int:
        return Count(value)
    if isinstance(value, dict):
        return {key: _counts(item) for key, item in value.items()}
    return [_counts(item) for item in value] if isinstance(value, list) else value


def comma(number: float) -> str:
    """A whole number with commas."""
    return f"{round(number):,}"


def hour_words(hour: int) -> str:
    """An hour of the day as people say it: ``下午 3 点``."""
    parts = ((5, "凌晨"), (9, "早上"), (12, "上午"), (13, "中午"), (18, "下午"))
    part = next((name for end, name in parts if hour < end), "晚上")
    return f"{part} {hour - 12 if hour > 12 else hour} 点"


def data_uri(image: Image.Image, kind: str = "JPEG") -> str:
    """A picture as text that can stand inside an SVG."""
    buffer = io.BytesIO()
    if kind == "JPEG":
        image.convert("RGB").save(buffer, kind, quality=92, subsampling=0)
    else:
        image.save(buffer, kind)
    return f"data:image/{kind.lower()};base64,{base64.b64encode(buffer.getvalue()).decode()}"


def _open(path: str) -> Image.Image | None:
    """A picture from disk, for moving ones a frame from the middle."""
    if not path or not Path(path).is_file():
        return None
    try:
        image = Image.open(path)
        frames = getattr(image, "n_frames", 1)
        if frames > 1:
            image.seek(frames // 2)
        return image.convert("RGBA")
    except (OSError, ValueError, EOFError):
        return None


class Facts:
    """The numbers for one picture; see ``core/report.py`` for what they mean.

    Args:
        data: The numbers as plain data, with the paths of all pictures.
    """

    def __init__(self, data: dict[str, Any]):
        self.data = data = _counts(data)
        self.bot: str = data["bot"]
        self.group: str = data["group"]
        self.names: dict[str, str] = data["names"]
        self.phrase: str = data["when"]["phrase"]
        # The same as the beginning of a question: 最近都在聊什么, 昨天都在聊什么.
        self.lately = "最近" if data["when"]["name"].startswith("近") else self.phrase
        self.dates: str = data["when"]["dates"]
        self.days: int = data["when"]["days"]
        self.totals: dict[str, int] = data["totals"]
        self.people: list[dict[str, Any]] = data["people"]
        self.humans = [person for person in self.people if person["uid"]]
        self.bonds: list[dict[str, Any]] = data["bonds"]
        self.titles: list[dict[str, Any]] = data["titles"]
        self.topics: list[dict[str, Any]] = data["topics"]
        self.stickers: list[dict[str, Any]] = data["stickers"]
        self.faces: list[dict[str, Any]] = data["faces"]
        self.steps: list[dict[str, Any]] = data["steps"]
        self.clock: list[int] = data["clock"]
        self.busiest: dict[str, Any] = data["busiest"]
        self.person: dict[str, Any] = data.get("person") or {}
        self.pair: dict[str, Any] = data.get("pair") or {}
        self.menu: list[dict[str, Any]] = data.get("menu") or []
        self.hints: list[str] = data.get("hints") or []
        self.me: str | None = data.get("me")
        self.files: dict[str, dict[str, str]] = data.get("files") or {}
        self._made: dict[tuple[Any, ...], Any] = {}

    @cached_property
    def columns(self) -> list[dict[str, Any]]:
        """The time in up to eight steps; a single day in steps of three hours."""
        if len(self.steps) > 1:
            return self.steps
        return [{"label": f"{hour} 点", "count": sum(self.clock[hour : hour + 3])} for hour in range(0, 24, 3)]

    # ---- people ----

    def one(self, uid: str) -> dict[str, Any]:
        """The row of a member, empty if they said nothing."""
        return next((person for person in self.people if person["uid"] == uid), {})

    def title(self, key: str) -> dict[str, Any] | None:
        """A title with whose it is, if anybody has it."""
        return next((title for title in self.titles if title["key"] == key), None)

    def titles_of(self, uid: str) -> list[dict[str, Any]]:
        """The titles somebody holds."""
        return [title for title in self.titles if title["uid"] == uid]

    @staticmethod
    def amount(title: dict[str, Any]) -> str:
        """What a title was won with, in short: ``74 条``."""
        found = re.search(r"[\d,]+ .", title["why"])
        return found[0] if found else ""

    @cached_property
    def first_title(self) -> dict[str, Any] | None:
        """The title a picture is about: the one asked for, or the first."""
        return self.title(self.data.get("title", "")) or next(iter(self.titles), None)

    def best(self, key: str) -> float:
        """The highest number any member has; at least 1, to divide by."""
        return max([person[key] for person in self.humans] or [0]) or 1

    # ---- pictures ----

    def portrait(self, uid: str) -> Image.Image:
        """The avatar of somebody, or of the chat, square; without one, the initial on a colour."""
        key = ("portrait", uid)
        if key not in self._made:
            image = _open(self.files.get("avatars", {}).get(uid, ""))
            if image is None:
                image = self._initial(uid)
            back = Image.new("RGBA", image.size, "white")
            back.alpha_composite(image)
            side = min(back.size)
            self._made[key] = ImageOps.fit(back.convert("RGB"), (side, side), Image.Resampling.LANCZOS)
        return self._made[key]

    def _initial(self, uid: str) -> Image.Image:
        name = self.group if uid == CHAT else self.names.get(uid, "")
        own = self.group if uid == CHAT else uid or self.bot
        hue = HUES[zlib.crc32(own.encode()) % len(HUES)]
        image = Image.new("RGBA", (640, 640), (*rgb(lch(0.72, 0.13, hue)), 255))
        pen = ImageDraw.Draw(image)
        # The first letter one can read; a name of nothing but signs gets a figure.
        letters = "".join(ch for ch in name if ch.isalnum())
        if found := runs(letters.upper(), "Sans700"):
            family, text = found[0]
            pen.text((320, 320), text[0], "white", ImageFont.truetype(str(FONTS / f"{family}.ttf"), 330), "mm")
        else:
            pen.ellipse((215, 130, 425, 340), "white")
            pen.ellipse((110, 390, 530, 870), "white")
        return image

    def avatar(self, uid: str, size: float) -> str:
        """Somebody's avatar about as large as needed, for an SVG."""
        side = max(32, min(640, int(size)))
        key = ("avatar", uid, side)
        if key not in self._made:
            picture = self.portrait(uid).resize((side, side), Image.Resampling.LANCZOS)
            self._made[key] = data_uri(picture)
        return self._made[key]

    def sticker(self, key: str) -> Image.Image:
        """A sticker on white; plain white if the file is gone."""
        made = ("sticker", key)
        if made not in self._made:
            image = _open(self.files.get("stickers", {}).get(key, "")) or Image.new("RGBA", (300, 300), "white")
            back = Image.new("RGBA", image.size, "white")
            back.alpha_composite(image)
            self._made[made] = back.convert("RGB")
        return self._made[made]

    def sticker_uri(self, key: str, size: float, *, whole: bool = False) -> str:
        """A sticker for an SVG, square; cropped, or whole on white."""
        side = (int(size), int(size))
        image = self.sticker(key)
        if whole:
            return data_uri(ImageOps.pad(image, side, Image.Resampling.LANCZOS, color="white"))
        return data_uri(ImageOps.fit(image, side, Image.Resampling.LANCZOS))

    @staticmethod
    def meaning(sticker: dict[str, Any], most: int = 8) -> str:
        """What a sticker says, in a few characters: the start of its description."""
        said = re.split(r"[（(，。、！；：,.!;:\s]", sticker.get("caption") or "")[0].strip("「」“”\"'")
        return said if 1 < len(said) <= most else ""

    def face(self, name: str) -> Image.Image | None:
        """A QQ face, if its picture is there."""
        made = ("face", name)
        if made not in self._made:
            self._made[made] = _open(self.files.get("faces", {}).get(name, ""))
        return self._made[made]

    # ---- colours from pictures ----

    def hue_of(self, uid: str) -> tuple[float, float]:
        """The colour one remembers of an avatar: hue and how colourful it is."""
        key = ("hue", uid)
        if key not in self._made:
            self._made[key] = _main_hue(self.portrait(uid))
        return self._made[key]

    def tone(self, uid: str, lightness: float, chroma: float) -> str:
        """A colour that goes with somebody's avatar."""
        hue, much = self.hue_of(uid)
        return lch(lightness, chroma if much else chroma * 0.18, hue)

    @cached_property
    def hues(self) -> dict[str, float]:
        """A hue for everybody that suits their avatar and is not used too often."""
        used: Counter[float] = Counter()
        found = {}
        for person in self.people:
            hue, _ = self.hue_of(person["uid"])

            def far(one: float, hue: float = hue) -> float:
                return abs((one - hue + 180) % 360 - 180) + 70 * used[one]

            best = min(HUES, key=far)
            used[best] += 1
            found[person["uid"]] = best
        return found


@lru_cache(None)
def _pull(index: int) -> float:
    """The middle of an avatar counts more than its corners."""
    x, y = index % 48 - 23.5, index // 48 - 20
    return math.exp(-(x * x + y * y) / 420)


def _main_hue(image: Image.Image) -> tuple[float, float]:
    small = image.resize((48, 48), Image.Resampling.BILINEAR).tobytes()
    bins: Counter[int] = Counter()
    seen: dict[int, list[float]] = {}
    for index in range(48 * 48):
        light, much, hue = to_oklch((small[3 * index], small[3 * index + 1], small[3 * index + 2]))
        if much >= 0.018 and 0.2 < light < 0.97:
            bins[int(hue // 20)] += much**0.6 * _pull(index)
            seen.setdefault(int(hue // 20), []).append(much)
    if not bins:
        return 265.0, 0.0
    best = max(bins, key=lambda one: bins[one] + 0.6 * (bins[(one + 1) % 18] + bins[(one - 1) % 18]))
    return best * 20 + 10.0, sum(seen[best]) / len(seen[best])
