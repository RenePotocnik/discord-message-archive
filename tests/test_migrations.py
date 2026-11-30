"""Tests for the migration runner."""

from __future__ import annotations

from aggregator.db.connection import Database
from aggregator.db.migrations import MigrationRunner
from aggregator.db.schema import latest_version


async def test_fresh_db_applies_all_migrations(db: Database) -> None:
    assert await MigrationRunner(db).current_version() == latest_version()

    for table in (
        "guild_config",
        "included_channels",
        "excluded_channels",
        "channel_activity",
        "processed_messages",
    ):
        row = await db.fetchone(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        )
        assert row is not None, f"missing table {table}"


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