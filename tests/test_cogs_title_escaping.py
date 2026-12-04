"""/스킵, /삭제 응답에서 곡 제목의 마크다운 이스케이프 테스트."""

from app.cogs.playback import PlaybackCog
from app.cogs.queue import QueueCog
from app.config import Settings
from app.domain.models import Track
from app.ui.embeds import EmbedFactory

_MALICIOUS = "Song](https://evil.example/login) [x"
_ESCAPED = r"Song\](https://evil.example/login) \[x"


class _Response:
    def __init__(self):
        self.sent = []

    def is_done(self):
        return False

    async def send_message(self, *, embed, ephemeral=False):
        self.sent.append(embed)


class _Interaction:
    def __init__(self):
        self.response = _Response()


class _Player:
    def __init__(self, track):
        self.track = track

    def skip(self):
        return self.track

    def remove(self, position):
        return self.track


def _track(title):
    return Track(
        title=title, stream_url="http://s", webpage_url="http://w",
        duration=None, thumbnail=None, uploader="u", requester="@r",
    )


def _with_player(cog, player):
    async def require_control(interaction):
        return player

    cog.require_control = require_control
    return cog


async def test_skip_response_escapes_markdown_in_title():
    cog = PlaybackCog(
        bot=object(), registry=None, embeds=EmbedFactory(),
        settings=Settings(bot_token=None, log_level="INFO"), resolver=None,
    )
    _with_player(cog, _Player(_track(_MALICIOUS)))
    interaction = _Interaction()
    await PlaybackCog.skip.callback(cog, interaction)
    assert f"**{_ESCAPED}**" in interaction.response.sent[0].description


async def test_remove_response_escapes_markdown_in_title():
    cog = QueueCog(
        bot=object(), registry=None, embeds=EmbedFactory(),
        settings=Settings(bot_token=None, log_level="INFO"),
    )
    _with_player(cog, _Player(_track(_MALICIOUS)))
    interaction = _Interaction()
    await QueueCog.remove.callback(cog, interaction, 1)
    assert f"**{_ESCAPED}**" in interaction.response.sent[0].description
