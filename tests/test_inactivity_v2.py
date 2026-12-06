"""Tests for V2 inactivity mode (service, pipeline, and config)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from aggregator.db.connection import Database
from aggregator.db.migrations import MigrationRunner
from aggregator.discord.commands import AggregatorGroup
from aggregator.discord.events import MessageEventHandler
from aggregator.repository.activity_repo import ActivityRepository
from aggregator.repository.config_repo import (
    ConfigValidationError,
    ConfigRepository,
    validate_inactivity_minutes,
    validate_mode,
)
from aggregator.services.inactivity import InactivityService

from fakes import TEXT, FakeBot, FakeChannel, FakeMember, RecordingDestination

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
WINDOW = 120  # default quiet window in minutes (2 hours)


def _at(offset_hours: float) -> datetime:
    return T0 + timedelta(hours=offset_hours)


# --- Service-level decision logic -----------------------------------------


async def test_first_forwarded(inactivity, make_message) -> None:
    message = make_message(message_id=1, created_at=T0)

    assert await inactivity.decide_and_touch(1, 100, message, WINDOW) is True

    row = await inactivity.activity.get(1, 100)
    assert row is not None
    assert row.last_message_id == 1


async def test_within_window_suppressed(inactivity, make_message) -> None:
    first = make_message(message_id=1, created_at=T0)
    second = make_message(message_id=2, created_at=_at(1))

    assert await inactivity.decide_and_touch(1, 100, first, WINDOW) is True
    assert await inactivity.decide_and_touch(1, 100, second, WINDOW) is False


async def test_after_window_forwarded(inactivity, make_message) -> None:
    first = make_message(message_id=1, created_at=T0)
    later = make_message(message_id=2, created_at=_at(3))

    assert await inactivity.decide_and_touch(1, 100, first, WINDOW) is True
    assert await inactivity.decide_and_touch(1, 100, later, WINDOW) is True


async def test_fifteen_minute_window(inactivity, make_message) -> None:
    # A 15-minute window suppresses a message 10 minutes later, but forwards
    # one 20 minutes later (independent channels so timers don't interfere).
    a1 = make_message(message_id=1, created_at=T0, channel=FakeChannel(id=100, type=TEXT))
    a2 = make_message(message_id=2, created_at=_at(10 / 60), channel=FakeChannel(id=100, type=TEXT))
    b1 = make_message(message_id=3, created_at=T0, channel=FakeChannel(id=200, type=TEXT))
    b2 = make_message(message_id=4, created_at=_at(20 / 60), channel=FakeChannel(id=200, type=TEXT))

    assert await inactivity.decide_and_touch(1, 100, a1, 15) is True
    assert await inactivity.decide_and_touch(1, 100, a2, 15) is False
    assert await inactivity.decide_and_touch(1, 200, b1, 15) is True
    assert await inactivity.decide_and_touch(1, 200, b2, 15) is True


async def test_per_channel_isolation(inactivity, make_message) -> None:
    a = make_message(message_id=1, created_at=T0, channel=FakeChannel(id=100, type=TEXT))
    b = make_message(message_id=2, created_at=_at(1), channel=FakeChannel(id=200, type=TEXT))

    assert await inactivity.decide_and_touch(1, 100, a, WINDOW) is True
    # A different channel has no prior activity, so it forwards immediately.
    assert await inactivity.decide_and_touch(1, 200, b, WINDOW) is True


async def test_suppressed_resets_timer(inactivity, make_message) -> None:
    first = make_message(message_id=1, created_at=T0)
    suppressed = make_message(message_id=2, created_at=_at(1))
    # 2.5h after T0 would qualify, but the suppressed message at T0+1h reset
    # the timer, so only 1.5h has elapsed -> still suppressed.
    third = make_message(message_id=3, created_at=_at(2.5))

    assert await inactivity.decide_and_touch(1, 100, first, WINDOW) is True
    assert await inactivity.decide_and_touch(1, 100, suppressed, WINDOW) is False
    assert await inactivity.decide_and_touch(1, 100, third, WINDOW) is False


async def test_burst_single_forward(inactivity, make_message) -> None:
    messages = [
        make_message(message_id=i, created_at=T0) for i in range(1, 6)
    ]

    results = [
        await inactivity.decide_and_touch(1, 100, m, WINDOW) for m in messages
    ]

    assert results == [True, False, False, False, False]


async def test_activity_persists(tmp_path, make_message) -> None:
    path = tmp_path / "persist.db"

    first = Database(path)
    await first.connect()
    await MigrationRunner(first).migrate()
    svc = InactivityService(first, ActivityRepository(first))
    message = make_message(message_id=1, created_at=T0)
    assert await svc.decide_and_touch(1, 100, message, WINDOW) is True
    await first.close()

    second = Database(path)
    await second.connect()
    svc2 = InactivityService(second, ActivityRepository(second))
    # 1h later: suppressed only if the prior activity was persisted.
    later = make_message(message_id=2, created_at=_at(1))
    assert await svc2.decide_and_touch(1, 100, later, WINDOW) is False
    await second.close()


# --- Pipeline integration --------------------------------------------------


async def _handler(config_repo, forwarding, bot, inactivity):
    return MessageEventHandler(bot, config_repo, forwarding, inactivity)


async def test_pipeline_change_minutes_effective(
    config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    guild = make_guild()
    destination = RecordingDestination()
    destination.id = 777
    bot = FakeBot(user=FakeMember(id=999))
    bot.channels[777] = destination

    await config_repo.set_destination(guild.id, 777)
    await config_repo.set_mode(guild.id, "first_after_inactivity")
    await config_repo.set_inactivity_minutes(guild.id, 120)

    handler = await _handler(config_repo, forwarding, bot, inactivity)

    first = make_message(
        message_id=1, guild=guild, channel=FakeChannel(id=100, type=TEXT), created_at=T0
    )
    await handler.on_message(first)
    assert len(destination.sent) == 1

    # 90 minutes later with a 120-minute window -> suppressed.
    suppressed = make_message(
        message_id=2, guild=guild, channel=FakeChannel(id=100, type=TEXT), created_at=_at(1.5)
    )
    await handler.on_message(suppressed)
    assert len(destination.sent) == 1

    # Lower the window to 60 minutes; a message 90 minutes after the last
    # activity now qualifies and is forwarded.
    await config_repo.set_inactivity_minutes(guild.id, 60)
    qualified = make_message(
        message_id=3, guild=guild, channel=FakeChannel(id=100, type=TEXT), created_at=_at(3)
    )
    await handler.on_message(qualified)
    assert len(destination.sent) == 2


async def test_pipeline_full_mode_ignores_inactivity(
    config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    guild = make_guild()
    destination = RecordingDestination()
    destination.id = 777
    bot = FakeBot(user=FakeMember(id=999))
    bot.channels[777] = destination

    await config_repo.set_destination(guild.id, 777)
    handler = await _handler(config_repo, forwarding, bot, inactivity)

    for i in (1, 2, 3):
        message = make_message(
            message_id=i,
            guild=guild,
            channel=FakeChannel(id=100, type=TEXT),
            created_at=T0,
        )
        await handler.on_message(message)

    # Default mode is "full": every message is forwarded.
    assert len(destination.sent) == 3


# --- Configuration commands & validation -----------------------------------


class FakeResponse:
    def __init__(self) -> None:
        self.messages: list[tuple[str, dict]] = []

    async def send_message(self, content: str, **kwargs) -> None:
        self.messages.append((content, kwargs))


class FakeInteraction:
    def __init__(self, guild_id: int | None = 1) -> None:
        self.guild_id = guild_id
        self.response = FakeResponse()


async def test_set_mode_command(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    command = next(c for c in group.commands if c.name == "set-mode")

    await command.callback(group, FakeInteraction(guild_id=1), "first-after-inactivity")

    config = await config_repo.get(1)
    assert config is not None
    assert config.mode == "first_after_inactivity"


async def test_set_quiet_minutes_command(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    command = next(c for c in group.commands if c.name == "set-quiet-minutes")

    await command.callback(group, FakeInteraction(guild_id=1), 30)

    config = await config_repo.get(1)
    assert config is not None
    assert config.inactivity_minutes == 30


async def test_set_quiet_minutes_rejects_out_of_range(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    command = next(c for c in group.commands if c.name == "set-quiet-minutes")
    interaction = FakeInteraction(guild_id=1)

    await command.callback(group, interaction, 0)

    config = await config_repo.get(1)
    assert config is None or config.inactivity_minutes == 120
    assert "at least" in interaction.response.messages[-1][0]


async def test_status_reports_mode(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    status = next(c for c in group.commands if c.name == "status")
    await config_repo.set_destination(1, 555)
    await config_repo.set_mode(1, "first_after_inactivity")
    await config_repo.set_inactivity_minutes(1, 240)
    interaction = FakeInteraction(guild_id=1)

    await status.callback(group, interaction)

    content = interaction.response.messages[-1][0]
    assert "first_after_inactivity" in content
    assert "Inactivity minutes: 240" in content


@pytest.mark.parametrize("mode", ["full", "first_after_inactivity"])
def test_validate_mode_accepts(mode: str) -> None:
    assert validate_mode(mode) == mode


@pytest.mark.parametrize("mode", ["", "FULL", "quiet", "first-after-inactivity"])
def test_validate_mode_rejects(mode: str) -> None:
    with pytest.raises(ConfigValidationError):
        validate_mode(mode)


@pytest.mark.parametrize("minutes", [1, 15, 120, 43200, 100000])
def test_validate_minutes_accepts(minutes: int) -> None:
    assert validate_inactivity_minutes(minutes) == minutes


@pytest.mark.parametrize("minutes", [0, -1])
def test_validate_minutes_rejects(minutes: int) -> None:
    with pytest.raises(ConfigValidationError):
        validate_inactivity_minutes(minutes)