import discord

from app.domain.models import Track
from app.services.audio import FFmpegSourceFactory, TrackedVolumeTransformer


def _track():
    return Track(
        title="t", stream_url="http://stream", webpage_url="http://w",
        duration=None, thumbnail=None, uploader="u", requester="@r",
    )


class _FakeSource:
    def __init__(self, url, **opts):
        self.url = url
        self.opts = opts


class _FakeTransformer:
    def __init__(self, source, volume):
        self.source = source
        self.volume = volume


def test_create_wraps_stream_url_with_volume():
    factory = FFmpegSourceFactory(
        ffmpeg_options={"options": "-vn"},
        source_cls=_FakeSource,
        transformer_cls=_FakeTransformer,
    )
    result = factory.create(_track(), volume=0.7)
    assert isinstance(result, _FakeTransformer)
    assert result.volume == 0.7
    assert result.source.url == "http://stream"
    assert result.source.opts == {"options": "-vn"}


class _PCMSource(discord.AudioSource):
    def __init__(self, frames):
        self._frames = list(frames)

    def read(self):
        return self._frames.pop(0) if self._frames else b""

    def is_opus(self):
        return False


def test_default_factory_returns_tracked_transformer():
    factory = FFmpegSourceFactory(
        ffmpeg_options={}, source_cls=lambda url, **opts: _PCMSource([]),
    )
    result = factory.create(_track(), volume=0.5)
    assert isinstance(result, TrackedVolumeTransformer)
    assert result.volume == 0.5


def test_tracked_transformer_stays_false_without_audio():
    source = TrackedVolumeTransformer(_PCMSource([]), volume=1.0)
    assert source.read() == b""
    assert source.received_audio is False


def test_tracked_transformer_marks_received_audio():
    source = TrackedVolumeTransformer(_PCMSource([b"\x01\x00" * 1920]), volume=1.0)
    assert source.received_audio is False
    assert source.read()
    assert source.received_audio is True
    assert source.read() == b""
    assert source.received_audio is True  # EOF 이후에도 유지
