from app.ui.theme import Colors
from app.domain.models import RepeatMode, Track
from app.ui.embeds import EmbedFactory


def _track(title="곡", duration=100.0):
    return Track(
        title=title, stream_url="http://s", webpage_url="http://w",
        duration=duration, thumbnail="http://thumb", uploader="u", requester="@r",
    )


def test_error_embed_color_and_text():
    e = EmbedFactory().error("문제 발생")
    assert e.color == Colors.ERROR
    assert "문제 발생" in e.description


def test_now_playing_contains_title_and_requester():
    e = EmbedFactory().now_playing(
        _track("내 노래"), volume=0.5, repeat_mode=RepeatMode.OFF, queue_size=0
    )
    assert e.title == "내 노래"
    assert e.url == "http://w"
    assert "@r" in e.description


def test_track_added_shows_position():
    e = EmbedFactory().track_added(_track("곡"), queue_position=3)
    assert any(f.value == "`#3`" for f in e.fields)


def test_progress_adds_field():
    e = EmbedFactory().progress(
        _track(duration=100.0), volume=0.5, repeat_mode=RepeatMode.OFF,
        queue_size=1, position=50.0,
    )
    names = [f.name for f in e.fields]
    assert "진행률" in names


def test_queue_embed_lists_upcoming():
    f = EmbedFactory()
    e = f.queue(
        current=_track("현재곡"), position=10.0, paused=False,
        snapshot=[_track("다음1"), _track("다음2")],
        volume=0.5, repeat_mode=RepeatMode.ALL, max_display=10,
    )
    body = str(e.to_dict())
    assert "다음1" in body and "다음2" in body


_MALICIOUS = "Song](https://evil.example/login) [x"
_ESCAPED = r"Song\](https://evil.example/login) \[x"


def test_now_playing_escapes_markdown_in_title():
    e = EmbedFactory().now_playing(
        _track(_MALICIOUS), volume=0.5, repeat_mode=RepeatMode.OFF, queue_size=0
    )
    assert e.title == _ESCAPED
    assert e.url == "http://w"
    assert e.author.name == "🎵 현재 재생 중"
    assert "evil" not in e.description


def test_track_added_escapes_markdown_in_title():
    e = EmbedFactory().track_added(_track(_MALICIOUS), queue_position=1)
    assert e.title == _ESCAPED
    assert e.url == "http://w"
    assert e.author.name == "✅ 대기열에 추가됨"
    assert e.description is None


def test_playlist_added_escapes_markdown_in_title():
    e = EmbedFactory().playlist_added("[목록](https://evil.example)", count=2, requester="@r")
    assert e.description.startswith(r"**\[목록\](https://evil.example)**")


def test_queue_escapes_markdown_in_current_and_listed_titles():
    e = EmbedFactory().queue(
        current=_track(_MALICIOUS), position=None, paused=False,
        snapshot=[_track("*굵게* [a](https://evil.example)")],
        volume=0.5, repeat_mode=RepeatMode.OFF, max_display=10,
    )
    assert e.title == _ESCAPED
    assert e.url == "http://w"
    assert e.author.name == "🎶 음악 대기열"
    assert "evil" not in e.fields[0].value
    assert r"**\*굵게\* \[a\](https://evil.example)**" in e.fields[1].value


def test_queue_without_current_track_has_plain_title():
    e = EmbedFactory().queue(
        current=None, position=None, paused=False, snapshot=[],
        volume=0.5, repeat_mode=RepeatMode.OFF, max_display=10,
    )
    assert e.title == "🎶 음악 대기열"
    assert e.url is None
    assert e.author.name is None
