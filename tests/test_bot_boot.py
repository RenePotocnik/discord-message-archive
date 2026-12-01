"""Milestone 0 smoke tests: config + bot construction (no network)."""

from __future__ import annotations

import discord.ext.commands.bot as bot_mod

from aggregator.config import load_config
from aggregator.discord.bot import AggregatorBot


def test_bot_intents(tmp_path) -> None:
    config = load_config(
        {
            "DISCORD_TOKEN": "token",
            "DATABASE_PATH": str(tmp_path / "bot.db"),
        }
    )
    bot = AggregatorBot(config)

    assert bot.config is config
    assert bot.intents.message_content is True
    assert bot.intents.members is False
    assert bot.intents.presences is False
    assert bot.intents.guilds is True
    assert bot.intents.messages is True


class _FakeHandler:
    def __init__(self, mentioned: bool) -> None:
        self.mentioned = mentioned
        self.handled: list[object] = []

    def is_bot_mentioned(self, message: object) -> bool:
        return self.mentioned

    async def handle(self, message: object) -> None:
        self.handled.append(message)


async def test_on_message_skips_command_parsing_for_mentions(
    tmp_path, monkeypatch
) -> None:
    config = load_config(
        {"DISCORD_TOKEN": "token", "DATABASE_PATH": str(tmp_path / "bot.db")}
    )
    bot = AggregatorBot(config)
    handler = _FakeHandler(mentioned=True)
    bot.message_handler = handler

    super_calls = {"count": 0}

    async def fake_super_on_message(self, message):  # noqa: ANN001
        super_calls["count"] += 1

    monkeypatch.setattr(bot_mod.BotBase, "on_message", fake_super_on_message)

    message = object()
    await bot.on_message(message)

    # The tag message is handled by the pipeline and never reaches the
    # prefix-command parser (which would raise CommandNotFound).
    assert handler.handled == [message]
    assert super_calls["count"] == 0


async def test_on_message_runs_command_parsing_for_other_messages(
    tmp_path, monkeypatch
) -> None:
    config = load_config(
        {"DISCORD_TOKEN": "token", "DATABASE_PATH": str(tmp_path / "bot.db")}
    )
    bot = AggregatorBot(config)
    handler = _FakeHandler(mentioned=False)
    bot.message_handler = handler

    super_calls = {"count": 0}

    async def fake_super_on_message(self, message):  # noqa: ANN001
        super_calls["count"] += 1

    monkeypatch.setattr(bot_mod.BotBase, "on_message", fake_super_on_message)

    message = object()
    await bot.on_message(message)

    assert handler.handled == [message]
    assert super_calls["count"] == 1