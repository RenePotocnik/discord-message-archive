"""Tests for V6 full-text search (query building, service, formatting, tag)."""

from __future__ import annotations

from aggregator.discord.events import MessageEventHandler
from aggregator.repository.archive_repo import ArchiveRepository
from aggregator.repository.search_repo import SearchRepository
from aggregator.services.archive import ArchiveService
from aggregator.services.formatting import (
    MAX_MESSAGE_LEN,
    build_search_result_text,
    chunk_texts,
)
from aggregator.services.search import (
    DEFAULT_SEARCH_LIMIT,
    SearchService,
    build_match_query,
    clamp_search_limit,
    extract_terms,
)

from fakes import TEXT, FakeBot, FakeChannel, FakeMember, RecordingDestination

BOT_ID = 999


# --- Query building (pure) -------------------------------------------------


def test_extract_terms_splits_on_whitespace() -> None:
    assert extract_terms("vm setup ubuntu") == ["vm", "setup", "ubuntu"]


def test_extract_terms_strips_surrounding_punctuation() -> None:
    assert extract_terms('  "vm", (setup)!  ') == ["vm", "setup"]


def test_extract_terms_keeps_internal_punctuation() -> None:
    assert extract_terms("c++ node.js") == ["c++", "node.js"]


def test_extract_terms_dedupes_case_insensitively() -> None:
    assert extract_terms("Vm vm VM setup") == ["Vm", "setup"]


def test_extract_terms_empty() -> None:
    assert extract_terms("") == []
    assert extract_terms("   ...  ") == []


def test_build_match_query_single_and_multiple() -> None:
    assert build_match_query(["vm"]) == '"vm"'
    assert build_match_query(["vm", "ubuntu"]) == '"vm" OR "ubuntu"'


def test_build_match_query_empty() -> None:
    assert build_match_query([]) == ""


def test_build_match_query_escapes_embedded_quotes() -> None:
    assert build_match_query(['say "hi"']) == '"say ""hi"""'


def test_clamp_search_limit() -> None:
    assert clamp_search_limit(0) == 1
    assert clamp_search_limit(5) == 5
    assert clamp_search_limit(9999) == 50
    assert clamp_search_limit("nope") == DEFAULT_SEARCH_LIMIT


# --- Service / repository --------------------------------------------------


async def _seed(db, make_message, make_guild, rows):
    """Archive ``rows`` (list of kwargs for make_message) and return the service."""

    archive = ArchiveService(ArchiveRepository(db))
    for kwargs in rows:
        await archive.archive(make_message(**kwargs))
    return SearchService(SearchRepository(db))


async def test_search_matches_terms_in_any_order(db, make_message, make_guild) -> None:
    guild = make_guild()
    service = await _seed(
        db,
        make_message,
        make_guild,
        [
            dict(message_id=1, guild=guild, content="how to set up a vm on ubuntu"),
            dict(message_id=2, guild=guild, content="unrelated cats"),
        ],
    )

    results = await service.search(guild.id, "ubuntu vm")

    assert [r.message_id for r in results] == [1]


async def test_search_includes_partial_matches(db, make_message, make_guild) -> None:
    guild = make_guild()
    service = await _seed(
        db,
        make_message,
        make_guild,
        [
            dict(message_id=1, guild=guild, content="vm and ubuntu"),
            dict(message_id=2, guild=guild, content="only vm here"),
        ],
    )

    results = await service.search(guild.id, "vm ubuntu")

    # Both messages match (OR semantics); the one covering all terms ranks first.
    assert [r.message_id for r in results] == [1, 2]


async def test_search_ranks_full_match_above_partial(
    db, make_message, make_guild
) -> None:
    guild = make_guild()
    service = await _seed(
        db,
        make_message,
        make_guild,
        [
            # Partial match on a single (rarer) term.
            dict(message_id=1, guild=guild, content="ubuntu"),
            # Full match on all three terms.
            dict(message_id=2, guild=guild, content="vm setup ubuntu"),
        ],
    )

    results = await service.search(guild.id, "vm setup ubuntu")

    assert results[0].message_id == 2
    assert {r.message_id for r in results} == {1, 2}


