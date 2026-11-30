"""Per-channel activity bookkeeping for inactivity mode (V2).

The ``channel_activity`` row records the last message seen in a channel so the
inactivity service can decide whether a new message starts a fresh burst. Rows
are keyed by ``(guild_id, channel_id)``; threads therefore have independent
state because each thread is its own channel id.
"""

from __future__ import annotations

from ..db.connection import Database
from ..models import ChannelActivity


class ActivityRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def get(self, guild_id: int, channel_id: int) -> ChannelActivity | None:
        row = await self.db.fetchone(
            "SELECT guild_id, channel_id, last_message_id, last_activity_at "
            "FROM channel_activity WHERE guild_id = ? AND channel_id = ?",
            (guild_id, channel_id),
        )
        if row is None:
            return None
        return ChannelActivity(
            guild_id=int(row[0]),
            channel_id=int(row[1]),
            last_message_id=int(row[2]) if row[2] is not None else None,
            last_activity_at=str(row[3]),
        )

    async def upsert(
        self,
        guild_id: int,
        channel_id: int,
        message_id: int,
        last_activity_at: str,
    ) -> None:
        await self.db.execute(
            "INSERT INTO channel_activity "
            "(guild_id, channel_id, last_message_id, last_activity_at) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(guild_id, channel_id) DO UPDATE SET "
            "last_message_id = excluded.last_message_id, "
            "last_activity_at = excluded.last_activity_at",
            (guild_id, channel_id, message_id, last_activity_at),
        )