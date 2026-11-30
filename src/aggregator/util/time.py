"""Timestamp helpers.

All persisted timestamps are ISO-8601 UTC strings so they sort lexically.
"""

from __future__ import annotations

from datetime import datetime, timezone


def utcnow_iso() -> str:
    """Return the current UTC time as an ISO-8601 string."""

    return datetime.now(timezone.utc).isoformat()


def to_iso(value: datetime) -> str:
    """Normalize a datetime to an ISO-8601 UTC string."""

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()