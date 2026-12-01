"""Tests for the V3 local backup (VACUUM INTO snapshot + CLI)."""

from __future__ import annotations

from pathlib import Path

from aggregator.backup import create_backup
from aggregator.db.connection import Database
from aggregator.models import ArchivedMessage
from aggregator.repository.archive_repo import ArchiveRepository


def _sample_row(message_id: int = 1) -> ArchivedMessage:
    return ArchivedMessage(
        message_id=message_id,
        guild_id=1,
        channel_id=100,
        thread_id=None,
        author_id=500,
        author_username="",
        author_display_name="Alice",
        content="hello",
        created_at="2026-01-01T12:00:00+00:00",
        edited_at=None,
        jump_url="https://discord.com/channels/1/100/1",
        attachments_json=None,
        embeds_json=None,
        stickers_json=None,
        message_type=0,
        archived_at="2026-01-01T12:00:00+00:00",
    )


async def test_backup_writes_snapshot_with_archived_rows(tmp_path, db) -> None:
    repo = ArchiveRepository(db)
    assert await repo.insert_if_new(_sample_row()) is True

    target = await create_backup(db, tmp_path / "backup")

    assert target == tmp_path / "backup" / "aggregator.db"
    assert target.exists() and target.stat().st_size > 0

    # The snapshot is a valid, self-contained database with the archive rows.
    snapshot = Database(target)
    await snapshot.connect()
    try:
        row = await snapshot.fetchone(
            "SELECT content FROM archived_messages WHERE message_id = ?", (1,)
        )
        assert row is not None
        assert row[0] == "hello"
    finally:
        await snapshot.close()


async def test_backup_overwrites_previous_snapshot(tmp_path, db) -> None:
    out = tmp_path / "backup"
    first = await create_backup(db, out)
    second = await create_backup(db, out)

    assert first == second
    assert second.exists()


def test_backup_cli(tmp_path, monkeypatch) -> None:
    from aggregator.__main__ import main

    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "cli.db"))
    out = tmp_path / "out"

    assert main(["backup", "--out", str(out)]) == 0
    assert (out / "aggregator.db").exists()