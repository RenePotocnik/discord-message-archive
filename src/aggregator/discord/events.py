"""Gateway event handlers (forwarding + V3 local archiving pipeline)."""

from __future__ import annotations

import logging
from typing import Any

import discord

from ..repository.config_repo import ConfigRepository
from ..repository.processed_repo import ProcessedRepository
from ..repository.search_user_repo import SearchUserRepository
from ..services.archive import ArchiveService
from ..services.eligibility import MonitorConfig, should_monitor
from ..services.formatting import (
    build_forward_text_from_parts,
    build_search_result_text,
    chunk_texts,
    strike_through,
)
from ..services.forwarding import ForwardingService
from ..services.inactivity import InactivityService
from ..services.search import DEFAULT_SEARCH_LIMIT, SearchService
from ..util.time import utcnow_iso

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
        processed: ProcessedRepository | None = None,
        search_access: SearchUserRepository | None = None,
    ) -> None:
        self.bot = bot
        self.config_repo = config_repo
        self.forwarding = forwarding
        self.inactivity = inactivity
        self.archive = archive
        self.search = search
        self.processed = processed if processed is not None else forwarding.processed
        self.search_access = search_access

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

    # --- Raw edit / delete events ----------------------------------------

    async def handle_edit(self, payload: Any) -> None:
        """Apply a raw message edit to the archive and forwarded copy.

        Never raises: failures are logged and swallowed.
        """

        try:
            await self._handle_edit(payload)
        except Exception:  # noqa: BLE001 - never stop the event loop
            logger.exception(
                "message_edit_error",
                extra={
                    "event": "on_raw_message_edit",
                    "guild_id": getattr(payload, "guild_id", None),
                    "channel_id": getattr(payload, "channel_id", None),
                    "message_id": getattr(payload, "message_id", None),
                },
            )

    async def _handle_edit(self, payload: Any) -> None:
        if self.archive is None:
            return

        data = getattr(payload, "data", None) or {}
        # Embed-only edits omit ``content``; the text is unchanged.
        if "content" not in data:
            return
        content = data.get("content")
        if content is None:
            return

        message_id = int(getattr(payload, "message_id"))
        edited_at = str(data.get("edited_at") or utcnow_iso())

        changed = await self.archive.update_content(message_id, str(content), edited_at)
        if not changed:
            return  # not an archived message → nothing to do

        row = await self.archive.get(message_id)
        if row is not None:
            await self._sync_forwarded_copy(row, deleted=False)

    async def handle_delete(self, payload: Any) -> None:
        """Apply a raw single-message delete. Never raises."""

        try:
            message_id = int(getattr(payload, "message_id"))
            await self._mark_deleted_and_sync([message_id])
        except Exception:  # noqa: BLE001 - never stop the event loop
            logger.exception(
                "message_delete_error",
                extra={
                    "event": "on_raw_message_delete",
                    "guild_id": getattr(payload, "guild_id", None),
                    "channel_id": getattr(payload, "channel_id", None),
                    "message_id": getattr(payload, "message_id", None),
                },
            )

    async def handle_bulk_delete(self, payload: Any) -> None:
        """Apply a raw bulk-message delete. Never raises."""

        try:
            raw_ids = getattr(payload, "message_ids", None) or []
            message_ids = [int(m) for m in raw_ids]
            await self._mark_deleted_and_sync(message_ids)
        except Exception:  # noqa: BLE001 - never stop the event loop
            logger.exception(
                "bulk_delete_error",
                extra={
                    "event": "on_raw_bulk_message_delete",
                    "guild_id": getattr(payload, "guild_id", None),
                    "channel_id": getattr(payload, "channel_id", None),
                },
            )

    async def _mark_deleted_and_sync(self, message_ids: list[int]) -> None:
        if self.archive is None or not message_ids:
            return

        deleted_at = utcnow_iso()
        await self.archive.mark_deleted_many(message_ids, deleted_at)
        for message_id in message_ids:
            row = await self.archive.get(message_id)
            if row is not None:
                await self._sync_forwarded_copy(row, deleted=True)

    async def _sync_forwarded_copy(self, row: Any, *, deleted: bool) -> None:
        """Edit or strike through the forwarded copy of ``row`` (best effort)."""

        if self.processed is None:
            return

        processed = await self.processed.get(row.message_id)
        if (
            processed is None
            or processed.forward_status != "sent"
            or processed.forwarded_message_id is None
        ):
            return  # never forwarded, or send failed → no copy to update

        config = await self.config_repo.get(row.guild_id)
        if config is None or config.destination_channel_id is None:
            return
        destination = self.bot.get_channel(config.destination_channel_id)
        if destination is None:
            logger.error(
                "destination_missing",
                extra={
                    "event": "forwarded_sync",
                    "guild_id": row.guild_id,
                    "channel_id": config.destination_channel_id,
                    "message_id": row.message_id,
                },
            )
            return

        try:
            forwarded = await destination.fetch_message(processed.forwarded_message_id)
        except Exception as exc:  # noqa: BLE001 - missing perms / cached only
            logger.warning(
                "forwarded_fetch_failed",
                extra={
                    "event": "forwarded_sync",
                    "guild_id": row.guild_id,
                    "message_id": row.message_id,
                    "forwarded_message_id": processed.forwarded_message_id,
                    "error": type(exc).__name__,
                },
            )
            return

        text = build_forward_text_from_parts(
            row.author_display_name, row.content, row.jump_url, config.max_length
        )
        if deleted:
            text = strike_through(text)

        try:
            await forwarded.edit(content=text)
        except Exception as exc:  # noqa: BLE001 - per-message isolation
            logger.warning(
                "forwarded_update_failed",
                extra={
                    "event": "forwarded_sync",
                    "guild_id": row.guild_id,
                    "message_id": row.message_id,
                    "forwarded_message_id": processed.forwarded_message_id,
                    "outcome": "deleted" if deleted else "edited",
                    "error": type(exc).__name__,
                },
            )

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

    async def _search_access_allows(self, message: Any, guild_id: int) -> bool:
        """Return whether the message author may search in ``guild_id``.

        The blocklist wins over the allowlist. When no access repository is
        wired (search access is not configured), every user is allowed.
        The bot's own messages are not searches by a user, so they are
        always allowed.
        """

        if self.search_access is None:
            return True

        author = getattr(message, "author", None)
        user_id = getattr(author, "id", None)
        if user_id is None:
            return True

        bot_user = getattr(self.bot, "user", None)
        if bot_user is not None and user_id == getattr(bot_user, "id", None):
            return True

        try:
            user_id = int(user_id)
        except (TypeError, ValueError):
            return True

        return await self.search_access.can_search(guild_id, user_id)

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

        # Search access control: only allowlisted users may search (unless the
        # allowlist is empty). The blocklist takes priority over the allowlist.
        if not await self._search_access_allows(message, guild_id):
            await channel.send(
                "You are not allowed to search the archive.",
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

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