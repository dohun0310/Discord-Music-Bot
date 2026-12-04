from app.domain.models import RepeatMode, Track
from app.domain.queue import TrackQueue
from app.domain.playback import decide_next_track


def _track(title):
    return Track(
        title=title, stream_url="http://s/" + title, webpage_url="http://w",
        duration=None, thumbnail=None, uploader="u", requester="@r",
    )


def test_off_returns_queue_head():
    q = TrackQueue()
    q.add(_track("a"))
    history: list = []
    nxt = decide_next_track(RepeatMode.OFF, None, q, history)
    assert nxt.title == "a"
    assert q.is_empty()
    assert history == []


def test_one_returns_current_without_consuming():
    q = TrackQueue()
    q.add(_track("a"))
    cur = _track("current")
    nxt = decide_next_track(RepeatMode.ONE, cur, q, [])
    assert nxt is cur
    assert q.size() == 1  # 큐를 소비하지 않음


def test_all_records_history():
    q = TrackQueue()
    q.add(_track("a"))
    history: list = []
    nxt = decide_next_track(RepeatMode.ALL, None, q, history)
    assert nxt.title == "a"
    assert [t.title for t in history] == ["a"]


def test_all_refills_from_history_when_empty():
    q = TrackQueue()
    history = [_track("a"), _track("b")]
    nxt = decide_next_track(RepeatMode.ALL, None, q, history)
    assert nxt.title == "a"
    # 히스토리에서 큐로 복원 후, 첫 곡을 다시 히스토리에 기록
    assert [t.title for t in q.snapshot()] == ["b"]
    assert [t.title for t in history] == ["a"]


def test_empty_returns_none():
    assert decide_next_track(RepeatMode.OFF, None, TrackQueue(), []) is None


def test_error_end_is_failure():
    from app.domain.playback import is_playback_failure

    assert is_playback_failure(True, 50.0, 100.0) is True


def test_instant_end_of_long_track_is_failure():
    from app.domain.playback import is_playback_failure

    assert is_playback_failure(False, 0.5, 100.0) is True


def test_short_track_fast_end_is_not_failure():
    from app.domain.playback import is_playback_failure

    assert is_playback_failure(False, 0.5, 5.0) is False


def test_normal_end_is_not_failure():
    from app.domain.playback import is_playback_failure

    assert is_playback_failure(False, 99.0, 100.0) is False


def test_unknown_elapsed_or_duration_is_not_failure():
    from app.domain.playback import is_playback_failure

    assert is_playback_failure(False, None, 100.0) is False
    assert is_playback_failure(False, 0.5, None) is False


def test_end_without_audio_is_failure():
    from app.domain.playback import is_playback_failure

    # 403 재시도 후 ~4초 만에 정상 종료해도 오디오가 없으면 실패
    assert is_playback_failure(False, 4.0, 240.0, received_audio=False) is True
    assert is_playback_failure(False, 4.0, None, received_audio=False) is True


def test_end_with_audio_keeps_time_rule():
    from app.domain.playback import is_playback_failure

    assert is_playback_failure(False, 4.0, 240.0, received_audio=True) is False
    assert is_playback_failure(False, 0.5, 100.0, received_audio=True) is True
