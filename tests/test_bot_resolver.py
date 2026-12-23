"""합성 루트가 설정값으로 조립한 resolver 테스트."""

import yt_dlp

from app.bot import build_bot
from app.config import Settings


async def test_resolver_uses_first_batch_size_from_settings(monkeypatch):
    requested = []

    def fake_extract_info(self, query, download=False):
        requested.append(self.params["playlist_items"])
        return {"title": "리스트", "webpage_url": "http://list", "entries": [
            dict(url="http://stream", title=title, webpage_url="http://watch") for title in ("a", "b")
        ]}

    monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", fake_extract_info)
    bot = build_bot(Settings(bot_token="토큰", log_level="INFO", playlist_first_batch_size=2))
    try:
        await bot.setup_hook()
        resolver = bot.get_cog("PlaybackCog").resolver
        result = await resolver.resolve("https://www.youtube.com/playlist?list=x", "@r")
        assert [t.title for t in result.tracks] == ["a", "b"]
        assert requested == ["1-2"]
    finally:
        await bot.close()
