"""재생목록 파라미터가 붙은 영상 주소를 영상 하나로 해석하는지 검증한다.

YouTube 믹스나 재생목록에서 영상 주소를 복사하면 `&list=...`가 붙는다.
"""

import pytest
import yt_dlp

from app.services.resolver import DEFAULT_YTDL_OPTIONS


class _SilentLogger:
    def __init__(self):
        self.errors = []

    def debug(self, msg):
        pass

    info = warning = debug

    def error(self, msg):
        self.errors.append(msg)


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=RDdQw4w9WgXcQ&start_radio=1",  # 믹스
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLx0sYbCqOb8TBPRdmBHs5Iftvv9TPboYG&index=3",
])
def test_video_url_with_list_param_resolves_to_the_video(monkeypatch, url):
    def no_network(self, *args, **kwargs):
        raise AssertionError("재생목록을 가져오려고 네트워크에 요청함")

    monkeypatch.setattr(yt_dlp.YoutubeDL, "urlopen", no_network)
    logger = _SilentLogger()
    ytdl = yt_dlp.YoutubeDL({**DEFAULT_YTDL_OPTIONS, "logger": logger})
    result = ytdl.extract_info(url, download=False, process=False)
    assert logger.errors == []
    assert result["_type"] == "url"
    assert result["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
