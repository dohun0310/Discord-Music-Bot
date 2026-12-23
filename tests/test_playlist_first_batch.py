"""플레이리스트 첫 배치에 재생할 수 있는 곡이 없을 때의 해석과 /재생 응답 테스트."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from app.cogs.playback import PlaybackCog
from app.config import Settings
from app.services.resolver import PlaylistResolution, YtDlpTrackResolver, build_resolution
from app.ui.embeds import EmbedFactory
from tests.test_cogs_playback import _Guild, _Interaction, _Player, _Registry, _VoiceChannel


def _entry(title):
    return dict(url="http://stream", title=title, webpage_url="http://watch")


def _fake_ytdl(pages, calls):
    """playlist_items 값마다 정해 둔 extract_info 결과를 돌려주는 가짜 YoutubeDL."""

    class _FakeYTDL:
        def __init__(self, opts):
            self._items = opts["playlist_items"]

        def extract_info(self, query, download=False):
            calls.append((query, self._items))
            return pages[self._items]

    return _FakeYTDL


@pytest.fixture
def executor():
    pool = ThreadPoolExecutor(max_workers=1)
    yield pool
    pool.shutdown(wait=False)


def _resolver(executor, pages, calls):
    return YtDlpTrackResolver(
        ytdl_options={}, batch_size=10, first_batch_size=10, executor=executor,
        ytdl_factory=_fake_ytdl(pages, calls),
    )


def test_build_resolution_keeps_playlist_without_playable_tracks():
    data = {"title": "리스트", "entries": [None, None]}
    res = build_resolution(data, query="http://list", requester="@r", is_search=False)
    assert isinstance(res, PlaylistResolution)
    assert res.tracks == []
    assert res.next_start_index == 3


def test_build_resolution_search_without_results_is_none():
    assert build_resolution({"entries": []}, query="q", requester="@r", is_search=True) is None


async def test_resolve_loads_next_batch_until_playable_track(executor):
    calls = []
    pages = {
        "1-10": {"title": "리스트", "webpage_url": "http://list", "entries": [None] * 10},
        "11-20": {"entries": [None, _entry("재생 가능")]},
    }
    res = await _resolver(executor, pages, calls).resolve("https://www.youtube.com/playlist?list=x", "@r")
    assert [t.title for t in res.tracks] == ["재생 가능"]
    assert res.next_start_index == 13  # 1~12번 위치까지 확인함
    assert calls[1] == ("http://list", "11-20")


async def test_resolve_returns_empty_playlist_when_nothing_is_playable(executor):
    calls = []
    pages = {
        "1-10": {"title": "리스트", "webpage_url": "http://list", "entries": [None] * 10},
        "11-20": {"entries": []},
    }
    res = await _resolver(executor, pages, calls).resolve("https://www.youtube.com/playlist?list=x", "@r")
    assert res.tracks == []
    assert len(calls) == 2


async def test_resolve_stops_looking_after_search_limit(executor):
    """모든 곡을 가져오지 못해도 PLAYABLE_SEARCH_LIMIT번째 항목까지만 확인한다."""
    calls = []
    pages = {f"{start}-{start + 9}": {"entries": [None] * 10} for start in range(11, 201, 10)}
    pages["1-10"] = {"title": "리스트", "webpage_url": "http://list", "entries": [None] * 10}
    res = await _resolver(executor, pages, calls).resolve("https://www.youtube.com/playlist?list=x", "@r")
    assert res.tracks == []
    assert [items for _, items in calls] == ["1-10", "11-20", "21-30", "31-40", "41-50"]


async def test_resolve_does_not_load_more_for_empty_playlist(executor):
    calls = []
    pages = {"1-10": {"title": "빈 리스트", "webpage_url": "http://list", "entries": []}}
    res = await _resolver(executor, pages, calls).resolve("https://www.youtube.com/playlist?list=x", "@r")
    assert res.tracks == []
    assert len(calls) == 1


async def test_first_batch_is_small_and_later_batches_use_batch_size(executor):
    calls = []
    pages = {
        "1-3": {"title": "리스트", "webpage_url": "http://list",
                "entries": [_entry("a"), _entry("b"), _entry("c")]},
        "4-13": {"entries": [_entry("d")]},
    }
    resolver = YtDlpTrackResolver(
        ytdl_options={}, batch_size=10, first_batch_size=3, executor=executor,
        ytdl_factory=_fake_ytdl(pages, calls),
    )
    res = await resolver.resolve("https://www.youtube.com/playlist?list=x", "@r")
    assert [t.title for t in res.tracks] == ["a", "b", "c"]
    assert res.next_start_index == 4
    batch = await resolver.load_playlist_batch(res.original_url, res.next_start_index, "@r")
    assert [t.title for t in batch.tracks] == ["d"]
    assert [items for _, items in calls] == ["1-3", "4-13"]


class _PlaylistPlayer(_Player):
    def __init__(self, voice_client):
        super().__init__(voice_client)
        self.playlists = []

    def set_playlist(self, url, next_index, requester):
        self.playlists.append((url, next_index))

    def add_tracks(self, tracks):
        return len(tracks)


class _PlaylistRegistry(_Registry):
    def create(self, *, guild, text_channel, voice_client):
        player = _PlaylistPlayer(voice_client)
        self.players[guild.id] = player
        self.created.append(player)
        return player


class _EmptyPlaylistResolver:
    async def resolve(self, query, requester):
        return PlaylistResolution(title="리스트", original_url="http://list", tracks=[], next_start_index=11)


async def test_play_warns_without_registering_playlist_that_has_no_playable_track():
    guild = _Guild()
    channel = _VoiceChannel(guild, "보이스A")
    registry = _PlaylistRegistry()
    cog = PlaybackCog(
        bot=object(), registry=registry, embeds=EmbedFactory(),
        settings=Settings(bot_token=None, log_level="INFO"), resolver=_EmptyPlaylistResolver(),
    )
    interaction = _Interaction(guild, channel)
    await PlaybackCog.play.callback(cog, interaction, "https://www.youtube.com/playlist?list=x")
    assert registry.created[0].playlists == []
    assert "유효한 곡을 찾지 못했습니다" in interaction.sent[-1].description
