"""Per-guild configuration and include/exclude channel lists."""

from __future__ import annotations

from ..db.connection import Database
from ..models import GuildConfig
from ..util.time import utcnow_iso

# Valid inactivity modes (stored form) and bounds for the quiet window.
VALID_MODES = frozenset({"full", "first_after_inactivity"})
MIN_INACTIVITY_MINUTES = 15
MAX_INACTIVITY_MINUTES = 720 * 60  # 720 hours expressed in minutes
DEFAULT_INACTIVITY_MINUTES = 120

# Bounds for the per-guild cap on forwarded message content length. The upper
# bound leaves headroom under Discord's 2000-character message ceiling for the
# link and author prefix added by the formatter.
MIN_MAX_LENGTH = 100
MAX_MAX_LENGTH = 1900
DEFAULT_MAX_LENGTH = 1000


class ConfigValidationError(ValueError):
    """Raised when a per-guild configuration value is out of range."""


def validate_mode(mode: str) -> str:
    if mode not in VALID_MODES:
        raise ConfigValidationError(
            f"mode must be one of {sorted(VALID_MODES)}, got {mode!r}"
        )
    return mode


def validate_inactivity_minutes(minutes: int) -> int:
    if not (MIN_INACTIVITY_MINUTES <= minutes <= MAX_INACTIVITY_MINUTES):
        raise ConfigValidationError(
            f"inactivity_minutes must be between {MIN_INACTIVITY_MINUTES} and "
            f"{MAX_INACTIVITY_MINUTES}, got {minutes}"
        )
    return minutes


def validate_max_length(length: int) -> int:
    if not (MIN_MAX_LENGTH <= length <= MAX_MAX_LENGTH):
        raise ConfigValidationError(
            f"max_length must be between {MIN_MAX_LENGTH} and "
            f"{MAX_MAX_LENGTH}, got {length}"
        )
    return length


class ConfigRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def get(self, guild_id: int) -> GuildConfig | None:
        row = await self.db.fetchone(
            "SELECT guild_id, destination_channel_id, created_at, updated_at, "
            "mode, inactivity_minutes, max_length, archive_enabled "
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
            mode=str(row[4]),
            inactivity_minutes=int(row[5]),
            max_length=int(row[6]),
            archive_enabled=bool(row[7]),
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

    async def set_mode(self, guild_id: int, mode: str) -> None:
        validate_mode(mode)
        await self.ensure(guild_id)
        await self.db.execute(
            "UPDATE guild_config SET mode = ?, updated_at = ? WHERE guild_id = ?",
            (mode, utcnow_iso(), guild_id),
        )

    async def set_inactivity_minutes(self, guild_id: int, minutes: int) -> None:
        validate_inactivity_minutes(minutes)
        await self.ensure(guild_id)
        await self.db.execute(
            "UPDATE guild_config SET inactivity_minutes = ?, updated_at = ? "
            "WHERE guild_id = ?",
            (minutes, utcnow_iso(), guild_id),
        )

    async def set_max_length(self, guild_id: int, length: int) -> None:
        validate_max_length(length)
        await self.ensure(guild_id)
        await self.db.execute(
            "UPDATE guild_config SET max_length = ?, updated_at = ? "
            "WHERE guild_id = ?",
            (length, utcnow_iso(), guild_id),
        )

    async def set_archive_enabled(self, guild_id: int, enabled: bool) -> None:
        await self.ensure(guild_id)
        await self.db.execute(
            "UPDATE guild_config SET archive_enabled = ?, updated_at = ? "
            "WHERE guild_id = ?",
            (1 if enabled else 0, utcnow_iso(), guild_id),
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