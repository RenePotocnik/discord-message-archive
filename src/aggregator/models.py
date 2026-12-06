"""Row dataclasses returned by the repository layer."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GuildConfig:
    guild_id: int
    destination_channel_id: int | None
    created_at: str
    updated_at: str
    mode: str = "full"  # "full" | "first_after_inactivity"
    inactivity_minutes: int = 120
    max_length: int = 1000
    archive_enabled: bool = False


@dataclass(frozen=True)
class ArchivedMessage:
    """A persisted archive row (V3 local backup payload)."""

    message_id: int
    guild_id: int
    channel_id: int
    thread_id: int | None
    author_id: int
    author_username: str
    author_display_name: str
    content: str
    created_at: str
    edited_at: str | None
    jump_url: str
    attachments_json: str | None
    embeds_json: str | None
    stickers_json: str | None
    message_type: int | None
    archived_at: str
    is_deleted: int = 0
    deleted_at: str | None = None


@dataclass(frozen=True)
class ChannelActivity:
    guild_id: int
    channel_id: int
    last_message_id: int | None
    last_activity_at: str


@dataclass(frozen=True)
class ProcessedMessage:
    message_id: int
    guild_id: int
    channel_id: int
    first_seen_at: str
    forward_status: str
    forwarded_at: str | None
    forwarded_message_id: int | None = None