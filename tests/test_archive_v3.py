"""Tests for V3 local archiving (service, pipeline, dedup, enable/disable)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aggregator.discord.commands import AggregatorGroup
from aggregator.discord.events import MessageEventHandler
from aggregator.repository.archive_repo import ArchiveRepository
from aggregator.services.archive import ArchiveService

from fakes import TEXT, FakeBot, FakeChannel, FakeMember, RecordingDestination

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def _at(offset_hours: float) -> datetime:
    return T0 + timedelta(hours=offset_hours)


# --- Service-level archiving ----------------------------------------------


async def test_full_content_archived(db, make_message) -> None:
    repo = ArchiveRepository(db)
    service = ArchiveService(repo)
    content = "x" * 5000  # far beyond the forward truncation limit
    message = make_message(message_id=1, content=content)

    assert await service.archive(message) is True

    row = await repo.get(1)
    assert row is not None
    assert row.content == content  # stored untruncated


async def test_archive_metadata_stored(db, make_message, make_guild) -> None:
    guild = make_guild()
    repo = ArchiveRepository(db)
    service = ArchiveService(repo)
    message = make_message(
        message_id=1,
        guild=guild,
        channel=FakeChannel(id=100, type=TEXT, name="general"),
        content="hello",
        created_at=T0,
        jump_url="https://discord.com/channels/1/100/1",
    )

    assert await service.archive(message) is True

    row = await repo.get(1)
    assert row is not None
    assert row.guild_id == guild.id
    assert row.channel_id == 100
    assert row.thread_id is None
    assert row.author_id == 500
    assert row.author_display_name == "Alice"
    assert row.jump_url == "https://discord.com/channels/1/100/1"
    assert row.created_at.startswith("2026-01-01T12:00:00")
    assert row.archived_at  # non-empty ISO timestamp


async def test_duplicate_not_archived_twice(db, make_message) -> None:
    repo = ArchiveRepository(db)
    service = ArchiveService(repo)
    message = make_message(message_id=1)

    assert await service.archive(message) is True
    assert await service.archive(message) is False
    assert await repo.exists(1) is True


# --- Pipeline integration --------------------------------------------------


async def _handler(config_repo, forwarding, inactivity, archive, bot):
    return MessageEventHandler(bot, config_repo, forwarding, inactivity, archive)


async def _setup(config_repo, guild, destination_id=777):
    destination = RecordingDestination()
    destination.id = destination_id
    bot = FakeBot(user=FakeMember(id=999))
    bot.channels[destination_id] = destination
    await config_repo.set_destination(guild.id, destination_id)
    archive_repo = ArchiveRepository(config_repo.db)
    archive = ArchiveService(archive_repo)
    return bot, destination, archive_repo, archive


async def test_archive_disabled_by_default(
    config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    guild = make_guild()
    bot, destination, archive_repo, archive = await _setup(config_repo, guild)
    handler = await _handler(config_repo, forwarding, inactivity, archive, bot)
    message = make_message(guild=guild, channel=FakeChannel(id=100, type=TEXT))

    await handler.on_message(message)

    assert await archive_repo.exists(message.id) is False
    assert len(destination.sent) == 1  # forwarding unaffected


async def test_archive_enabled_archives_message(
    config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    guild = make_guild()
    bot, destination, archive_repo, archive = await _setup(config_repo, guild)
    await config_repo.set_archive_enabled(guild.id, True)
    handler = await _handler(config_repo, forwarding, inactivity, archive, bot)
    message = make_message(guild=guild, channel=FakeChannel(id=100, type=TEXT))

    await handler.on_message(message)

    assert await archive_repo.exists(message.id) is True
    assert len(destination.sent) == 1


async def test_suppressed_message_is_archived(
    config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    guild = make_guild()
    bot, destination, archive_repo, archive = await _setup(config_repo, guild)
    await config_repo.set_archive_enabled(guild.id, True)
    await config_repo.set_mode(guild.id, "first_after_inactivity")
    await config_repo.set_inactivity_minutes(guild.id, 120)
    handler = await _handler(config_repo, forwarding, inactivity, archive, bot)

    channel = FakeChannel(id=100, type=TEXT)
    first = make_message(message_id=1, guild=guild, channel=channel, created_at=T0)
    suppressed = make_message(
        message_id=2, guild=guild, channel=channel, created_at=_at(1)
    )

    await handler.on_message(first)
    await handler.on_message(suppressed)

    # Only the first message of the burst is forwarded...
    assert len(destination.sent) == 1
    # ...but both messages are archived for the local backup.
    assert await archive_repo.exists(1) is True
    assert await archive_repo.exists(2) is True


# --- Enable/disable commands ----------------------------------------------


class FakeResponse:
    def __init__(self) -> None:
        self.messages: list[tuple[str, dict]] = []

    async def send_message(self, content: str, **kwargs) -> None:
        self.messages.append((content, kwargs))


class FakeInteraction:
    def __init__(self, guild_id: int | None = 1) -> None:
        self.guild_id = guild_id
        self.response = FakeResponse()


async def test_archive_enable_disable_commands(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    enable = next(c for c in group.commands if c.name == "archive-enable")
    disable = next(c for c in group.commands if c.name == "archive-disable")

    await enable.callback(group, FakeInteraction(guild_id=1))
    config = await config_repo.get(1)
    assert config is not None
    assert config.archive_enabled is True

    await disable.callback(group, FakeInteraction(guild_id=1))
    config = await config_repo.get(1)
    assert config is not None
    assert config.archive_enabled is False


async def test_status_reports_archive_state(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    status = next(c for c in group.commands if c.name == "status")
    await config_repo.set_destination(1, 555)
    await config_repo.set_archive_enabled(1, True)
    interaction = FakeInteraction(guild_id=1)

    await status.callback(group, interaction)

    assert "Archive: enabled" in interaction.response.messages[-1][0]