async def test_search_is_scoped_to_guild(db, make_message, make_guild) -> None:
    guild_a = make_guild(guild_id=1)
    guild_b = make_guild(guild_id=2)
    service = await _seed(
        db,
        make_message,
        make_guild,
        [
            dict(message_id=1, guild=guild_a, content="vm ubuntu one"),
            dict(message_id=2, guild=guild_b, content="vm ubuntu two"),
        ],
    )

    results = await service.search(guild_a.id, "vm ubuntu")

    assert [r.message_id for r in results] == [1]


async def test_search_matches_author_name(db, make_message, make_guild) -> None:
    from fakes import FakeAuthor

    guild = make_guild()
    service = await _seed(
        db,
        make_message,
        make_guild,
        [
            dict(
                message_id=1,
                guild=guild,
                author=FakeAuthor(id=500, display_name="Ubuntu Fan"),
                content="hello there",
            ),
        ],
    )

    results = await service.search(guild.id, "ubuntu")

    assert [r.message_id for r in results] == [1]


async def test_search_respects_limit(db, make_message, make_guild) -> None:
    guild = make_guild()
    service = await _seed(
        db,
        make_message,
        make_guild,
        [dict(message_id=i, guild=guild, content=f"vm ubuntu message {i}") for i in range(1, 8)],
    )

    results = await service.search(guild.id, "vm ubuntu", limit=3)

    assert len(results) == 3


async def test_search_empty_query_returns_nothing(db, make_guild) -> None:
    service = SearchService(SearchRepository(db))
    assert await service.search(1, "   ") == []


async def test_search_ranks_best_match_first(db, make_message, make_guild) -> None:
    guild = make_guild()
    service = await _seed(
        db,
        make_message,
        make_guild,
        [
            dict(message_id=1, guild=guild, content="vm ubuntu once"),
            dict(message_id=2, guild=guild, content="vm ubuntu ubuntu ubuntu"),
        ],
    )

    results = await service.search(guild.id, "vm ubuntu")

    # The message repeating the query terms ranks above the one mentioning them once.
    assert results[0].message_id == 2


# --- Result formatting -----------------------------------------------------


def _row(content: str, author: str = "Alice", jump_url: str = "https://x/jump"):
    return type(
        "Row",
        (),
        {"content": content, "author_display_name": author, "jump_url": jump_url},
    )()


def test_search_result_format_exact() -> None:
    text = build_search_result_text(_row("hello world"))
    assert text == "https://x/jump **Alice**: hello world"


def test_search_result_truncates_with_ellipsis() -> None:
    text = build_search_result_text(_row("a" * 5000))
    body = text.split("**Alice**: ", 1)[1]
    assert body == "a" * 1900 + "..."


def test_search_result_never_exceeds_discord_limit() -> None:
    text = build_search_result_text(_row("x" * 5000, author="A Very Long Display Name"))
    assert len(text) <= MAX_MESSAGE_LEN


def test_search_result_escapes_author_markdown() -> None:
    text = build_search_result_text(_row("hi", author="*Alice*"))
    assert "**\\*Alice\\***:" in text


def test_chunk_texts_packs_multiple() -> None:
    chunks = chunk_texts(["one", "two", "three"])
    assert chunks == ["one\n\ntwo\n\nthree"]


def test_chunk_texts_splits_when_over_limit() -> None:
    a = "a" * 1500
    b = "b" * 1500
    chunks = chunk_texts([a, b])
    assert len(chunks) == 2
    assert all(len(c) <= MAX_MESSAGE_LEN for c in chunks)


def test_chunk_texts_splits_between_results_not_within() -> None:
    # Three ~700-char results ≈ 2100 chars: two fit in one message, the third
    # is sent right after — never split in the middle of a result.
    results = [chr(ord("a") + i) * 700 for i in range(3)]
    chunks = chunk_texts(results)

    assert len(chunks) == 2
    assert chunks[0].count("\n\n") == 1  # exactly two results in the first message
    assert chunks[1] == results[2]
    assert all(len(c) <= MAX_MESSAGE_LEN for c in chunks)


