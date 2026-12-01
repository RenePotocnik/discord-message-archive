"""Minimal fakes for the discord.py surface the bot touches.

These let the pipeline, eligibility, formatting and forwarding logic be
tested without a live Discord connection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class FakePermissions:
    view_channel: bool = True
    read_message_history: bool = True
    send_messages: bool = True
    manage_guild: bool = True


@dataclass
class FakeMember:
    id: int
    display_name: str = "Bot"
    permissions: FakePermissions = field(default_factory=FakePermissions)


@dataclass
class FakeAuthor:
    id: int
    display_name: str
    bot: bool = False


@dataclass
class FakeAttachment:
    id: int
    filename: str
    url: str
    size: int = 0
    content_type: str | None = None


@dataclass(frozen=True)
class ChannelType:
    name: str


TEXT = ChannelType("text")
NEWS = ChannelType("news")
PUBLIC_THREAD = ChannelType("public_thread")
PRIVATE_THREAD = ChannelType("private_thread")
NEWS_THREAD = ChannelType("news_thread")
FORUM = ChannelType("forum")
VOICE = ChannelType("voice")
STAGE = ChannelType("stage_voice")
CATEGORY = ChannelType("category")


@dataclass
class FakeChannel:
    id: int
    type: ChannelType = TEXT
    name: str = "channel"
    parent: "FakeChannel | None" = None
    perms: FakePermissions = field(default_factory=FakePermissions)
    sent: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def permissions_for(self, member: Any) -> FakePermissions:
        return self.perms

    @property
    def mention(self) -> str:
        return f"<#{self.id}>"

    async def send(self, content: str, **kwargs: Any) -> None:
        self.sent.append((content, kwargs))


@dataclass
class FakeGuild:
    id: int
    me: FakeMember
    channels: dict[int, FakeChannel] = field(default_factory=dict)


@dataclass
class FakeMessage:
    id: int
    guild: FakeGuild | None
    channel: FakeChannel
    author: FakeAuthor
    content: str = ""
    attachments: list[FakeAttachment] = field(default_factory=list)
    jump_url: str = ""
    type: Any = None
    webhook_id: int | None = None
    created_at: Any = None


class RecordingDestination:
    """A fake channel that records ``send`` calls."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []

    async def send(self, content: str, **kwargs: Any) -> None:
        self.sent.append((content, kwargs))


class FailingDestination:
    """A fake channel whose ``send`` always raises."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error or RuntimeError("send failed")
        self.calls = 0

    async def send(self, content: str, **kwargs: Any) -> None:
        self.calls += 1
        raise self.error


class FakeBot:
    """A fake bot exposing the attributes the event handler uses."""

    def __init__(self, user: FakeMember | None = None) -> None:
        self.user = user
        self.channels: dict[int, Any] = {}

    def get_channel(self, channel_id: int) -> Any:
        return self.channels.get(channel_id)