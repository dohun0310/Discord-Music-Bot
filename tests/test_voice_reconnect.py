"""음성 연결이 잠깐 끊겼다가 다시 연결될 때 플레이어를 유지하는지 검증한다.

discord.py는 음성 웹소켓이 끊기면 채널을 잠시 나갔다가 같은 VoiceClient로 다시 들어온다.
그동안 봇 자신의 음성 상태가 channel=None으로 바뀌는 이벤트가 온다.
"""

import asyncio

import pytest

from app.player import guild_player
from app.player.guild_player import GuildPlayer
from app.player.registry import PlayerRegistry
from app.ui.embeds import EmbedFactory
from tests.test_guild_player import (
    _Channel,
    _FakeVoiceClient,
    _Resolver,
    _SourceFactory,
    _VoiceChannel,
    _settings,
    _track,
    _wait_until,
)

BOT_ID = 99


class _Guild:
    def __init__(self):
        self.id = 1
        self.name = "테스트길드"
        self.voice_client = None  # discord.py의 VoiceClient 캐시


class _Member:
    def __init__(self, member_id, guild):
        self.id = member_id
        self.guild = guild


class _VoiceState:
    def __init__(self, channel):
        self.channel = channel


async def _no_presence(track):
    pass


@pytest.fixture(autouse=True)
def fast_poll(monkeypatch):
    monkeypatch.setattr(guild_player, "VOICE_RECOVERY_POLL", 0.01)


def _setup(recovery_timeout, idle_timeout=1):
    guild = _Guild()
    vc = _FakeVoiceClient(_VoiceChannel())
    guild.voice_client = vc
    registry = PlayerRegistry(player_factory=lambda **kw: GuildPlayer(
        settings=_settings(voice_recovery_timeout=recovery_timeout, idle_timeout=idle_timeout),
        resolver=_Resolver(), source_factory=_SourceFactory(),
        embeds=EmbedFactory(), set_presence=_no_presence, **kw,
    ))
    player = registry.create(guild=guild, text_channel=_Channel(), voice_client=vc)
    return registry, guild, vc, player


async def _bot_left(registry, guild):
    await registry.notify_voice_state(
        _Member(BOT_ID, guild), _VoiceState("음성1"), _VoiceState(None), bot_user_id=BOT_ID,
    )


async def _reconnect_later(vc, delay=0.05):
    await asyncio.sleep(delay)
    vc._connected = True


async def test_player_is_kept_when_voice_reconnects():
    registry, guild, vc, player = _setup(recovery_timeout=1.0)
    try:
        player.add_track(_track("첫곡"))
        player.add_track(_track("둘째곡"))
        await _wait_until(lambda: vc.is_playing())
        vc._connected = False  # 재연결하려고 채널을 잠시 나감
        task = asyncio.create_task(_reconnect_later(vc))
        await _bot_left(registry, guild)
        await task
        assert registry.get(1) is player
        assert vc.is_playing()  # 재생을 멈추지 않는다.
        assert [t.title for t in player.snapshot()] == ["둘째곡"]
    finally:
        await player.destroy(notify=False)


async def test_empty_channel_is_checked_after_reconnect():
    """연결이 끊긴 동안 모두 나갔으면 다시 연결된 뒤 빈 채널 종료를 시작한다."""
    registry, guild, vc, player = _setup(recovery_timeout=1.0, idle_timeout=0)
    try:
        player.add_track(_track("첫곡"))
        await _wait_until(lambda: vc.is_playing())
        vc._connected = False
        vc.channel.members = [m for m in vc.channel.members if m.bot]  # 전원 퇴장
        task = asyncio.create_task(_reconnect_later(vc))
        await _bot_left(registry, guild)
        await task
        await _wait_until(lambda: registry.get(1) is None)  # 곡이 끝나기 전에 정리됨
    finally:
        await player.destroy(notify=False)


async def test_player_is_destroyed_when_voice_does_not_reconnect():
    registry, guild, vc, player = _setup(recovery_timeout=0.05)
    player.add_track(_track("첫곡"))
    player.add_track(_track("둘째곡"))
    await _wait_until(lambda: vc.is_playing())
    vc._connected = False
    await _bot_left(registry, guild)
    assert registry.get(1) is None
    assert player.snapshot() == []


async def test_player_is_destroyed_at_once_when_discord_drops_voice_client():
    """강제 퇴장처럼 discord.py가 VoiceClient를 캐시에서 제거하면 기다리지 않는다."""
    registry, guild, vc, player = _setup(recovery_timeout=5.0)
    vc._connected = False
    guild.voice_client = None
    await asyncio.wait_for(_bot_left(registry, guild), timeout=1.0)
    assert registry.get(1) is None


async def test_loop_waits_for_reconnect_before_playing_next_track():
    registry, guild, vc, player = _setup(recovery_timeout=1.0)
    try:
        vc._connected = False  # 대기열이 빈 채로 기다리는 동안 연결이 끊김
        task = asyncio.create_task(_reconnect_later(vc))
        player.add_track(_track("첫곡"))
        await _wait_until(lambda: vc.is_playing())
        await task
        assert registry.get(1) is player
        assert player.current.title == "첫곡"
    finally:
        await player.destroy(notify=False)
