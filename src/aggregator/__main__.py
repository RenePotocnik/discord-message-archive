"""Entry point: ``python -m aggregator``.

Subcommands:

* (no subcommand) run the Discord bot.
* ``backup --out <dir>`` write a consistent snapshot of the database to
  ``<dir>/aggregator.db`` (see :mod:`aggregator.backup`).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from .backup import create_backup
from .config import ConfigError, load_config, load_paths
from .db.connection import Database
from .db.migrations import MigrationRunner
from .discord.bot import AggregatorBot
from .logging_setup import setup_logging

DEFAULT_BACKUP_DIR = "./data/backup"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aggregator",
        description="Discord cross-channel message aggregator and archiver.",
    )
    subparsers = parser.add_subparsers(dest="command")

    backup = subparsers.add_parser(
        "backup",
        help="Write a consistent snapshot of the database.",
    )
    backup.add_argument(
        "--out",
        type=Path,
        default=Path(DEFAULT_BACKUP_DIR),
        help=f"Output directory (default: {DEFAULT_BACKUP_DIR}).",
    )
    return parser


async def _run_backup(out_dir: Path) -> int:
    database_path, _attachments_dir = load_paths()
    database = Database(database_path)
    await database.connect()
    try:
        # Make sure the schema exists so the snapshot is a usable database.
        await MigrationRunner(database).migrate()
        target = await create_backup(database, out_dir)
        print(f"backup written to {target}")
    finally:
        await database.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "backup":
        setup_logging("INFO")
        return asyncio.run(_run_backup(args.out))

    try:
        config = load_config()
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2

    setup_logging(config.log_level)
    bot = AggregatorBot(config)
    try:
        bot.run(config.discord_token)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())