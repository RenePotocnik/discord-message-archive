"""Gateway event handlers (V1: ``on_message`` forwarding pipeline)."""

from __future__ import annotations

import logging
from typing import Any

import discord

from ..repository.config_repo import ConfigRepository
from ..services.eligibility import MonitorConfig, should_monitor
from ..services.forwarding import ForwardingService
from ..services.inactivity import InactivityService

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
    """Applies the V1 filter pipeline, then forwards eligible messages."""

    def __init__(
        self,
        bot: Any,
        config_repo: ConfigRepository,
        forwarding: ForwardingService,
        inactivity: InactivityService,
    ) -> None:
        self.bot = bot
        self.config_repo = config_repo
        self.forwarding = forwarding
        self.inactivity = inactivity

    async def on_message(self, message: Any) -> None:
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

    async def _handle(self, message: Any) -> None:
        # 1. Ignore DMs.
        guild = getattr(message, "guild", None)
        if guild is None:
            return

        # 2. Ignore self (loop protection).
        bot_user = getattr(self.bot, "user", None)
        if bot_user is not None and getattr(message.author, "id", None) == bot_user.id:
            return

        # 3. Ignore webhooks (future opt-in).
        if getattr(message, "webhook_id", None) is not None:
            return

        # 4. Ignore other bots (future opt-in).
        if getattr(message.author, "bot", False):
            return

        # 5. Only forward ordinary message types.
        if getattr(message, "type", None) not in ALLOWED_MESSAGE_TYPES:
            return

        guild_id = int(guild.id)

        # 6. Channel must be eligible under the guild's current config.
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