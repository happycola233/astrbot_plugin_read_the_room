"""Make the plugin importable as a package, the way AstrBot loads it."""

import logging
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT.parent))

try:
    import astrbot.api  # noqa: F401
except ImportError:
    # Outside AstrBot only the logger is needed.
    package, api = types.ModuleType("astrbot"), types.ModuleType("astrbot.api")
    api.logger = logging.getLogger("astrbot")
    sys.modules.update({"astrbot": package, "astrbot.api": api})
