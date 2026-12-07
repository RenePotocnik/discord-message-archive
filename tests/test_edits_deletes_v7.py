"""Tests for V7 message edits & deletions (archive + forwarded copy + search)."""

from __future__ import annotations

from types import SimpleNamespace

from aggregator.discord.events import MessageEventHandler
from aggregator.repository.archive_repo import ArchiveRepository
from aggregator.repository.search_repo import SearchRepository
from aggregator.services.archive import ArchiveService
from aggregator.services.formatting import build_search_result_text
from aggregator.services.search import SearchService

from fakes import (
    TEXT,
    FakeBot,
    FakeChannel,
    FakeMember,
    ForwardingDestination,
)


async def _setup(config_repo, forwarding, inactivity, processed_repo, guild, destination_id=777):
    destination = ForwardingDestination()
    bot = FakeBot(user=FakeMember(id=999))
    bot.channels[destination_id] = destination
    await config_repo.set_destination(guild.id, destination_id)
    await config_repo.set_archive_enabled(guild.id, True)
    archive_repo = ArchiveRepository(config_repo.db)
    archive = ArchiveService(archive_repo)
    handler = MessageEventHandler(
        bot, config_repo, forwarding, inactivity, archive, None, processed_repo
    )
    return bot, destination, archive_repo, archive, handler


def _edit_payload(message_id, content, guild_id=1, channel_id=100):
    return SimpleNamespace(
        message_id=message_id,
        guild_id=guild_id,
        channel_id=channel_id,
        data={"content": content, "edited_at": "2026-01-01T13:00:00+00:00"},
    )


def _delete_payload(message_id, guild_id=1, channel_id=100):
    return SimpleNamespace(
        message_id=message_id, guild_id=guild_id, channel_id=channel_id
    )


def _bulk_delete_payload(message_ids, guild_id=1, channel_id=100):
    return SimpleNamespace(
        message_ids=message_ids, guild_id=guild_id, channel_id=channel_id
    )


# --- Edit -----------------------------------------------------------------


async def test_edit_updates_content(
    config_repo, forwarding, inactivity, processed_repo, make_message, make_guild
) -> None:
    guild = make_guild()
    _, _, archive_repo, _, handler = await _setup(
        config_repo, forwarding, inactivity, processed_repo, guild
    )
    message = make_message(
        message_id=1, guild=guild, channel=FakeChannel(id=100, type=TEXT), content="original"
    )
    await handler.on_message(message)

    await handler.handle_edit(_edit_payload(1, "updated content"))

    row = await archive_repo.get(1)
    assert row is not None
    assert row.content == "updated content"
    assert row.edited_at == "2026-01-01T13:00:00+00:00"


async def test_edit_reindexes_fts(
    config_repo, forwarding, inactivity, processed_repo, make_message, make_guild
) -> None:
    guild = make_guild()
    _, _, archive_repo, _, handler = await _setup(
        config_repo, forwarding, inactivity, processed_repo, guild
    )
    message = make_message(
        message_id=1, guild=guild, channel=FakeChannel(id=100, type=TEXT), content="original"
    )
    await handler.on_message(message)
    search = SearchService(SearchRepository(archive_repo.db))

    await handler.handle_edit(_edit_payload(1, "brandnewneedle"))

    rows = await search.search(guild.id, "brandnewneedle", 5)
    assert [r.message_id for r in rows] == [1]
    assert await search.search(guild.id, "original", 5) == []


async def test_edit_embed_only_is_noop(
    config_repo, forwarding, inactivity, processed_repo, make_message, make_guild
) -> None:
    guild = make_guild()
    _, _, archive_repo, _, handler = await _setup(
        config_repo, forwarding, inactivity, processed_repo, guild
    )
    message = make_message(
        message_id=1, guild=guild, channel=FakeChannel(id=100, type=TEXT), content="original"
    )
    await handler.on_message(message)

    payload = SimpleNamespace(message_id=1, guild_id=1, channel_id=100, data={})
    await handler.handle_edit(payload)

    row = await archive_repo.get(1)
    assert row is not None
    assert row.content == "original"


async def test_forwarded_copy_edited(
    config_repo, forwarding, inactivity, processed_repo, make_message, make_guild
) -> None:
    guild = make_guild()
    _, destination, _, _, handler = await _setup(
        config_repo, forwarding, inactivity, processed_repo, guild
    )
    message = make_message(
        message_id=1, guild=guild, channel=FakeChannel(id=100, type=TEXT), content="original"
    )
    await handler.on_message(message)
    forwarded_id = next(iter(destination.messages))

    await handler.handle_edit(_edit_payload(1, "edited body"))

    assert destination.messages[forwarded_id].content.endswith("edited body")
    assert "original" not in destination.messages[forwarded_id].content


