import asyncio
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

from aiogram import Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import FSInputFile, Message
from aiohttp import ClientError, ClientSession
from PIL import Image

from .apify import ProfileServiceUnavailable, profile_urls
from .download import (
    TooLarge,
    Unavailable,
    download,
    extract,
    profile_username,
    shortcode,
)
from .state import DAILY_LIMIT, State

logger = logging.getLogger(__name__)
router = Router()


async def private_chat(message: Message) -> bool:
    return message.chat.type == "private"


router.message.filter(private_chat)
active: set[int] = set()
HELP = (
    "لینک مستقیم یک پست یا ریلز عمومی اینستاگرام رو بفرست.\n"
    "برای آلبوم، فایل‌ها به ترتیب ارسال می‌شن. سقف هر فایل ۴۹ مگابایته.\n"
    f"سهمیهٔ روزانهٔ عکس پروفایل {DAILY_LIMIT} تاست و نیمه‌شب به وقت تهران تازه می‌شه.\n"
    "برای عکس پروفایل، لینک پیج رو بفرست. عکس رو با حداقل ابعاد ۶۴۰×۶۴۰ به‌صورت عکس داخل چت می‌فرستم.\nمثال: https://www.instagram.com/instagram/"
)


@router.message(Command("start", "help"))
async def help_message(message: Message):
    await message.answer(HELP)


@router.message(Command("id"))
async def chat_id(message: Message):
    await message.answer(f"شناسهٔ عددی شما: {message.chat.id}")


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


async def deliver_profile(
    message: Message, http: ClientSession, username: str, store: State
) -> str:
    chat = message.chat.id
    if not store.allowed(chat):
        return "سهمیهٔ امروزت تموم شده. بعد از نیمه‌شب به وقت تهران دوباره امتحان کن."
    async with store.lock(username):
        cached = store.cached(username)
        if cached:
            file_id, caption = cached
            try:
                await message.answer_photo(file_id, caption=caption)
            except TelegramBadRequest:
                logger.info("Cached Telegram photo rejected, refreshing")
            else:
                store.record(chat, username)
                return "عکس پروفایل ارسال شد ✅"
        return await fetch_profile(message, http, username, store)


async def fetch_profile(
    message: Message, http: ClientSession, username: str, store: State
) -> str:
    try:
        urls = await profile_urls(http, username)
        with TemporaryDirectory(prefix="instabot-") as directory:
            best = None
            width = height = 0
            for index, url in enumerate(urls):
                candidate = Path(directory) / f"{index}.jpg"
                try:
                    await download(http, url, candidate)
                    with Image.open(
                        candidate, formats=["JPEG", "PNG", "WEBP"]
                    ) as image:
                        w, h = image.size
                        suffix = image.format.lower().replace("jpeg", "jpg")
                        image.verify()
                except (
                    Unavailable,
                    ClientError,
                    TimeoutError,
                    TooLarge,
                    OSError,
                    Image.DecompressionBombError,
                ):
                    continue
                if min(w, h) > min(width, height):
                    best = candidate
                    width, height = w, h
                    extension = suffix
            if best is None:
                raise Unavailable
            if min(width, height) < 640:
                return f"بزرگ‌ترین عکسی که دریافت کردم {width}×{height} بود. نسخهٔ بزرگ فعلاً در دسترس نیست."
            caption = f"عکس پروفایل @{username} | {width}×{height}"
            sent = await message.answer_photo(
                FSInputFile(best, filename=f"{username}-profile.{extension}"),
                caption=caption,
                request_timeout=120,
            )
            photo = (sent.photo[-1].file_id, caption) if sent.photo else None
            store.record(message.chat.id, username, photo)
    except ProfileServiceUnavailable:
        return "سرویس عکس پروفایل فعلاً فعال نیست. لطفاً به مدیر بات اطلاع بده."
    except (Unavailable, ClientError):
        return "عکس پروفایل در دسترس نیست. لینک پیج رو بررسی کن یا کمی بعد دوباره امتحان کن."
    return "عکس پروفایل ارسال شد ✅"


@router.message()
async def handle(message: Message, http: ClientSession, state_store: State):
    code = shortcode(message.text or "")
    username = profile_username(message.text or "")
    if not code and not username:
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
            if username:
                result = await deliver_profile(message, http, username, state_store)
            else:
                result = await deliver(message, http, code)
        except Unavailable:
            result = "پست در دسترس نیست. ممکنه خصوصی یا حذف شده باشه یا اینستاگرام دسترسی رو محدود کرده باشه."
        except TimeoutError:
            result = "زمان دریافت تموم شد. کمی بعد دوباره امتحان کن."
        except (OSError, ValueError, TelegramAPIError) as error:
            logger.error("Delivery failed (%s)", type(error).__name__)
            result = "ارسال کامل نشد. لطفاً کمی بعد دوباره تلاش کن."
        try:
            await status.edit_text(result)
        except TelegramAPIError:
            logger.warning("Could not update status")
    finally:
        active.discard(chat)
