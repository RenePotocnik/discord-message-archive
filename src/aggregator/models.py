"""Row dataclasses returned by the repository layer."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GuildConfig:
    guild_id: int
    destination_channel_id: int | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ProcessedMessage:
    message_id: int
    guild_id: int
    channel_id: int
    first_seen_at: str
    forward_status: str
    forwarded_at: str | None