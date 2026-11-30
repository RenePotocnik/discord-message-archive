"""Channel eligibility decision (V1).

This is a pure function over duck-typed channel/config objects so it can be
unit-tested without Discord or a database. Real ``discord`` objects satisfy
the same surface (``id``, ``type``, ``parent``, ``permissions_for``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# discord.ChannelType names that represent threads.
THREAD_TYPES = frozenset({"public_thread", "private_thread", "news_thread"})
# Non-thread channel types that can carry messages.
TEXT_TYPES = frozenset({"text", "news"})


@dataclass(frozen=True)
class MonitorConfig:
    """Immutable snapshot of the per-guild monitoring rules."""

    destination_channel_id: int | None = None
    included: frozenset[int] = field(default_factory=frozenset)
    excluded: frozenset[int] = field(default_factory=frozenset)


def channel_type_name(channel: Any) -> str:
    """Return a lowercase channel type name (e.g. ``text``, ``public_thread``)."""

    channel_type = getattr(channel, "type", None)
    if channel_type is None:
        return ""
    name = getattr(channel_type, "name", None)
    if name is not None:
        return str(name)
    value = getattr(channel_type, "value", None)
    if value is not None:
        return str(value)
    return str(channel_type)


def is_monitorable_type(channel: Any) -> bool:
    """Return True for channel types that can carry monitorable messages."""

    return channel_type_name(channel) in (THREAD_TYPES | TEXT_TYPES)


def should_monitor(channel: Any, cfg: MonitorConfig, bot_member: Any) -> bool:
    """Return True iff ``channel`` should be monitored under ``cfg``.

    Precedence: destination exclusion > type > permissions > exclude >
    include.
    """

    channel_id = int(getattr(channel, "id"))

    # Without a bot member we cannot evaluate permissions.
    if bot_member is None:
        return False

    # 1. Never the destination, nor a thread under it.
    if cfg.destination_channel_id is not None:
        if channel_id == cfg.destination_channel_id:
            return False
        parent = getattr(channel, "parent", None)
        if (
            parent is not None
            and int(getattr(parent, "id")) == cfg.destination_channel_id
        ):
            return False

    # 2. Only monitorable types.
    type_name = channel_type_name(channel)
    is_thread = type_name in THREAD_TYPES
    if not is_thread and type_name not in TEXT_TYPES:
        return False

    # Resolve the config-bearing parent (threads inherit from their parent).
    if is_thread:
        parent = getattr(channel, "parent", None)
        parent_id = int(getattr(parent, "id")) if parent is not None else None
    else:
        parent = channel
        parent_id = channel_id

    # 3. The bot must be able to view the channel and read history.
    permissions = channel.permissions_for(bot_member)
    can_view = getattr(permissions, "view_channel", False)
    can_read = getattr(permissions, "read_message_history", False)
    if not (can_view and can_read):
        return False

    # 4. Exclude wins (the channel itself or its parent).
    if channel_id in cfg.excluded:
        return False
    if parent_id is not None and parent_id in cfg.excluded:
        return False

    # 5. A non-empty include list restricts monitoring.
    if cfg.included:
        key = parent_id if is_thread else channel_id
        if key not in cfg.included and channel_id not in cfg.included:
            return False

    return True