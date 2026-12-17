import asyncio
import logging
import os

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiohttp import ClientError, ClientSession, ClientTimeout

from .state import State

logger = logging.getLogger(__name__)


async def check_usage(
    bot: Bot, http: ClientSession, state: State, admin: int, token: str
):
    async with http.get(
        "https://api.apify.com/v2/users/me/limits",
        headers={"Authorization": f"Bearer {token}"},
        timeout=ClientTimeout(total=15),
        allow_redirects=False,
    ) as response:
        response.raise_for_status()
        data = (await response.json())["data"]
    cycle = data["monthlyUsageCycle"]["startAt"]
    limit = float(data["limits"]["maxMonthlyUsageUsd"])
    used = float(data["current"]["monthlyUsageUsd"])
    if limit <= 0 or used < 0.8 * limit or state.notified(admin, cycle):
        return
    await bot.send_message(
        admin,
        f"⚠️ مصرف Apify به {used / limit:.1%} سقف این دوره رسیده.\n"
        f"مصرف {used:.3f} دلار از {limit:.2f} دلار\nباقی‌مانده {max(0, limit - used):.3f} دلار",
    )
    state.mark_notified(admin, cycle)


async def monitor_usage(bot: Bot, http: ClientSession, state: State):
    admin = os.getenv("ADMIN_CHAT_ID", "").strip()
    token = os.getenv("APIFY_TOKEN", "").strip()
    if not admin.isdecimal() or not int(admin) or not token:
        logger.warning("Apify alerts disabled. Set ADMIN_CHAT_ID and APIFY_TOKEN.")
        return
    while True:
        try:
            await check_usage(bot, http, state, int(admin), token)
        except (
            ClientError,
            TimeoutError,
            KeyError,
            ValueError,
            TypeError,
            TelegramAPIError,
        ) as exc:
            logger.warning("Apify usage check failed (%s)", type(exc).__name__)
        await asyncio.sleep(900)
