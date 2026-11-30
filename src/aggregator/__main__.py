"""Entry point: ``python -m aggregator``."""

from __future__ import annotations

import sys

from .config import ConfigError, load_config
from .discord.bot import AggregatorBot
from .logging_setup import setup_logging


def main() -> int:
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