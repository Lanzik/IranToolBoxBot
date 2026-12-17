from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from instaloader import PostSidecarNode
from PIL import Image

from instabot import apify, bot, download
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
async def test_delivery(monkeypatch, failed, store):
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
    await bot.handle(message, None, store)
    assert message.answer_video.await_count == int(not failed)
    assert not paths[0].exists()
    assert 42 not in bot.active
    message.answer.return_value.edit_text.assert_awaited_once()


@pytest.mark.parametrize(
    "link",
    [
        "https://www.instagram.com/Test.Page_1/?igsh=abc==",
        "instagram.com/test.page_1",
        "https://m.instagram.com/test.page_1#profile",
    ],
)
def test_profile_link(link):
    assert download.profile_username(link) == "test.page_1"


@pytest.mark.parametrize(
    "path",
    [
        "explore/",
        "reels/",
        "accounts/",
        "p/abcde",
        "name/tagged",
        ".name",
        "a..b",
        "a.",
        "a" * 31,
        "a-b",
    ],
)
def test_invalid_profile(path):
    assert download.profile_username("https://instagram.com/" + path) is None


@pytest.mark.parametrize("size", [150, 1080])
async def test_profile_photo(monkeypatch, size, store):
    monkeypatch.setenv("APIFY_TOKEN", "test")
    message = AsyncMock()
    message.chat.id = 123
    message.text = "https://www.instagram.com/Test.Page/?igsh=abc"
    http = MagicMock()
    response = http.post.return_value.__aenter__.return_value
    response.status = 201
    response.json.return_value = [
        {"username": "Test.Page", "profilePicUrlHD": "hd", "profilePicUrl": "small"}
    ]

    async def save(session, url, path):
        n = size if url == "hd" else 150
        Image.new("RGB", (n, n)).save(path)

    async def send(photo, **kwargs):
        with Image.open(photo.path) as image:
            assert image.size == (1080, 1080)
        return SimpleNamespace(photo=[SimpleNamespace(file_id="photo-id")])

    message.answer_photo.side_effect = send
    monkeypatch.setattr(bot, "download", save)
    await bot.handle(message, http, store)
    options = http.post.call_args.kwargs
    assert options["json"] == {"usernames": ["test.page"]}
    assert options["headers"] == {"Authorization": "Bearer test"}
    assert options["params"]["maxItems"] == 1
    message.answer_document.assert_not_awaited()
    if size == 1080:
        message.answer_photo.assert_awaited_once()
        assert not message.answer_photo.call_args.args[0].path.exists()
    else:
        message.answer_photo.assert_not_awaited()
    assert 123 not in bot.active


async def test_missing_apify_token(monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    http = MagicMock()
    with pytest.raises(apify.ProfileServiceUnavailable):
        await apify.profile_urls(http, "sample")
    http.post.assert_not_called()


@pytest.mark.parametrize("status", [401, 402, 429])
async def test_service_error(monkeypatch, status):
    monkeypatch.setenv("APIFY_TOKEN", "test")
    http = MagicMock()
    http.post.return_value.__aenter__.return_value.status = status
    with pytest.raises(apify.ProfileServiceUnavailable):
        await apify.profile_urls(http, "sample")


async def test_wrong_profile(monkeypatch):
    monkeypatch.setenv("APIFY_TOKEN", "test")
    http = MagicMock()
    response = http.post.return_value.__aenter__.return_value
    response.status = 200
    response.json.return_value = [{"username": "another", "profilePicUrlHD": "wrong"}]
    with pytest.raises(download.Unavailable):
        await apify.profile_urls(http, "sample")
