"""Tests for the /aggregator command group (registration + behavior)."""

from __future__ import annotations

from aggregator.discord.commands import AggregatorGroup

from fakes import TEXT, VOICE, FakeChannel


class FakeResponse:
    def __init__(self) -> None:
        self.messages: list[tuple[str, dict]] = []

    async def send_message(self, content: str, **kwargs) -> None:
        self.messages.append((content, kwargs))


class FakeClient:
    def __init__(self, channels: dict[int, object] | None = None) -> None:
        self.channels = channels or {}

    def get_channel(self, channel_id: int) -> object | None:
        return self.channels.get(channel_id)


class FakeInteraction:
    def __init__(
        self, guild_id: int | None = 1, client: FakeClient | None = None
    ) -> None:
        self.guild_id = guild_id
        self.response = FakeResponse()
        self.client = client or FakeClient()


def test_group_registers_expected_commands(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    names = {command.name for command in group.commands}
    assert names == {
        "status",
        "channels",
        "destination",
        "include-add",
        "include-remove",
        "exclude-add",
        "exclude-remove",
        "set-mode",
        "set-quiet-minutes",
        "set-max-length",
        "archive-enable",
        "archive-disable",
        "search-allow-add",
        "search-allow-remove",
        "search-block-add",
        "search-block-remove",
    }


def test_commands_are_guild_only_and_manage_guild(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    for command in group.commands:
        assert command.guild_only is True
        assert command.default_permissions is not None
        assert command.default_permissions.manage_guild is True
        assert len(command.checks) >= 1


async def test_include_add_stores_channel(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    command = next(c for c in group.commands if c.name == "include-add")
    interaction = FakeInteraction(guild_id=1)
    channel = FakeChannel(id=100, type=TEXT, name="general")

    await command.callback(group, interaction, channel)

    assert await config_repo.included_ids(1) == {100}
    assert interaction.response.messages


async def test_include_add_rejects_non_monitorable(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    command = next(c for c in group.commands if c.name == "include-add")
    interaction = FakeInteraction(guild_id=1)
    voice = FakeChannel(id=100, type=VOICE, name="Lounge")

    await command.callback(group, interaction, voice)

    assert await config_repo.included_ids(1) == set()
    assert "cannot carry messages" in interaction.response.messages[-1][0]


async def test_exclude_add_and_remove(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    add = next(c for c in group.commands if c.name == "exclude-add")
    remove = next(c for c in group.commands if c.name == "exclude-remove")
    channel = FakeChannel(id=100, type=TEXT, name="general")

    await add.callback(group, FakeInteraction(guild_id=1), channel)
    assert await config_repo.excluded_ids(1) == {100}

    await remove.callback(group, FakeInteraction(guild_id=1), channel)
    assert await config_repo.excluded_ids(1) == set()


async def test_destination_sets_config(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    command = next(c for c in group.commands if c.name == "destination")
    channel = FakeChannel(id=555, type=TEXT, name="dest")

    await command.callback(group, FakeInteraction(guild_id=1), channel)

    config = await config_repo.get(1)
    assert config is not None
    assert config.destination_channel_id == 555


async def test_status_reports_configuration(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    status = next(c for c in group.commands if c.name == "status")
    await config_repo.set_destination(1, 555)
    await config_repo.add_included(1, 100)
    interaction = FakeInteraction(guild_id=1)

    await status.callback(group, interaction)

    content = interaction.response.messages[-1][0]
    assert "<#555>" in content
    assert "1 channel(s)" in content
    assert "Max message length: 1000" in content


async def test_channels_shows_include_and_exclude_lists(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    command = next(c for c in group.commands if c.name == "channels")
    await config_repo.add_included(1, 100)
    await config_repo.add_included(1, 200)
    await config_repo.add_excluded(1, 300)
    client = FakeClient(
        {
            100: FakeChannel(id=100, type=TEXT, name="general"),
            200: FakeChannel(id=200, type=TEXT, name="random"),
            300: FakeChannel(id=300, type=TEXT, name="announcements"),
        }
    )
    interaction = FakeInteraction(guild_id=1, client=client)

    await command.callback(group, interaction)

    content = interaction.response.messages[-1][0]
    assert "Included channels (2):" in content
    assert "#general (100)" in content
    assert "#random (200)" in content
    assert "Excluded channels (1):" in content
    assert "#announcements (300)" in content


async def test_channels_reports_empty_lists(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    command = next(c for c in group.commands if c.name == "channels")
    interaction = FakeInteraction(guild_id=1)

    await command.callback(group, interaction)

    content = interaction.response.messages[-1][0]
    assert "Included channels: none" in content
    assert "Excluded channels: none" in content


async def test_channels_falls_back_to_id_when_unresolved(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    command = next(c for c in group.commands if c.name == "channels")
    await config_repo.add_included(1, 404)
    interaction = FakeInteraction(guild_id=1)  # empty client, channel not cached

    await command.callback(group, interaction)

    content = interaction.response.messages[-1][0]
    assert "<#404> (404)" in content
    assert "Included channels (1):" in content
    assert "Excluded channels: none" in content


async def test_set_max_length_stores_value(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    command = next(c for c in group.commands if c.name == "set-max-length")

    await command.callback(group, FakeInteraction(guild_id=1), 500)

    config = await config_repo.get(1)
    assert config is not None
    assert config.max_length == 500


async def test_set_max_length_rejects_out_of_range(config_repo) -> None:
    group = AggregatorGroup(config_repo)
    command = next(c for c in group.commands if c.name == "set-max-length")
    interaction = FakeInteraction(guild_id=1)

    await command.callback(group, interaction, 5000)

    assert "must be between" in interaction.response.messages[-1][0]
    config = await config_repo.get(1)
    assert config is None or config.max_length != 5000