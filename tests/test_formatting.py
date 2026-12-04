from app.ui.formatting import (
    create_progress_bar,
    display_title,
    escape_text,
    format_time,
    truncate_string,
)


def test_format_time_none():
    assert format_time(None) == "--:--"


def test_format_time_minutes_seconds():
    assert format_time(75) == "01:15"


def test_format_time_hours():
    assert format_time(3661) == "1:01:01"


def test_progress_bar_zero_total():
    assert create_progress_bar(0, 0, 10) == "▬" * 10


def test_progress_bar_midpoint_has_head():
    bar = create_progress_bar(5, 10, 10)
    assert "🔘" in bar
    assert len(bar.replace("🔘", "X")) == 10


def test_truncate_short_unchanged():
    assert truncate_string("abc", 10) == "abc"


def test_truncate_long_adds_suffix():
    out = truncate_string("abcdefghij", 5)
    assert out.endswith("...")
    assert len(out) == 5


def test_escape_text_escapes_masked_link_brackets():
    title = "Song](https://evil.example/login) [x"
    assert escape_text(title) == r"Song\](https://evil.example/login) \[x"


def test_escape_text_escapes_complete_masked_link():
    assert escape_text("[a](https://evil.example)") == r"\[a\](https://evil.example)"


def test_escape_text_escapes_formatting_and_backslash():
    assert escape_text(r"*a* _b_ \]") == r"\*a\* \_b\_ \\\]"


def test_display_title_escapes_after_truncation():
    # 잘린 위치 바로 앞의 '*'가 이스케이프 백슬래시와 함께 남아야 한다.
    title = "a" * 46 + "*" + "bbbb"
    assert display_title(title, 50) == "a" * 46 + r"\*..."


def test_display_title_short_title_only_escaped():
    assert display_title("[x]", 50) == r"\[x\]"
