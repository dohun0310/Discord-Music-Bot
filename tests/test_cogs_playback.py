"""/재생 음성 연결 테스트 (가짜 길드/채널/VoiceClient 사용)."""

import asyncio

import discord
import pytest

from app.cogs import playback
from app.cogs.playback import PlaybackCog, connect_voice
from app.config import Settings
from app.ui.embeds import EmbedFactory


class _Guild:
    id = 1
    name = "테스트길드"

    def __init__(self):
        self.voice_client = None


class _VoiceClient:
    def __init__(self, guild, channel, connected=True):
        self.guild = guild
        self.channel = channel
        self._connected = connected
        self.calls = []

    def is_connected(self):
        return self._connected

    async def move_to(self, channel):
        self.calls.append(("move_to", channel))
        self.channel = channel

    async def disconnect(self, *, force=False):
        self.calls.append(("disconnect", force))
        self._connected = False
        self.guild.voice_client = None


class _VoiceChannel:
    def __init__(self, guild, name, connect_delay=0.0):
        self.guild = guild
        self.name = name
        self.connect_delay = connect_delay
        self.connect_calls = 0

    async def connect(self):
        # discord.py처럼 캐시에 VoiceClient가 남아 있으면 연결을 거절한다.
        if self.guild.voice_client is not None:
            raise discord.ClientException("Already connected to a voice channel.")
        self.connect_calls += 1
        voice_client = _VoiceClient(self.guild, self, connected=False)
        self.guild.voice_client = voice_client  # 핸드셰이크 전에 캐시에 먼저 등록된다.
        await asyncio.sleep(self.connect_delay)
        voice_client._connected = True
        return voice_client


@pytest.fixture(autouse=True)
def fast_poll(monkeypatch):
    monkeypatch.setattr(playback, "VOICE_RECOVERY_POLL", 0.01)


@pytest.fixture
def guild():
    return _Guild()


async def test_connects_when_no_voice_client(guild):
    channel = _VoiceChannel(guild, "보이스A")
    voice_client = await connect_voice(guild, channel, recovery_timeout=1.0)
    assert channel.connect_calls == 1
    assert voice_client is guild.voice_client


async def test_reuses_connected_leftover_in_same_channel(guild):
    channel = _VoiceChannel(guild, "보이스A")
    leftover = _VoiceClient(guild, channel)
    guild.voice_client = leftover
    assert await connect_voice(guild, channel, recovery_timeout=1.0) is leftover
    assert channel.connect_calls == 0
    assert leftover.calls == []


async def test_moves_connected_leftover_to_user_channel(guild):
    old = _VoiceChannel(guild, "보이스A")
    new = _VoiceChannel(guild, "보이스B")
    leftover = _VoiceClient(guild, old)
    guild.voice_client = leftover
    assert await connect_voice(guild, new, recovery_timeout=1.0) is leftover
    assert leftover.calls == [("move_to", new)]
    assert new.connect_calls == 0


async def test_failed_move_raises(guild):
    class _StuckVoiceClient(_VoiceClient):
        async def move_to(self, channel):
            self.calls.append(("move_to", channel))  # 타임아웃 시 discord.py는 예외 없이 채널을 유지한다.

    old = _VoiceChannel(guild, "보이스A")
    new = _VoiceChannel(guild, "보이스B")
    guild.voice_client = _StuckVoiceClient(guild, old)
    with pytest.raises(RuntimeError):
        await connect_voice(guild, new, recovery_timeout=1.0)


async def test_waits_for_reconnecting_leftover_and_reuses_it(guild):
    """재연결 중인 VoiceClient는 끊지 않고, 재연결이 끝나면 재사용한다."""
    channel = _VoiceChannel(guild, "보이스A")
    leftover = _VoiceClient(guild, channel, connected=False)
    guild.voice_client = leftover

    async def reconnect():
        await asyncio.sleep(0.05)
        leftover._connected = True

    task = asyncio.create_task(reconnect())
    assert await connect_voice(guild, channel, recovery_timeout=1.0) is leftover
    await task
    assert leftover.calls == []
    assert channel.connect_calls == 0


async def test_connects_after_discord_gives_up_reconnecting(guild):
    channel = _VoiceChannel(guild, "보이스A")
    guild.voice_client = _VoiceClient(guild, channel, connected=False)

    async def give_up():
        await asyncio.sleep(0.05)
        guild.voice_client = None  # discord.py의 cleanup()이 캐시에서 제거한다.

    task = asyncio.create_task(give_up())
    voice_client = await connect_voice(guild, channel, recovery_timeout=1.0)
    await task
    assert channel.connect_calls == 1
    assert voice_client.is_connected()


async def test_reconnecting_leftover_is_not_disconnected_on_timeout(guild):
    channel = _VoiceChannel(guild, "보이스A")
    leftover = _VoiceClient(guild, channel, connected=False)
    guild.voice_client = leftover
    with pytest.raises(RuntimeError, match="복구"):
        await connect_voice(guild, channel, recovery_timeout=0.05)
    assert leftover.calls == []
    assert guild.voice_client is leftover


# ---------- /재생 동시 실행 ----------

class _Player:
    def __init__(self, voice_client):
        self.voice_client = voice_client
        self.text_channel = None

    def is_connected(self):
        return self.voice_client.is_connected()

    async def wait_for_reconnect(self):
        return self.is_connected()

    @property
    def voice_channel(self):
        return self.voice_client.channel if self.is_connected() else None

    def set_text_channel(self, channel):
        self.text_channel = channel


class _Registry:
    def __init__(self):
        self.players = {}
        self.created = []

    def get(self, guild_id):
        return self.players.get(guild_id)

    def create(self, *, guild, text_channel, voice_client):
        player = _Player(voice_client)
        self.players[guild.id] = player
        self.created.append(player)
        return player


class _Resolver:
    async def resolve(self, query, requester):
        return None


class _Response:
    def __init__(self, sink):
        self.sink = sink
        self._done = False

    def is_done(self):
        return self._done

    async def defer(self, *, thinking=False):
        self._done = True

    async def send_message(self, *, embed, ephemeral=False):
        self.sink.append(embed)
        self._done = True


class _Followup:
    def __init__(self, sink):
        self.sink = sink

    async def send(self, *, embed, ephemeral=False):
        self.sink.append(embed)


class _VoiceState:
    def __init__(self, channel):
        self.channel = channel


class _User:
    mention = "@r"

    def __init__(self, channel):
        self.voice = _VoiceState(channel)


class _Interaction:
    def __init__(self, guild, user_channel):
        self.guild = guild
        self.channel = object()
        self.user = _User(user_channel)
        self.sent = []
        self.response = _Response(self.sent)
        self.followup = _Followup(self.sent)


async def test_concurrent_play_connects_once(guild):
    """동시에 들어온 /재생이 연결 중인 다른 요청의 VoiceClient를 덮어쓰지 않는다."""
    channel = _VoiceChannel(guild, "보이스A", connect_delay=0.05)
    registry = _Registry()
    cog = PlaybackCog(
        bot=object(), registry=registry, embeds=EmbedFactory(),
        settings=Settings(bot_token=None, log_level="INFO"), resolver=_Resolver(),
    )
    first, second = _Interaction(guild, channel), _Interaction(guild, channel)
    await asyncio.gather(
        PlaybackCog.play.callback(cog, first, "곡"),
        PlaybackCog.play.callback(cog, second, "곡"),
    )
    assert channel.connect_calls == 1
    assert len(registry.created) == 1
    assert all("연결 실패" not in (embed.description or "") for embed in first.sent + second.sent)
