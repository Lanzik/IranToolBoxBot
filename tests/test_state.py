import asyncio
import sqlite3
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.exceptions import TelegramBadRequest

from instabot import bot, monitor, state


def message(chat):
    msg = AsyncMock()
    msg.chat.id = chat
    msg.text = "https://instagram.com/test.page/"
    return msg


async def test_quota_and_reset(monkeypatch, store):
    monkeypatch.setattr(state, "today", lambda: "2026-12-17")
    store.record(2, "test.page", ("cached", "caption"))
    msg = message(1)
    for _ in range(6):
        await bot.handle(msg, None, store)
    assert msg.answer_photo.await_count == 5
    assert not store.allowed(1)
    assert store.allowed(2)
    monkeypatch.setattr(state, "today", lambda: "2026-12-18")
    await bot.handle(msg, None, store)
    assert msg.answer_photo.await_count == 6


def test_persistence_and_expiry(monkeypatch, tmp_path):
    file = tmp_path / "cache.db"
    monkeypatch.setattr(state, "time", lambda: 100)
    with closing(sqlite3.connect(file)) as db:
        store = state.State(db)
        store.record(1, "x", ("id", "caption"))
        for _ in range(4):
            store.record(1, "x")
        store.mark_notified(2, "cycle")
    with closing(sqlite3.connect(file)) as db:
        store = state.State(db)
        assert store.notified(2, "cycle")
        assert not store.allowed(1)
        monkeypatch.setattr(state, "time", lambda: 86499)
        assert store.cached("x") == ("id", "caption")
        store.record(2, "x")
        monkeypatch.setattr(state, "time", lambda: 86500)
        assert store.cached("x") is None


async def test_concurrent_requests(monkeypatch, store):
    async def fetch(msg, http, user, db):
        await asyncio.sleep(0)
        db.record(msg.chat.id, user, ("shared", "caption"))
        return "ok"

    fresh = AsyncMock(side_effect=fetch)
    monkeypatch.setattr(bot, "fetch_profile", fresh)
    a, b = message(1), message(2)
    await asyncio.gather(bot.handle(a, None, store), bot.handle(b, None, store))
    fresh.assert_awaited_once()
    b.answer_photo.assert_awaited_once_with("shared", caption="caption")


async def test_rejected_file_id(monkeypatch, store):
    store.record(2, "test.page", ("expired", "caption"))
    msg = message(1)
    msg.answer_photo.side_effect = TelegramBadRequest(
        method=MagicMock(), message="invalid file id"
    )
    fresh = AsyncMock(return_value="ok")
    monkeypatch.setattr(bot, "fetch_profile", fresh)
    await bot.handle(msg, None, store)
    fresh.assert_awaited_once()


async def test_failures_do_not_count(monkeypatch, store):
    monkeypatch.setattr(
        bot, "profile_urls", AsyncMock(side_effect=bot.ProfileServiceUnavailable)
    )
    for _ in range(6):
        await bot.handle(message(1), None, store)
    assert store.allowed(1)


async def test_alert_threshold_and_cycle(store):
    client = SimpleNamespace(send_message=AsyncMock())
    http = MagicMock()
    response = http.get.return_value.__aenter__.return_value
    response.raise_for_status = MagicMock()
    for used, cycle, count in [(3.99, "a", 0), (4, "a", 1), (5, "a", 1), (4.1, "b", 2)]:
        response.json.return_value = {
            "data": {
                "limits": {"maxMonthlyUsageUsd": 5},
                "current": {"monthlyUsageUsd": used},
                "monthlyUsageCycle": {"startAt": cycle},
            }
        }
        await monitor.check_usage(client, http, store, 123, "token")
        assert client.send_message.await_count == count
    assert client.send_message.call_args.args[0] == 123


async def test_dispatch_id_then_cached_photo(store):
    from aiogram import Bot, Dispatcher
    from aiogram.types import Update

    dispatcher = Dispatcher()
    dispatcher.include_router(bot.router)
    async with Bot("1234:mock") as client:
        store.record(22, "test.page", ("cached-id", "caption"))
        stub = AsyncMock()
        client.session.make_request = stub
        for i, text in enumerate(["/id", "https://instagram.com/test.page/"]):
            update = Update.model_validate(
                {
                    "update_id": i,
                    "message": {
                        "date": 1780000000,
                        "message_id": 1,
                        "chat": {"id": 12, "type": "private"},
                        "text": text,
                    },
                },
                context={"bot": client},
            )
            stub.return_value = update.message
            await dispatcher.feed_update(client, update, http=None, state_store=store)
        assert "12" in stub.call_args_list[0].args[1].text
        assert stub.call_args_list[2].args[1].photo == "cached-id"
