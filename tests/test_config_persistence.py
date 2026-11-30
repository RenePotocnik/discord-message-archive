"""Configuration must survive a process restart (new DB connection)."""

from __future__ import annotations

from aggregator.db.connection import Database
from aggregator.db.migrations import MigrationRunner
from aggregator.repository.config_repo import ConfigRepository


async def test_config_persists(tmp_path) -> None:
    path = tmp_path / "persist.db"

    first = Database(path)
    await first.connect()
    await MigrationRunner(first).migrate()
    repo = ConfigRepository(first)
    await repo.set_destination(1, 555)
    await repo.add_included(1, 100)
    await repo.add_excluded(1, 200)
    await repo.set_max_length(1, 750)
    await first.close()

    second = Database(path)
    await second.connect()
    reopened = ConfigRepository(second)

    config = await reopened.get(1)
    assert config is not None
    assert config.destination_channel_id == 555
    assert config.max_length == 750
    assert await reopened.included_ids(1) == {100}
    assert await reopened.excluded_ids(1) == {200}

    await second.close()