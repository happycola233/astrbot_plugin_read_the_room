"""The fonts of the pictures, which are larger than all the rest of the plugin.

They are fetched once and kept with the data, where an update of the plugin
leaves them alone.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import tarfile
import tempfile
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp

# A tag in the plugin's repository that has only the fonts.
RELEASE = "fonts-1"
SIZE = 16_356_560
SHA256 = "7e9550e6140e3b363976bcc3b645c94c53081c90077fde8e6dd5185c9f204035"
REPOSITORY = "happycola233/astrbot_plugin_read_the_room"
ORIGIN = f"https://raw.githubusercontent.com/{REPOSITORY}/{RELEASE}/fonts.tar.xz"
# Where they are, the quickest from China first.
SOURCES = (
    f"https://cdn.jsdelivr.net/gh/{REPOSITORY}@{RELEASE}/fonts.tar.xz",
    f"https://cdn.jsdmirror.com/gh/{REPOSITORY}@{RELEASE}/fonts.tar.xz",
    f"https://gh-proxy.com/{ORIGIN}",
    ORIGIN,
)
# How long one source may take, and how long it may send nothing.
TIMEOUT = aiohttp.ClientTimeout(total=600, sock_connect=10, sock_read=30)


class Fonts:
    """Fetches the fonts and knows where they are.

    Args:
        data: The plugin's data folder.
        sources: Addresses of the fonts, tried in this order.
    """

    def __init__(self, data: Path, sources: Sequence[str] = SOURCES):
        self.folder = data / RELEASE
        self.sources = sources
        # How much has arrived so far.
        self.percent = 0

    @property
    def ready(self) -> bool:
        """Whether they are there; the folder only appears once it is complete."""
        return self.folder.is_dir()

    async def fetch(self) -> None:
        """Download the fonts and put them in place.

        Raises:
            RuntimeError: If no source has them; says what was wrong with each.
        """
        problems = []
        async with aiohttp.ClientSession(timeout=TIMEOUT, trust_env=True) as web:
            for url in self.sources:
                try:
                    data = await self._download(web, url)
                except (aiohttp.ClientError, TimeoutError, ValueError) as error:
                    said = str(error) or "太久没有动静"
                    problems.append(f"{urlsplit(url).hostname}：{said}")
                else:
                    await asyncio.to_thread(self._unpack, data)
                    return
        raise RuntimeError("；".join(problems))

    async def _download(self, web: aiohttp.ClientSession, url: str) -> bytes:
        self.percent, data = 0, bytearray()
        async with web.get(url) as response:
            if response.status != 200:
                raise ValueError(f"回了 {response.status}")
            async for chunk in response.content.iter_chunked(1 << 16):
                data += chunk
                self.percent = min(99, 100 * len(data) // SIZE)
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise ValueError("给的文件不对")
        return bytes(data)

    def _unpack(self, data: bytes) -> None:
        self.folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.folder.parent) as made:
            unpacked = Path(made) / RELEASE
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as archive:
                archive.extractall(unpacked, filter="data")
            unpacked.rename(self.folder)
