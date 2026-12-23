"""yt-dlp가 ignoreerrors로 삼킨 오류를 resolve()가 DownloadError로 알리는지 검증한다 (#43)."""

import http.server
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
import yt_dlp

from app.services.resolver import (
    DEFAULT_YTDL_OPTIONS,
    PlaylistBatch,
    PlaylistResolution,
    YtDlpTrackResolver,
)


def _entry(title):
    return dict(url="http://stream", title=title, webpage_url="http://watch")


def _fake_ytdl(result, errors=()):
    """extract_info 중 errors를 yt-dlp logger로 보고하고 result를 반환하는 가짜 YoutubeDL."""

    class _FakeYTDL:
        def __init__(self, opts):
            self._logger = opts.get("logger")

        def extract_info(self, query, download=False):
            for message in errors:
                if self._logger is not None:
                    self._logger.error(message)
            return result

    return _FakeYTDL


@pytest.fixture
def executor():
    pool = ThreadPoolExecutor(max_workers=1)
    yield pool
    pool.shutdown(wait=False)


def _resolver(executor, factory=yt_dlp.YoutubeDL, options=None):
    return YtDlpTrackResolver(
        ytdl_options=options if options is not None else {}, batch_size=10, first_batch_size=10,
        executor=executor, ytdl_factory=factory,
    )


async def test_resolve_raises_last_reported_error_when_result_is_none(executor):
    factory = _fake_ytdl(None, errors=["ERROR: 첫 오류", "ERROR: [youtube] x: Private video"])
    with pytest.raises(yt_dlp.utils.DownloadError) as exc_info:
        await _resolver(executor, factory).resolve("https://youtu.be/x", "@user")
    assert str(exc_info.value) == "[youtube] x: Private video"


async def test_resolve_returns_none_without_reported_error(executor):
    result = await _resolver(executor, _fake_ytdl(None)).resolve("https://youtu.be/x", "@user")
    assert result is None


async def test_playlist_skips_unavailable_entry_despite_reported_error(executor):
    data = {"title": "리스트", "entries": [_entry("a"), None, _entry("c")]}
    factory = _fake_ytdl(data, errors=["ERROR: [youtube] b: Video unavailable"])
    result = await _resolver(executor, factory).resolve(
        "https://www.youtube.com/playlist?list=PLx", "@user",
    )
    assert isinstance(result, PlaylistResolution)
    assert [t.title for t in result.tracks] == ["a", "c"]
    assert result.next_start_index == 4


async def test_load_playlist_batch_stays_empty_on_reported_error(executor):
    factory = _fake_ytdl(None, errors=["ERROR: 배치 오류"])
    batch = await _resolver(executor, factory).load_playlist_batch("http://list", 11, "@user")
    assert batch == PlaylistBatch(tracks=[], entry_count=0)


class _HtmlHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<html><head><title>page</title></head><body>no media</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def html_url():
    server = http.server.HTTPServer(("127.0.0.1", 0), _HtmlHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/page"
    finally:
        server.shutdown()
        server.server_close()


async def test_resolve_raises_download_error_for_unsupported_url(executor, html_url):
    resolver = _resolver(executor, options=DEFAULT_YTDL_OPTIONS)
    with pytest.raises(yt_dlp.utils.DownloadError) as exc_info:
        await resolver.resolve(html_url, "@user")
    # generic 추출기가 켜져 있으면 "Unsupported URL", 꺼져 있으면 "No suitable extractor"다.
    message = str(exc_info.value)
    assert "Unsupported URL" in message or "No suitable extractor" in message
    assert html_url in message
