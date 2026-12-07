"""Tests for the search user allowlist/blocklist (V8) and their enforcement."""

from __future__ import annotations

from aggregator.discord.commands import AggregatorGroup
from aggregator.discord.events import MessageEventHandler
from aggregator.repository.archive_repo import ArchiveRepository
from aggregator.repository.search_repo import SearchRepository
from aggregator.repository.search_user_repo import SearchUserRepository
from aggregator.services.archive import ArchiveService
from aggregator.services.search import SearchService

from fakes import TEXT, FakeAuthor, FakeBot, FakeChannel, FakeMember

BOT_ID = 999
ALICE_ID = 500
BOB_ID = 600


# --- Repository / policy --------------------------------------------------


async def test_migration_creates_search_user_tables(db) -> None:
    for table in ("search_allowed_users", "search_blocked_users"):
        row = await db.fetchone(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        )
        assert row is not None, f"missing table {table}"


async def test_default_all_users_may_search(db) -> None:
    repo = SearchUserRepository(db)
    assert await repo.can_search(1, ALICE_ID) is True
    assert await repo.can_search(1, BOB_ID) is True
    assert await repo.allowed_ids(1) == set()
    assert await repo.blocked_ids(1) == set()


async def test_allowlist_restricts_search(db) -> None:
    repo = SearchUserRepository(db)
    await repo.add_allowed(1, ALICE_ID)

    assert await repo.can_search(1, ALICE_ID) is True
    assert await repo.can_search(1, BOB_ID) is False


async def test_blocked_user_is_denied_even_if_allowlisted(db) -> None:
    repo = SearchUserRepository(db)
    await repo.add_allowed(1, ALICE_ID)
    await repo.add_blocked(1, ALICE_ID)

    assert await repo.can_search(1, ALICE_ID) is False


async def test_blocklist_alone_denies_only_blocked(db) -> None:
    repo = SearchUserRepository(db)
    await repo.add_blocked(1, BOB_ID)

    assert await repo.can_search(1, ALICE_ID) is True
    assert await repo.can_search(1, BOB_ID) is False


async def test_lists_are_isolated_per_guild(db) -> None:
    repo = SearchUserRepository(db)
    await repo.add_allowed(1, ALICE_ID)
    await repo.add_blocked(2, BOB_ID)

    assert await repo.allowed_ids(1) == {ALICE_ID}
    assert await repo.allowed_ids(2) == set()
    assert await repo.blocked_ids(1) == set()
    assert await repo.blocked_ids(2) == {BOB_ID}


async def test_add_remove_user_lists(db) -> None:
    repo = SearchUserRepository(db)
    await repo.add_allowed(1, ALICE_ID)
    await repo.add_allowed(1, ALICE_ID)  # idempotent
    await repo.add_blocked(1, BOB_ID)
    await repo.remove_allowed(1, ALICE_ID)
    await repo.remove_blocked(1, BOB_ID)
    await repo.remove_allowed(1, ALICE_ID)  # no error

    assert await repo.allowed_ids(1) == set()
    assert await repo.blocked_ids(1) == set()
    assert await repo.is_allowed(1, ALICE_ID) is False
    assert await repo.is_blocked(1, BOB_ID) is False


# --- Commands ---------------------------------------------------------------


class FakeUser:
    def __init__(self, user_id: int) -> None:
        self.id = user_id


class FakeResponse:
    def __init__(self) -> None:
        self.messages: list[tuple[str, dict]] = []

    async def send_message(self, content: str, **kwargs) -> None:
        self.messages.append((content, kwargs))


class FakeInteraction:
    def __init__(self, guild_id: int = 1) -> None:
        self.guild_id = guild_id
        self.response = FakeResponse()


async def _group(config_repo, search_user_repo):
    return AggregatorGroup(config_repo, search_user_repo)


