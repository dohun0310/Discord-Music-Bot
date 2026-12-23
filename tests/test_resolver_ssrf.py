"""/재생 URL로 임의 주소(내부망 포함)에 요청을 보내지 않는지 검증한다 (#42)."""

import contextlib
import http.server
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
import yt_dlp

from app.services.resolver import DEFAULT_YTDL_OPTIONS, YtDlpTrackResolver


class _RecordingHandler(http.server.BaseHTTPRequestHandler):
    """받은 요청 경로를 기록하고 짧은 HTML을 돌려주는 핸들러."""

    hits: list[str] = []

    def do_GET(self):
        self.hits.append(self.path)
        body = b"<html><head><title>internal</title></head><body>secret</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


@pytest.fixture
def local_server():
    _RecordingHandler.hits = []
    server = http.server.HTTPServer(("127.0.0.1", 0), _RecordingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, _RecordingHandler.hits
    finally:
        server.shutdown()
        server.server_close()


def test_default_options_allow_only_youtube_extractors():
    assert DEFAULT_YTDL_OPTIONS["allowed_extractors"] == ["youtube.*"]


@pytest.mark.parametrize("path", [
    "/admin",
    "/a.mp3",
    # Mediasite 추출기는 호스트와 관계없이 이 경로 형식의 URL을 받는다.
    "/Mediasite/Play/2db6c271681e4f199af3c60d1f82869b1d",
])
async def test_resolve_does_not_request_arbitrary_url(local_server, path):
    server, hits = local_server
    url = f"http://127.0.0.1:{server.server_address[1]}{path}"
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        resolver = YtDlpTrackResolver(
            ytdl_options=DEFAULT_YTDL_OPTIONS, batch_size=10, first_batch_size=10, executor=executor,
        )
        # 해석 실패를 None으로 돌려주든 DownloadError로 알리든, 요청이 없어야 한다.
        with contextlib.suppress(yt_dlp.utils.DownloadError):
            result = await resolver.resolve(url, "@user")
            assert result is None
    finally:
        executor.shutdown(wait=False)

    assert hits == []


@pytest.mark.parametrize("query", [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://youtu.be/dQw4w9WgXcQ",
    "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://www.youtube.com/shorts/dQw4w9WgXcQ",
    "https://www.youtube.com/playlist?list=PLx0sYbCqOb8TBPRdmBHs5Iftvv9TPboYG",
    "ytsearch:아이유 밤편지",
])
def test_youtube_inputs_still_have_an_allowed_extractor(query):
    ytdl = yt_dlp.YoutubeDL(DEFAULT_YTDL_OPTIONS)
    assert any(ie.suitable(query) for ie in ytdl._ies.values())


def test_other_sites_are_not_allowed():
    ytdl = yt_dlp.YoutubeDL(DEFAULT_YTDL_OPTIONS)
    url = "https://soundcloud.com/rick-astley-official/never-gonna-give-you-up-4"
    assert not any(ie.suitable(url) for ie in ytdl._ies.values())
