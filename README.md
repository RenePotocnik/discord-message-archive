# Discord Message Archive

A Discord bot that aggregates messages from selected channels into a single
destination channel, and (in later milestones) archives message history
locally.

This repository currently implements **Phase 1** of the plan:

- **Milestone 0 — Skeleton:** packaging, configuration, SQLite connection and
  migrations, structured logging, and bot startup.
- **Milestone 1 — V1 forwarding:** the `on_message` pipeline, channel
  eligibility, forward formatting, `/aggregator` configuration commands, and
  restart-safe configuration.

Later milestones add inactivity mode (V2) and local archiving (V3).

## Features (Phase 1)

- Forwards eligible messages from monitored channels to one destination
  channel per guild.
- Per-guild configuration stored in SQLite: destination, include list, exclude
  list.
- Precedence rules: the destination is never monitored, the exclude list beats
  the include list, and a non-empty include list restricts monitoring.
- Threads inherit their parent channel's configuration.
- Idempotent forwarding: reconnects and redeliveries never produce duplicates.
- Mentions are neutralized in forwarded messages; author names are escaped.
- Configuration survives restarts.

## Requirements

- Python 3.12 or newer (developed against 3.14).
- A Discord bot token.
- The **Message Content Intent** enabled in the Discord Developer Portal.

## Discord setup

1. Create an application and bot at
   <https://discord.com/developers/applications>.
2. In **Bot → Privileged Gateway Intents**, enable **Message Content Intent**.
   Without it, `message.content` is empty and nothing useful is forwarded.
3. Invite the bot to your server with the `bot` and `applications.commands`
   scopes. It needs:
   - **View Channel** and **Read Message History** on monitored channels.
   - **View Channel** and **Send Messages** on the destination channel.
4. Copy the bot token into `.env` (see below). Never commit it.

## Installation (direct Linux)

```bash
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pip install -e .              # installs the `aggregator` package
cp .env.example .env          # then edit .env and set DISCORD_TOKEN
python -m aggregator
```

`pip install -e .` is what makes `python -m aggregator` (and the `aggregator`
console script) available. Without it, run with `PYTHONPATH=src python -m
aggregator`.

## Configuration

All secrets and paths come from the environment (`.env` in development):

| Variable             | Required | Default                 | Purpose                                  |
| -------------------- | -------- | ----------------------- | ---------------------------------------- |
| `DISCORD_TOKEN`      | yes      | —                       | Bot token                                |
| `DATABASE_PATH`      | no       | `./data/aggregator.db`  | SQLite database file                     |
| `ATTACHMENTS_DIR`    | no       | `./data/attachments`    | Attachment storage root (used in V3)     |
| `LOG_LEVEL`          | no       | `INFO`                  | `DEBUG`/`INFO`/`WARNING`/`ERROR`/`CRITICAL` |
| `MAX_ATTACHMENT_MB`  | no       | `50`                    | Attachment download size cap (V3)        |
| `COMMAND_SYNC_SCOPE` | no       | `guild`                 | `guild` (instant) or `global`            |

Per-guild behavior (destination, include/exclude lists) lives in SQLite and is
changed at runtime with slash commands — no restart or source edit required.

## Commands

All commands are guild-only and require the **Manage Server** permission
(administrators implicitly have it).

| Command                              | Description                                  |
| ------------------------------------ | -------------------------------------------- |
| `/aggregator status`                 | Show destination and include/exclude counts  |
| `/aggregator destination channel:#`  | Set the destination channel                  |
| `/aggregator include-add channel:#`  | Restrict monitoring to this channel          |
| `/aggregator include-remove channel:#` | Remove a channel from the include list     |
| `/aggregator exclude-add channel:#`  | Never monitor this channel                   |
| `/aggregator exclude-remove channel:#` | Remove a channel from the exclude list     |

`include-add` / `exclude-add` accept text, announcement, forum, and thread
channels. Voice, stage, and category channels are rejected with a friendly
message.

## How forwarding works

For each message the bot checks, in order:

1. It is not a DM.
2. It is not from the bot itself (loop protection).
3. It is not from a webhook or another bot.
4. Its type is an ordinary message (default, reply, thread starter, forward).
5. Its channel is eligible under the guild's configuration.
6. It has not already been processed (dedup).

Eligible messages are sent to the destination as ordinary text (never an
embed), with mentions disabled:

```
**Author**: message content
-# https://discord.com/channels/.../.../...
```

Content is truncated to fit Discord's 2000-character limit; the author name is
Markdown-escaped while message content keeps its original Markdown.

## Testing

No live Discord connection is required. Tests use fakes for the Discord
surface and a real temporary SQLite database.

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Project layout

```
src/aggregator/
├── __main__.py          # `python -m aggregator`
├── config.py            # environment configuration
├── logging_setup.py     # structured, content-free logging
├── db/                  # connection, migrations, schema
├── models.py            # row dataclasses
├── repository/          # config, channel, processed-message repos
├── services/            # eligibility, formatting, forwarding
├── discord/             # bot, events, /aggregator commands
└── util/                # time, text helpers
tests/                   # fakes, fixtures, and the test suite
```

## Limitations (Phase 1)

- **Message Content Intent is privileged** and must be enabled in the
  Developer Portal.
- Forwarded text is capped at Discord's 2000 characters.
- Other bots and webhooks are ignored (future opt-in).
- A failed send is logged and marked `failed`; it is not retried
  automatically (avoids duplicate spam).
- Inactivity mode (V2) and local archiving (V3) are not implemented yet.