async def test_search_allow_add_and_remove(config_repo, db) -> None:
    repo = SearchUserRepository(db)
    group = await _group(config_repo, repo)
    command = next(c for c in group.commands if c.name == "search-allow-add")
    interaction = FakeInteraction(guild_id=1)

    await command.callback(group, interaction, FakeUser(ALICE_ID))

    assert await repo.allowed_ids(1) == {ALICE_ID}
    assert "Allowed user" in interaction.response.messages[-1][0]

    command = next(c for c in group.commands if c.name == "search-allow-remove")
    interaction = FakeInteraction(guild_id=1)
    await command.callback(group, interaction, FakeUser(ALICE_ID))

    assert await repo.allowed_ids(1) == set()
    assert "Removed user" in interaction.response.messages[-1][0]


async def test_search_allow_add_is_idempotent(config_repo, db) -> None:
    repo = SearchUserRepository(db)
    group = await _group(config_repo, repo)
    command = next(c for c in group.commands if c.name == "search-allow-add")
    interaction = FakeInteraction(guild_id=1)

    await command.callback(group, interaction, FakeUser(ALICE_ID))
    await command.callback(group, interaction, FakeUser(ALICE_ID))

    assert await repo.allowed_ids(1) == {ALICE_ID}
    assert "already" in interaction.response.messages[-1][0]


async def test_search_block_add_and_remove(config_repo, db) -> None:
    repo = SearchUserRepository(db)
    group = await _group(config_repo, repo)
    command = next(c for c in group.commands if c.name == "search-block-add")
    interaction = FakeInteraction(guild_id=1)

    await command.callback(group, interaction, FakeUser(BOB_ID))

    assert await repo.blocked_ids(1) == {BOB_ID}
    assert "Blocked user" in interaction.response.messages[-1][0]

    command = next(c for c in group.commands if c.name == "search-block-remove")
    interaction = FakeInteraction(guild_id=1)
    await command.callback(group, interaction, FakeUser(BOB_ID))

    assert await repo.blocked_ids(1) == set()
    assert "Removed user" in interaction.response.messages[-1][0]


async def test_search_allow_remove_of_absent_user(config_repo, db) -> None:
    repo = SearchUserRepository(db)
    group = await _group(config_repo, repo)
    command = next(c for c in group.commands if c.name == "search-allow-remove")
    interaction = FakeInteraction(guild_id=1)

    await command.callback(group, interaction, FakeUser(ALICE_ID))

    assert "not in the search allowlist" in interaction.response.messages[-1][0]


async def test_status_shows_search_lists(config_repo, db) -> None:
    repo = SearchUserRepository(db)
    group = await _group(config_repo, repo)
    await config_repo.set_destination(1, 555)
    await repo.add_allowed(1, ALICE_ID)
    await repo.add_blocked(1, BOB_ID)

    status = next(c for c in group.commands if c.name == "status")
    interaction = FakeInteraction(guild_id=1)
    await status.callback(group, interaction)

    content = interaction.response.messages[-1][0]
    assert "Search allowlist: 1 user(s)" in content
    assert "Search blocklist: 1 user(s)" in content


# --- Search gating through the mention flow -------------------------------


async def _handler(db, config_repo, forwarding, inactivity, bot, search_access=None):
    archive = ArchiveService(ArchiveRepository(db))
    search = SearchService(SearchRepository(db))
    handler = MessageEventHandler(
        bot,
        config_repo,
        forwarding,
        inactivity,
        archive,
        search,
        None,
        search_access,
    )
    return handler, archive


async def _seed_one_message(db, make_message, make_guild) -> None:
    archive = ArchiveService(ArchiveRepository(db))
    guild = make_guild()
    await archive.archive(
        make_message(message_id=1, guild=guild, content="how to set up a vm on ubuntu")
    )


async def _tag_search(message_author_id: int, make_message, make_guild, channel):
    return make_message(
        message_id=50,
        guild=make_guild(),
        channel=channel,
        author=FakeAuthor(id=message_author_id, display_name="Searcher"),
        content=f"<@{BOT_ID}> vm ubuntu",
    )


