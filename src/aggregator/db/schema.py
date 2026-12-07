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

# V2: inactivity mode (forward only the first message after a quiet window).
# SQLite cannot add a CHECK constraint via ALTER TABLE, so ``mode`` and
# ``inactivity_hours`` are validated in the repository layer and by tests.
V2_MIGRATION = [
    """
    ALTER TABLE guild_config ADD COLUMN mode TEXT NOT NULL DEFAULT 'full';
    """,
    """
    ALTER TABLE guild_config ADD COLUMN inactivity_hours INTEGER NOT NULL DEFAULT 2;
    """,
]

# V3: switch the inactivity window from whole hours to minutes (granularity of
# 15 minutes) so short quiet windows are configurable.
V3_MIGRATION = [
    """
    ALTER TABLE guild_config ADD COLUMN inactivity_minutes INTEGER NOT NULL DEFAULT 120;
    """,
    """
    UPDATE guild_config SET inactivity_minutes = inactivity_hours * 60;
    """,
    """
    ALTER TABLE guild_config DROP COLUMN inactivity_hours;
    """,
]

# V4: per-guild cap on forwarded message content length (the body substring
# limit). Defaults to 1000, matching the historical forward limit.
V4_MIGRATION = [
    """
    ALTER TABLE guild_config ADD COLUMN max_length INTEGER NOT NULL DEFAULT 1000;
    """,
]

# V5: local archiving — opt-in archive flag plus the archived_messages table
# that persists the full, untruncated content of every eligible message (the
# local-backup payload).
V5_MIGRATION = [
    """
    ALTER TABLE guild_config ADD COLUMN archive_enabled INTEGER NOT NULL DEFAULT 0;
    """,
    """
    CREATE TABLE archived_messages (
        message_id          INTEGER PRIMARY KEY,
        guild_id            INTEGER NOT NULL,
        channel_id          INTEGER NOT NULL,
        thread_id           INTEGER,
        author_id           INTEGER NOT NULL,
        author_username     TEXT NOT NULL,
        author_display_name TEXT NOT NULL,
        content             TEXT NOT NULL,
        created_at          TEXT NOT NULL,
        edited_at           TEXT,
        jump_url            TEXT NOT NULL,
        attachments_json    TEXT,
        embeds_json         TEXT,
        stickers_json       TEXT,
        message_type        INTEGER,
        archived_at         TEXT NOT NULL,
        is_deleted          INTEGER NOT NULL DEFAULT 0,
        deleted_at          TEXT
    );
    """,
    """
    CREATE INDEX idx_archived_guild_channel
        ON archived_messages (guild_id, channel_id);
    """,
    """
    CREATE INDEX idx_archived_author
        ON archived_messages (guild_id, author_id);
    """,
]

# V6: full-text search index over the archived content (FTS5, shipped with
# SQLite >= 3.9, so no extra dependency is required). The virtual table is an
# *external content* table over ``archived_messages`` (indexed columns: message
# content and author display name; message_id / guild_id are UNINDEXED because
# they are storage keys, not searchable text). Incremental changes are kept in
# sync through the insert/update/delete triggers; a rebuild seeds the index for
# messages archived before this migration existed.
V6_MIGRATION = [
    """
    CREATE VIRTUAL TABLE archived_messages_fts USING fts5(
        content,
        author_display_name,
        message_id UNINDEXED,
        guild_id   UNINDEXED,
        content = 'archived_messages',
        content_rowid = 'message_id'
    );
    """,
    """
    CREATE TRIGGER archived_messages_fts_ai AFTER INSERT ON archived_messages
    BEGIN
        INSERT INTO archived_messages_fts(
            rowid, content, author_display_name, message_id, guild_id
        ) VALUES (
            new.message_id, new.content, new.author_display_name,
            new.message_id, new.guild_id
        );
    END;
    """,
    """
    CREATE TRIGGER archived_messages_fts_ad AFTER DELETE ON archived_messages
    BEGIN
        INSERT INTO archived_messages_fts(
            archived_messages_fts, rowid, content, author_display_name,
            message_id, guild_id
        ) VALUES (
            'delete', old.message_id, old.content, old.author_display_name,
            old.message_id, old.guild_id
        );
    END;
    """,
    """
    CREATE TRIGGER archived_messages_fts_au AFTER UPDATE ON archived_messages
    BEGIN
        INSERT INTO archived_messages_fts(
            archived_messages_fts, rowid, content, author_display_name,
            message_id, guild_id
        ) VALUES (
            'delete', old.message_id, old.content, old.author_display_name,
            old.message_id, old.guild_id
        );
        INSERT INTO archived_messages_fts(
            rowid, content, author_display_name, message_id, guild_id
        ) VALUES (
            new.message_id, new.content, new.author_display_name,
            new.message_id, new.guild_id
        );
    END;
    """,
    """
    INSERT INTO archived_messages_fts(archived_messages_fts) VALUES('rebuild');
    """,
]

# V7: track the destination message id of a forward, so later edits/deletes of
# the source message can be applied to the forwarded copy.
V7_MIGRATION = [
    """
    ALTER TABLE processed_messages ADD COLUMN forwarded_message_id INTEGER;
    """,
]

# V8: per-guild user allow/block lists that gate who may search the archive.
# The blocklist takes priority: a user in both lists is blocked. With an
# empty allowlist every user may search (the blocklist still applies).
V8_MIGRATION = [
    """
    CREATE TABLE search_allowed_users (
        guild_id INTEGER NOT NULL,
        user_id  INTEGER NOT NULL,
        added_at TEXT NOT NULL,
        PRIMARY KEY (guild_id, user_id)
    );
    """,
    """
    CREATE TABLE search_blocked_users (
        guild_id INTEGER NOT NULL,
        user_id  INTEGER NOT NULL,
        added_at TEXT NOT NULL,
        PRIMARY KEY (guild_id, user_id)
    );
    """,
]

# Ordered migration registry. Add new versions here as the schema evolves.
MIGRATIONS: dict[int, list[str]] = {
    1: V1_MIGRATION,
    2: V2_MIGRATION,
    3: V3_MIGRATION,
    4: V4_MIGRATION,
    5: V5_MIGRATION,
    6: V6_MIGRATION,
    7: V7_MIGRATION,
    8: V8_MIGRATION,
}


def latest_version() -> int:
    """Return the highest defined migration version."""

    return max(MIGRATIONS) if MIGRATIONS else 0