"""SQL schema definitions, organized by migration version.

Each migration is an ordered list of statements applied inside a single
transaction. Never drop or recreate existing tables.
"""

from __future__ import annotations

# Bootstrap table that tracks applied migrations.
SCHEMA_MIGRATIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);
"""

# V1: core forwarding configuration, channel lists, activity and dedup.
V1_MIGRATION = [
    """
    CREATE TABLE guild_config (
        guild_id               INTEGER PRIMARY KEY,
        destination_channel_id INTEGER,
        created_at             TEXT NOT NULL,
        updated_at             TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE included_channels (
        guild_id   INTEGER NOT NULL,
        channel_id INTEGER NOT NULL,
        added_at   TEXT NOT NULL,
        PRIMARY KEY (guild_id, channel_id)
    );
    """,
    """
    CREATE TABLE excluded_channels (
        guild_id   INTEGER NOT NULL,
        channel_id INTEGER NOT NULL,
        added_at   TEXT NOT NULL,
        PRIMARY KEY (guild_id, channel_id)
    );
    """,
    """
    CREATE TABLE channel_activity (
        guild_id         INTEGER NOT NULL,
        channel_id       INTEGER NOT NULL,
        last_message_id  INTEGER,
        last_activity_at TEXT NOT NULL,
        PRIMARY KEY (guild_id, channel_id)
    );
    """,
    """
    CREATE TABLE processed_messages (
        message_id     INTEGER PRIMARY KEY,
        guild_id       INTEGER NOT NULL,
        channel_id     INTEGER NOT NULL,
        first_seen_at  TEXT NOT NULL,
        forward_status TEXT NOT NULL DEFAULT 'pending',
        forwarded_at   TEXT
    );
    """,
    """
    CREATE INDEX idx_processed_guild_channel
        ON processed_messages (guild_id, channel_id);
    """,
]

# Ordered migration registry. Add new versions here as the schema evolves.
MIGRATIONS: dict[int, list[str]] = {
    1: V1_MIGRATION,
}


def latest_version() -> int:
    """Return the highest defined migration version."""

    return max(MIGRATIONS) if MIGRATIONS else 0