"""Per-guild configuration and include/exclude channel lists."""

from __future__ import annotations

from ..db.connection import Database
from ..models import GuildConfig
from ..util.time import utcnow_iso


class ConfigRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def get(self, guild_id: int) -> GuildConfig | None:
        row = await self.db.fetchone(
            "SELECT guild_id, destination_channel_id, created_at, updated_at "
            "FROM guild_config WHERE guild_id = ?",
            (guild_id,),
        )
        if row is None:
            return None
        return GuildConfig(
            guild_id=int(row[0]),
            destination_channel_id=int(row[1]) if row[1] is not None else None,
            created_at=str(row[2]),
            updated_at=str(row[3]),
        )

    async def ensure(self, guild_id: int) -> GuildConfig:
        """Return the config row, creating a default one if absent."""

        existing = await self.get(guild_id)
        if existing is not None:
            return existing
        now = utcnow_iso()
        await self.db.execute(
            "INSERT OR IGNORE INTO guild_config "
            "(guild_id, destination_channel_id, created_at, updated_at) "
            "VALUES (?, NULL, ?, ?)",
            (guild_id, now, now),
        )
        created = await self.get(guild_id)
        assert created is not None  # just inserted
        return created

    async def set_destination(self, guild_id: int, channel_id: int | None) -> None:
        await self.ensure(guild_id)
        await self.db.execute(
            "UPDATE guild_config SET destination_channel_id = ?, updated_at = ? "
            "WHERE guild_id = ?",
            (channel_id, utcnow_iso(), guild_id),
        )

    async def included_ids(self, guild_id: int) -> set[int]:
        rows = await self.db.fetchall(
            "SELECT channel_id FROM included_channels WHERE guild_id = ?",
            (guild_id,),
        )
        return {int(row[0]) for row in rows}

    async def excluded_ids(self, guild_id: int) -> set[int]:
        rows = await self.db.fetchall(
            "SELECT channel_id FROM excluded_channels WHERE guild_id = ?",
            (guild_id,),
        )
        return {int(row[0]) for row in rows}

    async def add_included(self, guild_id: int, channel_id: int) -> None:
        await self.db.execute(
            "INSERT OR IGNORE INTO included_channels (guild_id, channel_id, added_at) "
            "VALUES (?, ?, ?)",
            (guild_id, channel_id, utcnow_iso()),
        )

    async def remove_included(self, guild_id: int, channel_id: int) -> None:
        await self.db.execute(
            "DELETE FROM included_channels WHERE guild_id = ? AND channel_id = ?",
            (guild_id, channel_id),
        )

    async def add_excluded(self, guild_id: int, channel_id: int) -> None:
        await self.db.execute(
            "INSERT OR IGNORE INTO excluded_channels (guild_id, channel_id, added_at) "
            "VALUES (?, ?, ?)",
            (guild_id, channel_id, utcnow_iso()),
        )

    async def remove_excluded(self, guild_id: int, channel_id: int) -> None:
        await self.db.execute(
            "DELETE FROM excluded_channels WHERE guild_id = ? AND channel_id = ?",
            (guild_id, channel_id),
        )