"""Tests for environment configuration loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from aggregator.config import ConfigError, load_config


def test_token_required() -> None:
    with pytest.raises(ConfigError):
        load_config({})


def test_defaults() -> None:
    config = load_config({"DISCORD_TOKEN": "token"})
    assert config.discord_token == "token"
    assert config.database_path == Path("./data/aggregator.db")
    assert config.attachments_dir == Path("./data/attachments")
    assert config.log_level == "INFO"
    assert config.max_attachment_mb == 50
    assert config.command_sync_scope == "guild"


def test_overrides() -> None:
    config = load_config(
        {
            "DISCORD_TOKEN": "token",
            "DATABASE_PATH": "/tmp/x.db",
            "ATTACHMENTS_DIR": "/tmp/att",
            "LOG_LEVEL": "debug",
            "MAX_ATTACHMENT_MB": "10",
            "COMMAND_SYNC_SCOPE": "GLOBAL",
        }
    )
    assert config.database_path == Path("/tmp/x.db")
    assert config.log_level == "DEBUG"
    assert config.max_attachment_mb == 10
    assert config.max_attachment_bytes == 10 * 1024 * 1024
    assert config.command_sync_scope == "global"


@pytest.mark.parametrize("level", ["TRACE", "VERBOSE"])
def test_invalid_log_level(level: str) -> None:
    with pytest.raises(ConfigError):
        load_config({"DISCORD_TOKEN": "token", "LOG_LEVEL": level})


def test_empty_log_level_uses_default() -> None:
    config = load_config({"DISCORD_TOKEN": "token", "LOG_LEVEL": ""})
    assert config.log_level == "INFO"


def test_invalid_sync_scope() -> None:
    with pytest.raises(ConfigError):
        load_config({"DISCORD_TOKEN": "token", "COMMAND_SYNC_SCOPE": "shard"})


def test_invalid_max_attachment() -> None:
    with pytest.raises(ConfigError):
        load_config({"DISCORD_TOKEN": "token", "MAX_ATTACHMENT_MB": "0"})
    with pytest.raises(ConfigError):
        load_config({"DISCORD_TOKEN": "token", "MAX_ATTACHMENT_MB": "abc"})