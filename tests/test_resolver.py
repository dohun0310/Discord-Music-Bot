from app.domain.models import Track
from app.services.resolver import (
    PlaylistBatch,
    PlaylistResolution,
    TrackResolution,
    YtDlpTrackResolver,
    build_batch,
    build_resolution,
)


def _entry(**kw):
    base = dict(
        url="http://stream", title="제목", webpage_url="http://watch",
        duration=120, thumbnail="http://t", uploader="up", view_count=1,
    )
    base.update(kw)
    return base


def test_single_track_resolution():
    res = build_resolution(_entry(), query="http://watch", requester="@r", is_search=False)
    assert isinstance(res, TrackResolution)
    assert res.track.title == "제목"
    assert res.track.stream_url == "http://stream"
    assert res.track.requester == "@r"


def test_search_returns_first_valid():
    data = {"entries": [None, _entry(title="첫째"), _entry(title="둘째")]}
    res = build_resolution(data, query="검색어", requester="@r", is_search=True)
    assert isinstance(res, TrackResolution)
    assert res.track.title == "첫째"


def test_playlist_resolution_metadata():
    data = {
        "title": "내 리스트", "webpage_url": "http://list",
        "entries": [_entry(title="a"), _entry(title="b")],
    }
    res = build_resolution(data, query="http://list", requester="@r", is_search=False)
    assert isinstance(res, PlaylistResolution)
    assert res.title == "내 리스트"
    assert [t.title for t in res.tracks] == ["a", "b"]
    assert res.next_start_index == 1 + 2  # start(1) + 응답 항목 수


def test_playlist_next_start_index_counts_unavailable_entries():
    data = {"entries": [_entry(title="a"), None, _entry(title="c"), None, _entry(title="e")]}
    res = build_resolution(data, query="http://list", requester="@r", is_search=False)
    assert [t.title for t in res.tracks] == ["a", "c", "e"]
    assert res.next_start_index == 6  # 재생 불가 2곡도 위치를 차지


def test_missing_required_key_dropped():
    bad = _entry()
    del bad["url"]
    data = {"entries": [bad, _entry(title="ok")]}
    res = build_resolution(data, query="q", requester="@r", is_search=True)
    assert res.track.title == "ok"


def test_build_batch_returns_tracks():
    data = {"entries": [_entry(title="a"), _entry(title="b")]}
    batch = build_batch(data, requester="@auto")
    assert isinstance(batch, PlaylistBatch)
    assert [t.title for t in batch.tracks] == ["a", "b"]
    assert all(isinstance(t, Track) for t in batch.tracks)
    assert batch.tracks[0].requester == "@auto"
    assert batch.entry_count == 2


def test_build_batch_counts_unavailable_entries():
    batch = build_batch({"entries": [None, _entry(title="b"), None]}, requester="@r")
    assert [t.title for t in batch.tracks] == ["b"]
    assert batch.entry_count == 3


def test_build_batch_without_entries_is_empty():
    batch = build_batch({}, requester="@r")
    assert batch.tracks == [] and batch.entry_count == 0


def test_thumbnail_picks_highest_resolution():
    entry = _entry(thumbnail=None, thumbnails=[
        {"url": "low", "width": 10, "height": 10},
        {"url": "high", "width": 100, "height": 100},
    ])
    res = build_resolution(entry, query="q", requester="@r", is_search=False)
    assert res.track.thumbnail == "high"


async def test_resolve_uses_running_loop_without_injected_loop():
    """리졸버는 외부 주입 루프 없이 실행 중인 이벤트 루프를 사용해 동작해야 한다.

    회귀 방지: build_bot가 `bot.loop`을 생성 시점에 캡처하면 discord.py 2.x의
    `_LoopSentinel`이 들어와 재생 시 'loop attribute cannot be accessed' 오류가 났다.
    resolve()는 async 컨텍스트에서 스스로 running loop를 얻어야 한다.
    """
    from concurrent.futures import ThreadPoolExecutor

    class _FakeYTDL:
        def __init__(self, opts):
            pass

        def extract_info(self, query, download=False):
            return _entry(title="재생곡")

    executor = ThreadPoolExecutor(max_workers=1)
    try:
        resolver = YtDlpTrackResolver(
            ytdl_options={}, batch_size=10, first_batch_size=10, executor=executor,
            ytdl_factory=_FakeYTDL,
        )
        result = await resolver.resolve("검색어", "@user")
    finally:
        executor.shutdown(wait=False)

    assert isinstance(result, TrackResolution)
    assert result.track.title == "재생곡"
    assert result.track.stream_url == "http://stream"


def test_resolution_stamps_resolved_at():
    res = build_resolution(
        _entry(), query="q", requester="@r", is_search=False, resolved_at=123.0
    )
    assert res.track.resolved_at == 123.0


def test_resolved_at_defaults_to_none():
    res = build_resolution(_entry(), query="q", requester="@r", is_search=False)
    assert res.track.resolved_at is None


async def test_refresh_returns_new_track_preserving_requester():
    import time
    from concurrent.futures import ThreadPoolExecutor

    from app.domain.models import Track

    class _FakeYTDL:
        def __init__(self, opts):
            pass

        def extract_info(self, query, download=False):
            return _entry(title="새로고침", url="http://stream-new")

    old_resolved_at = time.monotonic() - 1.0  # 1 second ago
    old = Track(
        title="옛곡", stream_url="http://stream-old", webpage_url="http://watch",
        duration=100.0, thumbnail=None, uploader="u", requester="@r",
        resolved_at=old_resolved_at,
    )
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        resolver = YtDlpTrackResolver(
            ytdl_options={}, batch_size=10, first_batch_size=10, executor=executor,
            ytdl_factory=_FakeYTDL,
        )
        refreshed = await resolver.refresh(old)
    finally:
        executor.shutdown(wait=False)
    assert refreshed is not None
    assert refreshed.stream_url == "http://stream-new"
    assert refreshed.requester == "@r"
    assert refreshed.resolved_at is not None and refreshed.resolved_at > old.resolved_at
