"""Inactivity decision (V2).

In ``first_after_inactivity`` mode only the first message of a burst is
forwarded: a message qualifies when the channel has been quiet for at least
``inactivity_hours``. The activity timestamp is refreshed on *every* message,
so suppressed messages still extend the quiet window.

The read-decide-write sequence runs inside a ``BEGIN IMMEDIATE`` transaction.
Because the :class:`~aggregator.db.connection.Database` wraps a single shared
aiosqlite connection (which cannot host concurrent transactions), a single
process-wide :class:`asyncio.Lock` serializes the critical section. The
documented deployment assumption is one bot process per database.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from ..db.connection import Database
from ..repository.activity_repo import ActivityRepository
from ..util.time import to_iso

logger = logging.getLogger(__name__)


def _message_datetime(message: Any) -> datetime:
    """Return the message's own timestamp, falling back to processing time.

    ``message.created_at`` (Discord's timestamp) is preferred over the time the
    event was handled. Naive datetimes are assumed to be UTC.
    """

    created = getattr(message, "created_at", None)
    if created is None:
        return datetime.now(timezone.utc)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return created.astimezone(timezone.utc)


class InactivityService:
    def __init__(self, db: Database, activity: ActivityRepository) -> None:
        self.db = db
        self.activity = activity
        self._lock = asyncio.Lock()

    async def decide_and_touch(
        self,
        guild_id: int,
        channel_id: int,
        message: Any,
        inactivity_minutes: int,
    ) -> bool:
        """Return True if ``message`` should be forwarded; always records it."""

        message_id = int(getattr(message, "id"))
        async with self._lock:
            async with self.db.immediate():
                row = await self.activity.get(guild_id, channel_id)
                now = _message_datetime(message)
                if row is None:
                    forward = True
                else:
                    last = datetime.fromisoformat(row.last_activity_at)
                    if last.tzinfo is None:
                        last = last.replace(tzinfo=timezone.utc)
                    elapsed = now - last
                    forward = elapsed >= timedelta(minutes=inactivity_minutes)
                await self.activity.upsert(
                    guild_id, channel_id, message_id, to_iso(now)
                )

        logger.info(
            "inactivity_decision",
            extra={
                "event": "inactivity",
                "guild_id": guild_id,
                "channel_id": channel_id,
                "message_id": message_id,
                "outcome": "forward" if forward else "suppressed",
            },
        )
        return forward