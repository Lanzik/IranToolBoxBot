import asyncio
import logging
import os
import sqlite3
from contextlib import closing, suppress
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiohttp import ClientSession, ClientTimeout
from dotenv import load_dotenv

from .bot import router
from .monitor import monitor_usage
from .state import State


async def main():
    load_dotenv(".env")
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Set BOT_TOKEN in .env or the environment")
    logging.basicConfig(level=logging.INFO)
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    async with (
        Bot(token) as bot,
        ClientSession(timeout=ClientTimeout(total=90)) as http,
    ):
        directory = Path("data")
        directory.mkdir(mode=0o700, exist_ok=True)
        with closing(sqlite3.connect(directory / f"{bot.id}.sqlite3")) as db:
            state = State(db)
            monitor = asyncio.create_task(monitor_usage(bot, http, state))
            try:
                await dispatcher.start_polling(
                    bot, http=http, state_store=state, close_bot_session=False
                )
            finally:
                monitor.cancel()
                with suppress(asyncio.CancelledError):
                    await monitor


if __name__ == "__main__":
    asyncio.run(main())
