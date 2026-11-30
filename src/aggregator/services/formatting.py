"""Forward-message text formatting (V1).

Produces an ordinary text message (never an embed) of at most 2000
characters. Message content keeps its original Markdown; only the author
name is escaped.

The content cap is configurable per guild via ``/aggregator set-max-length``.
"""

from __future__ import annotations

from typing import Any

import discord

from ..repository.config_repo import (
    DEFAULT_MAX_LENGTH,
    MAX_MAX_LENGTH,
    MIN_MAX_LENGTH,
)

DEFAULT_FORWARD_LIMIT = DEFAULT_MAX_LENGTH
MIN_LIMIT = MIN_MAX_LENGTH
MAX_LIMIT = MAX_MAX_LENGTH
MAX_MESSAGE_LEN = 2000


def clamp_limit(limit: int) -> int:
    """Clamp a content limit into the supported ``[100, 1900]`` range."""

    try:
        value = int(limit)
    except (TypeError, ValueError):
        value = DEFAULT_FORWARD_LIMIT
    return max(MIN_LIMIT, min(MAX_LIMIT, value))


def _attachment_line(attachments: list[Any]) -> str:
    parts = [f"[{a.filename}]({a.url})" for a in attachments[:3]]
    line = " ".join(parts)
    if len(attachments) > 3:
        line += f" (+{len(attachments) - 3} more)"
    return line


def build_forward_text(message: Any, limit: int = DEFAULT_FORWARD_LIMIT) -> str:
    """Build the text sent to the destination channel for ``message``.

    The content is truncated to ``limit`` characters; when truncation occurs
    an ellipsis (``...``) is appended. The ellipsis is *not* counted towards
    ``limit`` (it only ever gives way to Discord's hard 2000-char ceiling).
    """

    limit = clamp_limit(limit)
    author = discord.utils.escape_markdown(str(message.author.display_name))

    raw = getattr(message, "content", "") or ""
    truncated = len(raw) > limit
    body = raw[:limit].strip()
    attachments = list(getattr(message, "attachments", None) or [])
    if not body and attachments:
        body = _attachment_line(attachments)
        truncated = False  # the attachment line is not a content truncation

    ellipsis = "..." if truncated and body else ""
    if ellipsis:
        body += ellipsis

    text = f"**{author}**: {body}" if body else f"**{author}**:"
    link = f"{getattr(message, 'jump_url', '')} "
    result = link + text

    # Guarantee the Discord 2000-char ceiling; shrink the body first,
    # preserving a trailing ellipsis where possible.
    if len(result) > MAX_MESSAGE_LEN:
        overflow = len(result) - MAX_MESSAGE_LEN
        if body:
            keep = len(body) - overflow
            if ellipsis and keep >= len(ellipsis):
                body = body[: keep - len(ellipsis)].rstrip() + ellipsis
            else:
                body = body[: max(0, keep)].rstrip()
            text = f"**{author}**: {body}" if body else f"**{author}**:"
            result = link + text
        if len(result) > MAX_MESSAGE_LEN:
            result = result[:MAX_MESSAGE_LEN]

    return result