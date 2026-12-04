"""플레이리스트 지연 로딩 상태와 배치 로드 (GuildPlayer에서 분리).

추가된 플레이리스트는 순서대로 보관하고, 앞의 플레이리스트가 끝나면 다음
플레이리스트를 이어서 불러온다.
로딩 플래그는 maybe_load에서 동기적으로 세워 이중 로드 레이스를 막는다.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Coroutine, Deque, List

from ..domain.models import Track
from ..services.resolver import TrackResolver

logger = logging.getLogger(__name__)

AddTracks = Callable[[List[Track]], int]
Spawn = Callable[[Coroutine[Any, Any, None]], None]


@dataclass
class _PendingPlaylist:
    url: str
    next_index: int
    requester: str


class PlaylistAutoLoader:
    def __init__(
        self, *, resolver: TrackResolver, threshold: int, guild_name: str = "",
    ) -> None:
        self._resolver = resolver
        self._threshold = threshold
        self._guild_name = guild_name
        self._pending: Deque[_PendingPlaylist] = deque()
        self._loading = False
        self._generation = 0

    @property
    def active(self) -> bool:
        return bool(self._pending)

    def add(self, url: str, next_index: int, requester: str) -> None:
        """플레이리스트를 대기 목록 끝에 추가한다. 진행 중인 로드는 유지한다."""
        self._pending.append(_PendingPlaylist(url, next_index, requester))

    def clear(self) -> None:
        self._generation += 1
        self._pending.clear()

    def maybe_load(self, queue_size: int, add_tracks: AddTracks, spawn: Spawn) -> None:
        """대기열이 임계값 미만이면 다음 배치 로드를 spawn한다 (비차단)."""
        if self.active and not self._loading and queue_size < self._threshold:
            self._loading = True
            spawn(self._load(add_tracks))

    async def _load(self, add_tracks: AddTracks) -> None:
        generation = self._generation
        try:
            while self._pending:
                playlist = self._pending[0]
                try:
                    batch = await self._resolver.load_playlist_batch(
                        playlist.url, playlist.next_index, playlist.requester or "자동 로드"
                    )
                except Exception as exc:  # noqa: BLE001 - 로딩 실패 시 해당 플레이리스트만 포기
                    logger.error("[%s] 배치 로드 실패 - %s", self._guild_name, exc, exc_info=True)
                    batch = None
                if generation != self._generation:
                    return  # 대기 중 clear()로 무효화된 결과는 폐기
                if batch is not None and batch.entry_count > 0:
                    added = add_tracks(batch.tracks)
                    # 재생 불가 항목도 플레이리스트 위치를 차지하므로 응답 항목 수만큼 전진한다.
                    playlist.next_index += batch.entry_count
                    logger.info("[%s] 플레이리스트 배치 로드 %d곡", self._guild_name, added)
                    return
                # 플레이리스트 끝이거나 로드 실패: 꺼내고 다음 플레이리스트에서 이어서 불러온다.
                self._pending.popleft()
        finally:
            self._loading = False
