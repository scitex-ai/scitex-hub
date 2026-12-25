"""Secrets never reach errors.log or stderr.

The error store scrubs its own copy; this covers the other handlers. Console
and file logs get shipped, copied and read by agents, so every handler in
LOGGING carries the ``scrub_secrets`` filter. These tests build the REAL
handler definitions from settings_logging (filters resolved by name, exactly
as dictConfig would) and read back what was written.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import logging.handlers
from pathlib import Path

import pytest

SETTINGS_DIR = Path(__file__).resolve().parents[2] / "config" / "settings"

# Test-only values shaped like real secrets. None is a real credential.
DB_PASSWORD = "pw-Qz81LmXp22"  # pragma: allowlist secret
API_TOKEN = "tok-Hh7Kk9Jj3Ll5"  # pragma: allowlist secret
BEARER = "bearerValue7788990011"  # pragma: allowlist secret
GITHUB = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4"
HOME_USER = "bob-private-name"
PLANTED = (DB_PASSWORD, API_TOKEN, BEARER, GITHUB, HOME_USER)


def _load(module_filename: str):
    path = SETTINGS_DIR / module_filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LOGGING = _load("settings_logging.py").LOGGING


def _filter_from_config(name: str) -> logging.Filter:
    spec = dict(LOGGING["filters"][name])
    module_path, cls_name = spec.pop("()").rsplit(".", 1)
    return getattr(importlib.import_module(module_path), cls_name)(**spec)


def _with_configured_filters(handler: logging.Handler, handler_name: str):
    for name in LOGGING["handlers"][handler_name].get("filters", []):
        if name.startswith("require_debug"):
            continue  # environment gate, not under test here
        handler.addFilter(_filter_from_config(name))
    fmt = LOGGING["formatters"][LOGGING["handlers"][handler_name]["formatter"]]
    handler.setFormatter(logging.Formatter(fmt["format"], style=fmt.get("style", "%")))
    return handler


class _ConnectionFailed(Exception):
    pass


def _log_failure(logger: logging.Logger) -> None:
    try:
        raise _ConnectionFailed(
            f"postgres://hub:{DB_PASSWORD}@db/hub refused; header "
            f"Authorization: Bearer {BEARER}; key {GITHUB}"
        )
    except _ConnectionFailed:
        logger.exception(
            "sync failed api_key=%s in /home/%s/proj/x.py", API_TOKEN, HOME_USER
        )


@pytest.fixture
def logger():
    log = logging.getLogger("tests.config.log_secret_scrubbing")
    log.propagate = False
    log.setLevel(logging.DEBUG)
    yield log
    for handler in list(log.handlers):
        log.removeHandler(handler)
        handler.close()


def test_errors_log_never_contains_a_planted_secret(logger, tmp_path):
    # Arrange
    path = tmp_path / "errors.log"
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000)
    logger.addHandler(_with_configured_filters(handler, "error_file"))
    # Act
    _log_failure(logger)
    handler.flush()
    # Assert
    text = path.read_text()
    assert ("[Filtered]" in text, [s for s in PLANTED if s in text]) == (True, [])


def test_stderr_never_contains_a_planted_secret(logger, capsys):
    # Arrange
    import sys

    handler = logging.StreamHandler(sys.stderr)
    logger.addHandler(_with_configured_filters(handler, "console"))
    # Act
    _log_failure(logger)
    # Assert
    err = capsys.readouterr().err
    assert ("[Filtered]" in err, [s for s in PLANTED if s in err]) == (True, [])


def test_the_traceback_is_kept_but_scrubbed(logger, tmp_path):
    # Arrange
    path = tmp_path / "errors.log"
    handler = logging.FileHandler(path)
    logger.addHandler(_with_configured_filters(handler, "error_file"))
    # Act
    _log_failure(logger)
    handler.flush()
    # Assert
    text = path.read_text()
    assert ("Traceback" in text, "_ConnectionFailed" in text) == (True, True)


def test_info_records_are_left_alone_to_stay_cheap(logger, tmp_path):
    # Arrange
    from apps.infra.errors_app.scrub import ScrubSecretsFilter

    record = logging.LogRecord(
        "x", logging.INFO, __file__, 1, "token=%s", (API_TOKEN,), None
    )
    # Act
    ScrubSecretsFilter().filter(record)
    # Assert
    assert record.args == (API_TOKEN,)


def test_every_base_handler_carries_the_scrub_filter():
    # Arrange
    handlers = LOGGING["handlers"]
    # Act
    missing = [
        name
        for name, h in handlers.items()
        if "scrub_secrets" not in h.get("filters", [])
    ]
    # Assert
    assert missing == []


def test_an_environment_handler_added_later_is_scrubbed_too():
    # Arrange
    merge = importlib.import_module("config.settings._logging_merge")
    override = {
        "handlers": {"extra_file": {"class": "logging.NullHandler"}},
        "loggers": {"tests.extra": {"handlers": ["extra_file"], "level": "ERROR"}},
    }
    # Act
    merged = merge.merge_logging(LOGGING, override)
    # Assert
    assert merged["handlers"]["extra_file"]["filters"][0] == "scrub_secrets"


def test_a_handler_without_the_filter_is_refused_by_the_wiring_check():
    # Arrange
    import copy

    merge = importlib.import_module("config.settings._logging_merge")
    config = copy.deepcopy(LOGGING)
    config["handlers"]["error_file"]["filters"].remove("scrub_secrets")
    # Act
    problems = merge.check_logging_wiring(config, LOGGING)
    # Assert
    assert any("scrub_secrets" in p and "error_file" in p for p in problems)