# --- Delete ---------------------------------------------------------------


async def test_delete_marks_deleted(
    config_repo, forwarding, inactivity, processed_repo, make_message, make_guild
) -> None:
    guild = make_guild()
    _, _, archive_repo, _, handler = await _setup(
        config_repo, forwarding, inactivity, processed_repo, guild
    )
    message = make_message(
        message_id=1, guild=guild, channel=FakeChannel(id=100, type=TEXT), content="original"
    )
    await handler.on_message(message)

    await handler.handle_delete(_delete_payload(1))

    row = await archive_repo.get(1)
    assert row is not None
    assert row.is_deleted == 1
    assert row.deleted_at
    assert row.content == "original"  # retained


async def test_search_marks_deleted(
    config_repo, forwarding, inactivity, processed_repo, make_message, make_guild
) -> None:
    guild = make_guild()
    _, _, archive_repo, _, handler = await _setup(
        config_repo, forwarding, inactivity, processed_repo, guild
    )
    message = make_message(
        message_id=1, guild=guild, channel=FakeChannel(id=100, type=TEXT), content="original"
    )
    await handler.on_message(message)
    await handler.handle_delete(_delete_payload(1))
    search = SearchService(SearchRepository(archive_repo.db))

    rows = await search.search(guild.id, "original", 5)
    assert [r.message_id for r in rows] == [1]
    rendered = build_search_result_text(rows[0])
    assert rendered.startswith("`deleted` ")


async def test_forwarded_copy_deleted(
    config_repo, forwarding, inactivity, processed_repo, make_message, make_guild
) -> None:
    guild = make_guild()
    _, destination, _, _, handler = await _setup(
        config_repo, forwarding, inactivity, processed_repo, guild
    )
    message = make_message(
        message_id=1,
        guild=guild,
        channel=FakeChannel(id=100, type=TEXT),
        content="original",
        jump_url="https://discord.com/channels/1/100/1",
    )
    await handler.on_message(message)
    forwarded_id = next(iter(destination.messages))

    await handler.handle_delete(_delete_payload(1))

    content = destination.messages[forwarded_id].content
    assert content.startswith("~~") and content.endswith("~~")
    assert "https://discord.com/channels/1/100/1" in content  # link struck through too


async def test_bulk_delete_marks_many(
    config_repo, forwarding, inactivity, processed_repo, make_message, make_guild
) -> None:
    guild = make_guild()
    _, _, archive_repo, _, handler = await _setup(
        config_repo, forwarding, inactivity, processed_repo, guild
    )
    for mid in (1, 2):
        await handler.on_message(
            make_message(
                message_id=mid,
                guild=guild,
                channel=FakeChannel(id=100, type=TEXT),
                content=f"msg{mid}",
            )
        )

    await handler.handle_bulk_delete(_bulk_delete_payload([1, 2]))

    assert (await archive_repo.get(1)).is_deleted == 1
    assert (await archive_repo.get(2)).is_deleted == 1


# --- No-op safety ---------------------------------------------------------


async def test_edit_delete_noop(
    config_repo, forwarding, inactivity, processed_repo, make_guild
) -> None:
    guild = make_guild()
    _, destination, archive_repo, _, handler = await _setup(
        config_repo, forwarding, inactivity, processed_repo, guild
    )

    # Never archived / forwarded.
    await handler.handle_edit(_edit_payload(999, "x"))
    await handler.handle_delete(_delete_payload(999))

    assert await archive_repo.get(999) is None
    assert destination.fetch_calls == []


async def test_forwarded_copy_neutralizes_mentions(
    config_repo, forwarding, inactivity, processed_repo, make_message, make_guild
) -> None:
    guild = make_guild()
    _, destination, _, _, handler = await _setup(
        config_repo, forwarding, inactivity, processed_repo, guild
    )
    message = make_message(
        message_id=1,
        guild=guild,
        channel=FakeChannel(id=100, type=TEXT),
        content="hey <@123> there",
    )
    await handler.on_message(message)
    forwarded_id = next(iter(destination.messages))

    await handler.handle_edit(_edit_payload(1, "edited <@123> body"))

    content = destination.messages[forwarded_id].content
    assert "edited `<@123>` body" in content
