import asyncio

from app.domain.models import Track
from app.player.autoloader import PlaylistAutoLoader
from app.services.resolver import PlaylistBatch


def _track(title):
    return Track(
        title=title, stream_url="http://s/" + title, webpage_url="http://w",
        duration=None, thumbnail=None, uploader="u", requester="@r",
    )


class _FakeResolver:
    """batches 리스트를 순서대로 반환. Exception 항목은 raise."""

    def __init__(self, batches):
        self.batches = list(batches)
        self.calls = []

    async def load_playlist_batch(self, url, start_index, requester):
        self.calls.append((url, start_index, requester))
        item = self.batches.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, PlaylistBatch):
            return item
        return PlaylistBatch(tracks=item, entry_count=len(item))


def _harness(loader):
    """(added, run_all) — spawn된 코루틴을 모아 실행하는 헬퍼."""
    added, pending = [], []

    def add_tracks(tracks):
        added.extend(tracks)
        return len(tracks)

    async def run_all():
        while pending:
            await pending.pop(0)

    def spawn(coro):
        pending.append(coro)

    return added, add_tracks, spawn, run_all


async def test_loads_batch_below_threshold_and_advances_index():
    resolver = _FakeResolver([[_track("a"), _track("b")], [_track("c")]])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://list", 4, "@r")
    added, add_tracks, spawn, run_all = _harness(loader)

    loader.maybe_load(2, add_tracks, spawn)
    await run_all()
    assert [t.title for t in added] == ["a", "b"]
    assert resolver.calls[0] == ("http://list", 4, "@r")

    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    assert resolver.calls[1] == ("http://list", 6, "@r")  # 4 + 2


async def test_no_load_when_queue_at_threshold():
    resolver = _FakeResolver([])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://list", 1, "@r")
    _, add_tracks, spawn, run_all = _harness(loader)
    loader.maybe_load(3, add_tracks, spawn)
    await run_all()
    assert resolver.calls == []


async def test_no_load_when_inactive():
    resolver = _FakeResolver([])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    _, add_tracks, spawn, run_all = _harness(loader)
    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    assert resolver.calls == []


async def test_no_double_load_before_first_finishes():
    resolver = _FakeResolver([[_track("a")]])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://list", 1, "@r")
    _, add_tracks, spawn, run_all = _harness(loader)
    loader.maybe_load(0, add_tracks, spawn)
    loader.maybe_load(0, add_tracks, spawn)  # 아직 첫 로드 미완료 → 무시
    await run_all()
    assert len(resolver.calls) == 1


async def test_empty_batch_deactivates():
    resolver = _FakeResolver([[]])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://list", 1, "@r")
    _, add_tracks, spawn, run_all = _harness(loader)
    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    assert loader.active is False


async def test_error_deactivates():
    resolver = _FakeResolver([RuntimeError("만료")])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://list", 1, "@r")
    _, add_tracks, spawn, run_all = _harness(loader)
    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    assert loader.active is False


class _GatedResolver:
    """gate가 열릴 때까지 로드를 지연시켜 in-flight 상태를 재현한다."""

    def __init__(self, tracks):
        self.tracks = tracks
        self.gate = asyncio.Event()
        self.calls = []

    async def load_playlist_batch(self, url, start_index, requester):
        self.calls.append((url, start_index, requester))
        await self.gate.wait()
        return PlaylistBatch(tracks=self.tracks, entry_count=len(self.tracks))


async def test_clear_during_inflight_load_discards_results():
    resolver = _GatedResolver([_track("a")])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://list", 1, "@r")
    added = []

    def add_tracks(tracks):
        added.extend(tracks)
        return len(tracks)

    tasks = []
    loader.maybe_load(0, add_tracks, lambda c: tasks.append(asyncio.ensure_future(c)))
    await asyncio.sleep(0)  # _load가 await 지점까지 진행
    loader.clear()          # 사용자가 대기열을 비움
    resolver.gate.set()
    await asyncio.gather(*tasks)
    assert added == []            # 폐기된 결과가 큐에 들어가지 않음
    assert loader.active is False


async def test_add_during_inflight_load_keeps_current_batch():
    resolver = _GatedResolver([_track("먼저곡")])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://first", 1, "@r")
    added = []

    def add_tracks(tracks):
        added.extend(tracks)
        return len(tracks)

    tasks = []
    loader.maybe_load(0, add_tracks, lambda c: tasks.append(asyncio.ensure_future(c)))
    await asyncio.sleep(0)
    loader.add("http://second", 5, "@r")  # 다른 플레이리스트를 이어서 추가
    resolver.gate.set()
    await asyncio.gather(*tasks)
    assert [t.title for t in added] == ["먼저곡"]  # 먼저 추가한 플레이리스트의 배치를 버리지 않음

    loader.maybe_load(0, add_tracks, lambda c: tasks.append(asyncio.ensure_future(c)))
    await asyncio.gather(*tasks)
    assert resolver.calls[1] == ("http://first", 2, "@r")  # 먼저 추가한 플레이리스트를 이어서 로드


async def test_next_index_advances_by_entry_count():
    resolver = _FakeResolver([
        PlaylistBatch(tracks=[_track("a"), _track("c")], entry_count=3),  # b는 재생 불가
        [_track("d")],
    ])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://list", 1, "@r")
    added, add_tracks, spawn, run_all = _harness(loader)

    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    assert [t.title for t in added] == ["a", "c", "d"]
    assert resolver.calls[1][1] == 4  # 1 + 응답 항목 3 (유효한 2곡이 아니라)


async def test_unavailable_only_batch_keeps_loading():
    resolver = _FakeResolver([
        PlaylistBatch(tracks=[], entry_count=10),  # 배치 전체가 재생 불가
        [_track("k")],
    ])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://list", 1, "@r")
    added, add_tracks, spawn, run_all = _harness(loader)

    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    assert loader.active is True  # 플레이리스트 끝으로 오인하지 않음
    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    assert resolver.calls[1][1] == 11
    assert [t.title for t in added] == ["k"]


async def test_finished_playlist_continues_with_next_playlist():
    resolver = _FakeResolver([[_track("a1")], [], [_track("b1")], []])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://a", 2, "@a")
    loader.add("http://b", 5, "@b")
    added, add_tracks, spawn, run_all = _harness(loader)

    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    loader.maybe_load(0, add_tracks, spawn)  # a가 끝나면 같은 로드에서 b를 이어서 불러옴
    await run_all()
    assert [t.title for t in added] == ["a1", "b1"]
    assert resolver.calls == [("http://a", 2, "@a"), ("http://a", 3, "@a"), ("http://b", 5, "@b")]

    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    assert loader.active is False  # 모든 플레이리스트가 끝남


async def test_failed_playlist_continues_with_next_playlist():
    resolver = _FakeResolver([RuntimeError("만료"), [_track("b1")]])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://a", 2, "@r")
    loader.add("http://b", 2, "@r")
    added, add_tracks, spawn, run_all = _harness(loader)

    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    assert [t.title for t in added] == ["b1"]
    assert [call[0] for call in resolver.calls] == ["http://a", "http://b"]


async def test_clear_removes_all_pending_playlists():
    resolver = _FakeResolver([])
    loader = PlaylistAutoLoader(resolver=resolver, threshold=3)
    loader.add("http://a", 2, "@r")
    loader.add("http://b", 2, "@r")
    _, add_tracks, spawn, run_all = _harness(loader)

    loader.clear()
    loader.maybe_load(0, add_tracks, spawn)
    await run_all()
    assert loader.active is False
    assert resolver.calls == []
