"""Local backup of the archive database (V3).

Writes a transactionally consistent snapshot of the live SQLite database via
the ``VACUUM INTO`` command (available since SQLite 3.27; the bot already runs
a SQLite version that supports it):

    VACUUM INTO '<dir>/aggregator.db'

See https://sqlite.org/lang_vacuum.html. For a single-file CLI backup this is
the recommended default: one SQL statement through the existing database
wrapper, no extra dependency, and a consistent snapshot of a live database.

The snapshot file contains the archive tables (``archived_messages`` and
friends) together with the rest of the bot state, so it can be used both as a
bot database backup and as the "lost access to the server" export. The FTS
index (once added) lives inside the same database and is therefore covered
automatically.

Restore procedure: stop the bot, replace the database file (and the attachments
directory, once attachment downloads are implemented) with the snapshot, start
the bot again.
"""

from __future__ import annotations

import logging
from pathlib import Path

from .db.connection import Database

logger = logging.getLogger(__name__)

BACKUP_FILENAME = "aggregator.db"


def _sql_string_literal(value: str) -> str:
    """Quote a string for use inside a SQLite SQL literal."""

    return "'" + value.replace("'", "''") + "'"


async def create_backup(database: Database, out_dir: Path) -> Path:
    """Write a consistent snapshot of ``database`` into ``out_dir``.

    Returns the path of the snapshot file (``<out_dir>/aggregator.db``).
    """

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / BACKUP_FILENAME
    if target.exists():
        target.unlink()

    await database.execute(f"VACUUM INTO {_sql_string_literal(str(target))}")
    logger.info("backup_created", extra={"event": "backup", "path": str(target)})
    return target
