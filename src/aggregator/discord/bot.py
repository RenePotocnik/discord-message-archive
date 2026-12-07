"""The Discord bot client and startup wiring."""

from __future__ import annotations

import logging

import discord
from discord.ext import commands

from ..config import AppConfig
from ..db.connection import Database
from ..db.migrations import MigrationRunner
from ..repository.activity_repo import ActivityRepository
from ..repository.archive_repo import ArchiveRepository
from ..repository.config_repo import ConfigRepository
from ..repository.processed_repo import ProcessedRepository
from ..repository.search_repo import SearchRepository
from ..repository.search_user_repo import SearchUserRepository
from ..services.archive import ArchiveService
from ..services.forwarding import ForwardingService
from ..services.inactivity import InactivityService
from ..services.search import SearchService
from .commands import AggregatorGroup
from .events import MessageEventHandler

logger = logging.getLogger(__name__)


class AggregatorBot(commands.Bot):
    """``discord.py`` bot that forwards eligible messages between channels."""

    def __init__(self, config: AppConfig) -> None:
        intents = discord.Intents.default()
        intents.message_content = True  # privileged: enable in the Dev Portal
        intents.members = False
        intents.presences = False

        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
        )

        self.config = config
        self.db = Database(config.database_path)
        self.config_repo: ConfigRepository | None = None
        self.processed_repo: ProcessedRepository | None = None
        self.activity_repo: ActivityRepository | None = None
        self.archive_repo: ArchiveRepository | None = None
        self.search_repo: SearchRepository | None = None
        self.search_user_repo: SearchUserRepository | None = None
        self.forwarding: ForwardingService | None = None
        self.inactivity: InactivityService | None = None
        self.archive: ArchiveService | None = None
        self.search: SearchService | None = None
        self.message_handler: MessageEventHandler | None = None
        self._commands_synced = False

    async def setup_hook(self) -> None:
        await self.db.connect()
        await MigrationRunner(self.db).migrate()

        self.config_repo = ConfigRepository(self.db)
        self.processed_repo = ProcessedRepository(self.db)
        self.activity_repo = ActivityRepository(self.db)
        self.archive_repo = ArchiveRepository(self.db)
        self.search_repo = SearchRepository(self.db)
        self.search_user_repo = SearchUserRepository(self.db)
        self.forwarding = ForwardingService(self.processed_repo)
        self.inactivity = InactivityService(self.db, self.activity_repo)
        self.archive = ArchiveService(self.archive_repo)
        self.search = SearchService(self.search_repo)

        events = MessageEventHandler(
            self,
            self.config_repo,
            self.forwarding,
            self.inactivity,
            self.archive,
            self.search,
            self.processed_repo,
            search_access=self.search_user_repo,
        )
        self.message_handler = events

        self.tree.add_command(
            AggregatorGroup(self.config_repo, self.search_user_repo)
        )
        logger.info("setup_complete", extra={"event": "startup"})

    async def sync_commands(self) -> None:
        """Register slash commands (idempotent across reconnects)."""

        if self._commands_synced:
            return
        if self.config.command_sync_scope == "guild":
            for guild in self.guilds:
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
            logger.info(
                "commands_synced",
                extra={"scope": "guild", "guilds": len(self.guilds)},
            )
        else:
            await self.tree.sync()
            logger.info("commands_synced", extra={"scope": "global"})
        self._commands_synced = True

    async def on_ready(self) -> None:
        await self.sync_commands()
        logger.info(
            "bot_ready",
            extra={
                "event": "gateway",
                "user_id": getattr(self.user, "id", None),
                "guilds": len(self.guilds),
            },
        )

    async def on_message(self, message: discord.Message) -> None:
        """Dispatch incoming messages.

        Every message goes through :meth:`MessageEventHandler.handle` (tag-based
        searches are handled there and return early; everything else is
        forwarded/archived). Messages that tag the bot are *not* handed to the
        prefix-command parser, so a query like ``@aggregator vm setup ubuntu``
        does not produce a spurious ``CommandNotFound``.
        """

        handler = self.message_handler
        mentioned = handler is not None and handler.is_bot_mentioned(message)
        if handler is not None:
            await handler.handle(message)
        if not mentioned:
            await super().on_message(message)

    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
        """Dispatch a raw message edit (archive + forwarded copy)."""

        if self.message_handler is not None:
            await self.message_handler.handle_edit(payload)

    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        """Dispatch a raw single-message delete."""

        if self.message_handler is not None:
            await self.message_handler.handle_delete(payload)

    async def on_raw_bulk_message_delete(
        self, payload: discord.RawBulkMessageDeleteEvent
    ) -> None:
        """Dispatch a raw bulk-message delete."""

        if self.message_handler is not None:
            await self.message_handler.handle_bulk_delete(payload)

    async def close(self) -> None:
        await super().close()
        await self.db.close()