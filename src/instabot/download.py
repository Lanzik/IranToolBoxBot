import asyncio
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientSession

LINK = re.compile(
    r"(?i:https?://(?:www\.|m\.)?instagram\.com/(?:p|reels?|tv)/)"
    r"([A-Za-z0-9_-]{5,20})/?(?:[?#][^\s]*)?"
)
PROFILE_LINK = re.compile(
    r"(?i:(?:https?://)?(?:www\.|m\.)?instagram\.com/)"
    r"([a-zA-Z0-9_.]{1,30})/?(?:[?#][^\s]*)?"
)
RESERVED = frozenset(
    [
        "p",
        "reel",
        "reels",
        "tv",
        "accounts",
        "direct",
        "explore",
        "stories",
        "highlights",
        "share",
        "about",
        "developer",
        "developers",
        "legal",
        "privacy",
        "terms",
        "web",
        "api",
    ]
)
MAX_BYTES = 49_000_000


class Unavailable(Exception):
    pass


class TooLarge(Exception):
    pass


def shortcode(text: str) -> str | None:
    match = LINK.fullmatch(text.strip())
    return match[1] if match else None


def profile_username(text: str) -> str | None:
    match = PROFILE_LINK.fullmatch(text.strip())
    if not match:
        return None
    name = match[1].lower()
    if name in RESERVED or name.startswith(".") or name.endswith(".") or ".." in name:
        return None
    return name


async def extract(code: str) -> list:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "instabot.extract",
        code,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(40):
            data, _ = await process.communicate()
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode:
        raise Unavailable
    items = json.loads(data)
    if not 1 <= len(items) <= 20:
        raise Unavailable
    return items


async def download(session: ClientSession, url: str, target: Path) -> None:
    if not url:
        raise Unavailable
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.username is not None
        or parts.port not in (443, None)
        or not (parts.hostname or "").endswith((".cdninstagram.com", ".fbcdn.net"))
    ):
        raise Unavailable
    async with session.get(url, allow_redirects=False) as response:
        if response.status != 200:
            raise Unavailable
        if (response.content_length or 0) > MAX_BYTES:
            raise TooLarge
        with target.open("wb") as file:
            async for chunk in response.content.iter_chunked(128 * 1024):
                if file.tell() + len(chunk) > MAX_BYTES:
                    raise TooLarge
                file.write(chunk)
            if not file.tell():
                raise Unavailable
