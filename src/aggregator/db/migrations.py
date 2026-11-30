"""Versioned migration runner.

On startup the runner reads the highest applied version, then applies each
pending migration inside its own transaction. A failed migration rolls back
and aborts startup (fail fast, no partial schema).
"""

from __future__ import annotations

import logging

from ..util.time import utcnow_iso
from .connection import Database
from .schema import MIGRATIONS, SCHEMA_MIGRATIONS_DDL

logger = logging.getLogger(__name__)


class MigrationRunner:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def current_version(self) -> int:
        row = await self.db.fetchone(
            "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
        )
        return int(row[0]) if row is not None else 0

    async def _ensure_table(self) -> None:
        await self.db.executescript(SCHEMA_MIGRATIONS_DDL)

    async def migrate(self) -> int:
        """Apply all pending migrations; return the resulting version."""

        await self._ensure_table()
        current = await self.current_version()

        for version in sorted(MIGRATIONS):
            if version <= current:
                continue
            statements = MIGRATIONS[version]
            async with self.db.immediate():
                for statement in statements:
                    await self.db.execute(statement)
                await self.db.execute(
                    "INSERT INTO schema_migrations (version, applied_at) "
                    "VALUES (?, ?)",
                    (version, utcnow_iso()),
                )
            logger.info("migration_applied", extra={"version": version})
            current = version

        if current == 0:
            logger.info("migration_noop", extra={"version": current})
        return current