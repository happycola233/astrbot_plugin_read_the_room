"""Make the plugin importable as a package, the way AstrBot loads it."""

import logging
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT.parent))
# They are not in the repository; unpack them here to test the drawing as well.
FONTS = ROOT / "tests/fonts"
os.environ["READ_THE_ROOM_FONTS"] = str(FONTS)

try:
    import astrbot.api  # noqa: F401
except ImportError:
    # Keep the QQ component tests runnable without installing AstrBot.
    package, api = types.ModuleType("astrbot"), types.ModuleType("astrbot.api")
    api.logger = logging.getLogger("astrbot")
    components = types.ModuleType("astrbot.api.message_components")

    class Face(types.SimpleNamespace):
        pass

    class Image(types.SimpleNamespace):
        pass

    components.Face, components.Image = Face, Image
    sys.modules.update(
        {
            "astrbot": package,
            "astrbot.api": api,
            "astrbot.api.message_components": components,
        }
    )
