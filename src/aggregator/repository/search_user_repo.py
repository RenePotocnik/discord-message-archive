"""Per-guild user allow/block lists that gate archive search access.

The lists live in SQLite (migration V8) and are managed by the
``/aggregator search-allow-*`` / ``/aggregator search-block-*`` commands.

Access policy (see :meth:`SearchUserRepository.can_search`):

- By default every user may search.
- If the allowlist is non-empty, only allowlisted users may search.
- The blocklist always wins: a user present in both lists is blocked.
"""

from __future__ import annotations

from ..db.connection import Database
from ..util.time import utcnow_iso


class SearchUserRepository:
    """Manages the per-guild search allowlist and blocklist."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # --- Reads -----------------------------------------------------------

    async def allowed_ids(self, guild_id: int) -> set[int]:
        """Return the allowlisted user ids for ``guild_id``."""

        rows = await self.db.fetchall(
            "SELECT user_id FROM search_allowed_users WHERE guild_id = ?",
            (guild_id,),
        )
        return {int(row[0]) for row in rows}

    async def blocked_ids(self, guild_id: int) -> set[int]:
        """Return the blocked user ids for ``guild_id``."""

        rows = await self.db.fetchall(
            "SELECT user_id FROM search_blocked_users WHERE guild_id = ?",
            (guild_id,),
        )
        return {int(row[0]) for row in rows}

    async def is_allowed(self, guild_id: int, user_id: int) -> bool:
        """Return whether ``user_id`` is in the allowlist."""

        return user_id in await self.allowed_ids(guild_id)

    async def is_blocked(self, guild_id: int, user_id: int) -> bool:
        """Return whether ``user_id`` is in the blocklist."""

        return user_id in await self.blocked_ids(guild_id)

    # --- Writes ----------------------------------------------------------

    async def add_allowed(self, guild_id: int, user_id: int) -> None:
        await self.db.execute(
            "INSERT OR IGNORE INTO search_allowed_users "
            "(guild_id, user_id, added_at) VALUES (?, ?, ?)",
            (guild_id, int(user_id), utcnow_iso()),
        )

    async def remove_allowed(self, guild_id: int, user_id: int) -> None:
        await self.db.execute(
            "DELETE FROM search_allowed_users "
            "WHERE guild_id = ? AND user_id = ?",
            (guild_id, int(user_id)),
        )

    async def add_blocked(self, guild_id: int, user_id: int) -> None:
        await self.db.execute(
            "INSERT OR IGNORE INTO search_blocked_users "
            "(guild_id, user_id, added_at) VALUES (?, ?, ?)",
            (guild_id, int(user_id), utcnow_iso()),
        )

    async def remove_blocked(self, guild_id: int, user_id: int) -> None:
        await self.db.execute(
            "DELETE FROM search_blocked_users "
            "WHERE guild_id = ? AND user_id = ?",
            (guild_id, int(user_id)),
        )

    # --- Access policy ---------------------------------------------------

    async def can_search(self, guild_id: int, user_id: int) -> bool:
        """Return whether ``user_id`` may search the archive in ``guild_id``.

        The blocklist takes priority: a blocked user is never allowed, even
        if the user is also in the allowlist. With an empty allowlist every
        user may search (the blocklist still applies).
        """

        if await self.is_blocked(guild_id, user_id):
            return False
        allowed = await self.allowed_ids(guild_id)
        if allowed and user_id not in allowed:
            return False
        return True
