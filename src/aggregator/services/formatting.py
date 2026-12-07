"""Forward-message text formatting (V1).

Produces an ordinary text message (never an embed) of at most 2000
characters. Message content keeps its original Markdown; only the author
name is escaped. Mention markup in the content (user, role and channel
references) is wrapped in code spans so it is displayed as literal text
instead of being rendered as a mention in the target channel.

The content cap is configurable per guild via ``/aggregator set-max-length``.
"""

from __future__ import annotations

import re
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

# Discord mention markup: user (`<@id>`, `<@!id>`), role (`<@&id>`)
# and channel (`<#id>`) references.
_MENTION_RE = re.compile(r"<@!?\d+>|<@[&]\d+>|<#[^>\s]*>")


def neutralize_mentions(content: str) -> str:
    """Wrap mention markup in code spans so it is not rendered as a mention.

    Message content is copied verbatim into forwarded text, and Discord
    clients render mention markup in a message as a mention even when the
    send uses ``allowed_mentions=none()`` (that only suppresses the pings).
    Surrounding the markup with backticks makes it display as literal text.
    """
    return _MENTION_RE.sub(lambda m: f"`{m.group(0)}`", content)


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


def _assemble(author: str, body: str, jump_url: str, ellipsis: str = "") -> str:
    """Assemble ``{link} **{author}**: {body}`` and clamp it to 2000 chars.

    ``ellipsis`` (if any) has already been appended to ``body``; when the text
    has to shrink, the ellipsis is preserved where possible.
    """

    text = f"**{author}**: {body}" if body else f"**{author}**:"
    link = f"{jump_url} "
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


def build_forward_text(message: Any, limit: int = DEFAULT_FORWARD_LIMIT) -> str:
    """Build the text sent to the destination channel for ``message``.

    The content is truncated to ``limit`` characters; when truncation occurs
    an ellipsis (``...``) is appended. The ellipsis is *not* counted towards
    ``limit`` (it only ever gives way to Discord's hard 2000-char ceiling).
    Mention markup in the content is wrapped in code spans (see
    :func:`neutralize_mentions`).
    """

    return build_forward_text_from_parts(
        getattr(getattr(message, "author", None), "display_name", "") or "",
        getattr(message, "content", "") or "",
        getattr(message, "jump_url", "") or "",
        limit,
        list(getattr(message, "attachments", None) or []),
    )


def build_forward_text_from_parts(
    author: str,
    content: str,
    jump_url: str,
    limit: int = DEFAULT_FORWARD_LIMIT,
    attachments: list[Any] | None = None,
) -> str:
    """Build forward text from explicit parts (used when re-rendering edits).

    Mirrors :func:`build_forward_text` exactly, but takes the raw author name,
    content, jump URL and attachments instead of a message object, so an edited
    or deleted message can be re-rendered from its archived row.
    Mention markup in the content is wrapped in code spans (see
    :func:`neutralize_mentions`).
    """

    limit = clamp_limit(limit)
    escaped_author = discord.utils.escape_markdown(str(author or ""))

    raw = neutralize_mentions(content or "")
    truncated = len(raw) > limit
    body = raw[:limit].strip()
    atts = list(attachments or [])
    if not body and atts:
        body = _attachment_line(atts)
        truncated = False  # the attachment line is not a content truncation

    ellipsis = "..." if truncated and body else ""
    if ellipsis:
        body += ellipsis

    return _assemble(escaped_author, body, str(jump_url or ""), ellipsis)


def strike_through(text: str, limit: int = MAX_MESSAGE_LEN) -> str:
    """Wrap ``text`` in Discord strikethrough, clamped to ``limit`` chars."""

    if len(text) + 4 <= limit:
        return f"~~{text}~~"
    keep = max(0, limit - 4)
    return f"~~{text[:keep]}~~"


def build_search_result_text(
    message: Any, limit: int = MAX_LIMIT
) -> str:
    """Build one search-result line: ``{link} **{user}**: {content}``.

    ``message`` is an archived-message row (anything exposing
    ``author_display_name``, ``content`` and ``jump_url``). The content is
    truncated to ``limit`` characters (default 1900, leaving headroom under
    Discord's 2000-char ceiling for the link and author prefix); when truncation
    occurs an ellipsis is appended. Mention markup in the content is wrapped
    in code spans (see :func:`neutralize_mentions`).
    """

    limit = clamp_limit(limit)
    author = discord.utils.escape_markdown(
        str(getattr(message, "author_display_name", "") or "")
    )

    raw = neutralize_mentions(str(getattr(message, "content", "") or ""))
    truncated = len(raw) > limit
    body = raw[:limit].strip()

    ellipsis = "..." if truncated and body else ""
    if ellipsis:
        body += ellipsis

    result = _assemble(author, body, str(getattr(message, "jump_url", "") or ""), ellipsis)

    if getattr(message, "is_deleted", 0):
        prefix = "`deleted` "
        if len(result) + len(prefix) > MAX_MESSAGE_LEN:
            result = result[: MAX_MESSAGE_LEN - len(prefix)]
        result = prefix + result

    return result


def chunk_texts(texts: list[str], limit: int = MAX_MESSAGE_LEN) -> list[str]:
    """Pack ``texts`` into as few messages as possible, each ≤ ``limit`` chars.

    Texts are separated by a blank line. A single text longer than ``limit`` is
    emitted on its own (callers are expected to keep individual texts within
    the limit).
    """

    chunks: list[str] = []
    current = ""
    for text in texts:
        candidate = f"{current}\n\n{text}" if current else text
        if len(candidate) <= limit or not current:
            current = candidate
        else:
            chunks.append(current)
            current = text
    if current:
        chunks.append(current)
    return chunks
