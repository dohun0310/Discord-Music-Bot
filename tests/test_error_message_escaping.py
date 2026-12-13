"""오류 안내 임베드에 넣는 예외 문구의 마크다운 이스케이프 테스트."""

import time

from app.cogs.playback import PlaybackCog
from app.domain.models import Track
from tests.test_guild_player import _make_player, _wait_until

_MALICIOUS = "Song](https://evil.example/login) [x"
_ESCAPED = r"Song\](https://evil.example/login) \[x"


def test_download_error_fallback_escapes_markdown():
    message = PlaybackCog._download_error_message(Exception(_MALICIOUS))
    assert message == f"영상을 가져오는 중 오류 발생: {_ESCAPED}"


async def test_refresh_failure_message_escapes_title():
    player, _, channel, _, _, resolver = _make_player()

    async def refresh(track):
        return None

    resolver.refresh = refresh
    expired = Track(
        title=_MALICIOUS, stream_url="http://s", webpage_url="http://w",
        duration=100.0, thumbnail=None, uploader="u", requester="@r",
        resolved_at=time.monotonic() - 10 ** 6,
    )
    try:
        player.add_track(expired)
        await _wait_until(lambda: channel.sent)
        assert channel.sent[0].description.endswith(f"재생 오류: 만료된 곡 재해석 실패: {_ESCAPED}")
    finally:
        await player.destroy(notify=False)


async def test_playback_error_message_escapes_markdown():
    player, vc, channel, _, _, _ = _make_player()
    try:
        player.add_track(Track(
            title="곡", stream_url="http://s", webpage_url="http://w",
            duration=100.0, thumbnail=None, uploader="u", requester="@r",
        ))
        await _wait_until(lambda: vc.is_playing())
        vc.finish_track(RuntimeError(_MALICIOUS))
        await _wait_until(lambda: len(channel.sent) >= 2)
        assert channel.sent[1].description.endswith(f"재생 중 오류: {_ESCAPED}")
    finally:
        await player.destroy(notify=False)
