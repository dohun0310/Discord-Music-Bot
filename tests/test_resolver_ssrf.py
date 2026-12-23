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


def test_default_options_disable_generic_extractor():
    assert DEFAULT_YTDL_OPTIONS["allowed_extractors"] == ["default", "-generic"]


@pytest.mark.parametrize("path", ["/admin", "/a.mp3"])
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
