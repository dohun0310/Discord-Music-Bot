"""/재생에서 곡을 해석하는 동안 플레이어가 정리된 경우의 테스트."""

from app.cogs.playback import PlaybackCog
from app.config import Settings
from app.domain.models import Track
from app.services.resolver import TrackResolution
from app.ui.embeds import EmbedFactory
from tests.test_cogs_playback import _Guild, _Interaction, _Registry, _VoiceChannel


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
