import asyncio
import logging
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from app.core.config import get_settings

logger = logging.getLogger("news_summary_agent.storage")


class StorageRepository:
    def __init__(self, db_path: str | None = None) -> None:
        settings = get_settings()
        self.db_path = db_path or settings.DB_PATH
        self.admin_id = settings.ADMIN_USER_ID
        self.daily_limit = settings.DAILY_LIMIT
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db_sync(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS usage (
                    user_id INTEGER NOT NULL,
                    day TEXT NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, day)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_context (
                    user_id INTEGER PRIMARY KEY,
                    source_title TEXT NOT NULL,
                    last_doc TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def _check_and_increment_sync(self, user_id: int) -> tuple[bool, int]:
        if self.admin_id and user_id == self.admin_id:
            return True, 9999

        today = date.today().isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT count FROM usage WHERE user_id = ? AND day = ?",
                (user_id, today),
            ).fetchone()
            current = row[0] if row else 0
            if current >= self.daily_limit:
                return False, 0

            conn.execute(
                """
                INSERT INTO usage (user_id, day, count) VALUES (?, ?, 1)
                ON CONFLICT(user_id, day) DO UPDATE SET count = count + 1
                """,
                (user_id, today),
            )
            return True, self.daily_limit - (current + 1)

    def _get_remaining_sync(self, user_id: int) -> int:
        if self.admin_id and user_id == self.admin_id:
            return 9999
        today = date.today().isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT count FROM usage WHERE user_id = ? AND day = ?",
                (user_id, today),
            ).fetchone()
            used = row[0] if row else 0
            return max(0, self.daily_limit - used)

    def _save_context_sync(self, user_id: int, source_title: str, text: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_context (user_id, source_title, last_doc, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    source_title = excluded.source_title,
                    last_doc = excluded.last_doc,
                    updated_at = excluded.updated_at
                """,
                (user_id, source_title[:200], text[:150_000], now),
            )

    def _get_context_sync(self, user_id: int) -> tuple[str, str] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT source_title, last_doc FROM user_context WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            return (row[0], row[1]) if row else None

    def _clear_context_sync(self, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM user_context WHERE user_id = ?", (user_id,))

    async def init_db(self) -> None:
        logger.info(f"Initializing SQLite database at {self.db_path}")
        await asyncio.to_thread(self._init_db_sync)

    async def check_and_increment_quota(self, user_id: int) -> tuple[bool, int]:
        return await asyncio.to_thread(self._check_and_increment_sync, user_id)

    async def get_remaining_quota(self, user_id: int) -> int:
        return await asyncio.to_thread(self._get_remaining_sync, user_id)

    async def save_user_doc(self, user_id: int, source_title: str, text: str) -> None:
        await asyncio.to_thread(self._save_context_sync, user_id, source_title, text)

    async def get_user_doc(self, user_id: int) -> tuple[str, str] | None:
        return await asyncio.to_thread(self._get_context_sync, user_id)

    async def clear_user_doc(self, user_id: int) -> None:
        await asyncio.to_thread(self._clear_context_sync, user_id)
