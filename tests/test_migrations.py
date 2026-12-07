"""Tests for the migration runner."""

from __future__ import annotations

from aggregator.db.connection import Database
from aggregator.db.migrations import MigrationRunner
from aggregator.db.schema import latest_version
from aggregator.repository.config_repo import ConfigRepository


async def test_fresh_db_applies_all_migrations(db: Database) -> None:
    assert await MigrationRunner(db).current_version() == latest_version()

    for table in (
        "guild_config",
        "included_channels",
        "excluded_channels",
        "channel_activity",
        "processed_messages",
        "archived_messages",
        "archived_messages_fts",
        "search_allowed_users",
        "search_blocked_users",
    ):
        row = await db.fetchone(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        )
        assert row is not None, f"missing table {table}"


async def test_v2_columns_present(db: Database) -> None:
    columns = {
        row[1]
        for row in await db.fetchall("PRAGMA table_info(guild_config)")
    }
    assert "mode" in columns
    assert "inactivity_minutes" in columns
    # The hours column is removed by V3.
    assert "inactivity_hours" not in columns


async def test_v1_db_upgrades_to_head(tmp_path) -> None:
    path = tmp_path / "upgrade.db"

    # Build a database at V1 only.
    from aggregator.db import migrations as migrations_mod

    original = dict(migrations_mod.MIGRATIONS)
    migrations_mod.MIGRATIONS = {1: original[1]}
    try:
        first = Database(path)
        await first.connect()
        await MigrationRunner(first).migrate()
        assert await MigrationRunner(first).current_version() == 1
        await first.execute(
            "INSERT INTO guild_config "
            "(guild_id, destination_channel_id, created_at, updated_at) "
            "VALUES (1, 555, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"
        )
        await first.close()
    finally:
        migrations_mod.MIGRATIONS = original

    # Reopen with the full registry: V2+V3 apply without data loss.
    second = Database(path)
    await second.connect()
    runner = MigrationRunner(second)
    assert await runner.migrate() == latest_version()
    config = await ConfigRepository(second).get(1)
    assert config is not None
    assert config.destination_channel_id == 555
    assert config.mode == "full"
    assert config.inactivity_minutes == 120
    assert config.max_length == 1000
    await second.close()


async def test_v6_indexes_preexisting_archived_rows(tmp_path) -> None:
    from aggregator.db import migrations as migrations_mod

    path = tmp_path / "v5.db"
    original = dict(migrations_mod.MIGRATIONS)
    migrations_mod.MIGRATIONS = {v: original[v] for v in range(1, 6)}
    try:
        first = Database(path)
        await first.connect()
        await MigrationRunner(first).migrate()
        assert await MigrationRunner(first).current_version() == 5
        await first.execute(
            "INSERT INTO archived_messages (message_id, guild_id, channel_id, "
            "thread_id, author_id, author_username, author_display_name, content, "
            "created_at, edited_at, jump_url, attachments_json, embeds_json, "
            "stickers_json, message_type, archived_at, is_deleted, deleted_at) "
            "VALUES (1, 1, 100, NULL, 500, '', 'Alice', "
            "'set up a vm on ubuntu', '2026-01-01T00:00:00+00:00', NULL, "
            "'https://x/1', NULL, NULL, NULL, 0, "
            "'2026-01-01T00:00:00+00:00', 0, NULL)"
        )
        await first.close()
    finally:
        migrations_mod.MIGRATIONS = original

    # Upgrading to V6 builds the FTS index over the pre-existing row.
    second = Database(path)
    await second.connect()
    assert await MigrationRunner(second).migrate() == latest_version()
    row = await second.fetchone(
        "SELECT rowid FROM archived_messages_fts "
        "WHERE archived_messages_fts MATCH ?",
        ('"vm" AND "ubuntu"',),
    )
    assert row is not None
    await second.close()


async def test_rerun_is_noop(db: Database) -> None:
    runner = MigrationRunner(db)
    before = await runner.current_version()
    after = await runner.migrate()
    assert before == after == latest_version()


async def test_reopen_applies_nothing_new(tmp_path) -> None:
    path = tmp_path / "persist.db"

    first = Database(path)
    await first.connect()
    await MigrationRunner(first).migrate()
    await first.close()

    second = Database(path)
    await second.connect()
    runner = MigrationRunner(second)
    assert await runner.current_version() == latest_version()
    assert await runner.migrate() == latest_version()
    await second.close()