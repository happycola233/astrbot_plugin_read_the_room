"""Draws one picture: data as JSON on stdin, the picture on stdout."""

from __future__ import annotations

import importlib
import io
import json
import sys
from typing import Any

from PIL import Image

from . import STYLES
from .facts import Facts


def draw(data: dict[str, Any]) -> bytes:
    """Draw a picture.

    Args:
        data: The numbers from ``core/report.py`` with the ``kind`` and
            ``style`` of the picture; ``wide`` asks for a small preview.

    Returns:
        A PNG, or a JPEG if that is smaller; for a preview a WebP.
    """
    module = importlib.import_module(f"{__package__}.{STYLES[data['style']]}")
    wide = data.get("wide") or 0
    picture = module.PICTURES[data["kind"]](Facts(data)).png(wide)
    image = Image.open(io.BytesIO(picture)).convert("RGB")
    if wide:
        return _encode(image, "WEBP", quality=86)
    # Avatars and stickers make a PNG large, and QQ takes long to upload it.
    return min(picture, _encode(image, "JPEG", quality=93, subsampling=0), key=len)


def _encode(image: Image.Image, kind: str, **options: Any) -> bytes:
    out = io.BytesIO()
    image.save(out, kind, **options)
    return out.getvalue()


if __name__ == "__main__":
    sys.stdout.buffer.write(draw(json.load(sys.stdin.buffer)))
