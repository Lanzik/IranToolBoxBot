import asyncio
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import FSInputFile, Message
from aiohttp import ClientError, ClientSession

from .download import TooLarge, Unavailable, download, extract, shortcode

logger = logging.getLogger(__name__)
router = Router()
router.message.filter(F.chat.type == "private")
active: set[int] = set()
HELP = (
    "لینک مستقیم یک پست یا ریلز عمومی اینستاگرام رو بفرست.\n"
    "برای آلبوم، فایل‌ها به ترتیب ارسال می‌شن. سقف هر فایل ۴۹ مگابایته.\n"
    "در ضمن میتونی با فرستادن لینک پروفایل یا پیج عکس پروفایل اون پیج رو دریافت کنی"
)


@router.message(Command("start", "help"))
async def help_message(message: Message):
    await message.answer(HELP)


async def send_file(message: Message, path: Path):
    try:
        if path.suffix == ".mp4":
            await message.answer_video(FSInputFile(path), request_timeout=120)
            return
        if path.stat().st_size <= 9_900_000:
            await message.answer_photo(FSInputFile(path))
            return
    except TelegramBadRequest:
        pass
    await message.answer_document(FSInputFile(path), request_timeout=120)


async def deliver(message: Message, http: ClientSession, code: str) -> str:
    items = await extract(code)
    sent = oversized = 0
    for index, (url, video) in enumerate(items, 1):
        try:
            with TemporaryDirectory(prefix="instabot-") as directory:
                path = Path(directory) / f"{code}-{index}.{'mp4' if video else 'jpg'}"
                await download(http, url, path)
                await send_file(message, path)
                sent += 1
        except TooLarge:
            oversized += 1
        except (Unavailable, ClientError, TimeoutError, TelegramBadRequest) as error:
            logger.warning("Media item failed (%s)", type(error).__name__)
        if index < len(items):
            await asyncio.sleep(1)
    result = f"ارسال شد ✅ {sent} از {len(items)} فایل"
    if oversized:
        result += f"\n{oversized} فایل بزرگ‌تر از ۴۹ مگابایت بود."
    if sent + oversized < len(items):
        result += "\nدریافت یا ارسال بعضی فایل‌ها ناموفق بود. کمی بعد دوباره امتحان کن."
    return result


@router.message()
async def handle(message: Message, http: ClientSession):
    code = shortcode(message.text or "")
    if not code:
        return await help_message(message)
    chat = message.chat.id
    if chat in active:
        return await message.answer("لطفاً صبر کن تا دانلود قبلی تموم بشه.")
    if len(active) >= 3:
        return await message.answer("بات مشغوله. کمی بعد دوباره امتحان کن.")
    active.add(chat)
    try:
        status = await message.answer("در حال دریافت از اینستاگرام…")
        try:
            result = await deliver(message, http, code)
        except Unavailable:
            result = "پست در دسترس نیست. ممکنه خصوصی یا حذف شده باشه یا اینستاگرام دسترسی رو محدود کرده باشه."
        except TimeoutError:
            result = "زمان دریافت پست تموم شد. کمی بعد دوباره امتحان کن."
        except (OSError, ValueError, TelegramAPIError) as error:
            logger.error("Delivery failed (%s)", type(error).__name__)
            result = "ارسال کامل نشد. لطفاً کمی بعد دوباره تلاش کن."
        try:
            await status.edit_text(result)
        except TelegramAPIError:
            logger.warning("Could not update status")
    finally:
        active.discard(chat)
