"""Forwarding service (V1).

The dedup gate (``insert_if_new``) runs before sending, so reconnects and
redeliveries are idempotent. A send failure is logged and the row is marked
``failed``; we deliberately do not retry forever (avoids duplicate spam).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import discord

from ..repository.processed_repo import ProcessedRepository
from ..util.time import utcnow_iso
from .formatting import DEFAULT_FORWARD_LIMIT, build_forward_text

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ForwardResult:
    status: str  # "sent" | "skipped" | "failed"
    message_id: int


class ForwardingService:
    def __init__(
        self,
        processed: ProcessedRepository,
        max_len: int = DEFAULT_FORWARD_LIMIT,
    ) -> None:
        self.processed = processed
        self.max_len = max_len

    async def forward(
        self,
        message: Any,
        destination: Any,
        max_len: int | None = None,
    ) -> ForwardResult:
        """Forward ``message`` to ``destination``.

        ``max_len`` overrides the per-guild cap for this send; when omitted
        the service's own (default) limit is used.
        """

        message_id = int(getattr(message, "id"))
        guild_id = int(getattr(message.guild, "id"))
        channel_id = int(getattr(message.channel, "id"))

        inserted = await self.processed.insert_if_new(
            message_id, guild_id, channel_id, utcnow_iso()
        )
        if not inserted:
            logger.info(
                "forward_skipped",
                extra={
                    "event": "forward",
                    "guild_id": guild_id,
                    "channel_id": channel_id,
                    "message_id": message_id,
                    "outcome": "duplicate",
                },
            )
            return ForwardResult("skipped", message_id)

        text = build_forward_text(
            message, self.max_len if max_len is None else max_len
        )
        try:
            sent = await destination.send(
                text, allowed_mentions=discord.AllowedMentions.none()
            )
        except Exception as exc:  # noqa: BLE001 - per-message isolation
            await self.processed.mark_failed(message_id)
            logger.warning(
                "forward_failed",
                extra={
                    "event": "forward",
                    "guild_id": guild_id,
                    "channel_id": channel_id,
                    "message_id": message_id,
                    "outcome": "failed",
                    "error": type(exc).__name__,
                },
            )
            return ForwardResult("failed", message_id)

        forwarded_message_id = getattr(sent, "id", None)
        await self.processed.mark_sent(
            message_id,
            utcnow_iso(),
            int(forwarded_message_id) if forwarded_message_id is not None else None,
        )
        logger.info(
            "forward_sent",
            extra={
                "event": "forward",
                "guild_id": guild_id,
                "channel_id": channel_id,
                "message_id": message_id,
                "outcome": "sent",
            },
        )
        return ForwardResult("sent", message_id)