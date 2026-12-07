# Discord Message Archive

A Discord bot that gathers messages from selected channels into one destination
channel per server, so important conversations don't get lost across a busy
server. It also archives message history locally, so the archive doubles as a
durable backup of the server's important conversations.

It uses only the official Discord Bot API — no self-bots, user tokens, or
browser automation — and keeps all data on your own machine.

## Why

Servers often spread discussion across many channels. Reading every channel to
follow a topic is tedious, and good messages scroll away. This bot lets you
pick which channels matter and mirrors their messages into a single feed you
actually watch. Because everything runs locally, your history stays yours.

## How it works (short)

1. The bot listens for new messages through the Discord Gateway.
2. Each message is filtered: DMs, the bot itself, webhooks, other bots, and
   system messages are ignored; the channel must be eligible.
3. Eligibility is per server: the destination is never monitored, the exclude
   list beats the include list, a non-empty include list restricts monitoring,
   and threads inherit their parent channel's rules.
4. Eligible messages are forwarded to the destination as plain text with
   mentions disabled (author name escaped, content capped at a per-server
   limit, itself capped at Discord's 2000 characters). Mention markup in
   the content (e.g. `<@123>`) is wrapped in code blocks so the
   destination channel does not render it as a mention.
5. Per-server settings (destination, include/exclude lists) live in SQLite and
   are changed with `/aggregator` commands; they survive restarts. A
   processed-messages table prevents duplicates on reconnects.
6. Edits and deletions are mirrored: an edited message updates the forwarded
   copy and the archive, and a deleted message is struck through in the feed and
   flagged in the archive and search results.

### Viewing the channel lists

To see exactly which channels are in the include and exclude lists (resolved to
channel names where the bot can see them, otherwise shown as a raw ID):

```text
/aggregator channels
```

The reply lists the included channels first (or "none" if the include list is
empty, meaning all eligible channels are monitored) and then the excluded
channels.

### Inactivity mode

By default every eligible message is forwarded. Server admins can switch to
inactivity mode, which only forwards the **first message after a quiet window**:

```text
/aggregator set-mode first-after-inactivity
/aggregator set-quiet-minutes 120   # quiet period in minutes (min 1, default 120)
```

While the quiet window is open, further messages in the same burst are
suppressed; the window only closes after the configured number of hours of
silence. The last activity timestamp is kept per channel and persists across
restarts, so a restart never causes an immediate burst of forwards.

### Message length

Each forwarded message is formatted as `{link} **{user}**: {content}`, with the
content truncated to a per-server limit (default 1000, range 100..1900). When
the content is cut off, `...` is appended (not counted towards the limit). The
limit leaves headroom under Discord's 2000-character message ceiling for the
link and author prefix:

```text
/aggregator set-max-length 500   # forward at most 500 content characters
```

### Local archive & backup

Archiving is **off by default**. Enable it per server with:

```text
/aggregator archive-enable    # start storing new eligible messages locally
/aggregator archive-disable   # stop storing new messages (existing rows are kept)
```

When enabled, **every eligible message is archived** — the full, untruncated
content plus metadata (author, channel/thread, timestamps, jump link) — even
messages that inactivity mode suppresses from forwarding. Archiving starts
when enabled; there is no historical backfill. Attachment downloads are not
implemented yet, so only message content and metadata are stored.

The archive lives in the SQLite database (`DATABASE_PATH`, default
`./data/aggregator.db`). To back it up, write a consistent snapshot of the
live database:

```bash
python -m aggregator backup --out ./data/backup
# -> ./data/backup/aggregator.db
```

The snapshot is created with SQLite's `VACUUM INTO`, so it is transactionally
consistent even while the bot is running. To **restore**, stop the bot,
replace `DATABASE_PATH` with the snapshot file, and start the bot again.

### Searching the archive

Tag the bot in any channel and follow the mention with the words you are looking
for:

```text
@aggregator vm setup ubuntu
```

The search is **term based, not whole-phrase**: the words after the mention are
matched individually (in any order and any position), in the message text or the
author's display name. Messages containing **all** the words are ranked first,
but partial matches are still returned, so a search is never empty just because
one word is missing. Results are ranked by relevance (SQLite FTS5 / BM25), and
the bot replies in the channel with the top matches, each formatted as
`{link to message} **{user}**: {content}` (content truncated to fit Discord's
2000-character limit). Mention markup in the content (e.g. `<@123>`) is
wrapped in code blocks, so it is shown as literal text and not rendered as a
mention:

```text
https://discord.com/channels/1/2/1000 **Alice**: how to set up a vm on ubuntu
```

If the matches do not fit in a single Discord message, they are split across
several messages — always between results, never in the middle of one.

If nothing matches, the bot says so; if you mention it without a query, it shows
a short usage hint. Searching only covers messages archived **after** archiving
was enabled (there is no historical backfill), and only within the server where
you tagged the bot. The messages you use to tag the bot are **not** archived or
forwarded themselves, so they never show up in later searches.

### Search user allowlist & blocklist

By default every user in a server can search the archive. Server admins can
restrict searching with an allowlist (only allowlisted users may search) and a
blocklist (blocked users may never search). The blocklist takes priority: a
user who is in both lists is blocked.

```text
/aggregator search-allow-add <user>     # only this user may search
/aggregator search-allow-remove <user>  # stop restricting to this user
/aggregator search-block-add <user>     # this user may never search
/aggregator search-block-remove <user>  # stop blocking this user
```

The lists are per server and stored in SQLite, so they survive restarts. The
`/aggregator status` command also shows the allowlist and blocklist sizes.

When a user is not allowed to search, tagging the bot with a search query
does not run the search; the bot replies that the user is not allowed to
search the archive.

### Edits & deletions

Messages are often edited to add detail, and sometimes deleted. The bot keeps
the forwarded feed and the local archive in sync with both:

- **Edited message** — the forwarded copy in the destination channel is updated
  in place, and the archived content is replaced with the new text (the archive
  always reflects the latest version).
- **Deleted message** — the forwarded copy is struck through (`~~like this~~`,
  including the link), and the archived row is flagged as deleted. In search
  results a deleted message is prefixed with `` `deleted` `` so it stands out;
  its last content is still searchable.

These updates happen live while the bot is running; edits and deletions that
occur while it is offline are not picked up. To update forwarded copies after a
restart, the bot needs **Read Message History** on the destination channel — if
that permission is missing, the local archive is still kept in sync and only the
forwarded copy is left as it was. Forwarded copies are kept in sync for messages
that were archived.

## What you need to create the bot

- A Discord account and a server to test in.
- A bot application: <https://discord.com/developers/applications> →
  **New Application** → **Bot** → copy the **token**.
- **Message Content Intent** enabled under **Bot → Privileged Gateway
  Intents** (without it, message text is empty).
- Invite the bot with the `bot` and `applications.commands` scopes.
- Channel permissions:
  - **View Channel** + **Read Message History** on monitored channels.
  - **View Channel** + **Send Messages** on the destination channel.
  - **Read Message History** on the destination channel is also recommended: it
    lets the bot update forwarded copies when a source message is edited or
    deleted after a restart (without it, copy updates are skipped and only the
    local archive is kept in sync).
- Python 3.12+ to run the bot, and a machine/host to keep it running.
- The token supplied via the `DISCORD_TOKEN` environment variable (or `.env`).

## Quick start

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && pip install -e .
cp .env.example .env        # set DISCORD_TOKEN
python -m aggregator
```

Run the tests with `pip install -r requirements-dev.txt && pytest -q`
(no live Discord connection required).

`.env` is loaded automatically at startup; real environment variables take
precedence over values in `.env`.

## Running with Docker

The bot ships with a `Dockerfile` and `docker-compose.yml` so you can run it as
a container that **auto-restarts** on failure or after a host reboot. The SQLite
database and downloaded attachments live in `./data`, which is mounted into the
container so your history persists across restarts and rebuilds.

1. Create your `.env` from the example and set the token (never commit it):

   ```bash
   cp .env.example .env        # set DISCORD_TOKEN
   ```

2. Build and start the container in the background:

   ```bash
   docker compose up -d --build
   ```

3. Follow the logs (Ctrl-C to stop watching, the bot keeps running):

   ```bash
   docker compose logs -f
   ```

Useful commands:

```bash
docker compose ps           # status
docker compose restart      # restart the bot
docker compose down         # stop and remove the container (data/ is kept)
```

The container sets `DATABASE_PATH=/app/data/aggregator.db` and
`ATTACHMENTS_DIR=/app/data/attachments` so all state lands in the mounted
`./data` volume, regardless of the defaults in `.env`. Because a restart never
causes a burst of duplicate forwards (processed messages are tracked in SQLite),
`restart: unless-stopped` is safe to leave on.

### File permissions (`user:`)

The container runs as your host user (`user: "${UID:-1000}:${GID:-1000}"`) so it
can write to the bind-mounted `./data` directory, which your host account owns.
If your user/group IDs are not `1000`, export them before starting (or add
`UID`/`GID` lines to `.env`):

```bash
export UID=$(id -u) GID=$(id -g)
docker compose up -d --build
```

Without this, SQLite fails with `attempt to write a readonly database` because
the container's default non-root user does not own `./data`.

To run a one-off command inside the image instead of the bot, override the
command, e.g. `docker compose run --rm aggregator python -c "import aggregator; print('ok')"`.
