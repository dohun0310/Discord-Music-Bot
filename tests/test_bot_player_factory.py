"""합성 루트가 조립한 플레이어 팩토리 테스트."""

from app.bot import build_bot
from app.config import Settings
from app.player.guild_player import GuildPlayer
from tests.test_guild_player import _Channel, _FakeVoiceClient, _Guild, _VoiceChannel


async def test_registry_creates_guild_player_with_assembled_dependencies():
    bot = build_bot(Settings(bot_token="토큰", log_level="INFO"))
    try:
        await bot.setup_hook()
        registry = bot.get_cog("PlaybackCog").registry
        player = registry.create(
            guild=_Guild(), text_channel=_Channel(),
            voice_client=_FakeVoiceClient(_VoiceChannel()),
        )
        try:
            assert isinstance(player, GuildPlayer)
            assert registry.get(1) is player
        finally:
            await player.destroy(notify=False)
        assert registry.get(1) is None
    finally:
        await bot.close()
