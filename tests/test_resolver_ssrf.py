"""/재생 URL로 내부망 주소에 요청을 보내지 않는지, YouTube 밖의 사이트는 허용되는지 검증한다 (#42, #78)."""

import http.server
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
import yt_dlp

from app.services.resolver import DEFAULT_YTDL_OPTIONS, TrackResolution, YtDlpTrackResolver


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


def _resolver(executor):
    return YtDlpTrackResolver(
        ytdl_options=DEFAULT_YTDL_OPTIONS, batch_size=10, first_batch_size=10, executor=executor,
    )


def test_default_options_do_not_restrict_extractors():
    # yt-dlp가 지원하는 모든 추출기를 쓴다. 내부망 차단은 추출기 목록이 아니라 주소 검사로 한다.
    assert "allowed_extractors" not in DEFAULT_YTDL_OPTIONS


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
        # 내부망 주소는 yt-dlp를 실행하기 전에 거부되므로 요청이 전혀 발생하지 않는다.
        with pytest.raises(yt_dlp.utils.DownloadError):
            await _resolver(executor).resolve(url, "@user")
    finally:
        executor.shutdown(wait=False)

    assert hits == []


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/a.mp3",
    "http://10.0.0.1/a.mp3",
    "http://172.16.0.1/a.mp3",
    "http://192.168.0.1/a.mp3",
    "http://169.254.169.254/latest/meta-data",
    "http://[::1]/a.mp3",
    "http://localhost/a.mp3",
])
async def test_private_addresses_are_rejected(url):
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        with pytest.raises(yt_dlp.utils.DownloadError) as exc_info:
            await _resolver(executor).resolve(url, "@user")
    finally:
        executor.shutdown(wait=False)

    assert "내부망" in str(exc_info.value)


@pytest.mark.parametrize("query", [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://youtu.be/dQw4w9WgXcQ",
    "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://www.youtube.com/shorts/dQw4w9WgXcQ",
    "https://www.youtube.com/playlist?list=PLx0sYbCqOb8TBPRdmBHs5Iftvv9TPboYG",
    "ytsearch:아이유 밤편지",
])
def test_youtube_inputs_have_extractors(query):
    ytdl = yt_dlp.YoutubeDL(DEFAULT_YTDL_OPTIONS)
    assert any(ie.suitable(query) for ie in ytdl._ies.values())


@pytest.mark.parametrize("url", [
    "https://soundcloud.com/rick-astley-official/never-gonna-give-you-up-4",
    "https://vimeo.com/76979871",
    "https://www.dailymotion.com/video/x86pgux",
])
def test_other_sites_have_extractors(url):
    ytdl = yt_dlp.YoutubeDL(DEFAULT_YTDL_OPTIONS)
    assert any(ie.suitable(url) for ie in ytdl._ies.values())


async def test_public_non_youtube_url_reaches_ytdlp():
    """공용 주소의 YouTube 밖 URL은 추출기 제한 없이 yt-dlp에 전달된다."""
    seen = []

    def factory(opts):
        class _Fake:
            def extract_info(self, query, download=False):
                seen.append(query)
                return {"url": "http://stream", "title": "트랙", "webpage_url": query}

        return _Fake()

    executor = ThreadPoolExecutor(max_workers=1)
    try:
        resolver = YtDlpTrackResolver(
            ytdl_options=DEFAULT_YTDL_OPTIONS, batch_size=10, first_batch_size=10,
            executor=executor, ytdl_factory=factory,
        )
        result = await resolver.resolve(
            "https://soundcloud.com/rick-astley-official/never-gonna-give-you-up-4", "@user",
        )
    finally:
        executor.shutdown(wait=False)

    assert seen == ["https://soundcloud.com/rick-astley-official/never-gonna-give-you-up-4"]
    assert isinstance(result, TrackResolution)