def test_chunk_texts_empty() -> None:
    assert chunk_texts([]) == []


# --- Bot-tag integration ---------------------------------------------------


async def _handler(db, config_repo, forwarding, inactivity, bot):
    archive = ArchiveService(ArchiveRepository(db))
    search = SearchService(SearchRepository(db))
    return MessageEventHandler(bot, config_repo, forwarding, inactivity, archive, search), archive


async def test_mention_runs_search_and_replies(
    db, config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    guild = make_guild()
    bot = FakeBot(user=FakeMember(id=BOT_ID))
    handler, archive = await _handler(db, config_repo, forwarding, inactivity, bot)

    # Seed one archived message.
    await archive.archive(
        make_message(message_id=1, guild=guild, content="set up a vm on ubuntu")
    )

    channel = FakeChannel(id=100, type=TEXT, name="general")
    query_message = make_message(
        message_id=50, guild=guild, channel=channel, content="<@999> vm ubuntu"
    )

    await handler.on_message(query_message)

    assert len(channel.sent) == 1
    reply = channel.sent[0][0]
    assert "**Alice**:" in reply
    assert "set up a vm on ubuntu" in reply


async def test_mention_with_no_query_returns_help(
    db, config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    guild = make_guild()
    bot = FakeBot(user=FakeMember(id=BOT_ID))
    handler, _ = await _handler(db, config_repo, forwarding, inactivity, bot)

    channel = FakeChannel(id=100, type=TEXT, name="general")
    await handler.on_message(
        make_message(message_id=50, guild=guild, channel=channel, content="<@999>")
    )

    assert len(channel.sent) == 1
    assert "search term" in channel.sent[0][0]


async def test_mention_with_no_results(
    db, config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    guild = make_guild()
    bot = FakeBot(user=FakeMember(id=BOT_ID))
    handler, _ = await _handler(db, config_repo, forwarding, inactivity, bot)

    channel = FakeChannel(id=100, type=TEXT, name="general")
    await handler.on_message(
        make_message(
            message_id=50, guild=guild, channel=channel, content="<@999> zzzznope"
        )
    )

    assert len(channel.sent) == 1
    assert "No archived messages match" in channel.sent[0][0]


async def test_mention_message_is_not_forwarded_or_archived(
    db, config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    guild = make_guild()
    destination = RecordingDestination()
    destination.id = 777
    bot = FakeBot(user=FakeMember(id=BOT_ID))
    bot.channels[777] = destination
    await config_repo.set_destination(guild.id, 777)
    await config_repo.set_archive_enabled(guild.id, True)
    handler, archive = await _handler(db, config_repo, forwarding, inactivity, bot)

    channel = FakeChannel(id=100, type=TEXT, name="general")
    await handler.on_message(
        make_message(
            message_id=50, guild=guild, channel=channel, content="<@999> vm ubuntu"
        )
    )

    # The tagging message is neither forwarded nor archived.
    assert destination.sent == []
    assert await archive.repo.exists(50) is False


async def test_non_mention_message_still_forwards(
    db, config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    guild = make_guild()
    destination = RecordingDestination()
    destination.id = 777
    bot = FakeBot(user=FakeMember(id=BOT_ID))
    bot.channels[777] = destination
    await config_repo.set_destination(guild.id, 777)
    handler, _ = await _handler(db, config_repo, forwarding, inactivity, bot)

    channel = FakeChannel(id=100, type=TEXT, name="general")
    await handler.on_message(
        make_message(message_id=60, guild=guild, channel=channel, content="hello")
    )

    assert len(destination.sent) == 1


def test_search_result_wraps_mention_markup_in_code() -> None:
    text = build_search_result_text(_row("hey <@123> there"))
    assert "hey `<@123>` there" in text


def test_search_result_keeps_plain_mention_text() -> None:
    text = build_search_result_text(_row("hey @Pero there"))
    assert "hey @Pero there" in text
