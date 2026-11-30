"""Forward-message text formatting (V1).

Produces an ordinary text message (never an embed) of at most 2000
characters. Message content keeps its original Markdown; only the author
name is escaped.
"""

from __future__ import annotations

from typing import Any

import discord

DEFAULT_FORWARD_LIMIT = 1000
MIN_LIMIT = 100
MAX_LIMIT = 1900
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
    """Build the text sent to the destination channel for ``message``."""

    limit = clamp_limit(limit)
    author = discord.utils.escape_markdown(str(message.author.display_name))

    body = (getattr(message, "content", "") or "")[:limit].strip()
    attachments = list(getattr(message, "attachments", None) or [])
    if not body and attachments:
        body = _attachment_line(attachments)

    text = f"**{author}**: {body}" if body else f"**{author}**:"
    link = f"\n-# {getattr(message, 'jump_url', '')}"
    result = text + link

    # Guarantee the Discord 2000-char ceiling; shrink the body first.
    if len(result) > MAX_MESSAGE_LEN:
        overflow = len(result) - MAX_MESSAGE_LEN
        if body:
            body = body[: max(0, len(body) - overflow)].rstrip()
            text = f"**{author}**: {body}" if body else f"**{author}**:"
            result = text + link
        if len(result) > MAX_MESSAGE_LEN:
            result = result[:MAX_MESSAGE_LEN]

    return result