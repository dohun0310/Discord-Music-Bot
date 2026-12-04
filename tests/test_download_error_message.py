"""DownloadError 문구를 사용자 안내 문구로 바꾸는 매핑을 검증한다 (#43).

예시 문구는 현재 yt-dlp가 실제로 내는 오류 메시지다.
"""

import pytest
import yt_dlp

from app.cogs.playback import PlaybackCog

_NOT_FOUND = "해당 영상을 찾을 수 없거나 비공개 영상입니다."
_UNSUPPORTED = "지원하지 않는 URL 형식입니다."


@pytest.mark.parametrize("text", [
    "ERROR: [youtube] yZIXLfi8CZQ: Private video. If the owner of this video has granted you access, please sign in.",
    "ERROR: [youtube] yYr8q0y5Jfg: Video unavailable. This video is not available",
    "ERROR: [youtube] aaaaaaaaaaa: This video is unavailable",
    "ERROR: [youtube] 6SJNVb0GnPI: This video has been removed for violating YouTube's policy on hate speech.",
])
def test_unavailable_or_private_video_message(text):
    exc = yt_dlp.utils.DownloadError(text)
    assert PlaybackCog._download_error_message(exc) == _NOT_FOUND


@pytest.mark.parametrize("text", [
    "ERROR: Unsupported URL: http://127.0.0.1:8000/page",
    "ERROR: No suitable extractor found for URL http://127.0.0.1:8000/page",
])
def test_unsupported_url_message(text):
    exc = yt_dlp.utils.DownloadError(text)
    assert PlaybackCog._download_error_message(exc) == _UNSUPPORTED


def test_other_error_message_includes_original_text():
    exc = yt_dlp.utils.DownloadError("ERROR: 알 수 없는 오류")
    assert PlaybackCog._download_error_message(exc) == "영상을 가져오는 중 오류 발생: ERROR: 알 수 없는 오류"
