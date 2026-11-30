"""Milestone 0 smoke tests: config + bot construction (no network)."""

from __future__ import annotations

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