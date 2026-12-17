"""Persistent state for one polling process and one Telegram bot."""

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from time import time
from weakref import WeakValueDictionary

TEHRAN = timezone(timedelta(hours=3, minutes=30))
DAILY_LIMIT = 5
CACHE_SECONDS = 24 * 3600


def today() -> str:
    return datetime.now(TEHRAN).date().isoformat()


class State:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        db.executescript("""
            CREATE TABLE IF NOT EXISTS photos (
                username TEXT PRIMARY KEY, file_id TEXT NOT NULL,
                caption TEXT NOT NULL, expires REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS expiry ON photos(expires);
            CREATE TABLE IF NOT EXISTS counts (
                chat INTEGER PRIMARY KEY, day TEXT NOT NULL, used INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS days ON counts(day);
            CREATE TABLE IF NOT EXISTS alerts (
                admin INTEGER, cycle TEXT, PRIMARY KEY(admin, cycle)
            );
        """)

    def lock(self, username: str) -> asyncio.Lock:
        return self.locks.setdefault(username, asyncio.Lock())

    def cached(self, username: str) -> tuple[str, str] | None:
        return self.db.execute(
            "SELECT file_id,caption FROM photos WHERE username=? AND expires>?",
            (username, time()),
        ).fetchone()

    def allowed(self, chat: int) -> bool:
        row = self.db.execute(
            "SELECT used FROM counts WHERE chat=? AND day=?", (chat, today())
        ).fetchone()
        return row is None or row[0] < DAILY_LIMIT

    def record(self, chat: int, username: str, photo: tuple[str, str] | None = None):
        # Cached deliveries count toward the quota but never extend the TTL.
        day = today()
        now = time()
        with self.db:
            self.db.execute("DELETE FROM photos WHERE expires<=?", (now,))
            self.db.execute("DELETE FROM counts WHERE day<?", (day,))
            if photo:
                self.db.execute(
                    "INSERT OR REPLACE INTO photos VALUES (?,?,?,?)",
                    (username, *photo, now + CACHE_SECONDS),
                )
            self.db.execute(
                """INSERT INTO counts VALUES (?,?,1)
                ON CONFLICT(chat) DO UPDATE SET used=used+1""",
                (chat, day),
            )

    def notified(self, admin: int, cycle: str) -> bool:
        return (
            self.db.execute(
                "SELECT 1 FROM alerts WHERE admin=? AND cycle=?", (admin, cycle)
            ).fetchone()
            is not None
        )

    def mark_notified(self, admin: int, cycle: str):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO alerts VALUES (?,?)", (admin, cycle))
