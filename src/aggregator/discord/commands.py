"""``/aggregator`` command group (V1 configuration commands).

All commands are guild-only and require ``manage_guild`` (administrators
imply it). ``default_permissions`` is a hint; ``has_permissions`` enforces
at runtime.
"""

from __future__ import annotations

import logging
from typing import Any, Literal, Union

import discord
from discord import app_commands

from ..repository.config_repo import (
    MAX_MAX_LENGTH,
    MIN_INACTIVITY_MINUTES,
    MIN_MAX_LENGTH,
    ConfigRepository,
)
from ..repository.search_user_repo import SearchUserRepository
from ..services.eligibility import is_monitorable_type

logger = logging.getLogger(__name__)

# Command-facing mode values (hyphenated) mapped to their stored form.
MODE_TO_STORED = {
    "full": "full",
    "first-after-inactivity": "first_after_inactivity",
}
ModeChoice = Literal["full", "first-after-inactivity"]

# Channel types accepted by include/exclude options. Non-monitorable types
# (voice/stage/category) are rejected at runtime with a friendly message.
ChannelT = Union[
    discord.TextChannel,
    discord.ForumChannel,
    discord.Thread,
    discord.VoiceChannel,
    discord.StageChannel,
    discord.CategoryChannel,
]

_MANAGE = app_commands.checks.has_permissions(manage_guild=True)
_GUILD_ONLY = app_commands.guild_only()
_DEFAULT_PERMS = app_commands.default_permissions(manage_guild=True)


def _extract_user_id(user: object) -> int | None:
    """Return the id of a discord user/member-like object, or None."""

    if user is None:
        return None
    user_id = getattr(user, "id", None)
    if user_id is None:
        return None
    try:
        return int(user_id)
    except (TypeError, ValueError):
        return None


def _channel_label(channel: object) -> str:
    channel_id = getattr(channel, "id", "?")
    name = getattr(channel, "name", None) or getattr(channel, "parent", None)
    return f"#{getattr(name, 'name', name) or channel_id} ({channel_id})"


