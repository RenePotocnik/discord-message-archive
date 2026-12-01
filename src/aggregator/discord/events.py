"""Gateway event handlers (forwarding + V3 local archiving pipeline)."""

from __future__ import annotations

import logging
from typing import Any

import discord

from ..repository.config_repo import ConfigRepository
from ..services.archive import ArchiveService
from ..services.eligibility import MonitorConfig, should_monitor
from ..services.formatting import build_search_result_text, chunk_texts
from ..services.forwarding import ForwardingService
from ..services.inactivity import InactivityService
from ..services.search import DEFAULT_SEARCH_LIMIT, SearchService

logger = logging.getLogger(__name__)


def _allowed_message_types() -> set[Any]:
    allowed: set[Any] = {discord.MessageType.default, discord.MessageType.reply}
    for name in ("thread_starter_message", "forward"):
        member = getattr(discord.MessageType, name, None)
        if member is not None:
            allowed.add(member)
    return allowed


ALLOWED_MESSAGE_TYPES = _allowed_message_types()


class MessageEventHandler:
    """Applies the V1 filter pipeline, then forwards eligible messages.

    Messages that tag the bot (``@aggregator <terms>``) run a local archive
    search instead of the forwarding pipeline; the tagging message itself is
    never archived or forwarded.
    """

    def __init__(
        self,
        bot: Any,
        config_repo: ConfigRepository,
        forwarding: ForwardingService,
        inactivity: InactivityService,
        archive: ArchiveService | None = None,
        search: SearchService | None = None,
    ) -> None:
        self.bot = bot
        self.config_repo = config_repo
        self.forwarding = forwarding
        self.inactivity = inactivity
        self.archive = archive
        self.search = search

    async def handle(self, message: Any) -> None:
        """Run the full message pipeline (filters, archive, forward; tag → search).

        Never raises: a per-message failure is logged and swallowed so the event
        loop keeps running.
        """

        try:
            await self._handle(message)
        except Exception:  # noqa: BLE001 - never stop the event loop
            logger.exception(
                "message_handler_error",
                extra={
                    "event": "on_message",
                    "guild_id": getattr(getattr(message, "guild", None), "id", None),
                    "channel_id": getattr(
                        getattr(message, "channel", None), "id", None
                    ),
                    "message_id": getattr(message, "id", None),
                },
            )

    async def on_message(self, message: Any) -> None:
        await self.handle(message)

    async def _handle(self, message: Any) -> None:
        # 1. Ignore DMs.
        guild = getattr(message, "guild", None)
        if guild is None:
            return

        # 2. Bot-tag search: `@aggregator <search terms>` queries the local
        #    archive. Handled before the forwarding pipeline; the tagging
        #    message itself is never archived or forwarded.
        if self.is_bot_mentioned(message):
            await self._handle_search(message)
            return

        # 3. Ignore self (loop protection).
        bot_user = getattr(self.bot, "user", None)
        if bot_user is not None and getattr(message.author, "id", None) == bot_user.id:
            return

        # 4. Ignore webhooks (future opt-in).
        if getattr(message, "webhook_id", None) is not None:
            return

        # 5. Ignore other bots (future opt-in).
        if getattr(message.author, "bot", False):
            return

        # 6. Only forward ordinary message types.
        if getattr(message, "type", None) not in ALLOWED_MESSAGE_TYPES:
            return

        guild_id = int(guild.id)

        # 7. Channel must be eligible under the guild's current config.
        config = await self.config_repo.get(guild_id)
        if config is None or config.destination_channel_id is None:
            return

        monitor_cfg = MonitorConfig(
            destination_channel_id=config.destination_channel_id,
            included=frozenset(await self.config_repo.included_ids(guild_id)),
            excluded=frozenset(await self.config_repo.excluded_ids(guild_id)),
        )
        if not should_monitor(message.channel, monitor_cfg, getattr(guild, "me", None)):
            return

        # V3 local archive: persist every eligible message, even ones the
        # inactivity mode below will suppress. Runs before forwarding so the
        # backup stays complete; a failure here must not block forwarding.
        if self.archive is not None and config.archive_enabled:
            try:
                await self.archive.archive(message)
            except Exception:  # noqa: BLE001 - archive failure is isolated
                logger.exception(
                    "archive_error",
                    extra={
                        "event": "archive",
                        "guild_id": guild_id,
                        "channel_id": getattr(message.channel, "id", None),
                        "message_id": getattr(message, "id", None),
                    },
                )

        # Resolve the destination and forward (dedup happens inside).
        destination = self.bot.get_channel(config.destination_channel_id)
        if destination is None:
            logger.error(
                "destination_missing",
                extra={
                    "event": "forward",
                    "guild_id": guild_id,
                    "channel_id": config.destination_channel_id,
                    "message_id": getattr(message, "id", None),
                },
            )
            return

        # Inactivity mode: forward only the first message of a burst.
        if config.mode == "first_after_inactivity":
            forward = await self.inactivity.decide_and_touch(
                guild_id,
                int(getattr(message.channel, "id")),
                message,
                config.inactivity_minutes,
            )
            if not forward:
                logger.info(
                    "forward_suppressed",
                    extra={
                        "event": "forward",
                        "guild_id": guild_id,
                        "channel_id": getattr(message.channel, "id", None),
                        "message_id": getattr(message, "id", None),
                        "outcome": "suppressed",
                    },
                )
                return

        await self.forwarding.forward(message, destination, config.max_length)

    # --- Bot-tag search ---------------------------------------------------

    def is_bot_mentioned(self, message: Any) -> bool:
        """Return True if ``message`` tags this bot.

        Public so the bot client can decide whether a message is a tag-based
        search before handing it to the prefix-command parser.
        """

        bot_user = getattr(self.bot, "user", None)
        if bot_user is None:
            return False
        bot_id = getattr(bot_user, "id", None)
        if bot_id is None:
            return False

        for mention in getattr(message, "mentions", None) or []:
            if getattr(mention, "id", None) == bot_id:
                return True

        # Fallback for messages whose ``mentions`` list is unavailable: look
        # for the raw mention markup in the content.
        content = getattr(message, "content", "") or ""
        return f"<@{bot_id}>" in content or f"<@!{bot_id}>" in content

    def _extract_search_query(self, message: Any) -> str:
        """Strip the bot mention(s) from the content, leaving the query."""

        bot_user = getattr(self.bot, "user", None)
        content = getattr(message, "content", "") or ""
        bot_id = getattr(bot_user, "id", None)
        if bot_id is not None:
            content = content.replace(f"<@{bot_id}>", " ")
            content = content.replace(f"<@!{bot_id}>", " ")
        return content.strip()

    async def _handle_search(self, message: Any) -> None:
        guild = getattr(message, "guild", None)
        channel = getattr(message, "channel", None)
        if guild is None or channel is None or self.search is None:
            return

        guild_id = int(guild.id)
        query = self._extract_search_query(message)
        if not query:
            await channel.send(
                "Tag me with a search term, e.g. `@aggregator vm setup ubuntu`.",
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        try:
            rows = await self.search.search(guild_id, query, DEFAULT_SEARCH_LIMIT)
        except Exception:  # noqa: BLE001 - a failed search must not crash the loop
            logger.exception(
                "search_error",
                extra={
                    "event": "search",
                    "guild_id": guild_id,
                    "channel_id": getattr(channel, "id", None),
                    "message_id": getattr(message, "id", None),
                },
            )
            await channel.send(
                "Something went wrong while searching the archive.",
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        logger.info(
            "search_performed",
            extra={
                "event": "search",
                "guild_id": guild_id,
                "channel_id": getattr(channel, "id", None),
                "message_id": getattr(message, "id", None),
                "result_count": len(rows),
            },
        )

        if not rows:
            await channel.send(
                f"No archived messages match `{query}`.",
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        chunks = chunk_texts([build_search_result_text(row) for row in rows])
        for chunk in chunks:
            await channel.send(
                chunk, allowed_mentions=discord.AllowedMentions.none()
            )