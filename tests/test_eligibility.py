"""Tests for the V1 eligibility algorithm."""

from __future__ import annotations

from aggregator.services.eligibility import MonitorConfig, should_monitor

from fakes import (
    NEWS,
    PRIVATE_THREAD,
    PUBLIC_THREAD,
    TEXT,
    VOICE,
    FakeMember,
    FakePermissions,
)


def _cfg(destination=None, included=None, excluded=None) -> MonitorConfig:
    return MonitorConfig(
        destination_channel_id=destination,
        included=frozenset(included or ()),
        excluded=frozenset(excluded or ()),
    )


def test_empty_include_monitors_all(make_channel) -> None:
    channel = make_channel(channel_id=10)
    assert should_monitor(channel, _cfg(), FakeMember(id=1)) is True


def test_include_restricts(make_channel) -> None:
    included = make_channel(channel_id=10)
    other = make_channel(channel_id=11)
    cfg = _cfg(included={10})
    assert should_monitor(included, cfg, FakeMember(id=1)) is True
    assert should_monitor(other, cfg, FakeMember(id=1)) is False


def test_exclude_wins(make_channel) -> None:
    channel = make_channel(channel_id=10)
    cfg = _cfg(included={10}, excluded={10})
    assert should_monitor(channel, cfg, FakeMember(id=1)) is False


def test_destination_never_monitored(make_channel) -> None:
    destination = make_channel(channel_id=10)
    assert should_monitor(destination, _cfg(destination=10), FakeMember(id=1)) is False


def test_thread_under_destination_not_monitored(make_channel) -> None:
    destination = make_channel(channel_id=10)
    thread = make_channel(
        channel_id=11, type_=PUBLIC_THREAD, parent=destination
    )
    assert should_monitor(thread, _cfg(destination=10), FakeMember(id=1)) is False


def test_voice_channel_rejected(make_channel) -> None:
    voice = make_channel(channel_id=10, type_=VOICE)
    assert should_monitor(voice, _cfg(), FakeMember(id=1)) is False


def test_missing_view_permission_rejected(make_channel) -> None:
    channel = make_channel(
        channel_id=10, perms=FakePermissions(view_channel=False)
    )
    assert should_monitor(channel, _cfg(), FakeMember(id=1)) is False


def test_missing_read_history_rejected(make_channel) -> None:
    channel = make_channel(
        channel_id=10, perms=FakePermissions(read_message_history=False)
    )
    assert should_monitor(channel, _cfg(), FakeMember(id=1)) is False


def test_news_channel_monitored(make_channel) -> None:
    channel = make_channel(channel_id=10, type_=NEWS)
    assert should_monitor(channel, _cfg(), FakeMember(id=1)) is True


def test_thread_inherits_parent_include(make_channel) -> None:
    parent = make_channel(channel_id=10)
    thread = make_channel(channel_id=11, type_=PUBLIC_THREAD, parent=parent)
    cfg = _cfg(included={10})
    assert should_monitor(thread, cfg, FakeMember(id=1)) is True

    other_parent = make_channel(channel_id=20)
    other_thread = make_channel(
        channel_id=21, type_=PUBLIC_THREAD, parent=other_parent
    )
    assert should_monitor(other_thread, cfg, FakeMember(id=1)) is False


def test_excluding_parent_excludes_thread(make_channel) -> None:
    parent = make_channel(channel_id=10)
    thread = make_channel(channel_id=11, type_=PUBLIC_THREAD, parent=parent)
    cfg = _cfg(excluded={10})
    assert should_monitor(thread, cfg, FakeMember(id=1)) is False


def test_private_thread_monitored(make_channel) -> None:
    thread = make_channel(channel_id=11, type_=PRIVATE_THREAD)
    assert should_monitor(thread, _cfg(), FakeMember(id=1)) is True


def test_text_type_name(make_channel) -> None:
    channel = make_channel(channel_id=10, type_=TEXT)
    assert should_monitor(channel, _cfg(), FakeMember(id=1)) is True