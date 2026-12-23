"""재생 계열 명령: /재생 /스킵 /정지 /일시정지 /재개 /현재곡."""

from __future__ import annotations

import asyncio
import logging

import discord
import yt_dlp
from discord import app_commands
from discord.ext import commands

from ..config import Settings
from ..player.registry import PlayerRegistry
from ..services.resolver import PlaylistResolution, TrackResolver
from ..ui.embeds import EmbedFactory
from ..ui.formatting import display_title, escape_text
from ..ui.theme import Emoji
from .base import MusicCog

logger = logging.getLogger(__name__)

VOICE_RECOVERY_POLL = 0.5


async def connect_voice(
    guild: discord.Guild, channel: discord.abc.Connectable,
    *, recovery_timeout: float,
) -> discord.VoiceClient:
    """음성 채널에 연결한다. 플레이어 없이 남은 VoiceClient가 있으면 재사용한다.

    discord.py는 음성 웹소켓이 끊기면 채널을 잠시 나갔다가 재연결한다. 재연결이
    recovery_timeout보다 오래 걸리면 플레이어만 정리되고 VoiceClient는 캐시에 남는다.
    이때 channel.connect()는 'Already connected to a voice channel.'로 실패한다.
    재연결 중인 VoiceClient를 강제로 끊으면 discord.py의 재연결 태스크가 나중에 새
    연결까지 정리하므로, 재연결이 끝나기를 기다렸다가 재사용한다.
    """
    voice_client = guild.voice_client
    if voice_client is None:
        return await channel.connect()

    loop = asyncio.get_running_loop()
    deadline = loop.time() + recovery_timeout
    while not voice_client.is_connected():
        if guild.voice_client is None:
            # discord.py가 재연결을 포기하고 연결을 정리했다.
            return await channel.connect()
        if loop.time() >= deadline:
            raise RuntimeError("음성 연결을 복구하는 중입니다. 잠시 후 다시 시도해주세요.")
        await asyncio.sleep(VOICE_RECOVERY_POLL)

    if voice_client.channel != channel:
        await voice_client.move_to(channel)
        if voice_client.channel != channel:
            raise RuntimeError("음성 채널을 이동하지 못했습니다.")
    return voice_client


