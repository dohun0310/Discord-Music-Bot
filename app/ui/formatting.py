"""표시용 포맷 헬퍼 (순수 함수)."""

from __future__ import annotations

import re
from typing import Optional

from discord.utils import escape_markdown

# escape_markdown()은 마스킹 링크의 대괄호를 이스케이프하지 않으므로 따로 처리한다.
# 백슬래시로 시작하는 두 글자는 이미 이스케이프된 것이므로 그대로 둔다.
_UNESCAPED_BRACKET = re.compile(r"(\\.)|([\[\]])", re.DOTALL)


def format_time(seconds: Optional[float]) -> str:
    """초를 'H:MM:SS' 또는 'MM:SS'로 변환. None이면 '--:--'."""
    if seconds is None:
        return "--:--"
    total_seconds = int(seconds)
    minutes, secs = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def create_progress_bar(current: float, total: float, length: int = 12) -> str:
    """진행률 바 문자열을 만든다."""
    if total <= 0:
        return "▬" * length
    progress = min(current / total, 1.0)
    filled = int(progress * length)
    return "▬" * filled + "🔘" + "▬" * (length - filled - 1)


def truncate_string(text: str, max_length: int = 50, suffix: str = "...") -> str:
    """최대 길이를 넘으면 접미사를 붙여 자른다."""
    if len(text) <= max_length:
        return text
    return text[: max_length - len(suffix)] + suffix


def escape_text(text: str) -> str:
    """사용자 입력 문자열이 마크다운(마스킹 링크 포함)으로 해석되지 않도록 이스케이프한다."""
    escaped = escape_markdown(text)
    return _UNESCAPED_BRACKET.sub(lambda m: m.group(1) or "\\" + m.group(2), escaped)


def display_title(title: str, max_length: int) -> str:
    """제목을 자른 뒤 이스케이프한다. 자르기가 이스케이프 백슬래시를 끊지 않도록 순서를 지킨다."""
    return escape_text(truncate_string(title, max_length))
