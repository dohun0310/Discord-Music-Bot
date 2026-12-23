"""query → Track 해석. 순수 파싱 함수 + yt-dlp 비동기 어댑터.

순수 함수(build_resolution/build_batch/_entry_to_track/_best_thumbnail)는 단위
테스트가 쉽고, YtDlpTrackResolver는 yt-dlp 호출을 스레드 풀에서 수행한 뒤 위임한다.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any, Optional, Protocol, Union
from urllib.parse import urlparse

import yt_dlp

from ..domain.models import Track

logger = logging.getLogger(__name__)

DEFAULT_YTDL_OPTIONS: dict[str, Any] = {
    "format": "bestaudio/best",
    # 영상 주소에 재생목록 파라미터(list=)가 붙어 있으면 그 영상만 가져온다.
    # 재생목록 주소(playlist?list=)는 그대로 재생목록으로 가져온다.
    "noplaylist": True,
    "ignoreerrors": True,
    "logtostderr": False,
    "quiet": True,
    "no_warnings": True,
    "default_search": "auto",
    "source_address": "0.0.0.0",
    "extractor_args": {"youtube": {"player_client": ["visionos"]}},
}

_REQUIRED_KEYS = ("url", "title", "webpage_url")

# yt-dlp가 스킴 없는 입력을 URL로 보는 규칙과 같다 (예: youtube.com/watch?v=...).
_URL_WITHOUT_SCHEME = re.compile(r"[^\s/]+\.[^\s/]+/")


def build_query(query: str) -> tuple[str, bool]:
    """사용자 입력을 yt-dlp 입력으로 바꾼다. 반환값은 (입력, 검색 여부).

    URL이 아닌 입력에 검색 접두사를 붙이지 않으면, yt-dlp가 11자 문자열을
    YouTube 영상 ID로, PL 등으로 시작하는 문자열을 재생목록 ID로 해석한다.
    """
    if query.lower().startswith(("http://", "https://")):
        return query, False
    if _URL_WITHOUT_SCHEME.match(query):
        return "https://" + query, False
    return "ytsearch:" + query, True


def _assert_public_host(url: str) -> None:
    """URL의 호스트가 전역(공용) 주소인지 확인한다.

    generic 추출기처럼 임의 호스트에 요청을 보내는 추출기로 내부망 주소에
    접근하는 것(SSRF)을 막는다. 호스트가 IP 리터럴이 아니면 DNS로 조회하고,
    나온 주소 중 하나라도 전역 주소가 아니면 요청 전에 거부한다.
    """
    host = urlparse(url).hostname
    if not host:
        return
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise yt_dlp.utils.DownloadError(
            f"주소를 확인할 수 없어 재생할 수 없습니다: {host}"
        ) from exc
    for info in infos:
        try:
            address = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        except ValueError as exc:
            raise yt_dlp.utils.DownloadError(
                f"주소를 확인할 수 없어 재생할 수 없습니다: {host}"
            ) from exc
        if not address.is_global:
            raise yt_dlp.utils.DownloadError(
                f"사설 또는 내부망 주소는 재생할 수 없습니다: {host}"
            )


@dataclass(frozen=True)
class TrackResolution:
    """단일 곡 또는 검색 결과."""

    track: Track


@dataclass(frozen=True)
class PlaylistResolution:
    """플레이리스트 첫 배치 + lazy loading 메타데이터."""

    title: str
    original_url: str
    tracks: list[Track]
    next_start_index: int


@dataclass(frozen=True)
class PlaylistBatch:
    """플레이리스트 다음 배치. entry_count는 재생 불가 항목을 포함한 응답 항목 수."""

    tracks: list[Track]
    entry_count: int


ResolveResult = Union[TrackResolution, PlaylistResolution]


def _best_thumbnail(thumbnails: list[dict[str, Any]]) -> Optional[str]:
    candidates = [t for t in thumbnails if t.get("url")]
    if not candidates:
        return None
    candidates.sort(
        key=lambda x: (x.get("height", 0) or 0) * (x.get("width", 0) or 0), reverse=True
    )
    return candidates[0]["url"]


def _entry_to_track(
    entry: Optional[dict[str, Any]], requester: str,
    resolved_at: Optional[float] = None,
) -> Optional[Track]:
    if not entry:
        return None
    if not all(key in entry for key in _REQUIRED_KEYS):
        missing = [k for k in _REQUIRED_KEYS if k not in entry]
        logger.warning("항목 누락으로 제외 - 키: %s, 제목: %s", missing, entry.get("title"))
        return None
    thumbnail = entry.get("thumbnail")
    if not thumbnail and entry.get("thumbnails"):
        thumbnail = _best_thumbnail(entry["thumbnails"])
    return Track(
        title=entry["title"],
        stream_url=entry["url"],
        webpage_url=entry["webpage_url"],
        duration=entry.get("duration"),
        thumbnail=thumbnail,
        uploader=entry.get("uploader", "알 수 없음"),
        requester=requester,
        resolved_at=resolved_at,
    )


def build_resolution(
    data: dict[str, Any], *, query: str, requester: str, is_search: bool,
    resolved_at: Optional[float] = None,
) -> Optional[ResolveResult]:
    """extract_info 결과(dict)를 도메인 결과로 변환한다 (초기 해석용, 순수).

    플레이리스트는 재생할 수 있는 곡이 없어도 tracks가 빈 PlaylistResolution을 반환한다.
    """
    if "entries" in data:
        valid = [
            t for t in (
                _entry_to_track(e, requester, resolved_at) for e in data["entries"]
            ) if t
        ]
        if is_search:
            return TrackResolution(track=valid[0]) if valid else None
        title = data.get("title", "알 수 없는 플레이리스트")
        original_url = data.get("webpage_url") or data.get("original_url") or query
        return PlaylistResolution(
            title=title, original_url=original_url, tracks=valid,
            next_start_index=1 + len(data["entries"]),  # 재생 불가 항목도 위치를 차지
        )
    track = _entry_to_track(data, requester, resolved_at)
    return TrackResolution(track=track) if track else None


def build_batch(
    data: dict[str, Any], requester: str, resolved_at: Optional[float] = None,
) -> PlaylistBatch:
    """플레이리스트 다음 배치(dict)를 PlaylistBatch로 변환한다 (순수)."""
    entries = data.get("entries") or []
    tracks = [
        t for t in (_entry_to_track(e, requester, resolved_at) for e in entries) if t
    ]
    return PlaylistBatch(tracks=tracks, entry_count=len(entries))


class TrackResolver(Protocol):
    async def resolve(self, query: str, requester: str) -> Optional[ResolveResult]: ...
    async def load_playlist_batch(
        self, url: str, start_index: int, requester: str
    ) -> PlaylistBatch: ...
    async def refresh(self, track: Track) -> Optional[Track]: ...


class _YtDlpLogger:
    """yt-dlp logger 인터페이스 구현. 메시지를 logging으로 넘기고 마지막 오류를 기록한다.

    ignoreerrors=True이면 yt-dlp는 DownloadError 대신 None을 반환하므로, 원인은
    여기에 기록된 오류 메시지로만 알 수 있다. quiet/no_warnings 설정과 맞추기 위해
    오류가 아닌 메시지는 DEBUG로 남긴다.
    """

    def __init__(self) -> None:
        self.last_error: Optional[str] = None

    def debug(self, msg: str) -> None:
        logger.debug("yt-dlp: %s", msg)

    def info(self, msg: str) -> None:
        logger.debug("yt-dlp: %s", msg)

    def warning(self, msg: str) -> None:
        logger.debug("yt-dlp 경고: %s", msg)

    def error(self, msg: str) -> None:
        # 사용자 안내에 그대로 쓰이므로 yt-dlp가 붙이는 "ERROR: " 접두사는 뗀다.
        self.last_error = msg.removeprefix("ERROR: ")
        # 재생 불가 항목 건너뛰기처럼 앱이 처리하는 실패도 포함되므로 WARNING으로 남긴다.
        logger.warning("yt-dlp 오류: %s", msg)


# 첫 배치에 재생할 수 있는 곡이 없을 때 확인할 플레이리스트 항목 수의 상한.
# 모든 곡을 가져오지 못하는 오류(예: YouTube의 봇 확인 요구)가 나도 /재생 응답이
# 플레이리스트 끝까지 늦어지지 않게 한다.
PLAYABLE_SEARCH_LIMIT = 50


class YtDlpTrackResolver:
    """yt-dlp 기반 TrackResolver 구현."""

    def __init__(
        self, *, ytdl_options: dict[str, Any], batch_size: int, first_batch_size: int,
        executor: ThreadPoolExecutor, ytdl_factory=yt_dlp.YoutubeDL,
    ) -> None:
        self._options = ytdl_options
        self._batch_size = batch_size
        self._first_batch_size = first_batch_size
        self._executor = executor
        self._ytdl_factory = ytdl_factory

    async def _extract(self, query: str, playlist_items: str) -> Optional[dict[str, Any]]:
        data, _ = await self._extract_with_log(query, playlist_items)
        return data

    async def _extract_with_log(
        self, query: str, playlist_items: str
    ) -> tuple[Optional[dict[str, Any]], _YtDlpLogger]:
        """extract_info 결과와, 그 호출 중 yt-dlp가 보고한 오류를 담은 로거를 반환한다."""
        ytdl_logger = _YtDlpLogger()
        opts = dict(self._options)
        opts["playlist_items"] = playlist_items
        opts["logger"] = ytdl_logger
        ytdl = self._ytdl_factory(opts)
        # 실행 중인 이벤트 루프를 호출 시점에 얻는다. (생성 시점의 bot.loop은
        # discord.py 2.x에서 아직 _LoopSentinel이라 저장해두면 런타임에 깨진다.)
        loop = asyncio.get_running_loop()
        data = await loop.run_in_executor(
            self._executor, lambda: ytdl.extract_info(query, download=False)
        )
        return data, ytdl_logger

    async def resolve(self, query: str, requester: str) -> Optional[ResolveResult]:
        target, is_search = build_query(query)
        _assert_public_host(target)
        # 플레이리스트는 곡마다 정보를 가져오므로 첫 배치만 작게 불러와 바로 응답하고,
        # 나머지는 재생하는 동안 PlaylistAutoLoader가 batch_size씩 불러온다.
        data, ytdl_logger = await self._extract_with_log(target, f"1-{self._first_batch_size}")
        if data is None:
            # ignoreerrors 때문에 삼켜진 오류를 되살려 호출자가 원인을 안내할 수 있게 한다.
            if ytdl_logger.last_error is not None:
                raise yt_dlp.utils.DownloadError(ytdl_logger.last_error)
            return None
        result = build_resolution(
            data, query=query, requester=requester, is_search=is_search,
            resolved_at=time.monotonic(),
        )
        if isinstance(result, PlaylistResolution) and not result.tracks and data["entries"]:
            return await self._find_first_playable_batch(result, requester)
        return result

    async def _find_first_playable_batch(
        self, playlist: PlaylistResolution, requester: str,
    ) -> PlaylistResolution:
        """재생할 수 있는 곡이 나올 때까지 다음 배치를 불러온다.

        플레이리스트가 끝나거나 PLAYABLE_SEARCH_LIMIT번째 항목까지 확인해도 없으면
        tracks가 빈 결과를 반환한다.
        """
        next_index = playlist.next_start_index
        while next_index <= PLAYABLE_SEARCH_LIMIT:
            batch = await self.load_playlist_batch(playlist.original_url, next_index, requester)
            if batch.entry_count == 0:  # 플레이리스트 끝이거나 배치를 불러오지 못함
                break
            next_index += batch.entry_count  # 재생 불가 항목도 위치를 차지
            if batch.tracks:
                return replace(playlist, tracks=batch.tracks, next_start_index=next_index)
        return replace(playlist, next_start_index=next_index)

    async def load_playlist_batch(
        self, url: str, start_index: int, requester: str
    ) -> PlaylistBatch:
        end = start_index + self._batch_size - 1
        data = await self._extract(url, f"{start_index}-{end}")
        if data is None:
            return PlaylistBatch(tracks=[], entry_count=0)
        return build_batch(data, requester, resolved_at=time.monotonic())

    async def refresh(self, track: Track) -> Optional[Track]:
        """만료 의심 트랙을 webpage_url로 재해석해 새 Track을 반환한다."""
        data = await self._extract(track.webpage_url, "1")
        if data is None:
            return None
        entry: Optional[dict[str, Any]] = data
        if "entries" in data:
            entries = [e for e in data["entries"] if e]
            entry = entries[0] if entries else None
        return _entry_to_track(entry, track.requester, resolved_at=time.monotonic())
