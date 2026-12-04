"""로깅 설정 분리. main 진입점에서 1회 호출한다."""

from __future__ import annotations

import logging
from typing import Optional


def parse_log_level(level: str) -> Optional[int]:
    """LOG_LEVEL 값을 로그 수준 숫자로 바꾼다. 표준 수준 이름이 아니면 None."""
    # 등록되지 않은 이름이면 getLevelName은 "Level X" 문자열을 반환한다.
    resolved = logging.getLevelName(level.strip().upper())
    return resolved if isinstance(resolved, int) else None


def configure_logging(level: str = "INFO") -> None:
    resolved = parse_log_level(level)
    logging.basicConfig(
        level=logging.INFO if resolved is None else resolved,
        format="[%(asctime)s] [%(levelname)s] [%(name)s] [%(funcName)s:%(lineno)d] %(message)s",
    )
    for noisy in ("discord", "discord.gateway", "discord.client", "discord.http"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if resolved is None:
        logging.getLogger(__name__).warning("알 수 없는 LOG_LEVEL 값 %r - INFO로 실행합니다.", level)
