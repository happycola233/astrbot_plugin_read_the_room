"""What QQ keeps on its own servers: people's avatars and the small faces."""

from __future__ import annotations

import asyncio
import time
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path

import aiohttp

from .face_pictures import FACE_ARCHIVES, FACE_SIDE, FACE_SOURCE, unpack_face

# How long to wait for pictures, and how long to leave a server alone after it
# could not be reached.
TIMEOUT = 6
PAUSE = 600
# People change their avatar now and then.
AVATAR_SECONDS = 86400


class QQPictures:
    """Fetches avatars and faces, and keeps them on disk.

    Args:
        faces: Folder of the faces.
        avatars: Folder of the avatars.
        avatar_url: Address of an avatar with ``{uid}`` for the QQ number.
        group_url: Address of a group's avatar with ``{group}`` for its number.
        on_error: Told about failures.
    """

    def __init__(
        self,
        faces: Path,
        avatars: Path,
        avatar_url: str,
        group_url: str,
        on_error: Callable[[str], None] = lambda text: None,
    ):
        self.face_folder = faces
        self.avatar_folder = avatars
        self.group_folder = avatars / "groups"
        self.avatar_url = avatar_url
        self.group_url = group_url
        self.on_error = on_error
        # Several pictures drawn at once want the same faces.
        self.fetching = asyncio.Lock()
        self.paused_until: dict[Path, float] = {}
        for folder in (faces, avatars, self.group_folder):
            folder.mkdir(parents=True, exist_ok=True)
        for old in faces.glob("*.webp"):
            if not old.stem.endswith(f"-{FACE_SIDE}"):
                # Kept in another size by an earlier version.
                old.unlink()

    async def faces(self, names: Iterable[str]) -> dict[str, Path]:
        """The files of some faces by name; those QQ has no picture of are left out."""
        archives = {n: FACE_ARCHIVES[n] for n in names if n in FACE_ARCHIVES}
        return await self._get(
            {
                name: (
                    self.face_folder / f"{archive}-{FACE_SIDE}.webp",
                    FACE_SOURCE.format(archive),
                )
                for name, archive in archives.items()
            },
            lambda name, data: unpack_face(archives[name], data),
        )

    async def portrait(self, uid: str) -> bytes:
        """A current avatar for one edit. Don't overwrite the group report cache."""
        if not uid.isdecimal():
            raise ValueError("无效的头像来源。")
        limit = 6 * 1024 * 1024
        timeout = aiohttp.ClientTimeout(total=TIMEOUT)
        async with (
            aiohttp.ClientSession(timeout=timeout, trust_env=True) as web,
            web.get(self.avatar_url.format(uid=uid)) as resp,
        ):
            resp.raise_for_status()
            data = bytearray()
            async for chunk in resp.content.iter_chunked(65536):
                if len(data) + len(chunk) > limit:
                    raise ValueError("头像文件过大。")
                data.extend(chunk)
            return bytes(data)

    async def avatars(self, uids: Iterable[str]) -> dict[str, Path]:
        """The files of some people's avatars by QQ number, as far as there are any."""
        return await self._get(
            {
                uid: (self.avatar_folder / uid, self.avatar_url.format(uid=uid))
                for uid in uids
                if uid.isdecimal()
            },
            lambda uid, data: data,
            AVATAR_SECONDS,
        )

    async def group_avatar(self, group: str) -> Path | None:
        """The file of a group's avatar by the number of the group, if there is one."""
        address = self.group_url.format(group=group)
        found = await self._get(
            {group: (self.group_folder / group, address)},
            lambda group, data: data,
            AVATAR_SECONDS,
        )
        return found.get(group)

    async def _get(
        self,
        wanted: dict[str, tuple[Path, str]],
        unpack: Callable[[str, bytes], bytes],
        lasts: float | None = None,
    ) -> dict[str, Path]:
        """Fetch whatever is missing or too old.

        Args:
            wanted: File and address of each picture.
            unpack: Makes the file out of what was fetched.
            lasts: How many seconds a file is good for; for ever when left out.

        Returns:
            The files that are there now, old ones included.
        """
        async with self.fetching:
            now = time.time()
            missing = [
                (name, path, url)
                for name, (path, url) in wanted.items()
                if not path.is_file()
                or (lasts is not None and now - path.stat().st_mtime > lasts)
            ]
            if missing and now >= self.paused_until.get(missing[0][1].parent, 0):
                timeout = aiohttp.ClientTimeout(total=TIMEOUT)
                async with aiohttp.ClientSession(
                    timeout=timeout, trust_env=True
                ) as web:
                    await asyncio.gather(
                        *(self._fetch(web, *one, unpack) for one in missing)
                    )
        return {name: path for name, (path, _) in wanted.items() if path.is_file()}

    async def _fetch(
        self,
        web: aiohttp.ClientSession,
        name: str,
        path: Path,
        url: str,
        unpack: Callable[[str, bytes], bytes],
    ) -> None:
        try:
            async with web.get(url) as response:
                response.raise_for_status()
                data = await response.read()
            data = await asyncio.to_thread(unpack, name, data)
        except (aiohttp.ClientConnectionError, TimeoutError) as error:
            if time.time() >= self.paused_until.get(path.parent, 0):
                self.on_error(f"Could not reach QQ's server for pictures: {error!r}")
            self.paused_until[path.parent] = time.time() + PAUSE
        except (
            aiohttp.ClientError,
            OSError,
            KeyError,
            zipfile.BadZipFile,
        ) as error:
            self.on_error(f"QQ's picture of {name} cannot be used: {error!r}")
        else:
            # Somebody may be reading the old one right now.
            fresh = path.with_name(f"{path.name}.new")
            fresh.write_bytes(data)
            fresh.replace(path)
