"""Environment-based application configuration.

Secrets and filesystem paths come from the environment only. Per-guild
behavior lives in SQLite (see the repository layer).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv

VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
VALID_SYNC_SCOPES = {"guild", "global"}

DEFAULT_DATABASE_PATH = "./data/aggregator.db"
DEFAULT_ATTACHMENTS_DIR = "./data/attachments"
DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_MAX_ATTACHMENT_MB = 50
DEFAULT_COMMAND_SYNC_SCOPE = "guild"


class ConfigError(Exception):
    """Raised when the environment configuration is invalid."""


@dataclass(frozen=True)
class AppConfig:
    """Validated application configuration."""

    discord_token: str
    database_path: Path
    attachments_dir: Path
    log_level: str
    max_attachment_mb: int
    command_sync_scope: str

    @property
    def max_attachment_bytes(self) -> int:
        return self.max_attachment_mb * 1024 * 1024


def _get(env: Mapping[str, str], name: str, default: str) -> str:
    value = env.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def _parse_positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = _get(env, name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc
    if value <= 0:
        raise ConfigError(f"{name} must be a positive integer, got {value}")
    return value


def load_paths(env: Mapping[str, str] | None = None) -> tuple[Path, Path]:
    """Return ``(database_path, attachments_dir)`` without requiring a token.

    Used by offline commands such as ``python -m aggregator backup`` that do
    not connect to Discord.
    """

    if env is None:
        load_dotenv()
        env = os.environ

    database_path = Path(_get(env, "DATABASE_PATH", DEFAULT_DATABASE_PATH))
    attachments_dir = Path(_get(env, "ATTACHMENTS_DIR", DEFAULT_ATTACHMENTS_DIR))
    return database_path, attachments_dir


def load_config(env: Mapping[str, str] | None = None) -> AppConfig:
    """Build an :class:`AppConfig` from environment variables.

    ``env`` defaults to :data:`os.environ`; tests may pass a plain dict.
    When ``env`` is omitted, a local ``.env`` file is loaded first (real
    environment variables still take precedence over ``.env`` values).
    """

    if env is None:
        load_dotenv()
        env = os.environ

    token = _get(env, "DISCORD_TOKEN", "")
    if not token:
        raise ConfigError("DISCORD_TOKEN is required")

    log_level = _get(env, "LOG_LEVEL", DEFAULT_LOG_LEVEL).upper()
    if log_level not in VALID_LOG_LEVELS:
        raise ConfigError(
            f"LOG_LEVEL must be one of {sorted(VALID_LOG_LEVELS)}, got {log_level!r}"
        )

    sync_scope = _get(env, "COMMAND_SYNC_SCOPE", DEFAULT_COMMAND_SYNC_SCOPE).lower()
    if sync_scope not in VALID_SYNC_SCOPES:
        raise ConfigError(
            "COMMAND_SYNC_SCOPE must be 'guild' or 'global', "
            f"got {sync_scope!r}"
        )

    max_attachment_mb = _parse_positive_int(
        env, "MAX_ATTACHMENT_MB", DEFAULT_MAX_ATTACHMENT_MB
    )

    database_path = Path(_get(env, "DATABASE_PATH", DEFAULT_DATABASE_PATH))
    attachments_dir = Path(_get(env, "ATTACHMENTS_DIR", DEFAULT_ATTACHMENTS_DIR))

    return AppConfig(
        discord_token=token,
        database_path=database_path,
        attachments_dir=attachments_dir,
        log_level=log_level,
        max_attachment_mb=max_attachment_mb,
        command_sync_scope=sync_scope,
    )