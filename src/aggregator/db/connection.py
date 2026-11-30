"""A thin async wrapper around a single aiosqlite connection.

The connection runs in autocommit mode (``isolation_level=None``); callers
that need atomicity use :meth:`Database.immediate` to open a
``BEGIN IMMEDIATE`` transaction.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Iterable, Sequence

import aiosqlite

logger = logging.getLogger(__name__)


class Database:
    """Owns one aiosqlite connection and applies standard PRAGMAs."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._conn: aiosqlite.Connection | None = None

    @property
    def connection(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected")
        return self._conn

    async def connect(self) -> None:
        parent = Path(self.path).parent
        if str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)

        self._conn = await aiosqlite.connect(self.path, isolation_level=None)
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._conn.execute("PRAGMA busy_timeout=5000")
        logger.info("database_connected", extra={"path": self.path})

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
            logger.info("database_closed", extra={"path": self.path})

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> aiosqlite.Cursor:
        return await self.connection.execute(sql, params)

    async def executemany(
        self, sql: str, seq_of_params: Iterable[Sequence[Any]]
    ) -> aiosqlite.Cursor:
        return await self.connection.executemany(sql, seq_of_params)

    async def executescript(self, script: str) -> None:
        await self.connection.executescript(script)

    async def fetchone(
        self, sql: str, params: Sequence[Any] = ()
    ) -> aiosqlite.Row | None:
        async with self.connection.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def fetchall(
        self, sql: str, params: Sequence[Any] = ()
    ) -> list[aiosqlite.Row]:
        async with self.connection.execute(sql, params) as cursor:
            return await cursor.fetchall()

    @asynccontextmanager
    async def immediate(self) -> AsyncIterator[None]:
        """Run a block inside ``BEGIN IMMEDIATE`` / ``COMMIT``."""

        await self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except Exception:
            await self.connection.execute("ROLLBACK")
            raise
        else:
            await self.connection.execute("COMMIT")