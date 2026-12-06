"""Archive service (V3 local backup).

Persists the full, untruncated content of a message plus the metadata needed
to re-contextualize it once its source channel is gone. Archiving is
independent of forwarding: every eligible message is stored exactly once,
including messages the inactivity mode suppresses (the local backup must be
complete).

Attachment bytes are intentionally out of scope for now; only the message
content and metadata are persisted.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from ..models import ArchivedMessage
from ..repository.archive_repo import ArchiveRepository
from ..util.time import to_iso, utcnow_iso
from .eligibility import THREAD_TYPES, channel_type_name

logger = logging.getLogger(__name__)


def _message_datetime(message: Any) -> datetime:
    """Return the message's own timestamp, falling back to processing time."""

    created = getattr(message, "created_at", None)
    if created is None:
        return datetime.now(timezone.utc)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return created.astimezone(timezone.utc)


def _message_type_value(message: Any) -> int | None:
    """Return the numeric ``MessageType`` value, or None if unavailable."""

    message_type = getattr(message, "type", None)
    if message_type is None:
        return None
    value = getattr(message_type, "value", message_type)
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _thread_id(message: Any) -> int | None:
    channel = getattr(message, "channel", None)
    if channel is None:
        return None
    if channel_type_name(channel) in THREAD_TYPES:
        return int(getattr(channel, "id"))
    return None


def _edited_at(message: Any) -> str | None:
    edited = getattr(message, "edited_at", None)
    if edited is None:
        return None
    if edited.tzinfo is None:
        edited = edited.replace(tzinfo=timezone.utc)
    return to_iso(edited)


class ArchiveService:
    def __init__(self, repo: ArchiveRepository) -> None:
        self.repo = repo

    async def archive(self, message: Any) -> bool:
        """Persist ``message``; return True if this call created the row.

        The insert is idempotent (``INSERT OR IGNORE``), so reconnects and
        redeliveries never duplicate archive rows.
        """

        author = getattr(message, "author", None)
        author_id = int(getattr(author, "id"))
        username = getattr(author, "username", None)
        display_name = getattr(author, "display_name", None)

        row = ArchivedMessage(
            message_id=int(getattr(message, "id")),
            guild_id=int(getattr(message.guild, "id")),
            channel_id=int(getattr(message.channel, "id")),
            thread_id=_thread_id(message),
            author_id=author_id,
            author_username=str(username) if username else "",
            author_display_name=str(display_name) if display_name else "",
            content=str(getattr(message, "content", "") or ""),
            created_at=to_iso(_message_datetime(message)),
            edited_at=_edited_at(message),
            jump_url=str(getattr(message, "jump_url", "") or ""),
            attachments_json=None,
            embeds_json=None,
            stickers_json=None,
            message_type=_message_type_value(message),
            archived_at=utcnow_iso(),
        )

        inserted = await self.repo.insert_if_new(row)
        logger.info(
            "archive_written" if inserted else "archive_duplicate",
            extra={
                "event": "archive",
                "guild_id": row.guild_id,
                "channel_id": row.channel_id,
                "message_id": row.message_id,
                "outcome": "written" if inserted else "duplicate",
            },
        )
        return inserted

    async def get(self, message_id: int) -> ArchivedMessage | None:
        """Return the archived row for ``message_id``, if any."""

        return await self.repo.get(message_id)

    async def update_content(
        self, message_id: int, content: str, edited_at: str
    ) -> bool:
        """Update an archived message's content in place (edit)."""

        changed = await self.repo.update_content(message_id, content, edited_at)
        logger.info(
            "archive_edit",
            extra={
                "event": "archive",
                "message_id": message_id,
                "outcome": "updated" if changed else "missing",
            },
        )
        return changed

    async def mark_deleted(self, message_id: int, deleted_at: str) -> bool:
        """Flag an archived message as deleted (content retained)."""

        changed = await self.repo.mark_deleted(message_id, deleted_at)
        logger.info(
            "archive_delete",
            extra={
                "event": "archive",
                "message_id": message_id,
                "outcome": "deleted" if changed else "missing",
            },
        )
        return changed

    async def mark_deleted_many(
        self, message_ids: list[int], deleted_at: str
    ) -> int:
        """Flag many archived messages as deleted; return the count changed."""

        changed = await self.repo.mark_deleted_many(message_ids, deleted_at)
        logger.info(
            "archive_bulk_delete",
            extra={
                "event": "archive",
                "count": len(message_ids),
                "changed": changed,
            },
        )
        return changed