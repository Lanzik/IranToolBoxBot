import asyncio
import logging
import os

from aiogram import Bot, Dispatcher
from aiohttp import ClientSession, ClientTimeout
from dotenv import load_dotenv

from .bot import router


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
        await dispatcher.start_polling(bot, http=http, close_bot_session=False)


if __name__ == "__main__":
    asyncio.run(main())
