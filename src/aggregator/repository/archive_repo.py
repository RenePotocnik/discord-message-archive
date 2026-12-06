"""Archive persistence (V3 local backup).

``insert_if_new`` is the idempotency gate: the archive stores the *full,
untruncated* content of every eligible message exactly once, even messages
the inactivity mode suppresses. Rows are keyed by ``message_id``.
"""

from __future__ import annotations

from ..db.connection import Database
from ..models import ArchivedMessage

_INSERT_SQL = """
INSERT OR IGNORE INTO archived_messages (
    message_id, guild_id, channel_id, thread_id,
    author_id, author_username, author_display_name,
    content, created_at, edited_at, jump_url,
    attachments_json, embeds_json, stickers_json,
    message_type, archived_at, is_deleted, deleted_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


class ArchiveRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def insert_if_new(self, message: ArchivedMessage) -> bool:
        """Insert the row; return True if this call created it."""

        cursor = await self.db.execute(
            _INSERT_SQL,
            (
                message.message_id,
                message.guild_id,
                message.channel_id,
                message.thread_id,
                message.author_id,
                message.author_username,
                message.author_display_name,
                message.content,
                message.created_at,
                message.edited_at,
                message.jump_url,
                message.attachments_json,
                message.embeds_json,
                message.stickers_json,
                message.message_type,
                message.archived_at,
                message.is_deleted,
                message.deleted_at,
            ),
        )
        return cursor.rowcount > 0

    async def exists(self, message_id: int) -> bool:
        row = await self.db.fetchone(
            "SELECT 1 FROM archived_messages WHERE message_id = ?", (message_id,)
        )
        return row is not None

    async def update_content(
        self, message_id: int, content: str, edited_at: str
    ) -> bool:
        """Update content in place; return True if a row was changed.

        The V6 FTS update trigger reindexes the row automatically.
        """

        cursor = await self.db.execute(
            "UPDATE archived_messages SET content = ?, edited_at = ? "
            "WHERE message_id = ?",
            (content, edited_at, message_id),
        )
        return cursor.rowcount > 0

    async def mark_deleted(self, message_id: int, deleted_at: str) -> bool:
        """Flag a single archived message as deleted; return True if changed."""

        cursor = await self.db.execute(
            "UPDATE archived_messages SET is_deleted = 1, deleted_at = ? "
            "WHERE message_id = ?",
            (deleted_at, message_id),
        )
        return cursor.rowcount > 0

    async def mark_deleted_many(
        self, message_ids: list[int], deleted_at: str
    ) -> int:
        """Flag many archived messages as deleted; return the number changed."""

        changed = 0
        for message_id in message_ids:
            if await self.mark_deleted(message_id, deleted_at):
                changed += 1
        return changed

    async def get(self, message_id: int) -> ArchivedMessage | None:
        row = await self.db.fetchone(
            "SELECT message_id, guild_id, channel_id, thread_id, author_id, "
            "author_username, author_display_name, content, created_at, "
            "edited_at, jump_url, attachments_json, embeds_json, stickers_json, "
            "message_type, archived_at, is_deleted, deleted_at "
            "FROM archived_messages WHERE message_id = ?",
            (message_id,),
        )
        if row is None:
            return None
        return ArchivedMessage(
            message_id=int(row[0]),
            guild_id=int(row[1]),
            channel_id=int(row[2]),
            thread_id=int(row[3]) if row[3] is not None else None,
            author_id=int(row[4]),
            author_username=str(row[5]),
            author_display_name=str(row[6]),
            content=str(row[7]),
            created_at=str(row[8]),
            edited_at=str(row[9]) if row[9] is not None else None,
            jump_url=str(row[10]),
            attachments_json=str(row[11]) if row[11] is not None else None,
            embeds_json=str(row[12]) if row[12] is not None else None,
            stickers_json=str(row[13]) if row[13] is not None else None,
            message_type=int(row[14]) if row[14] is not None else None,
            archived_at=str(row[15]),
            is_deleted=int(row[16]),
            deleted_at=str(row[17]) if row[17] is not None else None,
        )