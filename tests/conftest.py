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
    # Outside AstrBot only the logger is needed.
    package, api = types.ModuleType("astrbot"), types.ModuleType("astrbot.api")
    api.logger = logging.getLogger("astrbot")
    sys.modules.update({"astrbot": package, "astrbot.api": api})
