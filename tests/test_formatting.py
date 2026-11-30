"""Tests for forward-text formatting."""

from __future__ import annotations

from aggregator.services.formatting import (
    MAX_MESSAGE_LEN,
    build_forward_text,
    clamp_limit,
)


def _message(content: str, author: str = "Alice", jump_url: str = "https://x/jump"):
    return type(
        "Msg",
        (),
        {
            "content": content,
            "author": type("Author", (), {"display_name": author})(),
            "jump_url": jump_url,
            "attachments": [],
        },
    )()


def test_format_exact() -> None:
    message = _message(
        "Hello **world**",
        jump_url="https://discord.com/channels/1/2/1000",
    )
    text = build_forward_text(message, limit=1000)
    assert text == (
        "**Alice**: Hello **world**\n-# https://discord.com/channels/1/2/1000"
    )


def test_author_markdown_escaped() -> None:
    message = _message("hi", author="*Alice*")
    text = build_forward_text(message, limit=100)
    assert text.startswith("**\\*Alice\\*")
    assert "*Alice*" not in text


def test_truncate_limit() -> None:
    long_text = "a" * 5000
    message = _message(long_text)
    text = build_forward_text(message, limit=100)
    assert len(text) <= MAX_MESSAGE_LEN
    assert len(text) < len(f"**Alice**: {long_text}\n-# https://x/jump")


def test_unicode_preserved() -> None:
    message = _message("héllo wörld 日本語 🚀", author="Ünïcode")
    text = build_forward_text(message, limit=1900)
    assert "héllo wörld 日本語 🚀" in text


def test_attachment_only() -> None:
    attachment = type(
        "Attachment",
        (),
        {"filename": "photo.png", "url": "https://cdn.example/photo.png"},
    )()
    message = _message("")
    message.attachments = [attachment] * 4
    text = build_forward_text(message, limit=100)
    assert "[photo.png](https://cdn.example/photo.png)" in text
    assert "+1 more" in text


def test_length_never_exceeds_discord_limit() -> None:
    message = _message(
        "x" * 3000,
        author="A Very Long Display Name",
    )
    text = build_forward_text(message, limit=1000)
    assert len(text) <= MAX_MESSAGE_LEN


def test_clamp_limit() -> None:
    assert clamp_limit(5) == 100
    assert clamp_limit(5000) == 1900
    assert clamp_limit(1000) == 1000