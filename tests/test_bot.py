from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from instaloader import PostSidecarNode

from instabot import bot, download
from instabot.extract import media_urls


@pytest.mark.parametrize("kind", ["p", "reel", "reels", "tv"])
def test_links(kind):
    assert (
        download.shortcode(f"https://www.instagram.com/{kind}/Ab_c-1/?igsh=test")
        == "Ab_c-1"
    )


@pytest.mark.parametrize(
    "link",
    [
        "https://instagram.com.evil.example/p/abcdef/",
        "https://instagram.com@evil.example/p/abcdef/",
        "https://instagram.com/stories/abcdef/",
        "https://instagram.com/p/abcdef/../../",
        "",
    ],
)
def test_invalid(link):
    assert download.shortcode(link) is None


def test_album():
    post = SimpleNamespace(
        typename="GraphSidecar",
        get_sidecar_nodes=lambda: [
            PostSidecarNode(False, "image", None),
            PostSidecarNode(True, "cover", "video"),
        ],
    )
    assert media_urls(post) == [("image", False), ("video", True)]


async def test_invalid_host(tmp_path):
    with pytest.raises(download.Unavailable):
        await download.download(None, "https://evil.example/file", tmp_path / "file")


async def test_stream_limit(monkeypatch, tmp_path):
    monkeypatch.setattr(download, "MAX_BYTES", 4)

    async def stream(size):
        yield b"123"
        yield b"45"

    session = MagicMock()
    session.get.return_value.__aenter__.return_value = SimpleNamespace(
        status=200, content_length=None, content=SimpleNamespace(iter_chunked=stream)
    )
    target = tmp_path / "file"
    with pytest.raises(download.TooLarge):
        await download.download(session, "https://s.cdninstagram.com/file", target)
    assert target.read_bytes() == b"123"


@pytest.mark.parametrize("failed", [True, False])
async def test_delivery(monkeypatch, failed):
    message = AsyncMock()
    message.chat.id = 42
    message.text = "https://instagram.com/reel/abcdef/"
    paths = []

    async def save(session, url, path):
        paths.append(path)
        path.write_bytes(b"video")
        if failed:
            raise download.TooLarge

    monkeypatch.setattr(bot, "extract", AsyncMock(return_value=[("url", True)]))
    monkeypatch.setattr(bot, "download", save)
    await bot.handle(message, None)
    assert message.answer_video.await_count == int(not failed)
    assert not paths[0].exists()
    assert 42 not in bot.active
    message.answer.return_value.edit_text.assert_awaited_once()