async def test_tag_search_allowed_for_everyone_by_default(
    db, config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    bot = FakeBot(user=FakeMember(id=BOT_ID))
    handler, archive = await _handler(db, config_repo, forwarding, inactivity, bot)
    await _seed_one_message(db, make_message, make_guild)

    channel = FakeChannel(id=100, type=TEXT, name="general")
    message = await _tag_search(ALICE_ID, make_message, make_guild, channel)
    await handler.on_message(message)

    assert len(channel.sent) == 1
    assert "set up a vm on ubuntu" in channel.sent[0][0]


async def test_tag_search_denied_when_user_not_allowlisted(
    db, config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    search_access = SearchUserRepository(db)
    await search_access.add_allowed(1, ALICE_ID)
    bot = FakeBot(user=FakeMember(id=BOT_ID))
    handler, archive = await _handler(
        db, config_repo, forwarding, inactivity, bot, search_access
    )

    channel = FakeChannel(id=100, type=TEXT, name="general")
    message = await _tag_search(BOB_ID, make_message, make_guild, channel)
    await handler.on_message(message)

    assert len(channel.sent) == 1
    assert "not allowed to search" in channel.sent[0][0]


async def test_tag_search_allowed_for_allowlisted_user(
    db, config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    search_access = SearchUserRepository(db)
    await search_access.add_allowed(1, ALICE_ID)
    bot = FakeBot(user=FakeMember(id=BOT_ID))
    handler, archive = await _handler(
        db, config_repo, forwarding, inactivity, bot, search_access
    )

    await _seed_one_message(db, make_message, make_guild)

    channel = FakeChannel(id=100, type=TEXT, name="general")
    message = await _tag_search(ALICE_ID, make_message, make_guild, channel)
    await handler.on_message(message)

    assert len(channel.sent) == 1
    assert "set up a vm on ubuntu" in channel.sent[0][0]


async def test_tag_search_blocked_even_if_allowlisted(
    db, config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    search_access = SearchUserRepository(db)
    await search_access.add_allowed(1, ALICE_ID)
    await search_access.add_blocked(1, ALICE_ID)
    bot = FakeBot(user=FakeMember(id=BOT_ID))
    handler, archive = await _handler(
        db, config_repo, forwarding, inactivity, bot, search_access
    )

    channel = FakeChannel(id=100, type=TEXT, name="general")
    message = await _tag_search(ALICE_ID, make_message, make_guild, channel)
    await handler.on_message(message)

    assert len(channel.sent) == 1
    assert "not allowed to search" in channel.sent[0][0]


async def test_tag_search_without_query_denied_for_disallowed_user(
    db, config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    search_access = SearchUserRepository(db)
    await search_access.add_allowed(1, ALICE_ID)
    bot = FakeBot(user=FakeMember(id=BOT_ID))
    handler, _ = await _handler(
        db, config_repo, forwarding, inactivity, bot, search_access
    )

    channel = FakeChannel(id=100, type=TEXT, name="general")
    message = make_message(
        message_id=50,
        guild=make_guild(),
        channel=channel,
        author=FakeAuthor(id=BOB_ID, display_name="Searcher"),
        content=f"<@{BOT_ID}>",
    )
    await handler.on_message(message)

    assert len(channel.sent) == 1
    assert "not allowed to search" in channel.sent[0][0]


async def test_tag_search_without_query_shows_usage_for_allowed_user(
    db, config_repo, forwarding, inactivity, make_message, make_guild
) -> None:
    search_access = SearchUserRepository(db)
    await search_access.add_allowed(1, ALICE_ID)
    bot = FakeBot(user=FakeMember(id=BOT_ID))
    handler, _ = await _handler(
        db, config_repo, forwarding, inactivity, bot, search_access
    )

    channel = FakeChannel(id=100, type=TEXT, name="general")
    message = make_message(
        message_id=50,
        guild=make_guild(),
        channel=channel,
        author=FakeAuthor(id=ALICE_ID, display_name="Searcher"),
        content=f"<@{BOT_ID}>",
    )
    await handler.on_message(message)

    assert len(channel.sent) == 1
    assert "search term" in channel.sent[0][0]
