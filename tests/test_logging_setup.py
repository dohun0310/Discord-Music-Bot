import logging

import pytest

from app.logging_setup import configure_logging, parse_log_level


@pytest.mark.parametrize("value, expected", [
    ("DEBUG", logging.DEBUG),
    ("debug ", logging.DEBUG),
    (" warning", logging.WARNING),
    ("Error", logging.ERROR),
])
def test_parse_log_level_accepts_level_names(value, expected):
    assert parse_log_level(value) == expected


@pytest.mark.parametrize("value", ["root", "verbose", "", "basicConfig"])
def test_parse_log_level_rejects_unknown_values(value):
    assert parse_log_level(value) is None


def test_configure_logging_warns_on_unknown_level(caplog):
    with caplog.at_level(logging.WARNING, logger="app.logging_setup"):
        configure_logging("root")
    assert "알 수 없는 LOG_LEVEL" in caplog.text


def test_configure_logging_does_not_warn_on_valid_level(caplog):
    with caplog.at_level(logging.WARNING, logger="app.logging_setup"):
        configure_logging("debug ")
    assert "알 수 없는 LOG_LEVEL" not in caplog.text
