"""Forwarding dedup bookkeeping.

``insert_if_new`` is the idempotency gate: the first caller wins and is
responsible for sending; later callers (reconnects, redeliveries) are
skipped.
"""

from __future__ import annotations

from ..db.connection import Database
from ..models import ProcessedMessage


class ProcessedRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def insert_if_new(
        self,
        message_id: int,
        guild_id: int,
        channel_id: int,
        first_seen_at: str,
    ) -> bool:
        """Insert a pending row; return True if this call created it."""

        cursor = await self.db.execute(
            "INSERT OR IGNORE INTO processed_messages "
            "(message_id, guild_id, channel_id, first_seen_at, forward_status) "
            "VALUES (?, ?, ?, ?, 'pending')",
            (message_id, guild_id, channel_id, first_seen_at),
        )
        return cursor.rowcount > 0

    async def mark_sent(
        self,
        message_id: int,
        forwarded_at: str,
        forwarded_message_id: int | None = None,
    ) -> None:
        await self.db.execute(
            "UPDATE processed_messages "
            "SET forward_status = 'sent', forwarded_at = ?, forwarded_message_id = ? "
            "WHERE message_id = ?",
            (forwarded_at, forwarded_message_id, message_id),
        )

    async def mark_failed(self, message_id: int) -> None:
        await self.db.execute(
            "UPDATE processed_messages SET forward_status = 'failed' "
            "WHERE message_id = ?",
            (message_id,),
        )

    async def exists(self, message_id: int) -> bool:
        row = await self.db.fetchone(
            "SELECT 1 FROM processed_messages WHERE message_id = ?", (message_id,)
        )
        return row is not None

    async def get(self, message_id: int) -> ProcessedMessage | None:
        row = await self.db.fetchone(
            "SELECT message_id, guild_id, channel_id, first_seen_at, "
            "forward_status, forwarded_at, forwarded_message_id "
            "FROM processed_messages WHERE message_id = ?",
            (message_id,),
        )
        if row is None:
            return None
        return ProcessedMessage(
            message_id=int(row[0]),
            guild_id=int(row[1]),
            channel_id=int(row[2]),
            first_seen_at=str(row[3]),
            forward_status=str(row[4]),
            forwarded_at=str(row[5]) if row[5] is not None else None,
            forwarded_message_id=int(row[6]) if row[6] is not None else None,
        )