class AggregatorGroup(app_commands.Group):
    """Stateful command group bound to the config and search-user repos."""

    def __init__(
        self,
        config_repo: ConfigRepository,
        search_user_repo: SearchUserRepository | None = None,
    ) -> None:
        super().__init__(
            name="aggregator",
            description="Configure cross-channel message aggregation.",
        )
        self.config_repo = config_repo
        self.search_user_repo = search_user_repo

    @app_commands.command(name="status", description="Show aggregation settings.")
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def status(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return

        config = await self.config_repo.get(guild_id)
        search_lines = await self._search_list_summary(guild_id)
        if config is None or config.destination_channel_id is None:
            await interaction.response.send_message(
                "Aggregation is not configured. Set a destination with "
                "`/aggregator destination`.\n" + search_lines,
                ephemeral=True,
            )
            return

        included = await self.config_repo.included_ids(guild_id)
        excluded = await self.config_repo.excluded_ids(guild_id)
        include_text = (
            "all eligible channels" if not included else f"{len(included)} channel(s)"
        )
        await interaction.response.send_message(
            f"Destination: <#{config.destination_channel_id}>\n"
            f"Mode: {config.mode}\n"
            f"Inactivity minutes: {config.inactivity_minutes}\n"
            f"Max message length: {config.max_length}\n"
            f"Archive: {'enabled' if config.archive_enabled else 'disabled'}\n"
            f"Included: {include_text}\n"
            f"Excluded: {len(excluded)} channel(s)"
            f"\n{search_lines}",
            ephemeral=True,
        )

    async def _search_list_summary(self, guild_id: int) -> str:
        """Describe the search allowlist/blocklist; "unconfigured" if absent."""

        if self.search_user_repo is None:
            return "Search allowlist: unconfigured\nSearch blocklist: unconfigured"
        allowed = await self.search_user_repo.allowed_ids(guild_id)
        blocked = await self.search_user_repo.blocked_ids(guild_id)
        allow_text = "all users" if not allowed else f"{len(allowed)} user(s)"
        block_text = "none" if not blocked else f"{len(blocked)} user(s)"
        return f"Search allowlist: {allow_text}\nSearch blocklist: {block_text}"

    @app_commands.command(
        name="channels",
        description="Show all channels in the include and exclude lists.",
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def channels(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return

        included = await self.config_repo.included_ids(guild_id)
        excluded = await self.config_repo.excluded_ids(guild_id)

        client = getattr(interaction, "client", None)

        def _label(channel_id: int) -> str:
            channel = client.get_channel(channel_id) if client is not None else None
            if channel is not None:
                return _channel_label(channel)
            return f"<#{channel_id}> ({channel_id})"

        def _section(title: str, ids: set[int]) -> str:
            if not ids:
                return f"{title}: none"
            lines = "\n".join(f"- {_label(cid)}" for cid in sorted(ids))
            return f"{title} ({len(ids)}):\n{lines}"

        await interaction.response.send_message(
            f"{_section('Included channels', included)}\n"
            f"{_section('Excluded channels', excluded)}",
            ephemeral=True,
        )

    @app_commands.command(
        name="set-mode", description="Set how messages are forwarded."
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def set_mode(
        self,
        interaction: discord.Interaction,
        mode: ModeChoice,
    ) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return

        stored = MODE_TO_STORED[mode]
        await self.config_repo.set_mode(guild_id, stored)
        logger.info(
            "config_change",
            extra={
                "event": "config",
                "guild_id": guild_id,
                "field": "mode",
            },
        )
        await interaction.response.send_message(
            f"Forwarding mode set to `{stored}`.",
            ephemeral=True,
        )

    @app_commands.command(
        name="set-quiet-minutes",
        description="Set the inactivity window in minutes before a message is forwarded.",
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def set_quiet_minutes(
        self,
        interaction: discord.Interaction,
        minutes: int,
    ) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return

        if minutes < MIN_INACTIVITY_MINUTES:
            await interaction.response.send_message(
                f"Inactivity minutes must be at least "
                f"{MIN_INACTIVITY_MINUTES}.",
                ephemeral=True,
            )
            return

        await self.config_repo.set_inactivity_minutes(guild_id, minutes)
        logger.info(
            "config_change",
            extra={
                "event": "config",
                "guild_id": guild_id,
                "field": "inactivity_minutes",
            },
        )
        await interaction.response.send_message(
            f"Inactivity window set to {minutes} minute(s).",
            ephemeral=True,
        )

    @app_commands.command(
        name="set-max-length",
        description="Set the maximum length of forwarded message content.",
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def set_max_length(
        self,
        interaction: discord.Interaction,
        length: int,
    ) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return

        if not (MIN_MAX_LENGTH <= length <= MAX_MAX_LENGTH):
            await interaction.response.send_message(
                f"Max message length must be between "
                f"{MIN_MAX_LENGTH} and {MAX_MAX_LENGTH}.",
                ephemeral=True,
            )
            return

        await self.config_repo.set_max_length(guild_id, length)
        logger.info(
            "config_change",
            extra={
                "event": "config",
                "guild_id": guild_id,
                "field": "max_length",
            },
        )
        await interaction.response.send_message(
            f"Max message length set to {length} character(s).",
            ephemeral=True,
        )

    @app_commands.command(
        name="archive-enable",
        description="Enable local archiving of every eligible message.",
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def archive_enable(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return
        await self.config_repo.set_archive_enabled(guild_id, True)
        logger.info(
            "config_change",
            extra={
                "event": "config",
                "guild_id": guild_id,
                "field": "archive_enabled",
            },
        )
        await interaction.response.send_message(
            "Local archiving enabled. New eligible messages are stored "
            "locally; use `python -m aggregator backup` to snapshot them.",
            ephemeral=True,
        )

    @app_commands.command(
        name="archive-disable",
        description="Stop archiving new messages locally.",
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def archive_disable(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return
        await self.config_repo.set_archive_enabled(guild_id, False)
        logger.info(
            "config_change",
            extra={
                "event": "config",
                "guild_id": guild_id,
                "field": "archive_enabled",
            },
        )
        await interaction.response.send_message(
            "Local archiving disabled. Already archived messages are kept.",
            ephemeral=True,
        )

    @app_commands.command(
        name="destination", description="Set the destination channel."
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def destination(
        self, interaction: discord.Interaction, channel: discord.TextChannel
    ) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return
        await self.config_repo.set_destination(guild_id, channel.id)
        logger.info(
            "config_change",
            extra={
                "event": "config",
                "guild_id": guild_id,
                "field": "destination_channel_id",
            },
        )
        await interaction.response.send_message(
            f"Destination set to {channel.mention}.", ephemeral=True
        )

    @app_commands.command(
        name="include-add", description="Monitor only the given channel."
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def include_add(
        self, interaction: discord.Interaction, channel: ChannelT
    ) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return
        if not is_monitorable_type(channel):
            await interaction.response.send_message(
                f"{_channel_label(channel)} cannot carry messages and was not added.",
                ephemeral=True,
            )
            return
        await self.config_repo.add_included(guild_id, channel.id)
        await interaction.response.send_message(
            f"Added {_channel_label(channel)} to the include list.", ephemeral=True
        )

    @app_commands.command(
        name="include-remove", description="Stop restricting to the given channel."
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def include_remove(
        self, interaction: discord.Interaction, channel: ChannelT
    ) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return
        await self.config_repo.remove_included(guild_id, channel.id)
        await interaction.response.send_message(
            f"Removed {_channel_label(channel)} from the include list.", ephemeral=True
        )

    @app_commands.command(
        name="exclude-add", description="Never monitor the given channel."
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def exclude_add(
        self, interaction: discord.Interaction, channel: ChannelT
    ) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return
        await self.config_repo.add_excluded(guild_id, channel.id)
        await interaction.response.send_message(
            f"Added {_channel_label(channel)} to the exclude list.", ephemeral=True
        )

    @app_commands.command(
        name="exclude-remove", description="Stop excluding the given channel."
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def exclude_remove(
        self, interaction: discord.Interaction, channel: ChannelT
    ) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return
        await self.config_repo.remove_excluded(guild_id, channel.id)
        await interaction.response.send_message(
            f"Removed {_channel_label(channel)} from the exclude list.", ephemeral=True
        )

    # --- Search user allowlist / blocklist ---------------------------------

    @app_commands.command(
        name="search-allow-add",
        description="Allow the given user to search the archive.",
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def search_allow_add(
        self, interaction: discord.Interaction, user: discord.User
    ) -> None:
        await self._set_search_user(interaction, user, adding=True, blocked=False)

    @app_commands.command(
        name="search-allow-remove",
        description="Stop allowing the given user to search the archive.",
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def search_allow_remove(
        self, interaction: discord.Interaction, user: discord.User
    ) -> None:
        await self._set_search_user(interaction, user, adding=False, blocked=False)

    @app_commands.command(
        name="search-block-add",
        description="Block the given user from searching the archive.",
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def search_block_add(
        self, interaction: discord.Interaction, user: discord.User
    ) -> None:
        await self._set_search_user(interaction, user, adding=True, blocked=True)

    @app_commands.command(
        name="search-block-remove",
        description="Stop blocking the given user from searching the archive.",
    )
    @_GUILD_ONLY
    @_DEFAULT_PERMS
    @_MANAGE
    async def search_block_remove(
        self, interaction: discord.Interaction, user: discord.User
    ) -> None:
        await self._set_search_user(interaction, user, adding=False, blocked=True)

    async def _set_search_user(
        self,
        interaction: discord.Interaction,
        user: Any,
        *,
        adding: bool,
        blocked: bool,
    ) -> None:
        """Shared implementation for the search allow/block add/remove commands."""

        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message(
                "This command can only be used in a server.",
                ephemeral=True,
            )
            return

        if self.search_user_repo is None:
            await interaction.response.send_message(
                "Search user lists are not available.",
                ephemeral=True,
            )
            return

        user_id = _extract_user_id(user)
        if user_id is None:
            await interaction.response.send_message(
                "A user is required.",
                ephemeral=True,
            )
            return

        if blocked:
            members = await self.search_user_repo.blocked_ids(guild_id)
            list_name = "blocklist"
        else:
            members = await self.search_user_repo.allowed_ids(guild_id)
            list_name = "allowlist"
        is_member = user_id in members

        if not adding:
            if not is_member:
                await interaction.response.send_message(
                    f"User {user_id} is not in the search {list_name}.",
                    ephemeral=True,
                )
                return
            if blocked:
                await self.search_user_repo.remove_blocked(guild_id, user_id)
            else:
                await self.search_user_repo.remove_allowed(guild_id, user_id)
            await interaction.response.send_message(
                f"Removed user {user_id} from the search {list_name}.",
                ephemeral=True,
            )
            return

        if is_member:
            await interaction.response.send_message(
                f"User {user_id} is already in the search {list_name}.",
                ephemeral=True,
            )
            return

        if blocked:
            await self.search_user_repo.add_blocked(guild_id, user_id)
            await interaction.response.send_message(
                f"Blocked user {user_id} from searching the archive.",
                ephemeral=True,
            )
        else:
            await self.search_user_repo.add_allowed(guild_id, user_id)
            await interaction.response.send_message(
                f"Allowed user {user_id} to search the archive.",
                ephemeral=True,
            )
