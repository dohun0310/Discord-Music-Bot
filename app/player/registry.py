"""guild_id → GuildPlayer 수명주기 관리 + 음성 상태 이벤트 라우팅."""

from __future__ import annotations

import logging
from typing import Callable, Optional

import discord

from .guild_player import GuildPlayer

logger = logging.getLogger(__name__)

PlayerFactory = Callable[..., GuildPlayer]


class PlayerRegistry:
    """길드별 GuildPlayer를 보관한다. 플레이어 생성은 주입받은 팩토리에 맡긴다."""

    def __init__(self, *, player_factory: PlayerFactory) -> None:
        self._player_factory = player_factory
        self._players: dict[int, GuildPlayer] = {}

    def get(self, guild_id: int) -> Optional[GuildPlayer]:
        return self._players.get(guild_id)

    def create(
        self, *, guild: discord.Guild, text_channel, voice_client,
    ) -> GuildPlayer:
        def on_destroy(guild_id: int) -> None:
            # 늦게 완료된 옛 플레이어의 정리가 새 플레이어를 제거하지 않도록
            # 등록된 플레이어가 자기 자신일 때만 제거한다.
            if self._players.get(guild_id) is player:
                del self._players[guild_id]

        player = self._player_factory(
            guild=guild, text_channel=text_channel, voice_client=voice_client,
            on_destroy=on_destroy,
        )
        self._players[guild.id] = player
        return player

    def all(self) -> list[GuildPlayer]:
        return list(self._players.values())

    async def notify_voice_state(
        self, member, before, after, bot_user_id: int,
    ) -> None:
        """음성 상태 변경을 해당 길드 플레이어에 라우팅한다."""
        player = self._players.get(member.guild.id)
        if player is None:
            return
        if member.id == bot_user_id and before.channel and not after.channel:
            logger.info("[%s] 봇 음성 연결 해제 감지 - 플레이어 정리", member.guild.name)
            await player.destroy(notify=False)
            return
        player.on_voice_members_changed()
