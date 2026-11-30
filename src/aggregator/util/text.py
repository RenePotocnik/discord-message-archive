"""Text helpers: filename sanitizing and truncation."""

from __future__ import annotations

import re

_UNSAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(name: str, max_len: int = 200) -> str:
    """Return a filesystem-safe filename derived from ``name``."""

    cleaned = _UNSAFE_FILENAME.sub("_", name or "").strip("._")
    if not cleaned:
        cleaned = "file"
    return cleaned[:max_len]


def truncate(text: str, limit: int) -> str:
    """Return at most ``limit`` characters of ``text``."""

    if limit < 0:
        limit = 0
    return text[:limit]