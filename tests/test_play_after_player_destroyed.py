"""/재생에서 곡을 해석하는 동안 플레이어가 정리된 경우의 테스트."""

from app.cogs.playback import PlaybackCog
from app.config import Settings
from app.domain.models import Track
from app.services.resolver import TrackResolution
from app.ui.embeds import EmbedFactory
from tests.test_cogs_playback import _Guild, _Interaction, _Player, _Registry, _VoiceChannel


class _DisconnectingResolver:
    """해석하는 동안 플레이어의 음성 연결이 끊기는 상황을 흉내 낸다."""

    def __init__(self, registry):
        self.registry = registry

    async def resolve(self, query, requester):
        self.registry.created[0].voice_client._connected = False
        return TrackResolution(track=Track(
            title="곡", stream_url="http://s", webpage_url="http://w",
            duration=None, thumbnail=None, uploader="u", requester=requester,
        ))


async def test_play_does_not_add_track_to_destroyed_player():
    guild = _Guild()
    channel = _VoiceChannel(guild, "보이스A")
    registry = _Registry()
    cog = PlaybackCog(
        bot=object(), registry=registry, embeds=EmbedFactory(),
        settings=Settings(bot_token=None, log_level="INFO"),
        resolver=_DisconnectingResolver(registry),
    )
    interaction = _Interaction(guild, channel)
    await PlaybackCog.play.callback(cog, interaction, "곡")
    assert "재생이 종료되었습니다" in interaction.sent[-1].description


class _ReconnectingTrackPlayer(_Player):
    """연결이 끊겨도 wait_for_reconnect()에서 다시 연결되는 플레이어."""

    def __init__(self, voice_client):
        super().__init__(voice_client)
        self.tracks = []

    async def wait_for_reconnect(self):
        self.voice_client._connected = True
        return True

    def add_track(self, track):
        self.tracks.append(track)

    @property
    def queue_size(self):
        return len(self.tracks)


class _ReconnectingRegistry(_Registry):
    def create(self, *, guild, text_channel, voice_client):
        player = _ReconnectingTrackPlayer(voice_client)
        self.players[guild.id] = player
        self.created.append(player)
        return player


async def test_play_adds_track_when_voice_reconnects_while_resolving():
    guild = _Guild()
    channel = _VoiceChannel(guild, "보이스A")
    registry = _ReconnectingRegistry()
    cog = PlaybackCog(
        bot=object(), registry=registry, embeds=EmbedFactory(),
        settings=Settings(bot_token=None, log_level="INFO"),
        resolver=_DisconnectingResolver(registry),
    )
    interaction = _Interaction(guild, channel)
    await PlaybackCog.play.callback(cog, interaction, "곡")
    assert [t.title for t in registry.created[0].tracks] == ["곡"]
    assert "재생이 종료되었습니다" not in (interaction.sent[-1].description or "")
