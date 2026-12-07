"""Tests for the V1 forwarding service and on_message pipeline."""

from __future__ import annotations

import discord

from aggregator.discord.events import MessageEventHandler

from fakes import (
    TEXT,
    FailingDestination,
    FakeAuthor,
    FakeBot,
    FakeChannel,
    FakeMember,
    RecordingDestination,
)


async def test_forward_sends_and_marks_sent(forwarding, make_message) -> None:
    message = make_message()
    destination = RecordingDestination()

    result = await forwarding.forward(message, destination)

    assert result.status == "sent"
    assert len(destination.sent) == 1
    content, kwargs = destination.sent[0]
    assert "Alice" in content
    mentions = kwargs["allowed_mentions"]
    assert isinstance(mentions, discord.AllowedMentions)
    assert mentions.everyone is False
    assert mentions.users is False
    assert mentions.roles is False

    row = await forwarding.processed.get(message.id)
    assert row is not None
    assert row.forward_status == "sent"
    assert row.forwarded_at is not None


async def test_forward_respects_max_len_override(forwarding, make_message) -> None:
    message = make_message(content="x" * 500)
    destination = RecordingDestination()

    await forwarding.forward(message, destination, max_len=100)

    content, _ = destination.sent[0]
    body = content.split("**Alice**: ", 1)[1]
    # 100 content chars plus the "..." ellipsis (not counted towards the limit).
    assert body == "x" * 100 + "..."


async def test_duplicate_is_skipped(forwarding, make_message) -> None:
    message = make_message()
    destination = RecordingDestination()

    first = await forwarding.forward(message, destination)
    second = await forwarding.forward(message, destination)

    assert first.status == "sent"
    assert second.status == "skipped"
    assert len(destination.sent) == 1


async def test_failure_marks_failed_and_does_not_retry(
    forwarding, make_message
) -> None:
    message = make_message()
    destination = FailingDestination()

    first = await forwarding.forward(message, destination)
    second = await forwarding.forward(message, destination)

    assert first.status == "failed"
    assert second.status == "skipped"
    assert destination.calls == 1

    row = await forwarding.processed.get(message.id)
    assert row is not None
    assert row.forward_status == "failed"


async def _handler(config_repo, forwarding, bot):
    from aggregator.repository.activity_repo import ActivityRepository
    from aggregator.services.inactivity import InactivityService

    inactivity = InactivityService(config_repo.db, ActivityRepository(config_repo.db))
    return MessageEventHandler(bot, config_repo, forwarding, inactivity)


async def _configure(config_repo, guild_id, destination):
    await config_repo.set_destination(guild_id, destination.id)


async def test_dm_is_ignored(config_repo, forwarding, make_message) -> None:
    message = make_message(guild=None)
    bot = FakeBot(user=FakeMember(id=999))
    handler = await _handler(config_repo, forwarding, bot)

    await handler.on_message(message)

    assert await forwarding.processed.exists(message.id) is False


async def test_self_message_is_ignored(
    config_repo, forwarding, make_message, make_guild
) -> None:
    guild = make_guild()
    bot = FakeBot(user=FakeMember(id=500))
    message = make_message(
        guild=guild,
        author=FakeAuthor(id=500, display_name="Bot"),
    )
    await _configure(config_repo, guild.id, _Dest(1))
    handler = await _handler(config_repo, forwarding, bot)

    await handler.on_message(message)

    assert await forwarding.processed.exists(message.id) is False


async def test_webhook_is_ignored(config_repo, forwarding, make_message) -> None:
    message = make_message(webhook_id=123)
    bot = FakeBot(user=FakeMember(id=999))
    handler = await _handler(config_repo, forwarding, bot)

    await handler.on_message(message)

    assert await forwarding.processed.exists(message.id) is False


async def test_other_bot_is_ignored(config_repo, forwarding, make_message) -> None:
    message = make_message(author=FakeAuthor(id=600, display_name="Other", bot=True))
    bot = FakeBot(user=FakeMember(id=999))
    handler = await _handler(config_repo, forwarding, bot)

    await handler.on_message(message)

    assert await forwarding.processed.exists(message.id) is False


async def test_system_message_type_is_ignored(
    config_repo, forwarding, make_message
) -> None:
    message = make_message(type_=discord.MessageType.new_member)
    bot = FakeBot(user=FakeMember(id=999))
    handler = await _handler(config_repo, forwarding, bot)

    await handler.on_message(message)

    assert await forwarding.processed.exists(message.id) is False


async def test_eligible_message_is_forwarded(
    config_repo, forwarding, make_message, make_guild
) -> None:
    guild = make_guild()
    destination = RecordingDestination()
    destination.id = 777
    bot = FakeBot(user=FakeMember(id=999))
    bot.channels[777] = destination
    message = make_message(guild=guild, channel=FakeChannel(id=100, type=TEXT))
    await _configure(config_repo, guild.id, _Dest(777))
    handler = await _handler(config_repo, forwarding, bot)

    await handler.on_message(message)

    assert len(destination.sent) == 1
    assert await forwarding.processed.exists(message.id) is True


async def test_missing_destination_is_safe(
    config_repo, forwarding, make_message, make_guild
) -> None:
    guild = make_guild()
    bot = FakeBot(user=FakeMember(id=999))  # no channels registered
    message = make_message(guild=guild)
    await _configure(config_repo, guild.id, _Dest(777))
    handler = await _handler(config_repo, forwarding, bot)

    await handler.on_message(message)  # must not raise

    assert await forwarding.processed.exists(message.id) is False


async def test_unconfigured_guild_is_ignored(
    config_repo, forwarding, make_message, make_guild
) -> None:
    guild = make_guild()
    bot = FakeBot(user=FakeMember(id=999))
    message = make_message(guild=guild)
    handler = await _handler(config_repo, forwarding, bot)

    await handler.on_message(message)

    assert await forwarding.processed.exists(message.id) is False


class _Dest:
    """Tiny stand-in carrying only an id for config purposes."""

    def __init__(self, channel_id: int) -> None:
        self.id = channel_id


async def test_forward_wraps_mention_markup_in_code(forwarding, make_message) -> None:
    message = make_message(content="hey <@123> there")
    destination = RecordingDestination()

    await forwarding.forward(message, destination)

    content, _ = destination.sent[0]
    assert "hey `<@123>` there" in content