class PlaybackCog(MusicCog):
    def __init__(
        self, bot: commands.Bot, registry: PlayerRegistry, embeds: EmbedFactory,
        settings: Settings, resolver: TrackResolver,
    ) -> None:
        super().__init__(bot, registry, embeds, settings)
        self.resolver = resolver
        self._connect_locks: dict[int, asyncio.Lock] = {}

    @app_commands.command(name="재생", description="YouTube에서 노래/플레이리스트를 재생합니다.")
    @app_commands.describe(query="재생할 노래/플레이리스트의 제목 또는 URL")
    @app_commands.guild_only()
    async def play(self, interaction: discord.Interaction, query: str) -> None:
        # 1) 사전 확인: 사용자가 음성 채널에 있는가 (defer 이전, 즉시 응답)
        user_voice = getattr(interaction.user, "voice", None)
        if not user_voice or not user_voice.channel:
            await self.warn(interaction, "먼저 음성 채널에 접속해주세요.")
            return
        channel = user_voice.channel

        # 2) 봇이 이미 다른 채널에서 재생 중이면 거절
        player = self.registry.get(interaction.guild.id)
        if player and player.is_connected() and channel != player.voice_channel:
            await self.warn(interaction, "봇이 다른 음성 채널에서 재생 중입니다. 같은 채널에서 사용해주세요.")
            return

        await interaction.response.defer(thinking=True)

        # 3) 플레이어 확보 (연결). 동시에 들어온 /재생이 서로의 연결을 덮어쓰지 않도록
        #    길드별로 직렬화하고, 대기 후 다른 요청이 만든 플레이어를 다시 확인한다.
        async with self._connect_locks.setdefault(interaction.guild.id, asyncio.Lock()):
            player = self.registry.get(interaction.guild.id)
            # 음성 연결이 잠깐 끊긴 플레이어는 바로 정리하지 않고 discord.py의 재연결을 기다린다.
            if player and not player.is_connected() and not await player.wait_for_reconnect():
                await player.destroy(notify=False)
                player = None
            if player and channel != player.voice_channel:
                await self.respond(interaction, self.embeds.warning(
                    "봇이 다른 음성 채널에서 재생 중입니다. 같은 채널에서 사용해주세요."
                ))
                return
            if player is None:
                try:
                    voice_client = await connect_voice(
                        interaction.guild, channel,
                        recovery_timeout=self.settings.voice_recovery_timeout,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.error("[%s] 음성 연결 실패 - %s", interaction.guild.name, exc, exc_info=True)
                    await self.respond(
                        interaction, self.embeds.error(f"음성 채널 연결 실패: {escape_text(str(exc))}"),
                    )
                    return
                player = self.registry.create(
                    guild=interaction.guild, text_channel=interaction.channel,
                    voice_client=voice_client,
                )
        player.set_text_channel(interaction.channel)

        # 4) 해석
        try:
            result = await self.resolver.resolve(query, interaction.user.mention)
        except yt_dlp.utils.DownloadError as exc:
            await self.respond(interaction, self.embeds.error(self._download_error_message(exc)))
            return
        except Exception as exc:  # noqa: BLE001
            logger.error("[%s] 정보 검색 실패 - %s", interaction.guild.name, exc, exc_info=True)
            await self.respond(
                interaction,
                self.embeds.error(f"음악 정보를 가져오는 중 오류 발생: {escape_text(str(exc))}"),
            )
            return

        if result is None:
            await self.respond(interaction, self.embeds.error("검색 결과가 없거나 처리 중 오류가 발생했습니다."))
            return

        # 해석하는 동안 플레이어가 정리됐으면(빈 채널 종료, /정지 등) 곡을 넣어도 재생되지 않는다.
        # 음성 연결이 잠깐 끊긴 경우에는 재연결을 기다린다.
        if not player.is_connected() and not await player.wait_for_reconnect():
            await self.respond(interaction, self.embeds.warning(
                "곡 정보를 가져오는 동안 재생이 종료되었습니다. 다시 시도해주세요."
            ))
            return

        # 5) 대기열 추가
        if isinstance(result, PlaylistResolution):
            if not result.tracks:
                await self.respond(
                    interaction,
                    self.embeds.warning(f"플레이리스트 '{escape_text(result.title)}'에서 유효한 곡을 찾지 못했습니다."),
                )
                return
            player.set_playlist(result.original_url, result.next_start_index, interaction.user.mention)
            count = player.add_tracks(result.tracks)
            await self.respond(
                interaction,
                self.embeds.playlist_added(result.title, count=count, requester=interaction.user.mention),
            )
        else:
            player.add_track(result.track)
            await self.respond(
                interaction,
                self.embeds.track_added(result.track, queue_position=player.queue_size),
            )

    @staticmethod
    def _download_error_message(exc: Exception) -> str:
        text = str(exc)
        if any(
            marker in text
            for marker in ("is not available", "is unavailable", "has been removed", "Private video")
        ):
            return "해당 영상을 찾을 수 없거나 비공개 영상입니다."
        # generic 추출기를 끄면 yt-dlp는 "Unsupported URL" 대신 이 문구를 낸다.
        if "Unsupported URL" in text or "No suitable extractor" in text:
            return "지원하지 않는 URL 형식입니다."
        # 오류 문구에는 곡 제목이나 사용자가 입력한 URL이 들어갈 수 있다.
        return f"영상을 가져오는 중 오류 발생: {escape_text(text)}"

    @app_commands.command(name="스킵", description="현재 재생 중인 곡을 건너뜁니다.")
    @app_commands.guild_only()
    async def skip(self, interaction: discord.Interaction) -> None:
        player = await self.require_control(interaction)
        if not player:
            return
        skipped = player.skip()
        if skipped is None:
            await self.warn(interaction, "재생 중인 곡이 없습니다.")
            return
        await self.respond(
            interaction,
            self.embeds.success(f"**{display_title(skipped.title, 40)}** 건너뛰었습니다."),
        )

    @app_commands.command(name="정지", description="음악 재생을 중지하고 봇을 퇴장시킵니다.")
    @app_commands.guild_only()
    async def stop(self, interaction: discord.Interaction) -> None:
        if self.registry.get(interaction.guild.id) is None and interaction.guild.voice_client:
            if not await self._disconnect_leftover_voice(interaction):
                return
        else:
            player = await self.require_control(interaction)
            if not player:
                return
            await player.destroy(notify=False)
        await self.respond(
            interaction,
            self.embeds.message(f"{Emoji.STOP} 음악 재생을 중지하고 연결을 종료했습니다."),
        )

    async def _disconnect_leftover_voice(self, interaction: discord.Interaction) -> bool:
        """플레이어 없이 남은 음성 연결을 끊는다. 끊었으면 True, 경고만 보냈으면 False.

        플레이어를 정리한 뒤에 discord.py의 재연결이 끝나면 봇이 플레이어 없이 채널에 남는다.
        """
        voice_client = interaction.guild.voice_client
        if not voice_client.is_connected():
            # 재연결 중인 연결을 끊으면 discord.py의 재연결 태스크가 나중에 새 연결까지 정리한다.
            await self.warn(interaction, "음성 연결을 복구하는 중입니다. 잠시 후 다시 시도해주세요.")
            return False
        if not await self.require_same_channel(interaction, voice_client.channel):
            return False
        await voice_client.disconnect(force=True)
        return True

    @app_commands.command(name="일시정지", description="음악 재생을 일시정지합니다.")
    @app_commands.guild_only()
    async def pause(self, interaction: discord.Interaction) -> None:
        player = await self.require_control(interaction)
        if not player:
            return
        if await player.pause():
            await self.respond(interaction, self.embeds.message(f"{Emoji.PAUSE} 일시정지되었습니다."))
        else:
            await self.warn(interaction, "재생 중인 곡이 없습니다.")

    @app_commands.command(name="재개", description="일시정지된 음악을 다시 재생합니다.")
    @app_commands.guild_only()
    async def resume(self, interaction: discord.Interaction) -> None:
        player = await self.require_control(interaction)
        if not player:
            return
        if await player.resume():
            await self.respond(interaction, self.embeds.success("재생을 재개합니다."))
        else:
            await self.warn(interaction, "일시정지된 곡이 없습니다.")

    @app_commands.command(name="현재곡", description="현재 재생 중인 곡 정보를 표시합니다.")
    @app_commands.guild_only()
    async def now_playing(self, interaction: discord.Interaction) -> None:
        player = await self.require_player(interaction)
        if not player:
            return
        if not player.current:
            await self.warn(interaction, "현재 재생 중인 곡이 없습니다.")
            return
        await interaction.response.defer()
        embed = self.embeds.progress(
            player.current, volume=player.volume, repeat_mode=player.repeat_mode,
            queue_size=player.queue_size, position=player.playback_position(),
        )
        await self.respond(interaction, embed)
