"""Shared pytest fixtures: temp database, repositories, and factories."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from aggregator.db.connection import Database
from aggregator.db.migrations import MigrationRunner
from aggregator.repository.activity_repo import ActivityRepository
from aggregator.repository.config_repo import ConfigRepository
from aggregator.repository.processed_repo import ProcessedRepository
from aggregator.services.forwarding import ForwardingService
from aggregator.services.inactivity import InactivityService

from fakes import (
    TEXT,
    FakeAuthor,
    FakeChannel,
    FakeGuild,
    FakeMember,
    FakeMessage,
    FakePermissions,
)


@pytest_asyncio.fixture
async def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "test.db")
    await database.connect()
    await MigrationRunner(database).migrate()
    yield database
    await database.close()


@pytest_asyncio.fixture
async def config_repo(db: Database) -> ConfigRepository:
    return ConfigRepository(db)


@pytest_asyncio.fixture
async def processed_repo(db: Database) -> ProcessedRepository:
    return ProcessedRepository(db)


@pytest_asyncio.fixture
async def activity_repo(db: Database) -> ActivityRepository:
    return ActivityRepository(db)


@pytest_asyncio.fixture
async def inactivity(
    db: Database, activity_repo: ActivityRepository
) -> InactivityService:
    return InactivityService(db, activity_repo)


@pytest_asyncio.fixture
async def forwarding(processed_repo: ProcessedRepository) -> ForwardingService:
    return ForwardingService(processed_repo)


@pytest.fixture
def make_channel():
    def _make(
        channel_id: int = 100,
        type_: Any = TEXT,
        name: str = "general",
        parent: FakeChannel | None = None,
        perms: FakePermissions | None = None,
    ) -> FakeChannel:
        return FakeChannel(
            id=channel_id,
            type=type_,
            name=name,
            parent=parent,
            perms=perms or FakePermissions(),
        )

    return _make


@pytest.fixture
def make_guild():
    def _make(guild_id: int = 1, me: FakeMember | None = None) -> FakeGuild:
        return FakeGuild(id=guild_id, me=me or FakeMember(id=999))

    return _make


@pytest.fixture
def make_message(make_guild):
    def _make(
        message_id: int = 1000,
        guild: FakeGuild | None = None,
        channel: FakeChannel | None = None,
        author: FakeAuthor | None = None,
        content: str = "hello",
        attachments: list[Any] | None = None,
        jump_url: str = "https://discord.com/channels/1/2/1000",
        type_: Any = None,
        webhook_id: int | None = None,
        created_at: Any = None,
    ) -> FakeMessage:
        import discord

        guild = guild or make_guild()
        channel = channel or FakeChannel(id=100, type=TEXT)
        author = author or FakeAuthor(id=500, display_name="Alice")
        return FakeMessage(
            id=message_id,
            guild=guild,
            channel=channel,
            author=author,
            content=content,
            attachments=attachments or [],
            jump_url=jump_url,
            type=type_ if type_ is not None else discord.MessageType.default,
            webhook_id=webhook_id,
            created_at=created_at,
        )

    return _make