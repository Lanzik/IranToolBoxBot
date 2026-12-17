import logging
import os

from aiohttp import ClientSession, ClientTimeout

from .download import Unavailable

logger = logging.getLogger(__name__)
ENDPOINT = "https://api.apify.com/v2/acts/apify~instagram-profile-scraper/run-sync-get-dataset-items"


class ProfileServiceUnavailable(Exception):
    pass


async def profile_urls(http: ClientSession, username: str) -> list[str]:
    token = os.getenv("APIFY_TOKEN", "").strip()
    if not token:
        logger.warning("Missing APIFY_TOKEN")
        raise ProfileServiceUnavailable
    async with http.post(
        ENDPOINT,
        headers={"Authorization": f"Bearer {token}"},
        params={
            "fields": "username,profilePicUrlHD,profilePicUrl",
            "limit": 1,
            "maxItems": 1,
        },
        json={"usernames": [username]},
        timeout=ClientTimeout(total=140),
        allow_redirects=False,
    ) as response:
        if response.status not in (200, 201):
            logger.warning("Apify returned HTTP %s", response.status)
            raise ProfileServiceUnavailable
        rows = await response.json()
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise Unavailable
    row = rows[0]
    if str(row.get("username")).lower() != username:
        raise Unavailable
    urls = [row.get("profilePicUrlHD"), row.get("profilePicUrl")]
    return list(dict.fromkeys(url for url in urls if isinstance(url, str) and url))
